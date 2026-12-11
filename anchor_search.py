"""Map experiment (PLAN.md part 2, 2.1, option B): which CARLA town and which anchor score keep a scene on the road.
Offline: the maps are built client-side from OpenDRIVE (carla.Map(name, xodr)), no world is loaded or rendered.

  python anchor_search.py --dataroot /workspace/data/nuscenes --xodr /workspace/xodr/*.xodr --out out/anchor_search
  (export a town's OpenDRIVE once with world.get_map().to_opendrive())
  -> <out>/anchor_search.json and .md: per scene, town and score, the best anchor and, measured exactly with
     get_waypoint: ego on a driving lane, ego in the central half of its lane, vehicles on a driving lane,
     vehicles on any road lane (map_check.ROAD).
Scores (both on replay.py's rasterized lane grid, same candidates: driving-lane waypoints facing along the lane):
  current: replay.object_anchor, 1/2 ego path on a driving lane + 1/2 vehicle keyframes on a driving lane.
  center:  the ego half counts only points in the central half of a lane (|offset| <= width / 4), so an anchor
           that puts the ego across a lane marking scores less.
"""
import argparse
import glob
import json
import os

import numpy as np

import convert as cv

ROAD_TYPES = ("Driving", "Parking", "Shoulder", "Bidirectional", "Stop")


def candidates(wmap, step):
    import carla
    wps = [w for w in wmap.generate_waypoints(step) if w.lane_type == carla.LaneType.Driving]
    xy = np.array([[w.transform.location.x, w.transform.location.y] for w in wps])
    yaws = np.array([w.transform.rotation.yaw for w in wps])
    widths = np.array([w.lane_width for w in wps])
    return wps, xy, yaws, widths


def best(origin, grid, core, ego_xy, veh_xy, xy, yaws, center):
    """Best candidate index for one score. center: ego points scored on the core grid."""
    pts = np.vstack([ego_xy, veh_xy]) if len(veh_xy) else ego_xy
    ne = len(ego_xy)
    w_e = 0.5 / ne if len(veh_xy) else 1.0 / ne
    w_v = 0.5 / len(veh_xy) if len(veh_xy) else 0.0
    w = np.r_[np.full(ne, w_e), np.full(len(pts) - ne, w_v)]
    eo, eg = core if center else (origin, grid)
    top = (-1.0, -1)
    for k in range(0, len(xy), 2000):  # candidates in blocks: (C, N, 2) points at once
        c, s_ = np.cos(np.radians(yaws[k:k + 2000])), np.sin(np.radians(yaws[k:k + 2000]))
        p = xy[k:k + 2000, None, :] + np.stack([c[:, None] * pts[:, 0] - s_[:, None] * pts[:, 1],
                                                s_[:, None] * pts[:, 0] + c[:, None] * pts[:, 1]], -1)
        on = np.concatenate([cv.on_grid(eo, eg, p[:, :ne].reshape(-1, 2)).reshape(len(c), ne),
                             cv.on_grid(origin, grid, p[:, ne:].reshape(-1, 2)).reshape(len(c), -1)], 1)
        s = on @ w
        j = len(s) - 1 - int(np.argmax(s[::-1]))  # ties -> highest index, like replay.object_anchor's max((score, i))
        if s[j] >= top[0]:
            top = (float(s[j]), k + j)
    return top


def measure(wmap, ego_xy, veh_xy, loc, yaw):
    """Exact shares (%) with get_waypoint, like replay.lane_share / map_check."""
    import carla
    road = carla.LaneType.Driving | carla.LaneType.Parking | carla.LaneType.Shoulder | carla.LaneType.Bidirectional | carla.LaneType.Stop
    world = lambda x, y: carla.Location(*map(float, cv.local_to_world((x, y, 0), (0, 0, 0), loc, yaw)[0]))
    drive = lambda q: wmap.get_waypoint(q, project_to_road=False, lane_type=carla.LaneType.Driving)
    ego_on = ego_core = 0
    for x, y in ego_xy:
        q = world(x, y)
        w = drive(q)
        if w is not None:
            ego_on += 1
            c = w.transform.location
            ego_core += np.hypot(q.x - c.x, q.y - c.y) <= w.lane_width / 4
    veh_on = sum(drive(world(x, y)) is not None for x, y in veh_xy)
    veh_road = sum(wmap.get_waypoint(world(x, y), project_to_road=False, lane_type=road) is not None for x, y in veh_xy)
    pct = lambda n, d: round(100 * n / d, 1) if d else None
    return {"ego_on_lane": pct(ego_on, len(ego_xy)), "ego_lane_center": pct(ego_core, len(ego_xy)),
            "veh_on_lane": pct(veh_on, len(veh_xy)), "veh_on_road": pct(veh_road, len(veh_xy))}


