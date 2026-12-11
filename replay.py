"""Phase 2 MVP: replay one nuScenes scene in CARLA and measure how well it lands.

Ego0 (the scene's first ego pose) is placed at an anchor on the current CARLA map. Every annotated
object gets one actor for the whole scene; each tick only moves actors (physics off). At every
keyframe the actor transform is read back, turned into a nuScenes box with from_carla() and compared
with the annotation, plus two scene-fit checks: gap between box bottom and the CARLA ground, and
vehicles off the driving lanes.

Usage (CARLA server running; switches it to synchronous mode while replaying, restored at the end):
  python replay.py --dataroot /workspace/data/nuscenes --scene scene-0061 --catalog blueprints_carla1.json
Outputs in out/replay/<scene>/: replay_errors.csv, summary.json, replay.mp4 (chase + top view).
ground_snap (default; --no-ground-snap for the baseline) moves each box so its bottom sits on the
CARLA ground: nuScenes boxes carry the real road height while the ego z is always 0 and the map is flat.
Anchor (default --anchor-mode objects): the driving-lane spot that keeps the ego path and the annotated
vehicles on driving lanes; --anchor-mode ego is the old spawn-point fit for the ego path only.
Phase 3 (--rig nuscenes | rig.json): the scene's 6 cameras (RGB, instance, depth), LiDAR and 5 radars fly
with the ego frame (no ego actor, its body would be in the images); every keyframe is saved under
sensors/ and scored against nuScenes (rig.py: LiDAR/radar point ratio, radar velocity, 2D IoU).
Per keyframe box also BEV IoU (replayed actor box, i.e. blueprint size, vs the annotation), and
penetration: pairs of replayed boxes overlapping in BEV and height, minus pairs that already overlap
in the annotations (rider + bicycle). refine_traj was tried in refine.py and lost to lerp.
--map-mode osm (PLAN.md map level B) replaces the server's world with the real roads around the scene from
OpenStreetMap (Osm2Odr -> generate_opendrive_world, origin = ego0's lat/lon), then nudges the anchor a few
meters so the ego path and the vehicles sit on lanes; town (default) keeps the server's map.
Night scenes (--time-of-day auto: 'night' in the scene description) put the sun below the horizon and
the vehicles' low beams on; the weather is restored at the end.
Phase 5 (export.py runs these): --weather (WeatherParameters fields as JSON), --rig-offset (viewpoint variant),
--hazard (hazards.py template), --labels (labels.json at every keyframe, export.frame_labels), --rgb-only (a
weather pass that only renders the RGB cameras), --variant (output in <out>/<scene>/<variant>/).
"""
import argparse
import csv
import json
import math
import os
import shutil
import subprocess
import urllib.request
from collections import defaultdict

import carla
import cv2
import numpy as np
from nuscenes.nuscenes import NuScenes

import convert as cv
import export
import hazards
import refine
import rig

DT = 0.05                                  # 20 Hz: one tick per nuScenes LiDAR sweep
EGO_SIZE = [1.73, 4.08, 1.56]              # nuScenes ego (Renault Zoe), [w, l, h]
# shortcut: rear axle -> box center from the Zoe's public dimensions; calibrate if ego box errors matter
EGO_CENTER = np.array([1.38, 0.0, 0.78])
PARK_Z = 1000.0                            # objects not in the scene yet wait up here
GROUND_LABELS = {getattr(carla.CityObjectLabel, n) for n in
                 ("Roads", "RoadLines", "RoadLine", "Sidewalks", "Terrain", "Ground", "Bridge", "RailTrack")
                 if hasattr(carla.CityObjectLabel, n)}
CHASE = (960, 540)
TOP = 540


def to_transform(loc, euler):
    return carla.Transform(carla.Location(*map(float, loc)),
                           carla.Rotation(pitch=float(euler[0]), yaw=float(euler[1]), roll=float(euler[2])))


def ego_box_track(ego):
    """Ego rear-axle poses -> ego box center poses."""
    return [(t, np.asarray(c) + cv.quat_to_matrix(q) @ EGO_CENTER, q) for t, c, q in ego]


def lane_share(world_map, local_xy, anchor_loc, anchor_yaw):
    """Share of points (CARLA axes, relative to ego0) on a driving lane for this anchor (exact, via get_waypoint)."""
    if not len(local_xy):
        return None
    on = sum(world_map.get_waypoint(carla.Location(*map(float, cv.local_to_world((x, y, 0), (0, 0, 0), anchor_loc, anchor_yaw)[0])),
                                    project_to_road=False, lane_type=carla.LaneType.Driving) is not None
             for x, y in local_xy)
    return on / len(local_xy)


def spawn_anchor(world_map, ego_xy, index=None):
    """Baseline: spawn point that keeps the most ego positions on a driving lane.
    Returns (spawn_index, anchor_location, anchor_yaw); anchor z is the road surface."""
    best = None
    for i, sp in enumerate(world_map.get_spawn_points()):
        if index is not None and i != index:
            continue
        road = world_map.get_waypoint(sp.location).transform.location
        loc, yaw = np.array([sp.location.x, sp.location.y, road.z]), sp.rotation.yaw
        score = lane_share(world_map, ego_xy, loc, yaw)
        if best is None or score > best[0]:
            best = (score, i, loc, yaw)
    return best[1:]


