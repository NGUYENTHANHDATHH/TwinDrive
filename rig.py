"""Phase 3: sensor rig (6 cameras + LiDAR + 5 radars) built from nuScenes calibrated_sensor, mounted in
CARLA, plus the sensor-fidelity metrics of PLAN.md group B.

Rig file (JSON) is what a customer swaps to use another sensor set. Poses are in the CARLA ego frame:
origin = nuScenes ego origin (rear axle, on the ground), x forward, y right, z up; rotation is CARLA
(pitch, yaw, roll) in degrees.
  {"cameras": [{"name", "width", "height", "fov", "location", "rotation"}],
   "lidars":  [{"name", "location", "rotation", "attributes"}],
   "radars":  [{"name", "location", "rotation", "attributes"}]}
Entries built from nuScenes also keep "intrinsic" and "nuscenes" (the real extrinsic) for the GT 2D IoU.

Camera: R_carla = S @ R_cam @ B (nuScenes camera axes: x right, y down, z forward; CARLA camera: x forward,
y right, z up), fov = 2 atan(W / (2 fx)). LiDAR / radar: R_carla = S @ R @ S (only the handedness flips).
CARLA puts the principal point at the image center; nuScenes' is off by a few to tens of px. The GT 2D IoU
shows that gap; it is reported, not corrected.

python rig.py --check ...: on a running CARLA, compares each camera mount with carla.Transform.get_matrix()
and runs the landmark test (a car 10 m along each optical axis must land in the image center).
"""
import argparse
import json
import math
import queue

import numpy as np

import convert as cv
from refine import in_box

B = np.array([[0.0, 1.0, 0.0], [0.0, 0.0, -1.0], [1.0, 0.0, 0.0]])
# HDL-32E as used by nuScenes: 32 channels, 20 Hz. 1.39 M rays/s matches the real point count (~35k per sweep)
# only because CARLA's defaults, not set here, drop points at random (dropoff_general_rate 0.45, plus an
# intensity-based drop) and add no range noise (noise_stddev 0); 700k gave half. Checked on CARLA 1.0, 2026-12-10.
LIDAR_ATTRS = {"channels": 32, "range": 70, "rotation_frequency": 20, "points_per_second": 1390000,
               "upper_fov": 10, "lower_fov": -30}
# shortcut: one cone for the ARS 408 (real: near mode +-60 deg / 70 m and far mode +-9 deg / 250 m);
# 2500 rays/s = ~125 per 0.05 s tick, the size of one real radar sweep. Split the modes if far objects matter.
RADAR_ATTRS = {"horizontal_fov": 120, "vertical_fov": 15, "range": 100, "points_per_second": 2500}
MIN_MASK_PX = 100  # PLAN.md label spec: smaller masks are not visible enough to score


# ---------- rig ----------

def camera_mount(translation, rotation, K, width):
    R = cv.S @ cv.quat_to_matrix(rotation) @ B
    return {"location": (cv.S @ np.asarray(translation, float)).tolist(), "rotation": list(cv.carla_euler(R)),
            "fov": math.degrees(2 * math.atan(width / (2 * K[0][0])))}


def frame_mount(translation, rotation):
    R = cv.S @ cv.quat_to_matrix(rotation) @ cv.S
    return {"location": (cv.S @ np.asarray(translation, float)).tolist(), "rotation": list(cv.carla_euler(R))}


def build_rig(nusc, scene_token):
    """nuScenes rig of the scene's first sample (calibration is fixed within a scene)."""
    scene = nusc.get("scene", scene_token)
    sample = nusc.get("sample", scene["first_sample_token"])
    rig = {"source": f"nuScenes calibrated_sensor, {scene['name']}", "cameras": [], "lidars": [], "radars": []}
    for ch, token in sorted(sample["data"].items()):
        sd = nusc.get("sample_data", token)
        cs = nusc.get("calibrated_sensor", sd["calibrated_sensor_token"])
        real = {"translation": cs["translation"], "rotation": cs["rotation"]}
        if ch.startswith("CAM"):
            rig["cameras"].append({"name": ch, "width": sd["width"], "height": sd["height"],
                                   **camera_mount(cs["translation"], cs["rotation"], cs["camera_intrinsic"], sd["width"]),
                                   "intrinsic": cs["camera_intrinsic"], "nuscenes": real})
        elif ch.startswith("LIDAR"):
            rig["lidars"].append({"name": ch, **frame_mount(cs["translation"], cs["rotation"]),
                                  "attributes": LIDAR_ATTRS, "nuscenes": real})
        elif ch.startswith("RADAR"):
            rig["radars"].append({"name": ch, **frame_mount(cs["translation"], cs["rotation"]),
                                  "attributes": RADAR_ATTRS, "nuscenes": real})
    return rig


