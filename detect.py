"""Phase 6: run a nuScenes-trained LiDAR detector (mmdet3d PointPillars) on the CARLA label passes and on the
real nuScenes LiDAR of the same keyframes (detector consistency, PLAN.md group E).

Runs in its own venv (mmdet3d 1.4, torch 2.1; scripts/setup_mmdet3d.sh builds it), not the CARLA one:
  /workspace/venv_mmdet3d/bin/python detect.py --dataroot /workspace/data/nuscenes --out out/p5v2 \
      --config /workspace/checkpoints/pointpillars_hv_fpn_sbn-all_8xb4-2x_nus-3d.py \
      --checkpoint /workspace/checkpoints/hv_pointpillars_fpn_sbn-all_4x8_2x_nus-3d_20210826_104936-fca299c1.pth
Writes <out>/<scene>/<variant>/detections.json for every label pass (the variants with a LiDAR):
  {"model", "frames": [{"t", "sample_token", "sim": [det], "real": [det]}]}
  det = {"label", "score", "center", "rotation", "size" [w, l, h]}, nuScenes ego frame at t, like labels.json "box".
The model expects points in the LIDAR_TOP frame, so both clouds go through the real LIDAR_TOP calibration.
Single sweep for both: CARLA saves only keyframes, so the time-lag column is 0 (the model was trained on 10).
Intensity does not matter: the nuScenes configs keep only [x, y, z, time lag] (LoadPointsFromMultiSweeps use_dim).
"""
import argparse
import json
import os

import zlib

import numpy as np

import convert as cv
import robo3d_c


def lidar_calib(dataroot, version):
    """{sample_token: (LIDAR_TOP file, R lidar->ego, t lidar->ego)} for the keyframes."""
    load = lambda n: json.load(open(os.path.join(dataroot, version, n + ".json")))
    cs = {c["token"]: c for c in load("calibrated_sensor")}
    out = {}
    for sd in load("sample_data"):
        if sd["is_key_frame"] and sd["filename"].startswith("samples/LIDAR_TOP/"):
            c = cs[sd["calibrated_sensor_token"]]
            out[sd["sample_token"]] = (os.path.join(dataroot, sd["filename"]), cv.quat_to_matrix(c["rotation"]),
                                       np.asarray(c["translation"], float))
    return out


def to_ego(pred, classes, R, t, min_score):
    """mmdet3d LiDAR boxes [x, y, z_bottom, l, w, h, yaw, vx, vy] in the lidar frame -> dets in the ego frame."""
    out = []
    for b, s, l in zip(pred["bboxes_3d"], pred["scores_3d"], pred["labels_3d"]):
        if s < min_score:
            continue
        x, y, z, L, W, H, yaw = b[:7]
        q = cv.matrix_to_quat(R @ cv.quat_to_matrix([np.cos(yaw / 2), 0, 0, np.sin(yaw / 2)]))
        out.append({"label": classes[l], "score": round(float(s), 3),
                    "center": np.round(R @ [x, y, z + H / 2] + t, 3).tolist(),
                    "rotation": np.round(q, 5).tolist(), "size": [round(float(v), 3) for v in (W, L, H)]})
    return out


def sim_points(path, R, t):
    """[x, y, z, intensity, ring] in the lidar frame, like the real .pcd.bin."""
    p = np.load(path)
    xyz = (p[:, :3] - t) @ R  # ego -> lidar: R^T (p - t)
    return np.c_[xyz, p[:, 3] * 255, robo3d_c.sim_ring(xyz)].astype(np.float32)


def real_points(path):
    return np.fromfile(path, np.float32).reshape(-1, 5)


def model_points(p, spec, token):
    """Optional Robo3D corruption (same seed for the sim and real cloud of a keyframe), then ring -> time lag 0
    of a single sweep."""
    if spec:
        p = robo3d_c.corrupt(p, spec, np.random.default_rng(zlib.crc32(f"{token} {spec}".encode())))
    p[:, 4] = 0
    return p


