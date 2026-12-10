"""Phase 6, group E: detector consistency (PLAN.md section 3 E). mAP of the detections that detect.py wrote, on the
CARLA frames and on the real frames of the same keyframes; gap = mAP_real - mAP_sim.

  python evaluate.py --dataroot /workspace/data/nuscenes --out out/p5v2    (CARLA venv: needs nuscenes-devkit)
  -> <out>/detector_map.json and detector_map.md, per label pass: each scene and all scenes together.

The nuScenes detection metric, with the devkit's own accumulate / calc_ap: BEV center distance, thresholds
0.5 / 1 / 2 / 4 m, class ranges of detection_cvpr_2019, ground truth needs >= 1 LiDAR or radar point.
  real ground truth: the nuScenes annotations.
  sim ground truth:  labels.json objects at their rendered box with lidar_pts + radar_pts > 0 (the same rule),
                     inserted hazards included.
Everything is in the ego frame at t, so the class range is the distance to the ego. mAP averages the classes
that have ground truth in both sets, so the two numbers cover the same classes. No NDS (no velocity, no
attributes). detect.py keeps scores >= 0.1 only; precision below 0.1 does not count in nuScenes AP anyway.
"""
import argparse
import json
import os
from collections import defaultdict

import numpy as np

CFG = None  # detection_cvpr_2019, loaded in main


def box(tok, center, size, rot, name, score=-1.0):
    from nuscenes.eval.detection.data_classes import DetectionBox
    return DetectionBox(sample_token=tok, translation=tuple(map(float, center)), size=tuple(map(float, size)),
                        rotation=tuple(map(float, rot)), ego_translation=tuple(map(float, center)),
                        detection_name=name, detection_score=float(score))


def in_range(name, center):
    return name in CFG.class_range and np.hypot(center[0], center[1]) <= CFG.class_range[name]


def sim_gt(tok, frame):
    from nuscenes.eval.detection.utils import category_to_detection_name
    out = []
    for o in frame["objects"]:
        name = category_to_detection_name(o["category"])
        if name and o["lidar_pts"] + o["radar_pts"] > 0 and in_range(name, o["box"]["center"]):
            out.append(box(tok, o["box"]["center"], o["box"]["size"], o["box"]["rotation"], name))
    return out


def real_gt(nusc, tok):
    from nuscenes.eval.detection.utils import category_to_detection_name
    from pyquaternion import Quaternion
    smp = nusc.get("sample", tok)
    ep = nusc.get("ego_pose", nusc.get("sample_data", smp["data"]["LIDAR_TOP"])["ego_pose_token"])
    out = []
    for at in smp["anns"]:
        ann = nusc.get("sample_annotation", at)
        name = category_to_detection_name(ann["category_name"])
        if name is None or ann["num_lidar_pts"] + ann["num_radar_pts"] == 0:
            continue
        b = nusc.get_box(at)
        b.translate(-np.array(ep["translation"]))
        b.rotate(Quaternion(ep["rotation"]).inverse)
        if in_range(name, b.center):
            out.append(box(tok, b.center, b.wlh, b.orientation.elements, name))
    return out


def preds(tok, dets):
    return [box(tok, d["center"], d["size"], d["rotation"], d["label"], d["score"])
            for d in dets if in_range(d["label"], d["center"])]


def evaluate(gt, pred, classes):
    """gt, pred: {sample_token: [DetectionBox]} -> {class: AP} (mean over the 4 distance thresholds)."""
    from nuscenes.eval.common.data_classes import EvalBoxes
    from nuscenes.eval.detection.algo import accumulate, calc_ap
    from nuscenes.eval.common.utils import center_distance
    G, P = EvalBoxes(), EvalBoxes()
    for tok in gt:
        G.add_boxes(tok, gt[tok])
        P.add_boxes(tok, pred.get(tok, []))
    return {c: round(float(np.mean([calc_ap(accumulate(G, P, c, center_distance, th), CFG.min_recall, CFG.min_precision)
                                    for th in CFG.dist_ths])), 3) for c in classes}