def object_anchor(world_map, ego_xy, vehicle_xy):
    """Driving-lane waypoint (every 1 m, facing along the lane) that keeps the most of the ego path and of
    the annotated vehicles on driving lanes, half the weight each (PLAN.md Phase 2 step 1).
    Scored on a rasterized lane grid so thousands of candidates take a second.
    Returns (anchor_location, anchor_yaw, grid score)."""
    wps = [w for w in world_map.generate_waypoints(1.0) if w.lane_type == carla.LaneType.Driving]
    xy = np.array([[w.transform.location.x, w.transform.location.y] for w in wps])
    yaws = [w.transform.rotation.yaw for w in wps]
    origin, grid = cv.lane_grid(xy, yaws, [w.lane_width for w in wps], 1.0)
    pts, wts = cv.anchor_points(ego_xy, vehicle_xy)
    score, i = max((cv.anchor_score(origin, grid, pts, wts, xy[i], yaws[i]), i) for i in range(len(wps)))
    loc = wps[i].transform.location
    return np.array([loc.x, loc.y, loc.z]), (yaws[i] + 180) % 360 - 180, score


def osm_world(client, nusc, scene_token, out_dir, pad=300.0):
    """map_mode=osm (PLAN.md map level B): OpenStreetMap around the scene -> OpenDRIVE -> a CARLA world whose
    origin is ego0 (transverse Mercator centred on ego0's lat/lon from the nuScenes reference coordinates).
    The .osm download is cached in out_dir. Returns (world, ego0 yaw in CARLA degrees)."""
    from nuscenes.scripts.export_poses import derive_latlon
    scene = nusc.get("scene", scene_token)
    _, e0t, e0q = refine._ego0(nusc, scene)
    ll = derive_latlon(nusc.get("log", scene["log_token"])["location"], [{"timestamp": 0, "translation": list(e0t)}])[0]
    lat, lon = ll["latitude"], ll["longitude"]
    path = os.path.join(out_dir, "map.osm")
    if not os.path.exists(path):
        dlat, dlon = pad / 111320.0, pad / (111320.0 * math.cos(math.radians(lat)))
        url = f"https://api.openstreetmap.org/api/0.6/map?bbox={lon - dlon},{lat - dlat},{lon + dlon},{lat + dlat}"
        req = urllib.request.Request(url, headers={"User-Agent": "twindrive-osm/0.1"})  # refuses Python's default agent
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
        with open(path, "wb") as f:
            f.write(data)
    s = carla.Osm2OdrSettings()
    s.proj_string = f"+proj=tmerc +lat_0={lat} +lon_0={lon} +k=1 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
    s.use_offsets = s.center_map = False
    s.generate_traffic_lights = False  # CARLA 1.0's server aborts (unordered_map::at) spawning OSM traffic lights
    with open(path, encoding="utf-8") as f:
        xodr = carla.Osm2Odr.convert(f.read(), s)
    with open(os.path.join(out_dir, "map.xodr"), "w", encoding="utf-8") as f:
        f.write(xodr)
    client.set_timeout(600)  # building the road mesh takes minutes
    world = client.generate_opendrive_world(xodr, carla.OpendriveGenerationParameters(
        vertex_distance=2.0, max_road_length=50.0, wall_height=0.0, additional_width=0.6,
        smooth_junctions=True, enable_mesh_visibility=True))
    client.set_timeout(30)
    R = cv.quat_to_matrix(e0q)
    return world, -math.degrees(math.atan2(R[1, 0], R[0, 0]))  # nuScenes yaw (left-handed flip) -> CARLA yaw


def osm_anchor(world_map, ego_xy, vehicle_xy, prior_yaw):
    """map_mode=osm: ego0 is the world origin by construction, but the nuScenes lat/lon and OSM disagree by a
    few meters, so search shifts and small turns around it, scored like object_anchor.
    Returns (anchor_location, anchor_yaw, grid score, shift in m)."""
    wps = [w for w in world_map.generate_waypoints(1.0) if w.lane_type == carla.LaneType.Driving]
    origin, grid = cv.lane_grid([[w.transform.location.x, w.transform.location.y] for w in wps],
                                [w.transform.rotation.yaw for w in wps], [w.lane_width for w in wps], 1.0)
    pts, wts = cv.anchor_points(ego_xy, vehicle_xy)
    score, xy, yaw = cv.best_shift(origin, grid, pts, wts, (0.0, 0.0), prior_yaw)
    road = world_map.get_waypoint(carla.Location(float(xy[0]), float(xy[1]), 0.0))
    return np.array([xy[0], xy[1], road.transform.location.z if road else 0.0]), yaw, score, float(np.hypot(*xy))


def ground_z_below(world, x, y, z_from):
    """First ground surface (road, sidewalk, terrain...) below (x, y, z_from), or None."""
    for p in world.cast_ray(carla.Location(x, y, z_from), carla.Location(x, y, z_from - 22)):
        if p.label in GROUND_LABELS:
            return p.location.z
    return None


