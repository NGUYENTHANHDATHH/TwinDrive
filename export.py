"""Phase 5: per-frame labels, the variant runner and the manifest (PLAN.md Phase 5, metric groups C and D).

Labels (replay.py --labels, at every keyframe of a label pass) go to <out>/<scene>/<variant>/labels.json:
  {"scene", "variant", "rig", "weather", "hazard", "occlusion_filter", "dropped": [...], "spawn_failed": [...],
   "frames": [{"t", "sample_token", "ego_pose": {"translation", "rotation"} (ego0, nuScenes axes),
               "objects": [{"instance_token", "category", "tier", "hazard" (role or null), "ttc_s",
                            "box": {"center", "rotation", "size"}      rendered actor, ego frame at t (nuScenes axes)
                            "box_gt": {...}                            annotation size at the rendered center
                            "lidar_pts", "radar_pts",
                            "cameras": {CAM: {"bbox" [x0, y0, x1, y1] from the mask, "mask_px", "visibility",
                                              "rle" (COCO uncompressed, column-major) or null, "kept", "reason"}},
                            "kept", "reason"}],
               "unlabeled": {CAM: ids of vehicle / pedestrian pixels that no label owns (map props, ...)}}]}
Filters (docs/label_spec.md): a camera entry is dropped when its mask has < MIN_MASK_PX pixels (too_small) or,
with occlusion_filter, when visibility < MIN_VISIBILITY (occluded). An object is kept when one camera entry is
kept or the LiDAR has a point in its box; otherwise reason no_pixels_no_points (a ghost label).
Visibility: points on the rendered box surface projected into the camera; a point counts as seen when its pixel
belongs to the object or the depth image is farther than the point (a box corner in empty air is seen).

  python export.py run --dataroot ... --variants variants.yaml --out out/p5 [--restart /workspace/restart_carla.sh]
  (scripts/restart_carla.sh; a weather pass runs only once its label pass has a summary.json)
  python export.py manifest --dataroot ... --out out/p5     -> out/p5/manifest.json + manifest.md
A run = one replay pass. A label pass renders the full rig and writes labels.json; its weather variants
render RGB only (same actors, same rig) and point to it with {"labels_from": variant}.
"""
import argparse
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict

import numpy as np

import convert as cv
import rig

MIN_MASK_PX = rig.MIN_MASK_PX
MIN_VISIBILITY = 0.1
DEPTH_TOL = 0.3  # m
# carla.CityObjectLabel Pedestrians, Rider, Car, Truck, Bus, Train, Motorcycle, Bicycle: same numbers on CARLA 1.0 (2026-12-10)
ACTOR_TAGS = (12, 13, 14, 15, 16, 17, 18, 19)
NEAR_CATEGORY = {"vehicle.emergency.ambulance", "vehicle.emergency.police", "vehicle.bus.bendy"}  # PLAN.md section 5, tier 2


def tier(category, hazard=None):
    """Asset tier (PLAN.md section 5): 1 same kind, 2 same broad group; hazards use their own blueprint (1)."""
    return 1 if hazard else (2 if category in NEAR_CATEGORY else 1)


def rle(mask):
    """COCO uncompressed RLE: column-major run lengths, starting with a (possibly empty) run of zeros."""
    m = np.asarray(mask, bool).T.ravel()
    edges = np.flatnonzero(m[1:] != m[:-1]) + 1
    runs = np.diff(np.r_[0, edges, m.size]).tolist()
    return {"size": list(np.asarray(mask).shape), "counts": ([0] + runs) if m[0] else runs}


def rle_decode(r):
    h, w = r["size"]
    m = np.zeros(h * w, bool)
    pos = 0
    for i, n in enumerate(r["counts"]):
        if i % 2:
            m[pos:pos + n] = True
        pos += n
    return m.reshape(w, h).T


