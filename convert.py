"""Phase 1: nuScenes annotation -> CARLA actor transforms.

Frames:
  nuScenes global / ego : right-handed, x forward, y left, z up. Quaternion [w, x, y, z].
  ego0                  : nuScenes ego frame of the scene's first sample.
  CARLA (UE4)           : left-handed, x forward, y right, z up. Rotation(pitch, yaw, roll) in degrees.

convert_scene() keeps boxes in ego0 (nuScenes convention) so Phase 2 can lerp/SLERP there,
then calls to_carla() per tick. from_carla() is the inverse, used for the Phase 2 error check.
"""
import bisect
import json
import logging
import math
import zlib

import numpy as np

log = logging.getLogger(__name__)

S = np.diag([1.0, -1.0, 1.0])  # nuScenes <-> CARLA handedness flip (y -> -y)

# nuScenes category -> CARLA blueprint group. Categories not listed are dropped and logged.
CATEGORY_GROUP = {
    "vehicle.car": "car",
    "vehicle.emergency.police": "car",
    "vehicle.emergency.ambulance": "van",
    "vehicle.truck": "truck",
    "vehicle.bus.rigid": "bus",
    "vehicle.bus.bendy": "bus",
    "vehicle.motorcycle": "motorcycle",
    "vehicle.bicycle": "bicycle",
    "human.pedestrian.adult": "pedestrian",
    "human.pedestrian.child": "pedestrian",
    "human.pedestrian.construction_worker": "pedestrian",
    "human.pedestrian.police_officer": "pedestrian",
    "movable_object.trafficcone": "cone",
    "movable_object.barrier": "barrier",
}

# nuScenes measures a barrier's long side along the box y axis (size w > l); CARLA's barrier is long
# along actor x. Value: yaw in degrees (nuScenes convention) from the nuScenes box frame to the CARLA
# actor frame. Only 0 or 90 are supported.
GROUP_YAW_OFFSET = {"barrier": 90.0}


def yaw_offset(category):
    return GROUP_YAW_OFFSET.get(CATEGORY_GROUP.get(category), 0.0)


def _rot_z(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


# ---------- quaternion / rotation helpers ----------

def quat_to_matrix(q):
    w, x, y, z = np.asarray(q, dtype=float) / np.linalg.norm(q)
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
    ])


def matrix_to_quat(R):
    """Rotation matrix -> [w, x, y, z] with w >= 0 (Shepperd's method)."""
    t = np.trace(R)
    if t > 0:
        s = 2 * math.sqrt(t + 1)
        q = [s / 4, (R[2, 1] - R[1, 2]) / s, (R[0, 2] - R[2, 0]) / s, (R[1, 0] - R[0, 1]) / s]
    else:
        i = int(np.argmax(np.diag(R)))
        j, k = (i + 1) % 3, (i + 2) % 3
        s = 2 * math.sqrt(1 + R[i, i] - R[j, j] - R[k, k])
        q = [0.0] * 4
        q[0] = (R[k, j] - R[j, k]) / s
        q[1 + i] = s / 4
        q[1 + j] = (R[j, i] + R[i, j]) / s
        q[1 + k] = (R[k, i] + R[i, k]) / s
    q = np.array(q)
    return q if q[0] >= 0 else -q


def carla_rotation_matrix(pitch, yaw, roll):
    """Same matrix as carla.Transform(Location(), Rotation(pitch, yaw, roll)).get_matrix()[:3, :3]
    (LibCarla geom/Transform.h). Degrees in, local->world in CARLA's left-handed axes."""
    p, y, r = (math.radians(a) for a in (pitch, yaw, roll))
    cp, sp, cy, sy, cr, sr = math.cos(p), math.sin(p), math.cos(y), math.sin(y), math.cos(r), math.sin(r)
    return np.array([
        [cp * cy, cy * sp * sr - sy * cr, -cy * sp * cr - sy * sr],
        [cp * sy, sy * sp * sr + cy * cr, -sy * sp * cr + cy * sr],
        [sp, -cp * sr, cp * cr],
    ])


