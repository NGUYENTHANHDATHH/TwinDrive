"""Phase 6: size of the CARLA blueprints actually used vs the nuScenes boxes they replace, per detection class,
next to the detector AP (real / sim). Explains the per-class mAP gap of evaluate.py: the sim label box is the
blueprint's box (docs/label_spec.md), so a wrong-size asset is what the detector sees, not a label error.

  python asset_sizes.py --dataroot /workspace/data/nuscenes --out out/p5v2   (CARLA venv: needs nuscenes-devkit)
  -> <out>/asset_sizes.json and .md, from the nuscenes-none-clear label pass of every scene.
Sizes are length x width x height in m, length = the longer horizontal side (so the barrier yaw offset of
convert.py does not matter). Error = median over instances of |blueprint - nuScenes| per side.
"""
import argparse
import json
import os
from collections import defaultdict

import numpy as np

PASS = "nuscenes-none-clear"


def lwh(l, w, h):
    return [max(l, w), min(l, w), h]


def table(rows, catalog, ap):
    """rows: [(detection class, blueprint id, nuScenes [w, l, h])] -> {class: summary}."""
    ext = {b["id"]: b["extent"] for bs in catalog.values() for b in bs}
    by = defaultdict(list)
    for cls, bp, (w, l, h) in rows:
        e = ext[bp]
        by[cls].append((lwh(l, w, h), lwh(2 * e[0], 2 * e[1], 2 * e[2]), bp))
    out = {}
    for cls, v in sorted(by.items()):
        real, sim = np.array([x[0] for x in v]), np.array([x[1] for x in v])
        out[cls] = {"instances": len(v), "blueprints_used": len({x[2] for x in v}),
                    "nuscenes_lwh": np.round(np.median(real, 0), 2).tolist(),
                    "blueprint_lwh": np.round(np.median(sim, 0), 2).tolist(),
                    "abs_err_lwh": np.round(np.median(np.abs(sim - real), 0), 2).tolist(),
                    "AP_real": ap.get("AP_real", {}).get(cls), "AP_sim": ap.get("AP_sim", {}).get(cls)}
    return out


def main():
    ap = argparse.ArgumentParser(description="Blueprint vs nuScenes sizes per detection class.")
    ap.add_argument("--dataroot", required=True)
    ap.add_argument("--version", default="v1.0-mini")
    ap.add_argument("--out", default="out/p5v2")
    ap.add_argument("--catalog", default="blueprints_carla1.json")
    a = ap.parse_args()
    from nuscenes.eval.detection.utils import category_to_detection_name
    from nuscenes.nuscenes import NuScenes
    nusc = NuScenes(version=a.version, dataroot=a.dataroot, verbose=False)
    size = {}
    for ann in nusc.sample_annotation:
        size.setdefault(ann["instance_token"], ann["size"])  # nuScenes keeps one size per instance
    rows = []
    for scene in sorted(s for s in os.listdir(a.out) if s.startswith("scene-")):
        with open(os.path.join(a.out, scene, PASS, "actors.json")) as f:
            for act in json.load(f).values():
                cls = category_to_detection_name(act["category"])
                if cls and act["instance_token"] in size:
                    rows.append((cls, act["blueprint"], size[act["instance_token"]]))
    with open(a.catalog) as f:
        catalog = json.load(f)
    mp = os.path.join(a.out, "detector_map.json")
    apr = json.load(open(mp))[PASS]["all"] if os.path.exists(mp) else {}
    res = table(rows, catalog, apr)
    with open(os.path.join(a.out, "asset_sizes.json"), "w") as f:
        json.dump(res, f, indent=1)
    fmt = lambda v: " × ".join(f"{x:.2f}" for x in v)
    lines = ["| Class | Instances | Blueprints used | nuScenes L × W × H | Blueprint L × W × H | Median abs error | AP real | AP sim |",
             "|---|---|---|---|---|---|---|---|"]
    lines += [f"| {c} | {r['instances']} | {r['blueprints_used']} | {fmt(r['nuscenes_lwh'])} | {fmt(r['blueprint_lwh'])} | "
              f"{fmt(r['abs_err_lwh'])} | {r['AP_real']} | {r['AP_sim']} |" for c, r in res.items()]
    md = "\n".join(lines) + "\n"
    with open(os.path.join(a.out, "asset_sizes.md"), "w") as f:
        f.write(md)
    print(md)


if __name__ == "__main__":
    main()