def surface_points(box, n=5):
    """n x n grid on each face of a box (center, quat, [w, l, h]) -> (6 n^2, 3) points."""
    g = np.linspace(-0.5, 0.5, n)
    a, b = (x.ravel() for x in np.meshgrid(g, g))
    unit = []
    for ax in range(3):
        for sgn in (-0.5, 0.5):
            p = np.zeros((len(a), 3))
            p[:, ax] = sgn
            p[:, (ax + 1) % 3], p[:, (ax + 2) % 3] = a, b
            unit.append(p)
    w, l, h = box[2]
    return (np.vstack(unit) * [l, w, h]) @ cv.quat_to_matrix(box[1]).T + np.asarray(box[0], float)


def visibility(box_world_pts, cam_M, W, H, fov, ids, aid, depth=None):
    """Share of the box surface points the camera sees (outside the image counts as not seen)."""
    uv, d = rig.project_carla(box_world_pts, cam_M, W, H, fov)
    ok = (d > 0.1) & (uv[:, 0] >= 0) & (uv[:, 0] < W) & (uv[:, 1] >= 0) & (uv[:, 1] < H)
    if not ok.any():
        return 0.0
    u, v = uv[ok, 0].astype(int), uv[ok, 1].astype(int)
    seen = ids[v, u] == aid
    if depth is not None:
        seen |= depth[v, u] >= d[ok] - DEPTH_TOL
    return round(float(seen.sum()) / len(box_world_pts), 3)


def to_ego(box, ego_pose):
    """ego0 box -> ego frame at t (nuScenes axes)."""
    R_e = cv.quat_to_matrix(ego_pose[1])
    c = (np.asarray(box[0], float) - np.asarray(ego_pose[0], float)) @ R_e
    q = cv.matrix_to_quat(R_e.T @ cv.quat_to_matrix(box[1]))
    return {"center": np.round(c, 3).tolist(), "rotation": np.round(q, 5).tolist(), "size": [round(float(x), 3) for x in box[2]]}


def frame_labels(t, data, rig_cfg, ego_pose, anchor, rep, meta, actor_key, occlusion_filter, sample_token=None):
    """Labels of one keyframe. rep: {key: rendered box in ego0}. meta: {key: {"category", "size_gt", "hazard",
    "ttc_s"}}. actor_key: {instance id: key}."""
    lidar = [rig.world_to_ego0(rig.apply_matrix(rig._meas_matrix(data[s["name"]]), rig._points(data[s["name"]])[:, :3]), *anchor)
             for s in rig_cfg["lidars"]]
    lidar = np.vstack(lidar) if lidar else np.zeros((0, 3))
    radar = [rig.world_to_ego0(rig.apply_matrix(rig._meas_matrix(data[s["name"]]), rig.radar_xyz(rig._points(data[s["name"]]))), *anchor)
             for s in rig_cfg["radars"]]
    radar = np.vstack(radar) if radar else np.zeros((0, 3))
    aid_of = {k: a for a, k in actor_key.items()}
    objects = {k: {"instance_token": k, "category": m["category"], "tier": tier(m["category"], m.get("hazard")),
                   "hazard": m.get("hazard"), "ttc_s": m.get("ttc_s"),
                   "box": to_ego(rep[k], ego_pose), "box_gt": to_ego((rep[k][0], rep[k][1], m["size_gt"]), ego_pose),
                   "lidar_pts": rig.count_in_box(lidar, rep[k]), "radar_pts": rig.count_in_box(radar, rep[k]),
                   "cameras": {}} for k, m in meta.items() if k in rep}
    unlabeled = {}
    for c in rig_cfg["cameras"]:
        W, H, name = c["width"], c["height"], c["name"]
        sem, ids = rig.decode_instance(rig.bgra(data[name + "_inst"]))
        depth = rig.decode_depth(rig.bgra(data[name + "_depth"])) if name + "_depth" in data else None
        cam_M = rig._meas_matrix(data[name + "_inst"])
        boxes = rig.mask_boxes(ids, set(actor_key), min_px=1)
        for k, o in objects.items():
            aid = aid_of.get(k)
            if aid not in boxes:
                continue
            n, bb = boxes[aid]
            vis = visibility(rig.ego0_to_world(surface_points(rep[k]), *anchor), cam_M, W, H, c["fov"], ids, aid, depth)
            reason = "too_small" if n < MIN_MASK_PX else ("occluded" if occlusion_filter and vis < MIN_VISIBILITY else None)
            o["cameras"][name] = {"bbox": [round(x, 1) for x in bb], "mask_px": n, "visibility": vis,
                                  "rle": rle(ids == aid) if reason is None else None, "kept": reason is None, "reason": reason}
        actor_px = np.isin(sem, ACTOR_TAGS) & ~np.isin(ids, list(actor_key))
        vals, cnt = np.unique(ids[actor_px], return_counts=True)
        unlabeled[name] = [int(v) for v, n in zip(vals, cnt) if n >= MIN_MASK_PX]
    for o in objects.values():
        o["kept"] = any(e["kept"] for e in o["cameras"].values()) or o["lidar_pts"] > 0
        o["reason"] = None if o["kept"] else "no_pixels_no_points"
    return {"t": round(t, 3), "sample_token": sample_token,
            "ego_pose": {"translation": np.round(ego_pose[0], 3).tolist(), "rotation": np.round(ego_pose[1], 5).tolist()},
            "objects": list(objects.values()), "unlabeled": unlabeled}