def snap_track(world, track, height, anchor_loc, anchor_yaw):
    """ground_snap: shift each keyframe's box z so its bottom sits on the CARLA ground under it.
    The ray starts 2 m above the box bottom, so overpasses above the object are ignored.
    Returns (snapped track, [dz per keyframe] with None where no ground was found)."""
    out, dzs = [], []
    for f in track:
        w = cv.local_to_world(cv.S @ np.asarray(f[1], float), (0, 0, 0), anchor_loc, anchor_yaw)[0]
        bottom = w[2] - height / 2
        g = ground_z_below(world, float(w[0]), float(w[1]), float(bottom + 2.0))
        dz = None if g is None else g - bottom
        dzs.append(dz)
        out.append((f[0], np.asarray(f[1], float) + [0.0, 0.0, dz or 0.0], *f[2:]))
    return out, dzs


def follow_road(wmap, track, anchor_loc, anchor_yaw):
    """Lift each pose by the road height under it relative to the anchor: hilly towns (Town12) climb metres over a
    scene, and a z held at the anchor puts the ego cameras under the road. ~0 on flat maps.
    shortcut: z only, no pitch from the slope; enough below ~5% grades."""
    out, dz = [], 0.0
    for f in track:  # time-ordered: the last dz keeps get_waypoint on this road, not an overpass
        w = cv.local_to_world(cv.S @ np.asarray(f[1], float), (0, 0, 0), anchor_loc, anchor_yaw)[0]
        wp = wmap.get_waypoint(carla.Location(float(w[0]), float(w[1]), float(w[2] + dz)))
        dz = wp.transform.location.z - float(anchor_loc[2]) if wp else dz
        out.append((f[0], np.asarray(f[1], float) + [0.0, 0.0, dz], *f[2:]))
    return out


def ground_gap(world, center, height):
    """Box bottom minus the first ground surface under the box center (m). None if no ground."""
    top = carla.Location(center.x, center.y, center.z + height)
    for p in world.cast_ray(top, carla.Location(center.x, center.y, center.z - 20)):
        if p.label in GROUND_LABELS:
            return center.z - height / 2 - p.location.z
    return None


def penetration(kf_boxes, cat_of, worst=10):
    """Overlapping replayed boxes at the keyframes, not counting pairs that overlap in the annotations."""
    n_rep = n_gt = 0
    new = []
    for t, (rep, gt) in sorted(kf_boxes.items()):
        r, g = cv.overlaps(rep), cv.overlaps(gt)
        n_rep, n_gt = n_rep + len(r), n_gt + len(g)
        new += [(frac, t, a, b) for (a, b), frac in r.items() if (a, b) not in g]
    pairs = defaultdict(int)
    for _, _, a, b in new:
        pairs[tuple(sorted((cat_of[a], cat_of[b])))] += 1
    return {"keyframes": len(kf_boxes), "replay_pair_boxes": n_rep, "annotated_pair_boxes": n_gt,
            "new_pair_boxes": len(new), "new_instance_pairs": len({(a, b) for _, _, a, b in new}),
            "new_by_category": {" + ".join(k): v for k, v in sorted(pairs.items(), key=lambda kv: -kv[1])},
            "worst": [{"t": round(t, 3), "a": a, "b": b, "cat_a": cat_of[a], "cat_b": cat_of[b],
                       "overlap_of_smaller": round(f, 2)} for f, t, a, b in sorted(new, reverse=True)[:worst]]}


class Video:
    """H.264 via ffmpeg when available (plays in VS Code / browsers), else OpenCV mp4v."""

    def __init__(self, path, w, h, fps):
        self.proc = self.cvw = None
        if shutil.which("ffmpeg"):
            self.proc = subprocess.Popen(
                ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}",
                 "-r", str(fps), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "23", path],
                stdin=subprocess.PIPE)
        else:
            self.cvw = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))

    def write(self, frame):
        if self.proc:
            self.proc.stdin.write(frame.tobytes())
        else:
            self.cvw.write(frame)

    def close(self):
        if self.proc:
            self.proc.stdin.close()
            self.proc.wait()
        else:
            self.cvw.release()


def bgr(image):
    return np.frombuffer(image.raw_data, np.uint8).reshape(image.height, image.width, 4)[:, :, :3]


def measure_blueprint(world, lib, bp_id, spot):
    """Catalog entry {id, extent, location} of a blueprint outside the catalog (a static prop), read from a
    temporary actor."""
    actor = world.spawn_actor(lib.find(bp_id), carla.Transform(spot))
    bb = actor.bounding_box
    actor.destroy()
    return {"id": bp_id, "extent": [bb.extent.x, bb.extent.y, bb.extent.z], "location": [bb.location.x, bb.location.y, bb.location.z]}


def hazard_blueprints(world, lib, catalog, cfg, spot):
    """Blueprint entries per hazard role: {"static"} or {"walker", "occluder"}, each {category, size, blueprint, entry}."""
    def role(cat, bp):
        return {"category": cat, "size": cv.blueprint_size(bp), "blueprint": bp["id"], "entry": bp}
    if cfg["template"] == "static":
        if cfg.get("object", "car") == "car":
            return {"static": role("vehicle.car", cv.pick_blueprint("vehicle.car", [1.9, 4.6, 1.6], catalog, True))}
        return {"static": role("movable_object.debris", measure_blueprint(world, lib, cfg.get("prop", "static.prop.creasedbox01"), spot))}
    return {"walker": role("human.pedestrian.adult", cv.pick_blueprint("human.pedestrian.adult", [0.7, 0.7, 1.75], catalog, True)),
            "occluder": role("vehicle.truck", next((b for b in catalog["truck"] if b["id"] == cfg.get("occluder", "vehicle.carlacola.actors")),
                                                   max(catalog["truck"], key=lambda b: b["extent"][0] * b["extent"][2])))}