def load_rig(spec, nusc=None, scene_token=None):
    if spec == "nuscenes":
        return build_rig(nusc, scene_token)
    with open(spec) as f:
        return json.load(f)


def offset_rig(rig, off):
    """Phase 5 viewpoint variant: add yaw / pitch / fov (deg) to every camera and z (m) to every sensor.
    The real nuScenes extrinsic no longer holds, so the keys used by the GT 2D IoU are dropped."""
    out = json.loads(json.dumps(rig))
    for kind in ("cameras", "lidars", "radars"):
        for s in out[kind]:
            s["location"][2] += off.get("z", 0.0)
            if kind == "cameras":
                s["rotation"][0] += off.get("pitch", 0.0)
                s["rotation"][1] += off.get("yaw", 0.0)
                s["fov"] += off.get("fov", 0.0)
                s.pop("nuscenes", None)
                s.pop("intrinsic", None)
    out["source"] = f"{out.get('source', 'rig')}, offset {json.dumps(off)}"
    return out


# ---------- frames ----------

def transform_matrix(location, rotation):
    M = np.eye(4)
    M[:3, :3], M[:3, 3] = cv.carla_rotation_matrix(*rotation), location
    return M


def matrix_to_transform(M):
    return M[:3, 3], cv.carla_euler(M[:3, :3])


def ego_world_matrix(center, quat, anchor_loc, anchor_yaw):
    """nuScenes ego pose in ego0 (rear axle) -> CARLA world matrix of the ego frame."""
    return transform_matrix(*cv.local_to_world(*cv.to_carla(center, quat), anchor_loc, anchor_yaw))


def ego0_to_world(pts, anchor_loc, anchor_yaw):
    Ra = cv.carla_rotation_matrix(0.0, anchor_yaw, 0.0)
    return np.asarray(anchor_loc, float) + (np.asarray(pts, float) @ cv.S) @ Ra.T


def world_to_ego0(pts, anchor_loc, anchor_yaw):
    Ra = cv.carla_rotation_matrix(0.0, anchor_yaw, 0.0)
    return ((np.asarray(pts, float) - np.asarray(anchor_loc, float)) @ Ra) @ cv.S


def apply_matrix(M, pts):
    return np.asarray(pts, float) @ M[:3, :3].T + M[:3, 3]


def radar_xyz(det):
    """CARLA radar detections [velocity, azimuth, altitude, depth] -> sensor-frame xyz (x fwd, y right, z up)."""
    v, az, alt, d = det.T
    return np.c_[d * np.cos(alt) * np.cos(az), d * np.cos(alt) * np.sin(az), d * np.sin(alt)]


# ---------- projection and 2D boxes ----------

def box_corners(center, quat, size):
    w, l, h = size
    c = np.array([[sx * l / 2, sy * w / 2, sz * h / 2] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])
    return c @ cv.quat_to_matrix(quat).T + np.asarray(center, float)


def project_carla(pts_world, cam_M, width, height, fov):
    """World points -> pixels with CARLA's pinhole (principal point at the image center). Returns (uv, depth)."""
    p = apply_matrix(np.linalg.inv(cam_M), pts_world)  # x forward, y right, z up
    f = width / (2 * math.tan(math.radians(fov) / 2))
    return np.c_[width / 2 + f * p[:, 1] / p[:, 0], height / 2 - f * p[:, 2] / p[:, 0]], p[:, 0]