# ---------- runner ----------

def variant_name(rig_name, hazard, weather):
    return f"{rig_name}-{hazard}-{weather}"


def plan(cfg, night):
    """[(variant, label variant or None, rig, hazard, weather)] for one scene; label passes first."""
    out = []
    for r in cfg["runs"]:
        weathers = [w for w in r["weathers"] if not (night and cfg["weathers"][w].get("day_only"))]
        label = variant_name(r["rig"], r["hazard"], weathers[0])
        for i, w in enumerate(weathers):
            out.append((variant_name(r["rig"], r["hazard"], w), None if i == 0 else label, r["rig"], r["hazard"], w))
    return out


def replay_cmd(a, cfg, scene, variant, label_from, rig_name, hazard, weather):
    w = {k: v for k, v in cfg["weathers"][weather].items() if k != "day_only"}
    tod = w.pop("time_of_day", "auto")
    cmd = [sys.executable, "replay.py", "--dataroot", a.dataroot, "--version", a.version, "--scene", scene,
           "--catalog", cfg["catalog"], "--map-mode", cfg.get("map_mode", "town"), "--rig", "nuscenes",
           "--out", a.out, "--variant", variant, "--time-of-day", tod, "--no-video"]
    if cfg.get("map_mode", "town") == "town":  # the server keeps the last town loaded (replay.py --map)
        cmd += ["--map", cfg.get("town", "Town10HD_Opt")]
    if w:
        cmd += ["--weather", json.dumps(w)]
    if cfg["rigs"][rig_name]:
        cmd += ["--rig-offset", json.dumps(cfg["rigs"][rig_name])]
    if cfg["hazards"][hazard]:
        cmd += ["--hazard", json.dumps(cfg["hazards"][hazard])]
    if label_from:
        cmd += ["--rgb-only"]
    else:
        cmd += ["--labels"] + (["--occlusion-filter"] if cfg.get("occlusion_filter") else [])
    return cmd