def main():
    ap = argparse.ArgumentParser(description="Replay a nuScenes scene in CARLA (Phase 2 MVP).")
    ap.add_argument("--dataroot", required=True)
    ap.add_argument("--version", default="v1.0-mini")
    ap.add_argument("--scene", required=True)
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=2000)
    ap.add_argument("--anchor-mode", choices=("objects", "ego"), default="objects",
                    help="objects: best lane fit for the ego path and the vehicles; ego (baseline): best spawn point for the ego path")
    ap.add_argument("--anchor", type=int, help="force this spawn point index (implies --anchor-mode ego)")
    ap.add_argument("--map", help="town to load first (e.g. Town12; anchor_search.py); default: the server's current map")
    ap.add_argument("--anchor-pose", help="JSON [x, y, z, yaw]: use this anchor (from anchor_search.json) instead of searching")
    ap.add_argument("--map-mode", choices=("town", "osm"), default="town",
                    help="town (baseline): the server's current map; osm: build the real roads from OpenStreetMap "
                         "(replaces the server's world; needs internet the first time per scene)")
    ap.add_argument("--no-interpolate", action="store_true", help="baseline: hold keyframes, no lerp/SLERP")
    ap.add_argument("--no-match-size", action="store_true", help="baseline: default blueprint per group")
    ap.add_argument("--no-ground-snap", action="store_true", help="baseline: keep nuScenes z (flat ego0 plane)")
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--rig", help="Phase 3: 'nuscenes' (this scene's calibration) or a rig JSON file")
    ap.add_argument("--no-depth", action="store_true", help="with --rig: skip the depth cameras")
    ap.add_argument("--max-seconds", type=float, help="replay only the first N seconds")
    ap.add_argument("--time-of-day", choices=("auto", "day", "night"), default="auto",
                    help="auto: night when the nuScenes scene description says 'night'")
    ap.add_argument("--out", default="out/replay")
    ap.add_argument("--variant", help="Phase 5: output in <out>/<scene>/<variant>/")
    ap.add_argument("--weather", help="Phase 5: JSON of carla.WeatherParameters fields; sun_azimuth_angle 'ego_front' = facing ego0")
    ap.add_argument("--rig-offset", help='Phase 5 viewpoint: JSON {"yaw", "pitch", "fov" (deg), "z" (m)} added to the rig')
    ap.add_argument("--hazard", help='Phase 5: JSON {"template": "static" | "ped", ...} (hazards.py)')
    ap.add_argument("--labels", action="store_true", help="with --rig: write labels.json (export.py)")
    ap.add_argument("--occlusion-filter", action="store_true", help="with --labels: drop camera labels below the visibility threshold")
    ap.add_argument("--rgb-only", action="store_true", help="with --rig: render only the RGB cameras (weather pass)")
    a = ap.parse_args()
    if (a.labels or a.rgb_only) and not a.rig:
        ap.error("--labels / --rgb-only need --rig")
    interpolate, ground_snap = not a.no_interpolate, not a.no_ground_snap

    nusc = NuScenes(version=a.version, dataroot=a.dataroot, verbose=False)
    scene_token = next((s["token"] for s in nusc.scene if s["name"] == a.scene), None)
    if scene_token is None:
        ap.error(f"scene {a.scene!r} not in {a.version}")
    night = a.time_of_day == "night" or (a.time_of_day == "auto" and
                                         "night" in nusc.get("scene", scene_token)["description"].lower())
    with open(a.catalog) as f:
        catalog = json.load(f)
    by_id = {b["id"]: b for group in catalog.values() for b in group}
    tracks, dropped = cv.convert_scene(nusc, scene_token, catalog, match_size=not a.no_match_size)
    ego_raw = cv.ego_track(nusc, scene_token)
    ego = ego_box_track(ego_raw)
    ego_bp = cv.pick_blueprint("vehicle.car", EGO_SIZE, catalog, True)

    t_end = ego[-1][0] if a.max_seconds is None else min(ego[-1][0], a.max_seconds)
    keyframes = sorted({round(f[0], 6) for tr in tracks.values() for f in tr if f[0] <= t_end + 1e-6})
    # one tick per LiDAR sweep: ~DT apart and the keyframes are among them, so the simulated time step
    # matches the real one (radar sensor velocity, LiDAR sweep)
    times = sorted({round(t, 6) for t, *_ in ego if t <= t_end + 1e-6} | set(keyframes))
    keyset = set(keyframes)

    out_dir = os.path.join(a.out, a.scene, *([a.variant] if a.variant else []))
    os.makedirs(out_dir, exist_ok=True)

    client = carla.Client(a.host, a.port)
    client.set_timeout(30)
    world = client.get_world()
    if a.map and not world.get_map().name.endswith("/" + a.map):
        client.set_timeout(600)
        world = client.load_world(a.map)
        client.set_timeout(30)
    if a.map_mode == "osm":
        world, osm_yaw = osm_world(client, nusc, scene_token, out_dir)
    wmap, lib = world.get_map(), world.get_blueprint_library()
    ego_xy = np.array([(cv.S @ c)[:2] for _, c, _ in ego[::10]])  # every 0.5 s, CARLA axes, relative to ego0
    veh_xy = np.array([(cv.S @ f[1])[:2] for tr in tracks.values() if tr[0][4].startswith("vehicle.") for f in tr]).reshape(-1, 2)
    anchor_mode, anchor_idx, osm_shift = ("ego" if a.anchor is not None else a.anchor_mode), None, None
    if a.map_mode == "osm":
        anchor_mode = "osm"
        anchor_loc, anchor_yaw, _, osm_shift = osm_anchor(wmap, ego_xy, veh_xy, osm_yaw)
        print(f"osm anchor: moved {osm_shift:.1f} m and {anchor_yaw - osm_yaw:+.0f} deg from the geolocated ego0")
    elif a.anchor_pose:
        anchor_mode = "given"
        *anchor_loc, anchor_yaw = json.loads(a.anchor_pose)
        anchor_loc = np.array(anchor_loc, float)
    elif anchor_mode == "ego":
        anchor_idx, anchor_loc, anchor_yaw = spawn_anchor(wmap, ego_xy, a.anchor)
    else:
        anchor_loc, anchor_yaw, _ = object_anchor(wmap, ego_xy, veh_xy)
    # large maps (Town12, 15) stream tiles around the spectator (there is no hero vehicle): bring it to the
    # scene and wait until the ground is there, or ground_snap's ray casts find nothing
    world.get_spectator().set_transform(carla.Transform(carla.Location(*map(float, anchor_loc[:2]), float(anchor_loc[2]) + 50)))
    for _ in range(120):
        if ground_z_below(world, float(anchor_loc[0]), float(anchor_loc[1]), float(anchor_loc[2]) + 20) is not None:
            break
        world.wait_for_tick()
    ego_raw = follow_road(wmap, ego_raw, anchor_loc, anchor_yaw)
    ego = ego_box_track(ego_raw)
    tracks = {k: follow_road(wmap, tr, anchor_loc, anchor_yaw) for k, tr in tracks.items()}
    ego_on, veh_on = lane_share(wmap, ego_xy, anchor_loc, anchor_yaw), lane_share(wmap, veh_xy, anchor_loc, anchor_yaw)
    print(f"anchor ({anchor_mode}): {np.round(anchor_loc, 1).tolist()} yaw {anchor_yaw:.0f} on {wmap.name}"
          f"{'' if anchor_idx is None else f', spawn point {anchor_idx}'}; on driving lanes: ego path {100 * ego_on:.0f}%, "
          f"vehicle keyframes {'-' if veh_on is None else f'{100 * veh_on:.0f}%'}")

    hazard_meta, hazard_role = None, {}
    if a.hazard:
        hz_cfg = json.loads(a.hazard)
        location = nusc.get("log", nusc.get("scene", scene_token)["log_token"])["location"]
        side = -1.0 if location.startswith("singapore") else 1.0  # curb side: Singapore drives on the left
        roles = hazard_blueprints(world, lib, catalog, hz_cfg, carla.Location(float(anchor_loc[0]), float(anchor_loc[1]), PARK_Z + 300))
        road = carla.LaneType.Driving | carla.LaneType.Parking | carla.LaneType.Shoulder

        def on_road(key, pts):
            if key == "hazard:walker":  # starts on the curb side, sidewalk allowed
                return True
            lt = carla.LaneType.Driving if key == "hazard:static" else road
            return all(wmap.get_waypoint(carla.Location(*map(float, cv.local_to_world(cv.S @ np.r_[p, 0.0], (0, 0, 0), anchor_loc, anchor_yaw)[0])),
                                         project_to_road=False, lane_type=lt) is not None for p in pts)
        sel = hazards.select(hz_cfg["template"], ego_raw, ego, EGO_SIZE, tracks, keyframes, roles, on_road, side, hz_cfg)
        if sel is None:
            hazard_meta = {"template": hz_cfg["template"], "placed": False}
            print("hazard: no valid placement in this scene")
        else:
            hz_tracks, hazard_meta = sel
            hazard_meta["placed"] = True
            for r in roles.values():
                by_id[r["blueprint"]] = r["entry"]
            for key, tr in hz_tracks.items():  # dense on the tick times, so every keyframe has a hazard box
                tracks[key] = [(t, *cv.pose_at(tr, t), *tr[0][3:]) for t in times if cv.pose_at(tr, t) is not None]
                hazard_role[key] = key.split(":")[1]
            print(f"hazard: {hazard_meta}")

    items =([] if a.rig else [("ego", ego_bp, ego, "ego", EGO_SIZE)]) + \
            [(inst, by_id[tr[0][5]], tr, tr[0][4], tr[0][3]) for inst, tr in tracks.items()]
    gt_tracks, snap_dz = {key: tr for key, _, tr, _, _ in items}, {}
    if ground_snap:
        snapped = []
        for key, bp, tr, cat, size in items:
            tr_s, snap_dz[key] = snap_track(world, tr, size[2], anchor_loc, anchor_yaw)
            snapped.append((key, bp, tr_s, cat, size))
        items = snapped
        found = [d for ds in snap_dz.values() for d in ds if d is not None]
        n_all = sum(len(ds) for ds in snap_dz.values())
        print(f"ground_snap: {len(found)}/{n_all} keyframe boxes found ground, median |dz| {np.median(np.abs(found)):.2f} m")

    rig_cfg = rig.load_rig(a.rig, nusc, scene_token) if a.rig else None
    if rig_cfg and a.rig_offset:
        rig_cfg = rig.offset_rig(rig_cfg, json.loads(a.rig_offset))
    if rig_cfg:
        samples = rig.keyframe_samples(nusc, scene_token)
        counts = rig.annotation_counts(nusc, samples)
        _, e0t, e0q = refine._ego0(nusc, nusc.get("scene", scene_token))
        with open(os.path.join(out_dir, "rig.json"), "w") as f:
            json.dump(rig_cfg, f, indent=1)

    # objects: [(key, actor, blueprint entry, yaw offset, replay track, category, size, park spot)]
    objs, spawn_failed, rows, rows_b, rows_2d = [], [], [], [], []
    video, sens = None, rig.Sensors(world)
    original, original_weather = world.get_settings(), world.get_weather()
    settings = world.get_settings()
    settings.synchronous_mode, settings.fixed_delta_seconds = True, DT
    world.apply_settings(settings)
    labels, label_meta = [], {}
    parked_layer = a.variant and a.map_mode == "town"
    map_vehicles = []
    try:  # right after apply_settings: `finally` restores settings, weather and layers whatever fails below
        if night:  # CARLA switches the street lights on by itself once the sun is below the horizon
            weather = world.get_weather()
            weather.sun_altitude_angle = -30.0
            world.set_weather(weather)
        if a.weather:
            weather = world.get_weather()
            for k, v in json.loads(a.weather).items():
                if v == "ego_front":  # sun azimuth shares CARLA's world yaw: checked on the glare images (PHASE_5.md)
                    v = float(anchor_yaw)
                setattr(weather, k, v)
            world.set_weather(weather)
        if parked_layer:  # Phase 5: Town 10's own parked cars are not in the real scene and would be unlabeled objects
            world.unload_map_layer(carla.MapLayer.ParkedVehicles)
            # CARLA 1.0 also places vehicles as static meshes outside that layer: hide them too
            L = carla.CityObjectLabel
            map_vehicles = [o.id for lab in (L.Car, L.Truck, L.Bus, L.Motorcycle, L.Bicycle)
                            for o in world.get_environment_objects(lab)]
            world.enable_environment_objects(map_vehicles, False)
        for i, (key, bp, tr, cat, size) in enumerate(items):
            park = carla.Location(float(anchor_loc[0]) + (i % 25) * 20, float(anchor_loc[1]) + (i // 25) * 20, PARK_Z)
            actor = world.try_spawn_actor(lib.find(bp["id"]), carla.Transform(park))
            if actor is None:
                spawn_failed.append({"instance_token": key, "category": cat, "blueprint": bp["id"]})
                continue
            actor.set_simulate_physics(False)
            if night and actor.type_id.startswith("vehicle."):
                actor.set_light_state(carla.VehicleLightState(carla.VehicleLightState.Position | carla.VehicleLightState.LowBeam))
            objs.append((key, actor, bp, cv.yaw_offset(cat) if key != "ego" else 0.0, tr, cat, size, park))
        ego_actor = objs[0][1] if objs and objs[0][0] == "ego" else None
        park = carla.Location(float(anchor_loc[0]), float(anchor_loc[1]), PARK_Z)
        if rig_cfg and not a.rgb_only:  # before any sensor exists, so the few ticks per actor only render one small camera
            inst_id = rig.instance_ids(world, [(o[1], carla.Transform(o[7])) for o in objs],
                                       carla.Location(park.x, park.y, PARK_Z + 500))
            print(f"instance ids: {len(inst_id)}/{len(objs)} actors identified")
        if not a.no_video:  # cameras fly with the ego frame (rear axle, on the ground)
            for name, (w, h), loc, rot in (("chase", CHASE, (-8, 0, 4), (-15, 0, 0)), ("top", (TOP, TOP), (0, 0, 60), (-90, 0, 0))):
                sens.add(name, "sensor.camera.rgb", {"image_size_x": w, "image_size_y": h, "fov": 90},
                         rig.transform_matrix(loc, rot), park)
            video = Video(os.path.join(out_dir, "replay.mp4"), CHASE[0] + TOP, CHASE[1], int(round(1 / DT)))
        if rig_cfg:
            sens.add_rig(rig_cfg, park, with_depth=not a.no_depth, rgb_only=a.rgb_only)
        if rig_cfg and not a.rgb_only:
            label_meta = {o[0]: {"category": o[5], "size_gt": o[6], "hazard": hazard_role.get(o[0])} for o in objs}
            actor_key = {inst_id[o[1].id]: o[0] for o in objs if o[1].id in inst_id}
            with open(os.path.join(out_dir, "actors.json"), "w") as f:  # label spec: instance id (G + 256 B) <-> instance_token
                json.dump({str(inst_id[o[1].id]): {"instance_token": o[0], "category": o[5], "blueprint": o[2]["id"],
                                                   "actor_id": o[1].id} for o in objs if o[1].id in inst_id}, f, indent=1)
        # warm-up: freshly spawned meshes render wheels-only for their first frames, and the sensors must
        # start at the first ego pose (CARLA's radar gets its own velocity from the last tick's position)
        ego_pose = cv.pose_at(ego_raw, times[0])
        client.apply_batch_sync(sens.move(rig.ego_world_matrix(ego_pose[0], ego_pose[1], anchor_loc, anchor_yaw)), False)
        for _ in range(3):
            frame = world.tick()
            if sens.items:
                sens.collect(frame)

        visible, kf_boxes = {}, defaultdict(lambda: ({}, {}))  # t -> (replayed boxes, annotated boxes)
        Ra = cv.carla_rotation_matrix(0.0, anchor_yaw, 0.0)
        for n, t in enumerate(times):
            batch = []
            for key, actor, bp, off, tr, cat, size, park in objs:
                pose = cv.pose_at(tr, t, interpolate)
                if pose is None:
                    if visible.get(key):
                        batch.append(carla.command.ApplyTransform(actor.id, carla.Transform(park)))
                        visible[key] = False
                    continue
                origin, euler = cv.to_carla(pose[0], pose[1], bp["location"], off)
                batch.append(carla.command.ApplyTransform(
                    actor.id, to_transform(*cv.local_to_world(origin, euler, anchor_loc, anchor_yaw))))
                visible[key] = True
                if actor.type_id.startswith("walker."):  # teleported walkers stand still: drive the walk animation
                    nxt = cv.pose_at(tr, t + DT, interpolate)
                    v = Ra @ (cv.S @ (nxt[0] - pose[0])) / DT if nxt is not None else np.zeros(3)
                    sp = float(np.hypot(v[0], v[1]))
                    batch.append(carla.command.ApplyWalkerControl(actor.id, carla.WalkerControl(
                        carla.Vector3D(*(float(x) for x in (v / sp if sp > 0.05 else np.zeros(3)))), sp if sp > 0.05 else 0.0)))
            ego_pose = cv.pose_at(ego_raw, t)
            batch += sens.move(rig.ego_world_matrix(ego_pose[0], ego_pose[1], anchor_loc, anchor_yaw))
            client.apply_batch_sync(batch, False)
            frame = world.tick()
            data = sens.collect(frame) if sens.items else {}

            if t in keyset:
                snap = world.get_snapshot()
                for key, actor, bp, off, tr, cat, size, park in objs:
                    k = next((j for j, f in enumerate(gt_tracks[key]) if abs(f[0] - t) < 1e-6), None)
                    if k is None:
                        continue
                    gt = gt_tracks[key][k]  # original annotation: ground_snap shows up as a z error here
                    dz = snap_dz[key][k] if ground_snap else None
                    tf = snap.find(actor.id).get_transform()
                    lo, le = cv.world_to_local((tf.location.x, tf.location.y, tf.location.z),
                                               (tf.rotation.pitch, tf.rotation.yaw, tf.rotation.roll),
                                               anchor_loc, anchor_yaw)
                    c, q = cv.from_carla(lo, le, bp["location"], off)
                    rep_box, gt_box = (c, q, cv.blueprint_size(bp, off)), (np.asarray(gt[1], float), gt[2], size)
                    kf_boxes[t][0][key], kf_boxes[t][1][key] = rep_box, gt_box
                    if key in hazard_role:  # inserted objects are not part of the group A replay metrics
                        continue
                    rot_err =np.degrees(np.arccos(np.clip(
                        (np.trace(cv.quat_to_matrix(q).T @ cv.quat_to_matrix(gt[2])) - 1) / 2, -1, 1)))
                    center = tf.transform(carla.Location(*map(float, bp["location"])))
                    gap = ground_gap(world, center, size[2])
                    off_road = None
                    if cat == "ego" or cat.startswith("vehicle."):
                        off_road = wmap.get_waypoint(center, project_to_road=False,
                                                     lane_type=carla.LaneType.Driving) is None
                    rows.append({"instance_token": key, "category": cat, "blueprint": bp["id"], "t": round(t, 3),
                                 "center_err_m": float(np.abs(c - np.asarray(gt[1])).max()),
                                 "rot_err_deg": float(rot_err),
                                 "bev_iou": round(cv.bev_iou(rep_box, gt_box), 3),
                                 "ground_gap_m": None if gap is None else round(gap, 3),
                                 "snap_dz_m": None if dz is None else round(dz, 3),
                                 "off_road": off_road})
                if rig_cfg and a.rgb_only:
                    d = os.path.join(out_dir, "sensors", f"t{t:07.3f}")
                    os.makedirs(d, exist_ok=True)
                    for c in rig_cfg["cameras"]:
                        cv2.imwrite(os.path.join(d, c["name"] + ".jpg"), bgr(data[c["name"]]), [cv2.IMWRITE_JPEG_QUALITY, 90])
                elif rig_cfg:
                    vel = {key: refine.track_velocity(gt_tracks[key], t) for key in kf_boxes[t][0]}
                    v_ego = refine.track_velocity(ego_raw, t)
                    real = {"counts": {key: counts[(key, t)] for key in kf_boxes[t][0] if (key, t) in counts},
                            "radar": refine.radar_points(nusc, samples[t], e0t, e0q) if t in samples else None,
                            "velocity": vel, "ego_velocity": np.zeros(2) if v_ego is None else v_ego}
                    rb, r2 = rig.record_keyframe(os.path.join(out_dir, "sensors", f"t{t:07.3f}"),
                                                 t, data, rig_cfg, ego_pose, (anchor_loc, anchor_yaw), kf_boxes[t],
                                                 actor_key, {o[0]: o[5] for o in objs}, real)
                    rows_b += rb
                    rows_2d += r2
                    if a.labels:
                        meta = {k: {**m, "ttc_s": round(hazard_meta["t_hit"] - t, 2) if m["hazard"] and m["hazard"] != "occluder" else None}
                                for k, m in label_meta.items()}
                        labels.append(export.frame_labels(t, data, rig_cfg, ego_pose, (anchor_loc, anchor_yaw), kf_boxes[t][0],
                                                          meta, actor_key, a.occlusion_filter,
                                                          samples[t]["token"] if t in samples else None))

            if video:
                imgs = {name: bgr(data[name]) for name in ("chase", "top")}
                canvas = np.hstack([imgs["chase"], np.vstack([imgs["top"], np.zeros((CHASE[1] - TOP, TOP, 3), np.uint8)])])
                cv2.putText(canvas, f"{a.scene}  t={t:5.2f}s  {'lerp+slerp' if interpolate else 'keyframes'}",
                            (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
                video.write(np.ascontiguousarray(canvas))
            if n % 100 == 0:
                print(f"  t={t:5.2f}s / {t_end:.2f}s")
    finally:
        sens.stop()
        client.apply_batch_sync([carla.command.DestroyActor(x.id) for x in sens.actors() + [o[1] for o in objs]], False)
        world.apply_settings(original)
        world.set_weather(original_weather)
        if parked_layer:
            world.load_map_layer(carla.MapLayer.ParkedVehicles)
            world.enable_environment_objects(map_vehicles, True)
        if video:
            video.close()

    with open(os.path.join(out_dir, "replay_errors.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["instance_token"])
        w.writeheader()
        w.writerows(rows)

    by_cat = defaultdict(list)
    for r in rows:
        by_cat[r["category"]].append(r)
    summary = {
        "scene": a.scene, "map": wmap.name, "map_mode": a.map_mode, "osm_anchor_shift_m": None if osm_shift is None else round(osm_shift, 1),
        "anchor_mode": anchor_mode, "anchor_spawn_point": anchor_idx,
        "anchor_location": np.round(anchor_loc, 2).tolist(), "anchor_yaw": round(float(anchor_yaw), 2),
        "ego_on_driving_lane_pct": round(100 * ego_on, 1),
        "vehicles_on_driving_lane_pct": None if veh_on is None else round(100 * veh_on, 1), "interpolate": interpolate, "ground_snap": ground_snap,
        "match_size": not a.no_match_size, "night": night, "seconds": round(t_end, 2), "ticks": len(times),
        "instances_replayed": len(objs) - (1 if ego_actor else 0), "dropped": len(dropped),
        "spawn_failed": spawn_failed, "penetration": penetration(kf_boxes, {o[0]: o[5] for o in objs}),
        "variant": a.variant, "weather": a.weather, "rig_offset": a.rig_offset, "hazard": hazard_meta,
        "per_category": {}}
    for cat, rs in sorted(by_cat.items()):
        gaps = np.array([r["ground_gap_m"] for r in rs if r["ground_gap_m"] is not None])
        offr = [r["off_road"] for r in rs if r["off_road"] is not None]
        dzs = [abs(r["snap_dz_m"]) for r in rs if r["snap_dz_m"] is not None]
        summary["per_category"][cat] = {
            "keyframe_boxes": len(rs),
            "center_err_m_max": round(max(r["center_err_m"] for r in rs), 4),
            "snap_dz_m_median_abs": round(float(np.median(dzs)), 2) if dzs else None,
            "rot_err_deg_max": round(max(r["rot_err_deg"] for r in rs), 3),
            "bev_iou_median": round(float(np.median([r["bev_iou"] for r in rs])), 3),
            "bev_iou_min": round(min(r["bev_iou"] for r in rs), 3),
            "ground_gap_m_median": round(float(np.median(gaps)), 2) if len(gaps) else None,
            "floating_or_sunk_pct": round(100 * float(np.mean(np.abs(gaps) > 0.3)), 1) if len(gaps) else None,
            "no_ground_pct": round(100 * (1 - len(gaps) / len(rs)), 1),
            "off_road_pct": round(100 * float(np.mean(offr)), 1) if offr else None}
    if rig_cfg and not a.rgb_only:
        for name, rs in (("sensor_errors.csv", rows_b), ("sensor_2d.csv", rows_2d)):
            with open(os.path.join(out_dir, name), "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rs[0]) if rs else ["instance_token"])
                w.writeheader()
                w.writerows(rs)
        summary["sensors"] = {"rig": rig_cfg.get("source", a.rig), "keyframes_recorded": len({r["t"] for r in rows_b}),
                              **rig.summarize(rows_b, rows_2d)}
    if a.labels:
        with open(os.path.join(out_dir, "labels.json"), "w") as f:
            json.dump({"scene": a.scene, "variant": a.variant, "rig": rig_cfg.get("source"), "weather": a.weather,
                       "hazard": a.hazard, "hazard_meta": hazard_meta, "occlusion_filter": a.occlusion_filter,
                       "map": wmap.name, "dropped": dropped, "spawn_failed": spawn_failed, "frames": labels}, f)
    with open(os.path.join(out_dir, "summary.json"), "w") as f:  # last: export.py run treats it as "variant done"
        json.dump(summary, f, indent=1)
    print(json.dumps(summary, indent=1))
    print("->", out_dir)


if __name__ == "__main__":
    main()