def main():
    ap = argparse.ArgumentParser(description="Anchor search over CARLA towns, current vs lane-center score.")
    ap.add_argument("--dataroot", required=True)
    ap.add_argument("--version", default="v1.0-mini")
    ap.add_argument("--catalog", default="blueprints_carla1.json")
    ap.add_argument("--xodr", nargs="+", required=True)
    ap.add_argument("--scenes", nargs="*")
    ap.add_argument("--step", type=float, default=1.0, help="candidate spacing on small towns (m)")
    ap.add_argument("--big-step", type=float, default=2.0, help="candidate spacing on towns over 20 MB of OpenDRIVE")
    ap.add_argument("--out", default="out/anchor_search")
    a = ap.parse_args()
    import carla
    from nuscenes.nuscenes import NuScenes
    import replay
    nusc = NuScenes(version=a.version, dataroot=a.dataroot, verbose=False)
    catalog = json.load(open(a.catalog))
    scenes = [s for s in nusc.scene if not a.scenes or s["name"] in a.scenes]
    data = {}
    for s in scenes:
        tracks, _ = cv.convert_scene(nusc, s["token"], catalog)
        ego = replay.ego_box_track(cv.ego_track(nusc, s["token"]))
        data[s["name"]] = (np.array([(cv.S @ c)[:2] for _, c, _ in ego[::10]]),  # as replay.py
                           np.array([(cv.S @ f[1])[:2] for tr in tracks.values() if tr[0][4].startswith("vehicle.")
                                     for f in tr]).reshape(-1, 2))
    os.makedirs(a.out, exist_ok=True)
    res = {}
    for path in sorted(p for g in a.xodr for p in glob.glob(g)):
        town = os.path.basename(path)[:-5]
        xodr = open(path).read()
        step = a.big_step if len(xodr) > 20e6 else a.step
        wmap = carla.Map(town, xodr)
        wps, xy, yaws, widths = candidates(wmap, step)
        origin, grid = cv.lane_grid(xy, yaws, widths, step)
        core = cv.lane_grid(xy, yaws, widths / 2, step)
        print(f"{town}: {len(wps)} candidates every {step} m, grid {grid.shape}", flush=True)
        for name, (ego_xy, veh_xy) in data.items():
            for score in ("current", "center"):
                s, i = best(origin, grid, core, ego_xy, veh_xy, xy, yaws, score == "center")
                loc = np.array([wps[i].transform.location.x, wps[i].transform.location.y, wps[i].transform.location.z])
                yaw = (yaws[i] + 180) % 360 - 180
                r = {"grid_score": round(float(s), 3), "anchor": np.round(loc, 2).tolist(), "yaw": round(float(yaw), 2),
                     **measure(wmap, ego_xy, veh_xy, loc, yaw)}
                res.setdefault(name, {}).setdefault(town, {})[score] = r
                print(name, town, score, r, flush=True)
        json.dump(res, open(os.path.join(a.out, "anchor_search.json"), "w"), indent=1)
    lines = ["| Scene | Town | Score | Ego on lane % | Ego in lane center % | Vehicles on lane % | Vehicles on road % |",
             "|---|---|---|---|---|---|---|"]
    lines += [f"| {n} | {t} | {k} | {r['ego_on_lane']} | {r['ego_lane_center']} | {r['veh_on_lane']} | {r['veh_on_road']} |"
              for n, towns in res.items() for t, ks in towns.items() for k, r in ks.items()]
    md = "\n".join(lines) + "\n"
    open(os.path.join(a.out, "anchor_search.md"), "w").write(md)
    print(md)


if __name__ == "__main__":
    main()
