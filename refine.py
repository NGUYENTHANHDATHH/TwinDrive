"""Phase 2 refine_traj: correct object positions between keyframes with the 20 Hz LiDAR sweeps.

Annotations exist only at the 2 Hz keyframes; lerp between them misses speed changes and turns.
For every non-keyframe sweep, the LiDAR points inside the interpolated box (slightly enlarged) are
averaged in box coordinates. The centroid of the visible points is not the box center (only the
sensor-facing side is seen), so the same centroid is taken at the two keyframes around the sweep,
where the box is known to be right, and that viewpoint bias is lerped and subtracted. What is left is
the box shift. Single sweeps are noisy (the visible point set changes from sweep to sweep), so per gap
one shift k is fitted to all sweeps with the constant-acceleration shape k * 4s(1-s), s in [0, 1]: zero at
both keyframes, largest in the middle. Gaps where the object barely moves (< MIN_MOVE) are left as lerp.
Only x/y is changed (z comes from ground_snap), |k| <= MAX_STEP, and keyframes are never moved, so the
keyframe error cannot grow.

Check (python refine.py ...): hold out every other keyframe, refine from the rest, compare both
interpolated and refined tracks with the held-out annotations; plus radar: radial speed of the track
vs the radar (vx_comp, vy_comp) of points inside the box at the held-out keyframes.

Result on all 10 v1.0-mini scenes (moving objects, 1 s held-out gaps): lerp mean error 0.038 m
(pedestrians) / 0.121 m (cars), refined 0.059 / 0.138 m; radar agrees with neither better. The LiDAR
centroid noise is larger than the lerp error, so replay.py keeps lerp + SLERP and does not use this.
"""
import argparse
import json
from collections import defaultdict

import numpy as np

import convert as cv

MARGIN = 0.5        # m added to each side of the box when collecting points
MIN_POINTS = 10     # fewer points than this: no centroid
GROUND_CUT = 0.3    # m above the box bottom; drops road points under the object
MAX_STEP = 0.5      # m, largest fitted shift in the middle of a gap
OUTLIER = 1.0       # m, single-sweep shifts beyond this are ignored in the fit
MIN_MOVE = 0.2      # m between two keyframes; less = static in this gap, keep lerp
MIN_SWEEPS = 3      # sweeps with points needed to fit a gap
RADAR_MARGIN = 1.0  # radar is sparse and noisy: wider box
RADARS = ("RADAR_FRONT", "RADAR_FRONT_LEFT", "RADAR_FRONT_RIGHT", "RADAR_BACK_LEFT", "RADAR_BACK_RIGHT")


def in_box(pts, center, quat, size, margin, ground_cut=GROUND_CUT):
    """pts (N, 3) ego0 -> (mask, pts in box coordinates). size = [w, l, h]."""
    loc = (pts - np.asarray(center, float)) @ cv.quat_to_matrix(quat)
    w, l, h = size
    m = (np.abs(loc[:, 0]) < l / 2 + margin) & (np.abs(loc[:, 1]) < w / 2 + margin) & \
        (loc[:, 2] > -h / 2 + ground_cut) & (loc[:, 2] < h / 2 + margin)
    return m, loc


def local_centroid(pts, center, quat, size):
    """x/y centroid of the LiDAR points in the box, in box coordinates; None if too few points."""
    m, loc = in_box(pts, center, quat, size, MARGIN)
    return loc[m, :2].mean(axis=0) if m.sum() >= MIN_POINTS else None


def keyframe_bias(frames, tracks):
    """frames: iterable of (t, pts ego0) covering the keyframes. Returns {inst: {t: local centroid}}
    at the track's own (annotated) times: the viewpoint bias of the visible points."""
    bias = defaultdict(dict)
    for t, pts in frames:
        for inst, tr in tracks.items():
            f = next((f for f in tr if abs(f[0] - t) < 1e-3), None)
            c = None if f is None else local_centroid(_near(pts, f[1], f[3]), f[1], f[2], f[3])
            if c is not None:
                bias[inst][f[0]] = c
    return bias


def _near(pts, center, size):
    return pts[np.abs(pts[:, :2] - np.asarray(center, float)[:2]).max(axis=1) < max(size) + 2]  # cheap pre-filter