def main():
    ap = argparse.ArgumentParser(description="PointPillars on CARLA label passes and the matching real keyframes.")
    ap.add_argument("--dataroot", required=True)
    ap.add_argument("--version", default="v1.0-mini")
    ap.add_argument("--out", default="out/p5v2")
    ap.add_argument("--config", required=True)
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--scenes", nargs="*")
    ap.add_argument("--variants", nargs="*", help="label passes to run (default: every one with labels.json frames)")
    ap.add_argument("--min-score", type=float, default=0.1)
    ap.add_argument("--device", default="cpu", help="cpu while the CARLA batch holds the GPU")
    ap.add_argument("--corrupt", help="Robo3D corruption on both clouds, e.g. fog:moderate (robo3d_c.SEVERITY); "
                                      "writes detections_<name>_<severity>.json")
    a = ap.parse_args()
    out_name = "detections.json" if not a.corrupt else f"detections_{a.corrupt.replace(':', '_')}.json"

    from mmdet3d.apis import LidarDet3DInferencer
    inf = LidarDet3DInferencer(a.config, a.checkpoint, device=a.device)
    classes = inf.model.dataset_meta["classes"]
    calib = lidar_calib(a.dataroot, a.version)
    # batch_size 1: with 8, the predictions no longer matched their frames (boxes 10 m off the labels)
    infer = lambda pts: [inf({"points": p}, show=False, no_save_pred=True)["predictions"][0] for p in pts]
    real_cache = {}  # sample_token -> dets: the real cloud is the same for every variant of a scene

    for scene in sorted(a.scenes or [s for s in os.listdir(a.out) if s.startswith("scene-")]):
        for variant in sorted(os.listdir(os.path.join(a.out, scene))):
            d = os.path.join(a.out, scene, variant)
            if a.variants and variant not in a.variants or not os.path.exists(os.path.join(d, "summary.json")):
                continue
            with open(os.path.join(d, "labels.json")) as f:
                lab = json.load(f)
            frames = [fr for fr in lab.get("frames", []) if fr["sample_token"] in calib]
            if not frames:  # a weather pass ({"labels_from"}): RGB only, no LiDAR
                continue
            cal = [calib[fr["sample_token"]] for fr in frames]
            sim = infer([model_points(sim_points(os.path.join(d, "sensors", f"t{fr['t']:07.3f}", "LIDAR_TOP.npy"), R, t),
                                      a.corrupt, fr["sample_token"])
                         for fr, (_, R, t) in zip(frames, cal)])
            todo = [(fr["sample_token"], c) for fr, c in zip(frames, cal) if fr["sample_token"] not in real_cache]
            for (tok, (_, R, t)), p in zip(todo, infer([model_points(real_points(c[0]), a.corrupt, tok)
                                                        for tok, c in todo]) if todo else []):
                real_cache[tok] = to_ego(p, classes, R, t, a.min_score)
            out = {"model": os.path.basename(a.checkpoint), "frames": [
                {"t": fr["t"], "sample_token": fr["sample_token"], "sim": to_ego(p, classes, R, t, a.min_score),
                 "real": real_cache[fr["sample_token"]]} for fr, p, (_, R, t) in zip(frames, sim, cal)]}
            out["corrupt"] = a.corrupt
            with open(os.path.join(d, out_name), "w") as f:
                json.dump(out, f)
            n = lambda k: np.mean([sum(x["score"] >= 0.3 for x in fr[k]) for fr in out["frames"]])
            print(f"{scene} {variant} {a.corrupt or ''}: {len(frames)} frames, detections/frame (score >= 0.3) sim {n('sim'):.1f}, real {n('real'):.1f}",
                  flush=True)
    if not real_cache:
        print("no label pass with LiDAR found")


if __name__ == "__main__":
    main()