def carla_euler(R):
    """Inverse of carla_rotation_matrix. Do not use scipy here: it assumes right-handed Euler."""
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, R[2, 0]))))
    yaw = math.degrees(math.atan2(R[1, 0], R[0, 0]))
    roll = math.degrees(math.atan2(-R[2, 1], R[2, 2]))
    return pitch, yaw, roll


# ---------- frame conversions ----------

def global_to_ego0(center, quat, ego_t, ego_q):
    """Step 1: p = q0^-1 (p_global - t0), q = q0^-1 q_box."""
    R0 = quat_to_matrix(ego_q)
    p = R0.T @ (np.asarray(center, float) - np.asarray(ego_t, float))
    return p, matrix_to_quat(R0.T @ quat_to_matrix(quat))


def level(quat):
    """Keep only the yaw of a [w, x, y, z] quaternion. nuScenes global is level (ego z is always 0),
    but the first ego pose has some pitch/roll (scene-0061: 0.6 / -1.2 deg); using it as is would tilt
    the whole replayed scene against CARLA's level ground (0.6 deg = 0.23 m height error after 21 m)."""
    R = quat_to_matrix(quat)
    h = math.atan2(R[1, 0], R[0, 0]) / 2
    return np.array([math.cos(h), 0.0, 0.0, math.sin(h)])


def ego0_to_global(center, quat, ego_t, ego_q):
    R0 = quat_to_matrix(ego_q)
    p = R0 @ np.asarray(center, float) + np.asarray(ego_t, float)
    return p, matrix_to_quat(R0 @ quat_to_matrix(quat))


def to_carla(center, quat, bbox_location=(0.0, 0.0, 0.0), yaw_offset=0.0):
    """Steps 2-3: ego0 box center + quat -> CARLA actor origin (x, y, z) and (pitch, yaw, roll).

    bbox_location is the blueprint's actor.bounding_box.location (actor-local, CARLA axes):
    the actor origin is the box center minus that offset rotated into the world.
    yaw_offset: yaw_offset(category), turns the box frame into the actor frame (barriers).
    """
    R = S @ quat_to_matrix(quat) @ _rot_z(yaw_offset) @ S
    c = S @ np.asarray(center, float)
    origin = c - R @ np.asarray(bbox_location, float)
    return origin, carla_euler(R)


def from_carla(location, rotation, bbox_location=(0.0, 0.0, 0.0), yaw_offset=0.0):
    """Inverse of to_carla: actor transform -> ego0 box center + quat (nuScenes convention)."""
    R = carla_rotation_matrix(*rotation)
    c = np.asarray(location, float) + R @ np.asarray(bbox_location, float)
    return S @ c, matrix_to_quat(S @ R @ S @ _rot_z(yaw_offset).T)


# ---------- Phase 2: interpolation and anchor ----------

def slerp(q0, q1, a):
    """Shortest-path SLERP between [w, x, y, z] quaternions, a in [0, 1]."""
    q0, q1 = np.asarray(q0, float), np.asarray(q1, float)
    d = float(q0 @ q1)
    if d < 0:  # q and -q are the same rotation; without this flip SLERP takes the long way round
        q1, d = -q1, -d
    if d > 0.9995:
        q = q0 + a * (q1 - q0)
    else:
        th = math.acos(d)
        q = (math.sin((1 - a) * th) * q0 + math.sin(a * th) * q1) / math.sin(th)
    return q / np.linalg.norm(q)


def pose_at(track, t, interpolate=True):
    """track: [(t, center, quat, ...)] sorted by t (ego0, nuScenes convention).
    Returns (center, quat) at time t, or None outside the track (the object is not in the scene).
    interpolate=False (baseline) holds the last keyframe; True lerps the center and SLERPs the quat."""
    times = [f[0] for f in track]
    if t < times[0] - 1e-6 or t > times[-1] + 1e-6:
        return None
    i = max(0, min(bisect.bisect_right(times, t + 1e-9) - 1, len(track) - 1))
    _, c0, q0 = track[i][:3]
    if not interpolate or i == len(track) - 1:
        return np.asarray(c0, float), np.asarray(q0, float)
    t0, t1, (_, c1, q1) = track[i][0], track[i + 1][0], track[i + 1][:3]
    a = (t - t0) / (t1 - t0)
    return (1 - a) * np.asarray(c0, float) + a * np.asarray(c1, float), slerp(q0, q1, a)