def score(sets):
    """sets: {"real"|"sim": (gt, pred)} -> row with per-class AP and mAP over the classes both ground truths have."""
    have = [{b.detection_name for bs in gt.values() for b in bs} for gt, _ in sets.values()]
    classes = sorted(set.intersection(*have))
    ap = {k: evaluate(gt, pred, classes) for k, (gt, pred) in sets.items()}
    m = {k: round(float(np.mean(list(v.values()))), 3) if v else None for k, v in ap.items()}
    gap = round(m["real"] - m["sim"], 3) if classes else None
    return {"frames": len(sets["sim"][0]), "classes": classes, "mAP_real": m["real"], "mAP_sim": m["sim"], "gap": gap,
            "AP_real": ap["real"], "AP_sim": ap["sim"]}


def main():
    global CFG
    ap = argparse.ArgumentParser(description="Detector mAP on CARLA vs real frames (group E).")
    ap.add_argument("--dataroot", required=True)
    ap.add_argument("--version", default="v1.0-mini")
    ap.add_argument("--out", default="out/p5v2")
    ap.add_argument("--corrupt", help="score detections_<name>_<severity>.json (detect.py --corrupt) "
                                      "into detector_map_<name>_<severity>.json/.md")
    a = ap.parse_args()
    suffix = "" if not a.corrupt else "_" + a.corrupt.replace(":", "_")
    from nuscenes.eval.detection.config import config_factory
    from nuscenes.nuscenes import NuScenes
    CFG = config_factory("detection_cvpr_2019")
    nusc = NuScenes(version=a.version, dataroot=a.dataroot, verbose=False)

    data = defaultdict(dict)  # variant -> scene -> {"real": (gt, pred), "sim": (gt, pred)}
    for scene in sorted(s for s in os.listdir(a.out) if s.startswith("scene-")):
        for variant in sorted(os.listdir(os.path.join(a.out, scene))):
            d = os.path.join(a.out, scene, variant)
            if not os.path.exists(os.path.join(d, f"detections{suffix}.json")):
                continue
            with open(os.path.join(d, f"detections{suffix}.json")) as f:
                det = json.load(f)["frames"]
            with open(os.path.join(d, "labels.json")) as f:
                lab = {fr["sample_token"]: fr for fr in json.load(f)["frames"]}
            data[variant][scene] = {
                "real": ({fr["sample_token"]: real_gt(nusc, fr["sample_token"]) for fr in det},
                         {fr["sample_token"]: preds(fr["sample_token"], fr["real"]) for fr in det}),
                "sim": ({fr["sample_token"]: sim_gt(fr["sample_token"], lab[fr["sample_token"]]) for fr in det},
                        {fr["sample_token"]: preds(fr["sample_token"], fr["sim"]) for fr in det})}

    result = {}
    for variant, scenes in sorted(data.items()):
        rows = {s: score(sets) for s, sets in scenes.items()}
        pooled = {k: tuple({t: v for sets in scenes.values() for t, v in sets[k][i].items()} for i in (0, 1))
                  for k in ("real", "sim")}
        rows["all"] = score(pooled)
        result[variant] = rows

    with open(os.path.join(a.out, f"detector_map{suffix}.json"), "w") as f:
        json.dump(result, f, indent=1)
    lines = ["| Label pass | Scene | Frames | mAP real | mAP sim | Gap (real - sim) |", "|---|---|---|---|---|---|"]
    lines += [f"| {v} | {s} | {r['frames']} | {r['mAP_real']} | {r['mAP_sim']} | {r['gap']} |"
              for v, rows in result.items() for s, r in rows.items()]
    for v, rows in result.items():
        r = rows["all"]
        lines += ["", f"AP per class, {v}, all scenes: " + ", ".join(f"{c} {r['AP_real'][c]} / {r['AP_sim'][c]}" for c in r["classes"])
                  + " (real / sim)"]
    md = "\n".join(lines) + "\n"
    with open(os.path.join(a.out, f"detector_map{suffix}.md"), "w") as f:
        f.write(md)
    print(md)


if __name__ == "__main__":
    main()