def project_nuscenes(pts_ego, translation, rotation, K):
    """nuScenes ego-frame points -> pixels with the real camera (devkit view_points). Returns (uv, depth)."""
    p = (np.asarray(pts_ego, float) - np.asarray(translation, float)) @ cv.quat_to_matrix(rotation)
    uv = p @ np.asarray(K, float).T
    return uv[:, :2] / uv[:, 2:], p[:, 2]


def bbox2d(uv, depth, width, height, min_depth=0.1):
    """2D box of projected corners clipped to the image; None if a corner is behind the camera or off-image."""
    if (depth < min_depth).any():
        return None
    x0, y0 = np.clip(uv.min(0), 0, [width, height])
    x1, y1 = np.clip(uv.max(0), 0, [width, height])
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


def iou2d(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


# ---------- CARLA images ----------

def bgra(image):
    return np.frombuffer(image.raw_data, np.uint8).reshape(image.height, image.width, 4)


def decode_instance(a):
    """BGRA instance-segmentation image -> (semantic tag, instance id) per pixel (id = G + 256 B).
    CARLA 0.9.16 writes actor.id; 1.0 writes the engine's AActor::GetUniqueID(): map it with instance_ids()."""
    return a[:, :, 2], a[:, :, 1].astype(np.int32) + 256 * a[:, :, 0].astype(np.int32)


def dominant_id(ids, background):
    """Most common id in `ids` that is not in `background`, or None."""
    vals, n = np.unique(ids[~np.isin(ids, list(background))], return_counts=True)
    return int(vals[n.argmax()]) if len(vals) else None


def decode_depth(a):
    """BGRA depth image -> meters."""
    a = a.astype(np.float64)
    return 1000.0 * (a[:, :, 2] + a[:, :, 1] * 256 + a[:, :, 0] * 65536) / (256 ** 3 - 1)


def mask_boxes(ids, keep, min_px=MIN_MASK_PX):
    """{id: (pixel count, (x0, y0, x1, y1))} for ids in `keep` with at least min_px pixels (one sort, no per-id scans)."""
    flat = ids.ravel()
    order = np.argsort(flat, kind="stable")
    s = flat[order]
    starts = np.r_[0, np.nonzero(np.diff(s))[0] + 1]
    counts = np.diff(np.r_[starts, len(s)])
    ys, xs = np.divmod(order, ids.shape[1])
    out = {}
    for st, n, i, x0, x1, y0, y1 in zip(starts, counts, s[starts], np.minimum.reduceat(xs, starts),
                                        np.maximum.reduceat(xs, starts), np.minimum.reduceat(ys, starts),
                                        np.maximum.reduceat(ys, starts)):
        if i in keep and n >= min_px:
            out[int(i)] = (int(n), (float(x0), float(y0), float(x1 + 1), float(y1 + 1)))
    return out


# ---------- metrics (group B) ----------

def count_in_box(pts_ego0, box, ground_cut=0.05):
    """Points inside a box (no margin). ground_cut drops CARLA's ray hits on the road right under the box."""
    m, _ = in_box(pts_ego0, box[0], box[1], box[2], 0.0, ground_cut)
    return int(m.sum())


def radial(points, origins, velocity_xy):
    """Radial speed (m/s, + = moving away) of a planar velocity seen from origins toward points."""
    u = np.asarray(points, float)[:, :2] - np.asarray(origins, float)[:, :2]
    u /= np.linalg.norm(u, axis=1, keepdims=True)
    return u @ np.asarray(velocity_xy, float)


def log_ratio(n_sim, n_real):
    return abs(math.log((n_sim + 1) / (n_real + 1)))


def summarize(rows, rows2d):
    """Group B summary from per-object rows and per-object-per-camera 2D rows."""
    def med(v):
        return round(float(np.median(v)), 3) if len(v) else None

    def block(rs):
        li = [r for r in rs if r["lidar_real"] > 0]
        ra = [r for r in rs if r["radar_real"] > 0]
        vs = [r for r in rs if r["radar_v_real"] is not None and r["radar_v_carla"] is not None]
        return {"objects": len(rs),
                "lidar_abs_log_ratio_median": med([log_ratio(r["lidar_carla"], r["lidar_real"]) for r in li]),
                "lidar_ratio_median": med([(r["lidar_carla"] + 1) / (r["lidar_real"] + 1) for r in li]),
                "radar_abs_log_ratio_median": med([log_ratio(r["radar_carla"], r["radar_real"]) for r in ra]),
                "radar_ratio_median": med([(r["radar_carla"] + 1) / (r["radar_real"] + 1) for r in ra]),
                "radar_v_err_mps_median_static": med([abs(r["radar_v_carla"] - r["radar_v_real"]) for r in vs if not r["moving"]]),
                "radar_v_err_mps_median_moving": med([abs(r["radar_v_carla"] - r["radar_v_real"]) for r in vs if r["moving"]]),
                "radar_v_err_mps_median_moving_track": med([abs(r["radar_v_track"] - r["radar_v_real"]) for r in vs if r["moving"]])}

    groups = {}
    for r in rows:
        groups.setdefault(cv.CATEGORY_GROUP.get(r["category"], r["category"]), []).append(r)
    cams = {}
    for r in rows2d:
        cams.setdefault(r["camera"], []).append(r)

    def block2d(rs):
        return {"masks": len(rs), **{f"{k}_median": med([r[k] for r in rs if r[k] is not None])
                                     for k in ("iou_carla", "iou_gt", "iou_gt_centered")}}
    big = [r for r in rows2d if r["mask_px"] >= 2000]  # small far masks are dominated by a few px of offset
    return {"all": block(rows), "per_group": {g: block(rs) for g, rs in sorted(groups.items())},
            "iou2d_masks_over_2000px": block2d(big),
            "iou2d": {"all": block2d(rows2d), **{c: block2d(rs) for c, rs in sorted(cams.items())}}}


# ---------- real-side references (nuScenes) ----------

def keyframe_samples(nusc, scene_token):
    """{t (s from the first sample, rounded to 1 us): sample} for the scene's keyframes."""
    first = s = nusc.get("sample", nusc.get("scene", scene_token)["first_sample_token"])
    out = {}
    while s:
        out[round((s["timestamp"] - first["timestamp"]) / 1e6, 6)] = s
        s = nusc.get("sample", s["next"]) if s["next"] else None
    return out


def annotation_counts(nusc, samples):
    """{(instance_token, t): (num_lidar_pts, num_radar_pts)} from the annotations."""
    out = {}
    for t, s in samples.items():
        for tok in s["anns"]:
            ann = nusc.get("sample_annotation", tok)
            out[(ann["instance_token"], t)] = (ann["num_lidar_pts"], ann["num_radar_pts"])
    return out


# ---------- one keyframe: save the sensor data and score it ----------

def _points(meas, n_fields=4):
    return np.frombuffer(meas.raw_data, np.float32).reshape(-1, n_fields)


def _meas_matrix(meas):
    tf = meas.transform
    return transform_matrix([tf.location.x, tf.location.y, tf.location.z], (tf.rotation.pitch, tf.rotation.yaw, tf.rotation.roll))


def record_keyframe(out_dir, t, data, rig_cfg, ego_pose, anchor, boxes, actor_key, cat_of, real, save=True):
    """Save one keyframe's sensor data and return the group-B rows.

    data: {sensor name: CARLA measurement} of this tick. ego_pose: nuScenes ego (rear axle) (center, quat)
    in ego0. anchor: (loc, yaw). boxes: (replayed boxes, annotated boxes), {key: (center, quat, [w, l, h])}
    in ego0. actor_key: {instance id (see instance_ids): key}. real: {"counts": {key: (n_lidar, n_radar)}, "radar": (P, V, O) real
    radar of this keyframe in ego0, "velocity": {key: v_xy or None}, "ego_velocity": v_xy}.
    Saved (ego frame = nuScenes ego frame at t): <CAM>.jpg, <CAM>_inst.png (raw CARLA BGR), <CAM>_depth.png
    (uint16 cm), <LIDAR>.npy [x, y, z, intensity], <RADAR>.npy [x, y, z, v_raw, v_comp, v_track].
    v_raw is CARLA's radial speed relative to the sensor; v_comp adds the ego motion back (what nuScenes'
    vx_comp/vy_comp give); CARLA reports 0 velocity for actors moved by transform, so v_comp is ~0 on
    moving objects too, and v_track is the radial speed of the object's track for points inside a box.
    """
    import cv2
    rep, gt = boxes
    ego_M = ego_world_matrix(ego_pose[0], ego_pose[1], *anchor)
    to_ego = np.linalg.inv(ego_M)
    R_e = cv.quat_to_matrix(ego_pose[1])
    if save:
        import os
        os.makedirs(out_dir, exist_ok=True)

    def ego_frame(pw):
        return apply_matrix(to_ego, pw) @ cv.S

    lidar = []
    for s in rig_cfg["lidars"]:
        p = _points(data[s["name"]])
        pw = apply_matrix(_meas_matrix(data[s["name"]]), p[:, :3])
        lidar.append(world_to_ego0(pw, *anchor))
        if save:
            np.save(f"{out_dir}/{s['name']}.npy", np.c_[ego_frame(pw), p[:, 3]].astype(np.float32))
    lidar = np.vstack(lidar) if lidar else np.zeros((0, 3))

    radar_p, radar_v, radar_vt = [], [], []
    for s in rig_cfg["radars"]:
        det = _points(data[s["name"]])
        M = _meas_matrix(data[s["name"]])
        pw = apply_matrix(M, radar_xyz(det))
        p0 = world_to_ego0(pw, *anchor)
        origin = np.repeat(world_to_ego0(M[None, :3, 3], *anchor), len(p0), axis=0)
        v_comp = det[:, 0] + (radial(p0, origin, real["ego_velocity"]) if len(p0) else 0.0)
        v_track = np.full(len(p0), np.nan)
        for key, box in rep.items():
            v = real["velocity"].get(key)
            if v is None or not len(p0):
                continue
            m, _ = in_box(p0, box[0], box[1], box[2], 0.0, 0.05)
            v_track[m] = radial(p0[m], origin[m], v)
        radar_p.append(p0), radar_v.append(v_comp), radar_vt.append(v_track)
        if save:
            np.save(f"{out_dir}/{s['name']}.npy", np.c_[ego_frame(pw), det[:, 0], v_comp, v_track].astype(np.float32))
    radar_p = np.vstack(radar_p) if radar_p else np.zeros((0, 3))
    radar_v, radar_vt = (np.concatenate(radar_v), np.concatenate(radar_vt)) if len(radar_p) else (np.zeros(0), np.zeros(0))

    rows = []
    P, V, O = real["radar"] if real.get("radar") is not None else (np.zeros((0, 3)), np.zeros((0, 2)), np.zeros((0, 2)))
    for key, box in rep.items():
        if key not in real["counts"]:
            continue
        n_lidar, n_radar = real["counts"][key]
        m_sim, _ = in_box(radar_p, box[0], box[1], box[2], 0.0, 0.05)
        m_real, _ = in_box(P, gt[key][0], gt[key][1], gt[key][2], 1.0, -1.0)  # real radar: wide box, as refine.py
        v = real["velocity"].get(key)
        rows.append({"instance_token": key, "category": cat_of[key], "t": round(t, 3),
                     "lidar_carla": count_in_box(lidar, box), "lidar_real": int(n_lidar),
                     "radar_carla": int(m_sim.sum()), "radar_real": int(n_radar),
                     "radar_v_carla": float(np.median(radar_v[m_sim])) if m_sim.any() else None,
                     "radar_v_track": float(np.nanmedian(radar_vt[m_sim])) if m_sim.any() and not np.isnan(radar_vt[m_sim]).all() else None,
                     "radar_v_real": float(np.median((V[m_real] * (lambda u: u / np.linalg.norm(u, axis=1, keepdims=True))(P[m_real, :2] - O[m_real])).sum(1))) if m_real.any() else None,
                     "moving": bool(v is not None and np.linalg.norm(v) > 0.5)})

    rows2d = []
    for c in rig_cfg["cameras"]:
        W, H, name = c["width"], c["height"], c["name"]
        inst = bgra(data[name + "_inst"])
        _, ids = decode_instance(inst)
        cam_M = _meas_matrix(data[name + "_inst"])
        for aid, (n, mbox) in mask_boxes(ids, set(actor_key)).items():
            key = actor_key[aid]
            if key not in rep:
                continue
            corners = ego0_to_world(box_corners(*rep[key]), *anchor)
            b_sim = bbox2d(*project_carla(corners, cam_M, W, H, c["fov"]), W, H)
            b_gt = b_gtc = None
            if "nuscenes" in c and key in gt:
                corners_e = (box_corners(*gt[key]) - np.asarray(ego_pose[0], float)) @ R_e  # ego0 -> ego frame at t
                K = np.asarray(c["intrinsic"], float)
                Kc = np.array([[K[0, 0], 0, W / 2], [0, K[0, 0], H / 2], [0, 0, 1]])  # CARLA's pinhole
                b_gt, b_gtc = (bbox2d(*project_nuscenes(corners_e, c["nuscenes"]["translation"], c["nuscenes"]["rotation"], k), W, H)
                               for k in (K, Kc))
            rows2d.append({"camera": name, "instance_token": key, "category": cat_of[key], "t": round(t, 3), "mask_px": n,
                           "iou_carla": None if b_sim is None else round(iou2d(mbox, b_sim), 3),
                           "iou_gt": None if b_gt is None else round(iou2d(mbox, b_gt), 3),
                           "iou_gt_centered": None if b_gtc is None else round(iou2d(mbox, b_gtc), 3)})
        if save:
            cv2.imwrite(f"{out_dir}/{name}.jpg", bgra(data[name])[:, :, :3], [cv2.IMWRITE_JPEG_QUALITY, 90])
            cv2.imwrite(f"{out_dir}/{name}_inst.png", inst[:, :, :3])
            if name + "_depth" in data:
                cm = np.clip(decode_depth(bgra(data[name + "_depth"])) * 100, 0, 65535).astype(np.uint16)
                cv2.imwrite(f"{out_dir}/{name}_depth.png", cm)
    return rows, rows2d


# ---------- CARLA sensors ----------

class Sensors:
    """Free-flying sensors moved with the ego frame each tick (no ego actor: its body would show up in the
    cameras and the LiDAR)."""

    def __init__(self, world):
        self.world, self.lib, self.items = world, world.get_blueprint_library(), {}

    def add(self, name, bp_id, attrs, mount_M, park):
        import carla
        bp = self.lib.find(bp_id)
        for k, v in attrs.items():
            if bp.has_attribute(k):
                bp.set_attribute(k, str(v))
        actor = self.world.spawn_actor(bp, carla.Transform(park))
        q = queue.Queue()
        actor.listen(q.put)
        self.items[name] = (actor, q, mount_M)

    def add_rig(self, rig, park, with_depth=True, rgb_only=False):
        for c in rig["cameras"]:
            attrs = {"image_size_x": c["width"], "image_size_y": c["height"], "fov": c["fov"]}
            M = transform_matrix(c["location"], c["rotation"])
            self.add(c["name"], "sensor.camera.rgb", attrs, M, park)
            if rgb_only:  # Phase 5 weather pass: labels come from the label pass
                continue
            self.add(c["name"] + "_inst", "sensor.camera.instance_segmentation", attrs, M, park)
            if with_depth:
                self.add(c["name"] + "_depth", "sensor.camera.depth", attrs, M, park)
        for kind, bp_id in (() if rgb_only else (("lidars", "sensor.lidar.ray_cast"), ("radars", "sensor.other.radar"))):
            for s in rig[kind]:
                self.add(s["name"], bp_id, s["attributes"], transform_matrix(s["location"], s["rotation"]), park)

    def move(self, ego_M):
        import carla
        out = []
        for actor, _, mount in self.items.values():
            loc, eul = matrix_to_transform(ego_M @ mount)
            out.append(carla.command.ApplyTransform(actor.id, carla.Transform(
                carla.Location(*map(float, loc)), carla.Rotation(pitch=float(eul[0]), yaw=float(eul[1]), roll=float(eul[2])))))
        return out

    def collect(self, frame, timeout=20):
        out = {}
        for name, (_, q, _) in self.items.items():
            d = q.get(timeout=timeout)
            while d.frame < frame:
                d = q.get(timeout=timeout)
            out[name] = d
        return out

    def actors(self):
        return [a for a, _, _ in self.items.values()]

    def stop(self):
        for a in self.actors():
            a.stop()


def instance_ids(world, actors, spot, ticks=3, size=128, fov=40.0, distance=10.0):
    """{actor.id: id the actor has in instance-segmentation images}. CARLA 1.0 draws AActor::GetUniqueID(),
    which Python cannot read, so each actor is shown alone to one camera at `spot` (empty sky, looking
    along +x) and the id it draws there is read back. actors: [(actor, carla.Transform to put it back at)]
    (get_transform() would give last tick's pose in synchronous mode). Synchronous mode only."""
    import carla
    bp = world.get_blueprint_library().find("sensor.camera.instance_segmentation")
    for k, v in (("image_size_x", size), ("image_size_y", size), ("fov", fov)):
        bp.set_attribute(k, str(v))
    cam = world.spawn_actor(bp, carla.Transform(spot))
    q = queue.Queue()
    cam.listen(q.put)

    def shot():
        for _ in range(ticks):  # a mesh moved in from far away renders wheels-only for its first 2 frames
            frame = world.tick()
        img = q.get(timeout=20)
        while img.frame < frame:
            img = q.get(timeout=20)
        return decode_instance(bgra(img))[1]

    half = max(2, int(size * 0.125))
    out = {}
    try:
        background = set(np.unique(shot()).tolist())
        for a, home in actors:
            bb = a.bounding_box.location
            a.set_transform(carla.Transform(carla.Location(spot.x + distance - bb.x, spot.y - bb.y, spot.z - bb.z)))
            found = dominant_id(shot()[size // 2 - half:size // 2 + half, size // 2 - half:size // 2 + half], background)
            if found is not None:
                out[a.id] = found
            a.set_transform(home)
    finally:
        cam.stop()
        cam.destroy()
    if len(set(out.values())) < len(out):
        raise RuntimeError("instance_ids: two actors read back the same id")
    return out


# ---------- landmark check ----------

def check(host, port, rig, distance=10.0, dump=None):
    """On a running CARLA: (1) each camera mount vs carla.Transform.get_matrix() and vs S R_cam B;
    (2) a car 10 m along each optical axis: projected center must be the image center, the car's mask must
    sit there, and the mask box must match the projected 3D box. Returns True when all pass."""
    import carla
    client = carla.Client(host, port)
    client.set_timeout(30)
    world = client.get_world()
    lib, wmap = world.get_blueprint_library(), world.get_map()
    ok = True
    for c in rig["cameras"]:
        tf = carla.Transform(carla.Location(*c["location"]), carla.Rotation(*c["rotation"]))  # (pitch, yaw, roll)
        got = np.array(tf.get_matrix())[:3, :3]
        want = cv.S @ cv.quat_to_matrix(c["nuscenes"]["rotation"]) @ B if "nuscenes" in c else got
        err = float(np.abs(got - want).max())
        ok &= err < 1e-5
        print(f"{c['name']:16s} get_matrix vs S R_cam B: max diff {err:.1e}")

    sp = wmap.get_spawn_points()[0]
    ego_M = transform_matrix([sp.location.x, sp.location.y, wmap.get_waypoint(sp.location).transform.location.z],
                             (0.0, sp.rotation.yaw, 0.0))
    original = world.get_settings()
    s = world.get_settings()
    s.synchronous_mode, s.fixed_delta_seconds = True, 0.05
    world.apply_settings(s)
    sensors, cars = Sensors(world), {}
    park = carla.Location(sp.location.x, sp.location.y, 1000.0)
    try:
        for c in rig["cameras"]:
            attrs = {"image_size_x": c["width"], "image_size_y": c["height"], "fov": c["fov"]}
            sensors.add(c["name"], "sensor.camera.instance_segmentation", attrs, transform_matrix(c["location"], c["rotation"]), park)
            cam_M = ego_M @ transform_matrix(c["location"], c["rotation"])
            target = apply_matrix(cam_M, [[distance, 0.0, 0.0]])[0]
            car = world.spawn_actor(lib.find("vehicle.tesla.model3"), carla.Transform(park))
            car.set_simulate_physics(False)
            yaw = math.degrees(math.atan2(cam_M[1, 0], cam_M[0, 0]))
            R = cv.carla_rotation_matrix(0.0, yaw, 0.0)
            bb = car.bounding_box.location
            origin = target - R @ [bb.x, bb.y, bb.z]  # put the box center (not the actor origin) on the axis
            home = carla.Transform(carla.Location(*map(float, origin)), carla.Rotation(yaw=yaw))
            car.set_transform(home)
            cars[c["name"]] = (car, target, cam_M, home)
        inst_id = instance_ids(world, [(v[0], v[3]) for v in cars.values()], carla.Location(park.x, park.y, park.z + 500))
        client.apply_batch_sync(sensors.move(ego_M), False)
        for _ in range(5):  # a mesh moved in from far away renders wheels-only for its first 2 frames
            frame = world.tick()
        data = sensors.collect(frame)
        print(f"landmark: a car {distance:.0f} m along each optical axis")
        for c in rig["cameras"]:
            car, target, cam_M, _ = cars[c["name"]]
            W, H = c["width"], c["height"]
            uv, _ = project_carla(target[None], cam_M, W, H, c["fov"])
            _, ids = decode_instance(bgra(data[c["name"]]))
            if dump:
                import cv2
                cv2.imwrite(f"{dump}/{c['name']}_inst.png", bgra(data[c["name"]])[:, :, :3])
            m = ids == inst_id.get(car.id, -1)
            if not m.any():
                print(f"{c['name']:16s} car not visible: FAIL")
                ok = False
                continue
            ys, xs = np.nonzero(m)
            centroid = np.array([xs.mean(), ys.mean()])
            verts = np.array([[v.x, v.y, v.z] for v in car.bounding_box.get_world_vertices(car.get_transform())])
            box = bbox2d(*project_carla(verts, cam_M, W, H, c["fov"]), W, H)
            iou = iou2d(box, (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)) if box else 0.0
            off_c = float(np.linalg.norm(uv[0] - [W / 2, H / 2]))
            box_c = np.array([(box[0] + box[2]) / 2, (box[1] + box[3]) / 2]) if box else np.array([0.0, 0.0])
            off_m = float(np.linalg.norm(box_c - [(xs.min() + xs.max() + 1) / 2, (ys.min() + ys.max() + 1) / 2]))
            good = off_c < 0.5 and off_m < 10 and iou > 0.5  # the 3D box's near face is bigger than the silhouette
            ok &= good
            print(f"{c['name']:16s} projected center off {off_c:.2f} px, mask centroid ({centroid[0]:.0f}, {centroid[1]:.0f}) "
                  f"vs center ({W / 2:.0f}, {H / 2:.0f}), box-center gap {off_m:.1f} px, 2D IoU {iou:.3f}: {'ok' if good else 'FAIL'}")
    finally:
        sensors.stop()
        client.apply_batch_sync([carla.command.DestroyActor(a.id) for a in sensors.actors() + [v[0] for v in cars.values()]], False)
        world.apply_settings(original)
    print("PASS" if ok else "FAIL")
    return ok


def main():
    ap = argparse.ArgumentParser(description="Phase 3 rig: write the nuScenes rig file, or check it in CARLA.")
    ap.add_argument("--dataroot", required=True)
    ap.add_argument("--version", default="v1.0-mini")
    ap.add_argument("--scene", required=True)
    ap.add_argument("--out", help="write the rig JSON here")
    ap.add_argument("--check", action="store_true", help="mount check + landmark test on a running CARLA")
    ap.add_argument("--dump", help="with --check: save the landmark instance images in this folder")
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=2000)
    a = ap.parse_args()
    from nuscenes.nuscenes import NuScenes
    nusc = NuScenes(version=a.version, dataroot=a.dataroot, verbose=False)
    scene = next((s for s in nusc.scene if s["name"] == a.scene), None)
    if scene is None:
        ap.error(f"scene {a.scene!r} not in {a.version}")
    rig = build_rig(nusc, scene["token"])
    if a.out:
        with open(a.out, "w") as f:
            json.dump(rig, f, indent=1)
        print("->", a.out)
    if a.check:
        raise SystemExit(0 if check(a.host, a.port, rig, dump=a.dump) else 1)


if __name__ == "__main__":
    main()
