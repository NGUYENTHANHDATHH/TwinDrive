"""Phase 6: frames whose replayed vehicles land off the road on the CARLA map, and the detector mAP without them
(PLAN.md part 2, 2.1: StyleVLA drops frames with off-road spawns instead of fixing the map).

  python map_check.py --dataroot /workspace/data/nuscenes --out out/p5v2   (CARLA venv, server running)
  -> <out>/map_check.json: per scene and keyframe, the CARLA lane type under each replayed vehicle's center
     (same anchor as replay.py, from summary.json); cached, so a second run needs no CARLA server.
  -> <out>/map_check.md: mAP real / sim (evaluate.py metric) on all frames and on the frames that keep
     every vehicle (or all but MAX_OFF of them) on a road lane.
Road lane = Driving, Parking, Shoulder, Bidirectional or Stop; anything else (Sidewalk, Border, Median, ...)
or no lane at all (building, grass) is off road. Vehicles only: walkers belong on sidewalks.
"""
import argparse
import json
import os

import convert as cv
import evaluate as ev

PASS = "nuscenes-none-clear"
ROAD = {"Driving", "Parking", "Shoulder", "Bidirectional", "Stop"}
FILTERS = {"all frames": None, "<= 50 % of vehicles off road": 0.5, "<= 25 % of vehicles off road": 0.25,
           "every vehicle on road": 0.0}


def lane_types(nusc, scene, wmap, anchor_loc, anchor_yaw, keep):
    """{sample_token: {instance_token: lane type name or None}} for the vehicles replay.py placed (keep)."""
    import carla
    sc = nusc.get("scene", scene["token"])
    smp = nusc.get("sample", sc["first_sample_token"])
    ego0 = nusc.get("ego_pose", nusc.get("sample_data", smp["data"]["LIDAR_TOP"])["ego_pose_token"])
    ego0_t, ego0_q = ego0["translation"], cv.level(ego0["rotation"])
    road = carla.LaneType.Driving | carla.LaneType.Parking | carla.LaneType.Shoulder | carla.LaneType.Bidirectional | carla.LaneType.Stop
    out = {}
    while True:
        out[smp["token"]] = {}
        for at in smp["anns"]:
            ann = nusc.get("sample_annotation", at)
            if ann["instance_token"] not in keep or not ann["category_name"].startswith("vehicle."):
                continue
            c, _ = cv.global_to_ego0(ann["translation"], ann["rotation"], ego0_t, ego0_q)
            x, y = (cv.S @ c)[:2]
            loc = carla.Location(*map(float, cv.local_to_world((x, y, 0), (0, 0, 0), anchor_loc, anchor_yaw)[0]))
            # one query per type, most specific first: a lane_type=Any query returns one of the overlapping lanes,
            # often not the Driving one (scene-0061: 51 % Driving vs replay.py's own 65 %)
            out[smp["token"]][ann["instance_token"]] = next(
                (str(w.lane_type) for lt in (carla.LaneType.Driving, road, carla.LaneType.Any)
                 for w in [wmap.get_waypoint(loc, project_to_road=False, lane_type=lt)] if w is not None), None)
        if not smp["next"]:
            break
        smp = nusc.get("sample", smp["next"])
    return out


def off_share(lanes):
    return sum(v not in ROAD for v in lanes.values()) / len(lanes) if lanes else 0.0


def main():
    ap = argparse.ArgumentParser(description="Off-road replayed vehicles per frame, and mAP without those frames.")
    ap.add_argument("--dataroot", required=True)
    ap.add_argument("--version", default="v1.0-mini")
    ap.add_argument("--out", default="out/p5v2")
    ap.add_argument("--host", default="localhost")
    a = ap.parse_args()
    from nuscenes.eval.detection.config import config_factory
    from nuscenes.nuscenes import NuScenes
    nusc = NuScenes(version=a.version, dataroot=a.dataroot, verbose=False)
    scenes = sorted(s for s in os.listdir(a.out) if s.startswith("scene-"))
    path = os.path.join(a.out, "map_check.json")
    if os.path.exists(path):
        lanes = json.load(open(path))
    else:
        import carla
        client = carla.Client(a.host, 2000)
        client.set_timeout(120)
        lanes = {}
        for s in scenes:
            d = os.path.join(a.out, s, PASS)
            summ, actors = json.load(open(os.path.join(d, "summary.json"))), json.load(open(os.path.join(d, "actors.json")))
            if not client.get_world().get_map().name.endswith(summ["map"].split("/")[-1]):
                client.load_world(summ["map"].split("/")[-1])
            scene = next(x for x in nusc.scene if x["name"] == s)
            lanes[s] = lane_types(nusc, scene, client.get_world().get_map(), summ["anchor_location"], summ["anchor_yaw"],
                                  {v["instance_token"] for v in actors.values()})
            pts = [v for f in lanes[s].values() for v in f.values()]
            # self-check against replay.py's own number (Driving only, same keyframe points)
            print(f"{s}: {len(pts)} vehicle keyframe boxes, on Driving {100 * sum(v == 'Driving' for v in pts) / max(len(pts), 1):.1f} % "
                  f"(replay: {summ['vehicles_on_driving_lane_pct']} %), on road {100 * sum(v in ROAD for v in pts) / max(len(pts), 1):.1f} %",
                  flush=True)
        with open(path, "w") as f:
            json.dump(lanes, f)

    ev.CFG = config_factory("detection_cvpr_2019")
    sets = {}  # sample_token -> {"real": (gt, pred), "sim": (gt, pred)} per frame
    for s in scenes:
        d = os.path.join(a.out, s, PASS)
        det = json.load(open(os.path.join(d, "detections.json")))["frames"]
        lab = {fr["sample_token"]: fr for fr in json.load(open(os.path.join(d, "labels.json")))["frames"]}
        for fr in det:
            tok = fr["sample_token"]
            sets[tok] = (s, {"real": (ev.real_gt(nusc, tok), ev.preds(tok, fr["real"])),
                             "sim": (ev.sim_gt(tok, lab[tok]), ev.preds(tok, fr["sim"]))})
    rows = {}
    for name, max_off in FILTERS.items():
        toks = [t for t, (s, _) in sets.items() if max_off is None or off_share(lanes[s].get(t, {})) <= max_off]
        pooled = {k: tuple({t: sets[t][1][k][i] for t in toks} for i in (0, 1)) for k in ("real", "sim")}
        r = ev.score(pooled)
        r["scenes"] = len({sets[t][0] for t in toks})
        rows[name] = r
    with open(os.path.join(a.out, "map_check_map.json"), "w") as f:
        json.dump(rows, f, indent=1)
    on = lambda vs: round(100 * sum(v in ROAD for v in vs) / max(len(vs), 1))
    per_scene = {s: on([v for f in lanes[s].values() for v in f.values()]) for s in scenes}
    lines = ["| Frames | Count | Scenes | mAP real | mAP sim | Gap |", "|---|---|---|---|---|---|"]
    lines += [f"| {n} | {r['frames']} | {r['scenes']} | {r['mAP_real']} | {r['mAP_sim']} | {r['gap']} |" for n, r in rows.items()]
    lines += ["", "Vehicle keyframe boxes on road, per scene (%): " + ", ".join(f"{s} {p}" for s, p in per_scene.items())]
    md = "\n".join(lines) + "\n"
    with open(os.path.join(a.out, "map_check.md"), "w") as f:
        f.write(md)
    print(md)


if __name__ == "__main__":
    main()