def refine_offsets(frames, tracks, bias, max_step=MAX_STEP, iters=3):
    """frames: iterable of (t, pts ego0). Returns {inst: [(t, dxy in ego0)]} for sweeps strictly
    between two keyframes that both have a bias and where the object moves. Per sweep, the box is
    shifted until the in-box centroid matches the lerped keyframe bias (a few ICP-like rounds: a far-off
    box first loses the points past its edge, re-centering brings them back); then one parabola per gap."""
    raw = defaultdict(list)
    for t, pts in frames:
        for inst, tr in tracks.items():
            i = next((j for j in range(len(tr) - 1) if tr[j][0] + 1e-3 < t < tr[j + 1][0] - 1e-3), None)
            if i is None:
                continue
            (ta, *_), (tb, *_) = tr[i], tr[i + 1]
            ca, cb = bias.get(inst, {}).get(ta), bias.get(inst, {}).get(tb)
            if ca is None or cb is None or np.linalg.norm(np.subtract(tr[i + 1][1], tr[i][1])[:2]) < MIN_MOVE:
                continue  # no bias reference, or static: keep plain interpolation in this gap
            a = (t - ta) / (tb - ta)
            b = (1 - a) * ca + a * cb
            center, quat = cv.pose_at(tr, t)
            R = cv.quat_to_matrix(quat)
            near, d = _near(pts, center, tr[0][3]), np.zeros(2)
            for _ in range(iters):
                c = local_centroid(near, center + R[:, :2] @ d, quat, tr[0][3])
                if c is None:
                    break
                d = d + (c - b)
            else:
                d = R[:2, :2] @ d
                if np.linalg.norm(d) <= OUTLIER:
                    raw[(inst, i)].append((4 * a * (1 - a), t, d))
    out = defaultdict(list)
    for (inst, _), gap in sorted(raw.items(), key=lambda kv: (kv[0][0], kv[1][0][1])):
        if len(gap) < MIN_SWEEPS:
            continue
        w = np.array([g[0] for g in gap])
        k = (w[:, None] * np.array([g[2] for g in gap])).sum(0) / (w @ w)  # least squares for d = k * w
        k *= min(1.0, max_step / max(np.linalg.norm(k), 1e-12))
        out[inst] += [(t, wi * k) for wi, t, _ in gap]
    return dict(out)


def apply_offsets(track, offs):
    """Insert refined poses (interpolated pose + x/y offset) between the keyframes of a track."""
    extra = []
    for t, d in offs:
        c, q = cv.pose_at(track, t)
        prev = max((f for f in track if f[0] <= t), key=lambda f: f[0])
        extra.append((t, c + [d[0], d[1], 0.0], q, *prev[3:]))
    return sorted(list(track) + extra, key=lambda f: f[0])


# ---------- nuScenes I/O ----------

def _sensor_to_ego0(nusc, sd, ego0_t, ego0_q):
    """4x4 matrix: sensor frame of sample_data sd -> ego0."""
    cs, ep = nusc.get("calibrated_sensor", sd["calibrated_sensor_token"]), nusc.get("ego_pose", sd["ego_pose_token"])
    T = np.eye(4)
    for t, q in ((cs["translation"], cs["rotation"]), (ep["translation"], ep["rotation"])):
        M = np.eye(4)
        M[:3, :3], M[:3, 3] = cv.quat_to_matrix(q), t
        T = M @ T
    R0 = cv.quat_to_matrix(ego0_q)
    G = np.eye(4)
    G[:3, :3], G[:3, 3] = R0.T, -R0.T @ np.asarray(ego0_t, float)
    return G @ T


def _ego0(nusc, scene):
    first = nusc.get("sample", scene["first_sample_token"])
    e = nusc.get("ego_pose", nusc.get("sample_data", first["data"]["LIDAR_TOP"])["ego_pose_token"])
    return first, e["translation"], cv.level(e["rotation"])  # same ego0 as convert_scene()


def lidar_frames(nusc, scene_token, keyframes_only=False):
    """Yields (t, LiDAR points (N, 3) in ego0) for every LIDAR_TOP sweep (or keyframe) of the scene."""
    from nuscenes.utils.data_classes import LidarPointCloud
    scene = nusc.get("scene", scene_token)
    first, e0t, e0q = _ego0(nusc, scene)
    t_end = nusc.get("sample", scene["last_sample_token"])["timestamp"]
    sd = nusc.get("sample_data", first["data"]["LIDAR_TOP"])
    while sd and sd["timestamp"] <= t_end:
        if keyframes_only and not sd["is_key_frame"]:
            sd = nusc.get("sample_data", sd["next"]) if sd["next"] else None
            continue
        pc = LidarPointCloud.from_file(nusc.get_sample_data_path(sd["token"]))
        T = _sensor_to_ego0(nusc, sd, e0t, e0q)
        yield (sd["timestamp"] - first["timestamp"]) / 1e6, (T[:3, :3] @ pc.points[:3] + T[:3, 3:]).T
        sd = nusc.get("sample_data", sd["next"]) if sd["next"] else None


def refine_scene(nusc, scene_token, tracks, max_step=MAX_STEP):
    """tracks as from convert_scene(). Returns (refined tracks, offsets)."""
    bias = keyframe_bias(lidar_frames(nusc, scene_token, keyframes_only=True), tracks)
    offs = refine_offsets(lidar_frames(nusc, scene_token), tracks, bias, max_step)
    return {k: apply_offsets(tr, offs.get(k, [])) for k, tr in tracks.items()}, offs


def radar_points(nusc, sample, e0t, e0q):
    """Radar points of one keyframe in ego0: (pos (N, 3), velocity xy (N, 2), sensor position xy (N, 2))."""
    from nuscenes.utils.data_classes import RadarPointCloud
    P, V, O = [], [], []
    for ch in RADARS:
        sd = nusc.get("sample_data", sample["data"][ch])
        pc = RadarPointCloud.from_file(nusc.get_sample_data_path(sd["token"]))
        T = _sensor_to_ego0(nusc, sd, e0t, e0q)
        P.append((T[:3, :3] @ pc.points[:3] + T[:3, 3:]).T)
        V.append((T[:2, :2] @ pc.points[8:10]).T)  # vx_comp, vy_comp: ego motion removed
        O.append(np.repeat(T[None, :2, 3], pc.points.shape[1], axis=0))
    return np.vstack(P), np.vstack(V), np.vstack(O)


