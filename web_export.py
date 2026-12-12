"""Data for the web demo (web/index.html): every variant of every scene as small files a static page can show.
Runs where the batch output and nuScenes are (CARLA venv: nuscenes-devkit, cv2):

  python web_export.py --dataroot /workspace/data/nuscenes --out out/p5v2 --web web --extra town12=out/p5town12
  -> web/img/<scene>/<variant>/<i>.jpg   CAM_FRONT, sim (every variant) and real ("real")
     web/data/scenes/<scene>.js           TD.addScene({...}): keyframes, per label pass the LiDAR (top view) and
                                          boxes, per variant its image list and label pass
--extra name=dir adds that output's nuscenes-none-clear pass as variant "<name>-none-clear" (e.g. Town12).
Frames: every --step-th keyframe of the label pass. LiDAR: --points points within 50 m, ego frame,
x/y in decimetres (int16) and z in decimetres (int8), base64. Boxes: [x, y, w, l, yaw, group(, score)] in the ego
frame (x forward, y left); 2D boxes: [x1, y1, x2, y2, group] in pixels of the resized image.
"""
import argparse
import base64
import json
import os

import numpy as np

import convert as cv
import detect

V = "nuscenes-none-clear"
CAM = "CAM_FRONT"
GROUPS = {"vehicle": 0, "human": 1, "hazard": 2, "other": 3}
RANGE = 50.0


def group(category, hazard=None):
    return GROUPS["hazard"] if hazard else GROUPS.get(category.split(".")[0], GROUPS["other"])


def yaw_of(q):
    w, x, y, z = q
    return float(np.arctan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)))


def bev_box(center, size, rotation, g, score=None):
    b = [round(float(center[0]), 2), round(float(center[1]), 2), round(float(size[0]), 2), round(float(size[1]), 2),
         round(yaw_of(rotation), 3), g]
    return b + [score] if score is not None else b


def near(c):
    return abs(c[0]) <= RANGE and abs(c[1]) <= RANGE


def pack_points(p, n, rng):
    """[N, >=3] ego-frame points -> {"xy": b64 int16 dm, "z": b64 int8 dm} of at most n points within RANGE."""
    p = p[(np.abs(p[:, 0]) <= RANGE) & (np.abs(p[:, 1]) <= RANGE)]
    if len(p) > n:
        p = p[rng.choice(len(p), n, replace=False)]
    xy = np.round(p[:, :2] * 10).astype(np.int16)
    z = np.clip(np.round(p[:, 2] * 10), -128, 127).astype(np.int8)
    return {"xy": base64.b64encode(xy.tobytes()).decode(), "z": base64.b64encode(z.tobytes()).decode()}


def save_jpg(cv2, src, dst, width):
    img = cv2.imread(src)
    if img is None:
        return None
    s = width / img.shape[1]
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    cv2.imwrite(dst, cv2.resize(img, (width, round(img.shape[0] * s)), interpolation=cv2.INTER_AREA),
                [cv2.IMWRITE_JPEG_QUALITY, 72])
    return s


def real_frame(nusc, calib, tok, dets, n, rng):
    """Real LiDAR (ego frame), annotation boxes and CAM_FRONT 2D boxes of one keyframe."""
    from nuscenes.utils.geometry_utils import view_points
    from pyquaternion import Quaternion
    smp = nusc.get("sample", tok)
    path, R, t = calib[tok]
    pts = detect.real_points(path)[:, :3] @ R.T + t
    ep = nusc.get("ego_pose", nusc.get("sample_data", smp["data"]["LIDAR_TOP"])["ego_pose_token"])
    gt = []
    for at in smp["anns"]:
        ann = nusc.get("sample_annotation", at)
        b = nusc.get_box(at)
        b.translate(-np.array(ep["translation"]))
        b.rotate(Quaternion(ep["rotation"]).inverse)
        if near(b.center):
            gt.append(bev_box(b.center, b.wlh, b.orientation.elements, group(ann["category_name"])))
    cam_sd = nusc.get("sample_data", smp["data"][CAM])
    _, boxes, K = nusc.get_sample_data(cam_sd["token"])
    box2d = []
    for b in boxes:
        c = b.corners()
        c = c[:, c[2] > 0.1]  # corners in front of the camera only
        if c.shape[1] < 2:
            continue
        uv = view_points(c, K, normalize=True)[:2]
        x1, y1 = np.clip(uv.min(1), 0, [cam_sd["width"], cam_sd["height"]])
        x2, y2 = np.clip(uv.max(1), 0, [cam_sd["width"], cam_sd["height"]])
        if x2 - x1 > 2 and y2 - y1 > 2:
            box2d.append([x1, y1, x2, y2, group(b.name)])
    det = [bev_box(d["center"], d["size"], d["rotation"], group(d["label"]), d["score"])
           for d in dets if d["score"] >= 0.3 and near(d["center"])]
    return (os.path.join(nusc.dataroot, cam_sd["filename"]), pack_points(pts, n, rng), gt, det, box2d)