def run(a):
    import yaml
    from nuscenes.nuscenes import NuScenes
    with open(a.variants) as f:
        cfg = yaml.safe_load(f)
    nusc = NuScenes(version=a.version, dataroot=a.dataroot, verbose=False)
    desc = {s["name"]: s["description"].lower() for s in nusc.scene}
    for scene in (a.scenes or cfg["scenes"]):
        restarted = False
        for variant, label_from, rig_name, hazard, weather in plan(cfg, "night" in desc[scene]):
            d = os.path.join(a.out, scene, variant)
            if os.path.exists(os.path.join(d, "summary.json")):
                print(f"skip {scene} {variant}", flush=True)
                continue
            if label_from and not os.path.exists(os.path.join(a.out, scene, label_from, "summary.json")):
                print(f"skip {scene} {variant}: label pass {label_from} failed", flush=True)  # no labels to point to
                continue
            os.makedirs(d, exist_ok=True)
            for attempt in range(2):
                if a.restart and (not restarted or attempt):
                    restarted = True
                    if subprocess.run(a.restart, shell=True).returncode:  # server down: count as a failed attempt
                        code = -1
                        print(f"{scene} {variant} restart failed", flush=True)
                        continue
                with open(os.path.join(d, "replay.log"), "w") as log:
                    code = subprocess.call(replay_cmd(a, cfg, scene, variant, label_from, rig_name, hazard, weather),
                                           stdout=log, stderr=subprocess.STDOUT)
                print(f"{scene} {variant} exit={code}", flush=True)
                if code == 0:
                    break
            if label_from and code == 0:
                with open(os.path.join(d, "labels.json"), "w") as f:
                    json.dump({"labels_from": label_from}, f)


# ---------- manifest (groups C and D) ----------

def manifest(a):
    from nuscenes.nuscenes import NuScenes
    nusc = NuScenes(version=a.version, dataroot=a.dataroot, verbose=False)
    scenes, total = {}, defaultdict(Counter)
    for scene in sorted(os.listdir(a.out)):
        sdir = os.path.join(a.out, scene)
        if not os.path.isdir(sdir) or not scene.startswith("scene-"):
            continue
        sc = next(s for s in nusc.scene if s["name"] == scene)
        gt_inst, gt_cat, tok = {}, Counter(), sc["first_sample_token"]
        while tok:
            smp = nusc.get("sample", tok)
            for at in smp["anns"]:
                ann = nusc.get("sample_annotation", at)
                gt_inst[ann["instance_token"]] = ann["category_name"]
                gt_cat[ann["category_name"]] += 1
            tok = smp["next"]
        variants, rec = {}, {"variants": 0, "label_passes": 0, "frames_labeled": 0, "hazards": []}
        for v in sorted(os.listdir(sdir)):
            p = os.path.join(sdir, v, "labels.json")
            if not os.path.exists(os.path.join(sdir, v, "summary.json")) or not os.path.exists(p):
                continue
            rec["variants"] += 1
            with open(p) as f:
                lab = json.load(f)
            if "labels_from" in lab:
                continue
            rec["label_passes"] += 1
            st = variants[v] = label_stats(lab, gt_inst)
            rec["frames_labeled"] += st["frames"]
            if lab.get("hazard_meta"):
                rec["hazards"].append({"variant": v, **lab["hazard_meta"], **st["hazard"]})
            for k in ("before", "after"):
                total[k].update({"all": st[k]})
            total["reasons"].update(st["reasons"])
        base = variants.get(variant_name("nuscenes", "none", "clear"))
        if base:
            rec["retention"] = base["retention"]
            rec["category_hist"] = {c: {"nuscenes": n, "kept": base["kept_by_cat"].get(c, 0)} for c, n in sorted(gt_cat.items())}
        rec["per_label_pass"] = {v: {k: s[k] for k in ("frames", "before", "after", "survival", "reasons", "ghost_rate",
                                                         "unlabeled_actor_masks_per_frame", "tiers", "per_camera")}
                                 for v, s in variants.items()}
        scenes[scene] = rec
    out = {"scenes": scenes, "total": {k: dict(v) for k, v in total.items()}}
    with open(os.path.join(a.out, "manifest.json"), "w") as f:
        json.dump(out, f, indent=1)
    with open(os.path.join(a.out, "manifest.md"), "w") as f:
        f.write(manifest_md(out))
    print(manifest_md(out))