def track_velocity(track, t, h=0.05):
    """x/y velocity by central difference, one-sided at the track ends; None for a single pose."""
    ta, tb = t - h, t + h
    a, b = cv.pose_at(track, ta), cv.pose_at(track, tb)
    if a is None:
        a, ta = cv.pose_at(track, t), t
    if b is None:
        b, tb = cv.pose_at(track, t), t
    return None if a is None or b is None or tb - ta < 1e-9 else (b[0][:2] - a[0][:2]) / (tb - ta)


# ---------- check ----------

def main():
    from nuscenes.nuscenes import NuScenes
    ap = argparse.ArgumentParser(description="refine_traj check: hold out every other keyframe.")
    ap.add_argument("--dataroot", required=True)
    ap.add_argument("--version", default="v1.0-mini")
    ap.add_argument("--scene", required=True)
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--max-step", type=float, default=MAX_STEP)
    a = ap.parse_args()
    nusc = NuScenes(version=a.version, dataroot=a.dataroot, verbose=False)
    scene = next((s for s in nusc.scene if s["name"] == a.scene), None)
    if scene is None:
        ap.error(f"scene {a.scene!r} not in {a.version}")
    with open(a.catalog) as f:
        tracks, _ = cv.convert_scene(nusc, scene["token"], json.load(f))

    kept = {k: tr[::2] for k, tr in tracks.items() if len(tr) >= 3}
    refined, offs = refine_scene(nusc, scene["token"], kept, a.max_step)
    first, e0t, e0q = _ego0(nusc, scene)
    samples, s = {}, first
    while s:
        samples[round((s["timestamp"] - first["timestamp"]) / 1e6, 6)] = s
        s = nusc.get("sample", s["next"]) if s["next"] else None

    rows, radar_cache = [], {}
    for k, tr in kept.items():
        for f in tracks[k][1:-1:2]:  # held-out keyframes inside the kept span
            t, gt = f[0], np.asarray(f[1])
            e_i = np.linalg.norm(cv.pose_at(tr, t)[0][:2] - gt[:2])
            e_r = np.linalg.norm(cv.pose_at(refined[k], t)[0][:2] - gt[:2])
            moved = np.linalg.norm(np.asarray(tracks[k][-1][1][:2]) - np.asarray(tracks[k][0][1][:2])) > 1.0
            row = {"cat": f[4], "moving": bool(moved), "err_interp": e_i, "err_refined": e_r, "radar": None}
            if t not in radar_cache:
                radar_cache[t] = radar_points(nusc, samples[round(t, 6)], e0t, e0q)
            P, V, O = radar_cache[t]
            m, _ = in_box(P, gt, f[2], f[3], RADAR_MARGIN, ground_cut=-1.0)
            if m.any():
                u = P[m, :2] - O[m]
                u /= np.linalg.norm(u, axis=1, keepdims=True)
                v_r = np.median((V[m] * u).sum(1))  # radar radial speed (radar only measures radial)
                row["radar"] = {name: abs(float(np.median(u @ v)) - v_r) for name, v in
                                (("interp", track_velocity(tr, t)), ("refined", track_velocity(refined[k], t)),
                                 ("gt", track_velocity(tracks[k], t))) if v is not None}
            rows.append(row)

    def stats(rs):
        ei, er = np.array([r["err_interp"] for r in rs]), np.array([r["err_refined"] for r in rs])
        rad = [r["radar"] for r in rs if r["radar"] and len(r["radar"]) == 3]
        return {"boxes": len(rs), "interp_median_m": round(float(np.median(ei)), 3),
                "refined_median_m": round(float(np.median(er)), 3),
                "interp_mean_m": round(float(ei.mean()), 3), "refined_mean_m": round(float(er.mean()), 3),
                "better_pct": round(100 * float(np.mean(er < ei - 0.01)), 1),
                "worse_pct": round(100 * float(np.mean(er > ei + 0.01)), 1),
                "radar_boxes": len(rad),
                **({f"radar_radial_err_{n}_median_mps": round(float(np.median([r[n] for r in rad])), 2)
                    for n in ("interp", "refined", "gt")} if rad else {})}

    groups = defaultdict(list)
    for r in rows:
        groups[("moving " if r["moving"] else "static ") + cv.CATEGORY_GROUP.get(r["cat"], "?")].append(r)
    report = {"scene": a.scene, "held_out_boxes": len(rows),
              "tracks_refined": len(offs), "sweeps_refined": sum(len(o) for o in offs.values()),
              "all": stats(rows), "moving": stats([r for r in rows if r["moving"]]),
              "per_group": {g: stats(rs) for g, rs in sorted(groups.items())}}
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