def local_to_world(origin, euler, anchor_loc, anchor_yaw):
    """CARLA transform relative to the anchor (ego0 placed at anchor_loc, facing anchor_yaw) -> world."""
    Ra = carla_rotation_matrix(0.0, anchor_yaw, 0.0)
    return np.asarray(anchor_loc, float) + Ra @ np.asarray(origin, float), carla_euler(Ra @ carla_rotation_matrix(*euler))


def world_to_local(location, euler, anchor_loc, anchor_yaw):
    """Inverse of local_to_world."""
    Ra = carla_rotation_matrix(0.0, anchor_yaw, 0.0)
    return Ra.T @ (np.asarray(location, float) - np.asarray(anchor_loc, float)), carla_euler(Ra.T @ carla_rotation_matrix(*euler))


# ---------- Phase 2: box metrics (boxes = (center, quat, [w, l, h]), nuScenes convention) ----------

def blueprint_size(bp, yaw_off=0.0):
    """Catalog entry -> the actor's box as nuScenes [w, l, h] (barriers: actor x lies along box y)."""
    l, w, h = (2 * float(e) for e in bp["extent"])
    return [l, w, h] if yaw_off else [w, l, h]


def bev_corners(center, quat, size):
    R = quat_to_matrix(quat)[:2, :2]
    w, l = size[0], size[1]
    return np.asarray(center, float)[:2] + (np.array([[l, w], [l, -w], [-l, -w], [-l, w]]) / 2) @ R.T


def bev_intersection(a, b):
    import cv2  # only needed for the Phase 2 metrics
    area, _ = cv2.intersectConvexConvex(bev_corners(*a).astype(np.float32), bev_corners(*b).astype(np.float32))
    return max(float(area), 0.0)


def bev_iou(a, b):
    """Bird's-eye-view IoU of two boxes (yaw from the full rotation, height ignored)."""
    inter = bev_intersection(a, b)
    return inter / (a[2][0] * a[2][1] + b[2][0] * b[2][1] - inter)


def overlaps(boxes, min_area=0.01):
    """Penetration: {(key_a, key_b): BEV overlap area / smaller footprint} for every pair of boxes
    that overlap in BEV by more than min_area m^2 and also overlap in height. boxes: {key: box}."""
    keys, out = list(boxes), {}
    for i, ka in enumerate(keys):
        ca, _, sa = boxes[ka]
        for kb in keys[i + 1:]:
            cb, _, sb = boxes[kb]
            if np.linalg.norm(np.subtract(ca[:2], cb[:2])) > (math.hypot(*sa[:2]) + math.hypot(*sb[:2])) / 2:
                continue
            if abs(ca[2] - cb[2]) >= (sa[2] + sb[2]) / 2:
                continue
            area = bev_intersection(boxes[ka], boxes[kb])
            if area > min_area:
                out[(ka, kb)] = area / min(sa[0] * sa[1], sb[0] * sb[1])
    return out


# ---------- Phase 2: anchor search on a rasterized lane map ----------

GRID_CELL = 0.5  # m


def lane_grid(centers, yaws, widths, length, cell=GRID_CELL):
    """Rasterize lane pieces (center xy, yaw deg, width m, `length` m long) into a boolean grid.
    Returns (origin xy, grid[ix, iy]); a cell is True when any sample of a lane piece falls in it."""
    pts = []
    for c, yaw, w in zip(centers, yaws, widths):
        f = np.array([math.cos(math.radians(yaw)), math.sin(math.radians(yaw))])
        a, b = np.meshgrid(np.arange(-length / 2, length / 2 + 1e-6, cell / 2), np.arange(-w / 2, w / 2 + 1e-6, cell / 2))
        pts.append(np.asarray(c, float) + a.reshape(-1, 1) * f + b.reshape(-1, 1) * np.array([-f[1], f[0]]))
    pts = np.vstack(pts)
    origin = pts.min(0)
    idx = np.floor((pts - origin) / cell).astype(int)
    grid = np.zeros(idx.max(0) + 1, bool)
    grid[idx[:, 0], idx[:, 1]] = True
    return origin, grid