def label_stats(lab, gt_inst):
    frames = lab["frames"]
    objs = [o for fr in frames for o in fr["objects"]]
    real = [o for o in objs if not o["hazard"]]
    reasons = Counter(o["reason"] for o in objs if not o["kept"])
    cams = defaultdict(Counter)
    for o in objs:
        for c, e in o["cameras"].items():
            cams[c]["masks"] += 1
            cams[c]["kept"] += e["kept"]
            if e["reason"]:
                cams[c][e["reason"]] += 1
    kept_inst = {o["instance_token"] for o in real if o["kept"]}
    seen_inst = {o["instance_token"] for o in real}
    dropped = Counter(d["category"] for d in lab.get("dropped", []))
    failed = Counter(d["category"] for d in lab.get("spawn_failed", []))
    retention = {}
    for cat in sorted(set(gt_inst.values())):
        insts = [i for i, c in gt_inst.items() if c == cat]
        retention[cat] = {"nuscenes": len(insts), "kept": sum(i in kept_inst for i in insts),
                          "no_blueprint": dropped.get(cat, 0), "spawn_failed": failed.get(cat, 0),
                          "filtered": sum(i in seen_inst and i not in kept_inst for i in insts)}
    hz = [o for o in objs if o["hazard"] and o["hazard"] != "occluder"]
    first = max((o["ttc_s"] for o in hz if any(e["kept"] for e in o["cameras"].values())), default=None)
    return {"frames": len(frames), "before": len(objs), "after": sum(o["kept"] for o in objs),
            "survival": round(sum(o["kept"] for o in objs) / max(len(objs), 1), 3), "reasons": dict(reasons),
            "ghost_rate": round(reasons.get("no_pixels_no_points", 0) / max(len(objs), 1), 3),
            "unlabeled_actor_masks_per_frame": round(np.mean([sum(len(v) for v in fr["unlabeled"].values()) for fr in frames]), 2) if frames else None,
            "tiers": dict(Counter(o["tier"] for o in objs if o["kept"])),
            "per_camera": {c: {**v, "survival": round(v["kept"] / v["masks"], 3)} for c, v in sorted(cams.items())},
            "retention": retention, "kept_by_cat": dict(Counter(o["category"] for o in real if o["kept"])),
            "hazard": {"keyframes_present": len(hz), "first_seen_camera_ttc_s": first,
                       "cameras_seen": sorted({c for o in hz for c, e in o["cameras"].items() if e["kept"]}),
                       "max_lidar_pts": max((o["lidar_pts"] for o in hz), default=0),
                       "max_radar_pts": max((o["radar_pts"] for o in hz), default=0)}}


def manifest_md(m):
    lines = ["| Scene | variants | label passes | labeled frames | labels before → after (base) | ghost | unlabeled masks/frame | hazards (variant: t_hit, first camera TTC) |",
             "|---|---|---|---|---|---|---|---|"]
    for s, r in m["scenes"].items():
        b = r["per_label_pass"].get(variant_name("nuscenes", "none", "clear"), {})
        # variant, not template: debris and static_car both use the "static" template
        hz = "; ".join(f"{h['variant']}: {h['t_hit']} s, {h['first_seen_camera_ttc_s']}" if h["placed"]
                       else f"{h['variant']}: not placed" for h in r["hazards"]) or "–"
        lines.append(f"| {s} | {r['variants']} | {r['label_passes']} | {r['frames_labeled']} | {b.get('before')} → {b.get('after')} "
                     f"| {b.get('ghost_rate')} | {b.get('unlabeled_actor_masks_per_frame')} | {hz} |")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description="Phase 5 variants runner and manifest.")
    ap.add_argument("cmd", choices=("run", "manifest"))
    ap.add_argument("--dataroot", required=True)
    ap.add_argument("--version", default="v1.0-mini")
    ap.add_argument("--variants", default="variants.yaml")
    ap.add_argument("--scenes", nargs="*")
    ap.add_argument("--restart", help="shell command that (re)starts the CARLA server and waits until it answers")
    ap.add_argument("--out", default="out/p5")
    a = ap.parse_args()
    run(a) if a.cmd == "run" else manifest(a)


if __name__ == "__main__":
    main()
