"""Phase 5: hazard templates (PLAN.md section 6) put on the real ego path.

The ego replays open-loop, so it reaches the hazard at t_hit whatever happens. Each hazard is removed at
t_hit (later frames are the plain replay) and TTC at time t is simply t_hit - t. Tracks use the
convert_scene format, ego0, nuScenes axes: [(t, center, quat, size [w, l, h], category, blueprint_id)].

Templates:
  static: an object standing in the ego lane (broken-down car or fallen cargo), its rear touching the ego
          front at t_hit, present for `lead` seconds before.
  ped:    a pedestrian steps out in front of a parked truck on the curb side and walks across the ego path,
          reaching it at t_hit; the truck hides them from the approaching ego.
select() tries hit times along the scene and keeps the first one whose hazard boxes overlap neither the
annotated objects nor the ego at the keyframes, and whose points the caller's on_road() accepts.
"""
import math

import numpy as np

import convert as cv

EGO_FRONT = 1.38 + 4.08 / 2  # rear axle -> front bumper of the nuScenes ego (replay.EGO_CENTER, EGO_SIZE)
DT = 0.05


def yaw_quat(v):
    h = math.atan2(v[1], v[0])
    return np.array([math.cos(h / 2), 0.0, 0.0, math.sin(h / 2)])


def frame(ego_raw, t):
    """Rear-axle position (on the ground), forward and right unit vectors (xy) of the ego at t."""
    c, q = cv.pose_at(ego_raw, t)
    f = cv.quat_to_matrix(q)[:, 0].copy()
    f[2] = 0.0
    f /= np.linalg.norm(f)
    return np.asarray(c, float), f, np.array([f[1], -f[0], 0.0])


def speed(ego_raw, t, h=0.25):
    a, b = cv.pose_at(ego_raw, max(t - h, ego_raw[0][0])), cv.pose_at(ego_raw, min(t + h, ego_raw[-1][0]))
    return float(np.linalg.norm(np.subtract(b[0], a[0])[:2]) / (2 * h))


def static(ego_raw, t_hit, obj, lead=8.0):
    """obj: {"category", "size": [w, l, h], "blueprint"}. Returns {key: track}."""
    c, f, _ = frame(ego_raw, t_hit)
    w, l, h = obj["size"]
    center = c + f * (EGO_FRONT + l / 2) + [0.0, 0.0, h / 2]
    q = yaw_quat(f)
    row = lambda t: (t, center, q, list(obj["size"]), obj["category"], obj["blueprint"])
    return {"hazard:static": [row(max(0.0, t_hit - lead)), row(t_hit - DT)]}


def ped(ego_raw, t_hit, walker, occluder, side=1.0, lateral=2.8, walk_speed=1.5, wait=3.0, lead=8.0, t_end=None):
    """walker / occluder: {"category", "size", "blueprint"}. side: +1 curb on the ego's right, -1 on its left.
    The walker starts `lateral` m to the curb side of the path, just in front of the parked occluder, and
    reaches the ego path (0.5 m ahead of the ego front at t_hit) at t_hit."""
    c, f, r = frame(ego_raw, t_hit)
    s = r * side
    P = c + f * (EGO_FRONT + 0.5)
    start = P + s * lateral
    t_go = t_hit - lateral / walk_speed
    wq, wh = yaw_quat(-s), walker["size"][2]
    wrow = lambda t, p: (t, p + [0.0, 0.0, wh / 2], wq, list(walker["size"]), walker["category"], walker["blueprint"])
    ow, ol, oh = occluder["size"]
    oc = start - f * (ol / 2 + 0.8) + s * (ow / 2 - 0.3) + [0.0, 0.0, oh / 2]  # walker 0.8 m past its front
    orow = lambda t: (t, oc, yaw_quat(f), list(occluder["size"]), occluder["category"], occluder["blueprint"])
    t_last = t_hit + lead if t_end is None else min(t_end, t_hit + lead)
    return {"hazard:walker": [wrow(max(0.0, t_go - wait), start), wrow(t_go, start),
                              wrow(t_hit - DT, P + s * walk_speed * DT)],
            "hazard:occluder": [orow(max(0.0, t_hit - lead)), orow(t_last)]}


def overlapping(hz, tracks, ego, ego_size, keyframes, clear=0.5):
    """True when a hazard box overlaps an annotated box or the ego box at a keyframe
    (the ego only until `clear` s before it is supposed to reach the hazard)."""
    t_hit = max(tr[-1][0] for k, tr in hz.items() if k != "hazard:occluder") + DT
    for t in keyframes:
        boxes = {}
        for k, tr in list(hz.items()) + list(tracks.items()):
            p = cv.pose_at(tr, t)
            if p is not None:
                boxes[k] = (p[0], p[1], tr[0][3])
        if not any(k.startswith("hazard") for k in boxes):
            continue
        if t < t_hit - clear:
            p = cv.pose_at(ego, t)
            if p is not None:
                boxes["ego"] = (p[0], p[1], ego_size)
        if any(a.startswith("hazard") != b.startswith("hazard") for a, b in cv.overlaps(boxes)):
            return True
    return False


def select(template, ego_raw, ego, ego_size, tracks, keyframes, objs, on_road, side=1.0, params=None,
           t_min=4.0, step=0.5):
    """First valid hazard along the scene. objs: blueprint entries by role ("static" | "walker", "occluder").
    on_road(key, xy points) -> bool. Returns (tracks, meta) or None."""
    params = dict(params or {})
    t_end = ego_raw[-1][0]
    min_speed = 4.0 if template == "static" else 3.0
    for t_hit in np.arange(t_min, t_end - 1.0, step):
        t_hit = round(float(t_hit), 2)
        if speed(ego_raw, t_hit) < min_speed:
            continue
        if template == "static":
            hz = static(ego_raw, t_hit, objs["static"], lead=params.get("lead", 8.0))
        else:
            hz = ped(ego_raw, t_hit, objs["walker"], objs["occluder"], side=side, t_end=t_end,
                     lateral=params.get("lateral", 2.8), walk_speed=params.get("speed", 1.5))
        if not all(on_road(k, [f[1][:2] for f in tr]) for k, tr in hz.items()):
            continue
        if overlapping(hz, tracks, ego, ego_size, keyframes):
            continue
        meta = {"template": template, "t_hit": t_hit, "ego_speed_mps": round(speed(ego_raw, t_hit), 2), "side": side}
        if template == "ped":
            meta["emerge_ttc_s"] = round(params.get("lateral", 2.8) / params.get("speed", 1.5), 2)
        return hz, meta
    return None