def sim_pass(d, frames, n, rng):
    """LiDAR, label boxes, detections and CAM_FRONT 2D boxes of a label pass at the chosen keyframes."""
    with open(os.path.join(d, "labels.json")) as f:
        lab = json.load(f)
    by_t = {round(fr["t"], 3): fr for fr in lab["frames"]}
    dets = {}
    if os.path.exists(os.path.join(d, "detections.json")):
        with open(os.path.join(d, "detections.json")) as f:
            dets = {round(fr["t"], 3): fr["sim"] for fr in json.load(f)["frames"]}
    out = {"bev": [], "gt": [], "det": [], "box2d": [], "hazard": lab.get("hazard_meta")}
    for t in frames:
        fr = by_t.get(t)
        p = os.path.join(d, "sensors", f"t{t:07.3f}", "LIDAR_TOP.npy")
        out["bev"].append(pack_points(np.load(p), n, rng) if os.path.exists(p) else None)
        objs = fr["objects"] if fr else []
        out["gt"].append([bev_box(o["box"]["center"], o["box"]["size"], o["box"]["rotation"],
                                  group(o["category"], o["hazard"])) for o in objs if o["kept"] and near(o["box"]["center"])])
        out["det"].append([bev_box(x["center"], x["size"], x["rotation"], group(x["label"]), x["score"])
                           for x in dets.get(t, []) if x["score"] >= 0.3 and near(x["center"])])
        out["box2d"].append([[*o["cameras"][CAM]["bbox"], group(o["category"], o["hazard"])] for o in objs
                             if o["kept"] and o["cameras"].get(CAM, {}).get("kept")])
    return out


def scale2d(boxes, s):
    return [[round(v * s, 1) for v in b[:4]] + [b[4]] for b in boxes]


def summary(out, town, anchor, web):
    """web/data/summary.js: the numbers of every page, read from the json the batch, detect, evaluate, asset_sizes,
    map_check and anchor_search wrote. Needs no nuScenes and no images."""
    load = lambda *p: json.load(open(os.path.join(*p), encoding="utf-8"))
    man = load(out, "manifest.json")
    scenes = {}
    for s, m in man["scenes"].items():
        sm = load(out, s, V, "summary.json")
        car = sm["per_category"].get("vehicle.car", {})
        sen, iou = sm["sensors"]["all"], sm["sensors"]["iou2d_masks_over_2000px"]
        p = m["per_label_pass"][V]
        scenes[s] = {"variants": m["variants"], "frames": m["frames_labeled"], "before": p["before"], "after": p["after"],
                     "ghost": p["ghost_rate"], "hazards": m["hazards"],
                     "ego_on_lane": sm["ego_on_driving_lane_pct"], "veh_on_lane": sm["vehicles_on_driving_lane_pct"],
                     "bev_iou_car": car.get("bev_iou_median"), "car_off_road": car.get("off_road_pct"),
                     "lidar_ratio": sen["lidar_ratio_median"], "radar_ratio": sen["radar_ratio_median"],
                     "radar_v_err": sen["radar_v_err_mps_median_static"], "iou2d": iou["iou_carla_median"],
                     "iou2d_gt": iou["iou_gt_centered_median"]}
    det = load(out, "detector_map.json")[V]
    robo = {c: {s: {k: load(out, f"detector_map_{c}_{s}.json")[V]["all"][k] for k in ("mAP_real", "mAP_sim")}
                for s in ("light", "moderate", "heavy")} for c in ("motion_blur", "beam_missing", "fog", "cross_sensor")}
    lanes = {}
    for sc in load(out, "map_check.json").values():
        for smp in sc.values():
            for lt in smp.values():
                lanes[str(lt)] = lanes.get(str(lt), 0) + 1
    towns = {k: load(town, d, "detector_map.json")[V] for k, d in (("town10", "p5town10_3"), ("town12", "p5town12"))}
    anc = load(anchor, "anchor_search.json")
    data = {"total": man["total"], "scenes": scenes, "detector": det, "robo3d": robo, "assets": load(out, "asset_sizes.json"),
            "lanes": lanes, "filters": load(out, "map_check_map.json"), "towns": towns,
            "anchor": {s: {t: anc[s][t]["current"] for t in anc[s]} for s in anc}}
    if os.path.exists(os.path.join(out, "qa", "qa_score.json")):  # qa.py score/merge
        data["qa"] = load(out, "qa", "qa_score.json")
    os.makedirs(os.path.join(web, "data"), exist_ok=True)
    with open(os.path.join(web, "data", "summary.js"), "w", encoding="utf-8") as f:
        f.write("TD.summary = " + json.dumps(data, separators=(",", ":"), ensure_ascii=False) + ";\n")