def on_grid(origin, grid, pts, cell=GRID_CELL):
    idx = np.floor((np.asarray(pts, float) - origin) / cell).astype(int)
    ok = (idx >= 0).all(1) & (idx < grid.shape).all(1)
    out = np.zeros(len(idx), bool)
    out[ok] = grid[idx[ok, 0], idx[ok, 1]]
    return out


def anchor_score(origin, grid, local_xy, weights, anchor_xy, anchor_yaw):
    """Weighted share of points (CARLA axes, relative to ego0) that land on the grid for this anchor."""
    R = carla_rotation_matrix(0.0, anchor_yaw, 0.0)[:2, :2]
    return float(np.asarray(weights) @ on_grid(origin, grid, np.asarray(anchor_xy, float) + np.asarray(local_xy) @ R.T))


def anchor_points(ego_xy, vehicle_xy):
    """Points and weights for anchor scoring: half the weight on the ego path, half on the vehicles."""
    if not len(vehicle_xy):
        return ego_xy, np.full(len(ego_xy), 1 / len(ego_xy))
    return np.vstack([ego_xy, vehicle_xy]), np.r_[np.full(len(ego_xy), 0.5 / len(ego_xy)),
                                                  np.full(len(vehicle_xy), 0.5 / len(vehicle_xy))]


def best_shift(origin, grid, local_xy, weights, prior_xy, prior_yaw, radius=15.0, step=1.0, dyaw=8):
    """Best anchor near a prior: shifts within `radius` m (grid of `step`), yaw within +-dyaw deg.
    Ties go to the smallest change. Returns (score, anchor_xy, anchor_yaw)."""
    offs = np.arange(-radius, radius + 1e-6, step)
    best = max((anchor_score(origin, grid, local_xy, weights, (prior_xy[0] + dx, prior_xy[1] + dy), prior_yaw + dw),
                -(dx * dx + dy * dy) - dw * dw, dx, dy, dw)
               for dx in offs for dy in offs for dw in range(-dyaw, dyaw + 1))
    return best[0], np.array([prior_xy[0] + best[2], prior_xy[1] + best[3]]), prior_yaw + best[4]


def ego_track(nusc, scene_token):
    """Ego pose (rear-axle origin) in ego0 at every LIDAR_TOP sample_data (20 Hz) of the scene:
    [(t, center, quat)], t in seconds from the first sample, same frame as convert_scene()."""
    scene = nusc.get("scene", scene_token)
    first = nusc.get("sample", scene["first_sample_token"])
    t0, t_end = first["timestamp"], nusc.get("sample", scene["last_sample_token"])["timestamp"]
    sd = nusc.get("sample_data", first["data"]["LIDAR_TOP"])
    ego0 = nusc.get("ego_pose", sd["ego_pose_token"])
    ego0_t, ego0_q = ego0["translation"], level(ego0["rotation"])  # same level ego0 as convert_scene()
    out = []
    while sd and sd["timestamp"] <= t_end:
        e = nusc.get("ego_pose", sd["ego_pose_token"])
        c, q = global_to_ego0(e["translation"], e["rotation"], ego0_t, ego0_q)
        out.append(((sd["timestamp"] - t0) / 1e6, c, q))
        sd = nusc.get("sample_data", sd["next"]) if sd["next"] else None
    return out


# ---------- blueprint choice ----------

SIZE_TOL = 0.1  # m: blueprints this close to the best size fit count as equally good