def main():
    ap = argparse.ArgumentParser(description="Export the batch output for the static web demo.")
    ap.add_argument("--dataroot", help="nuScenes root (not needed with --summary)")
    ap.add_argument("--version", default="v1.0-mini")
    ap.add_argument("--out", default="out/p5v2")
    ap.add_argument("--web", default="web")
    ap.add_argument("--extra", nargs="*", default=[], help="name=dir: that output's clear pass as variant <name>-none-clear")
    ap.add_argument("--step", type=int, default=2, help="every n-th keyframe (2 = one frame per second)")
    ap.add_argument("--points", type=int, default=5000)
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--scenes", nargs="*")
    ap.add_argument("--summary", nargs=2, metavar=("TOWN_TESTS", "ANCHOR_SEARCH"),
                    help="only write web/data/summary.js from the json files (no nuScenes, no images)")
    a = ap.parse_args()
    if a.summary:
        return summary(a.out, *a.summary, a.web)
    import cv2
    from nuscenes.nuscenes import NuScenes
    nusc = NuScenes(version=a.version, dataroot=a.dataroot, verbose=False)
    calib = detect.lidar_calib(a.dataroot, a.version)
    extra = dict(e.split("=", 1) for e in a.extra)
    os.makedirs(os.path.join(a.web, "data", "scenes"), exist_ok=True)
    index_path = os.path.join(a.web, "data", "scenes", "index.js")
    index = {}
    if os.path.exists(index_path):  # keep the scenes an earlier run (--scenes) exported
        with open(index_path, encoding="utf-8") as f:
            index = {m["name"]: m for m in json.loads(f.read().split("=", 1)[1].rstrip().rstrip(";"))}
    for scene in sorted(a.scenes or [s for s in os.listdir(a.out) if s.startswith("scene-")]):
        rng = np.random.default_rng(0)
        sc = next(s for s in nusc.scene if s["name"] == scene)
        log = nusc.get("log", sc["log_token"])
        with open(os.path.join(a.out, scene, V, "labels.json")) as f:
            frames = [fr for fr in json.load(f)["frames"]][::a.step]
        ts = [round(fr["t"], 3) for fr in frames]
        with open(os.path.join(a.out, scene, V, "detections.json")) as f:
            real_dets = {fr["sample_token"]: fr["real"] for fr in json.load(f)["frames"]}
        data = {"name": scene, "description": sc["description"], "location": log["location"],
                "night": "night" in sc["description"].lower(), "t": ts,
                "real": {"img": [], "bev": [], "gt": [], "det": [], "box2d": []}, "passes": {}, "variants": {}}
        for i, fr in enumerate(frames):
            src, bev, gt, det, box2d = real_frame(nusc, calib, fr["sample_token"], real_dets.get(fr["sample_token"], []),
                                                 a.points, rng)
            rel = f"img/{scene}/real/{i:02d}.jpg"
            s = save_jpg(cv2, src, os.path.join(a.web, rel), a.width)
            for k, v in (("img", rel), ("bev", bev), ("gt", gt), ("det", det), ("box2d", scale2d(box2d, s or 1))):
                data["real"][k].append(v)
        dirs = {v: os.path.join(a.out, scene, v) for v in sorted(os.listdir(os.path.join(a.out, scene)))
                if os.path.exists(os.path.join(a.out, scene, v, "summary.json"))}
        dirs.update({f"{k}-none-clear": os.path.join(d, scene, V) for k, d in extra.items()
                     if os.path.exists(os.path.join(d, scene, V, "summary.json"))})
        for variant, d in dirs.items():
            with open(os.path.join(d, "labels.json")) as f:
                src_pass = json.load(f).get("labels_from") or variant
            imgs, s = [], 1.0
            for i, t in enumerate(ts):
                rel = f"img/{scene}/{variant}/{i:02d}.jpg"
                s = save_jpg(cv2, os.path.join(d, "sensors", f"t{t:07.3f}", f"{CAM}.jpg"), os.path.join(a.web, rel), a.width) or s
                imgs.append(rel)
            data["variants"][variant] = {"pass": src_pass, "img": imgs}
            if src_pass == variant:
                p = sim_pass(d, ts, a.points, rng)
                p["box2d"] = [scale2d(b, s) for b in p["box2d"]]
                data["passes"][variant] = p
        with open(os.path.join(a.web, "data", "scenes", f"{scene}.js"), "w", encoding="utf-8") as f:
            f.write("TD.addScene(" + json.dumps(data, separators=(",", ":"), ensure_ascii=False) + ");\n")
        index[scene] = {k: data[k] for k in ("name", "description", "location", "night")}
        index[scene]["thumb"] = data["real"]["img"][len(ts) // 2]
        index[scene]["variants"] = sorted(data["variants"])
        with open(index_path, "w", encoding="utf-8") as f:
            f.write("TD.index = " + json.dumps(sorted(index.values(), key=lambda m: m["name"]), ensure_ascii=False) + ";\n")
        print(scene, len(ts), "frames,", len(data["variants"]), "variants,", len(data["passes"]), "label passes", flush=True)


if __name__ == "__main__":
    main()