def pick_blueprint(category, size, catalog, match_size, key=None):
    """size is nuScenes [width, length, height]. catalog: {group: [{id, extent, location}]},
    extent = half sizes (x=length, y=width, z=height). Returns the entry or None.
    With a key (instance_token), picks among the blueprints within SIZE_TOL of the best fit by a hash of the
    key: many walkers share one size, so the plain best fit made most pedestrians the same model."""
    group = CATEGORY_GROUP.get(category)
    candidates = sorted(catalog.get(group, []), key=lambda b: b["id"]) if group else []
    if not candidates:
        return None
    if not match_size:
        return candidates[0]  # baseline: fixed default per group
    w, l, h = size
    if yaw_offset(category):  # actor x lies along box y, so compare the blueprint's x with the box width
        w, l = l, w
    target = np.array([l, w, h])
    dist = [np.linalg.norm(2 * np.asarray(b["extent"]) - target) for b in candidates]
    if key is None:
        return candidates[int(np.argmin(dist))]
    near = [b for b, d in zip(candidates, dist) if d <= min(dist) + SIZE_TOL]
    return near[zlib.crc32(key.encode()) % len(near)]


# ---------- scene ----------

def convert_scene(nusc, scene_token, catalog, match_size=True):
    """Returns (tracks, dropped).

    tracks : {instance_token: [(t, center_ego0, quat_ego0, size, category, blueprint_id)]}
             t in seconds from the first sample; center/quat in ego0, nuScenes convention.
    dropped: [{instance_token, category, reason}], one entry per dropped instance.
    nusc only needs .get(table, token), so a real NuScenes object or a stub both work.
    """
    scene = nusc.get("scene", scene_token)
    sample = nusc.get("sample", scene["first_sample_token"])
    ego0 = nusc.get("ego_pose", nusc.get("sample_data", sample["data"]["LIDAR_TOP"])["ego_pose_token"])
    ego0_t, ego0_q = ego0["translation"], level(ego0["rotation"])
    t0 = sample["timestamp"]

    tracks, dropped, chosen = {}, {}, {}
    while True:
        t = (sample["timestamp"] - t0) / 1e6
        for ann_token in sample["anns"]:
            ann = nusc.get("sample_annotation", ann_token)
            inst, cat = ann["instance_token"], ann["category_name"]
            if inst in dropped:
                continue
            if inst not in chosen:
                bp = pick_blueprint(cat, ann["size"], catalog, match_size, key=inst)
                if bp is None:
                    dropped[inst] = {"instance_token": inst, "category": cat, "reason": "no blueprint"}
                    log.info("drop %s (%s): no blueprint", inst, cat)
                    continue
                chosen[inst] = bp["id"]
            center, quat = global_to_ego0(ann["translation"], ann["rotation"], ego0_t, ego0_q)
            tracks.setdefault(inst, []).append((t, center, quat, list(ann["size"]), cat, chosen[inst]))
        if not sample["next"]:
            break
        sample = nusc.get("sample", sample["next"])
    return tracks, list(dropped.values())


def main():
    import argparse
    from nuscenes.nuscenes import NuScenes

    ap = argparse.ArgumentParser(description="Convert one nuScenes scene to CARLA-ready tracks.")
    ap.add_argument("--dataroot", required=True)
    ap.add_argument("--version", default="v1.0-mini")
    ap.add_argument("--scene", required=True, help="scene name, e.g. scene-0061")
    ap.add_argument("--catalog", required=True, help="blueprints_carla1.json from dump_blueprints.py")
    ap.add_argument("--no-match-size", action="store_true", help="baseline: default blueprint per group")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO)

    nusc = NuScenes(version=a.version, dataroot=a.dataroot, verbose=False)
    scene_token = next((s["token"] for s in nusc.scene if s["name"] == a.scene), None)
    if scene_token is None:
        ap.error(f"scene {a.scene!r} not in {a.version}; available: {', '.join(s['name'] for s in nusc.scene)}")
    with open(a.catalog) as f:
        catalog = json.load(f)
    tracks, dropped = convert_scene(nusc, scene_token, catalog, match_size=not a.no_match_size)
    out = {
        "scene": a.scene,
        "tracks": {k: [{"t": t, "center": c.tolist(), "quat": q.tolist(), "size": s,
                        "category": cat, "blueprint": bp} for t, c, q, s, cat, bp in v]
                   for k, v in tracks.items()},
        "dropped": dropped,
    }
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1)
    print(f"{len(tracks)} instances kept, {len(dropped)} dropped -> {a.out}")


if __name__ == "__main__":
    main()
