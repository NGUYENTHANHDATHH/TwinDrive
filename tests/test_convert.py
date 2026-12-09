import math
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import convert as cv  # noqa: E402

ID = [1.0, 0.0, 0.0, 0.0]


def yaw_quat(deg):
    h = math.radians(deg) / 2
    return [math.cos(h), 0.0, 0.0, math.sin(h)]


def random_quat(rng):
    q = rng.normal(size=4)
    return q / np.linalg.norm(q)


def test_round_trip_1000_boxes():
    rng = np.random.default_rng(0)
    for _ in range(1000):
        ego_t, ego_q = rng.uniform(-2000, 2000, 3), random_quat(rng)
        center, quat = rng.uniform(-2000, 2000, 3), random_quat(rng)
        bbox_loc = rng.uniform(-2, 2, 3)

        c0, q0 = cv.global_to_ego0(center, quat, ego_t, ego_q)
        loc, rot = cv.to_carla(c0, q0, bbox_loc)
        c1, q1 = cv.from_carla(loc, rot, bbox_loc)
        c2, q2 = cv.ego0_to_global(c1, q1, ego_t, ego_q)

        assert np.abs(c2 - center).max() <= 1e-6
        assert np.abs(cv.quat_to_matrix(q2) - cv.quat_to_matrix(quat)).max() <= 1e-6


def test_object_left_of_ego_has_negative_carla_y():
    c0, q0 = cv.global_to_ego0([10, 5, 0], ID, [0, 0, 0], ID)
    loc, _ = cv.to_carla(c0, q0)
    assert loc[1] == pytest.approx(-5)
    assert loc[0] == pytest.approx(10)


def test_object_left_of_rotated_ego():
    # ego faces global +y; a box at global (-3, 0) is on its left
    c0, q0 = cv.global_to_ego0([-3, 0, 0], ID, [0, 0, 0], yaw_quat(90))
    loc, _ = cv.to_carla(c0, q0)
    assert loc[1] == pytest.approx(-3)


def test_left_turn_90_is_carla_yaw_minus_90():
    _, (pitch, yaw, roll) = cv.to_carla([0, 0, 0], yaw_quat(90))
    assert yaw == pytest.approx(-90)
    assert pitch == pytest.approx(0, abs=1e-9)
    assert roll == pytest.approx(0, abs=1e-9)


def test_nose_up_is_positive_carla_pitch():
    # rotate about nuScenes y (left) by -10 deg: x axis tilts toward +z
    h = math.radians(-10) / 2
    _, (pitch, _, _) = cv.to_carla([0, 0, 0], [math.cos(h), 0, math.sin(h), 0])
    assert pitch == pytest.approx(10)


def test_bbox_offset_gives_correct_center_after_spawn():
    center, bbox_loc = [10, 0, 1], [0.5, 0.0, 0.7]
    loc, rot = cv.to_carla(center, yaw_quat(90), bbox_loc)
    # CARLA yaw -90 => actor forward is CARLA -y, so the +0.5 x offset lands at y = -0.5
    assert np.allclose(loc, [10, 0.5, 0.3])
    # what CARLA would report as the box center once the actor is spawned at loc/rot
    spawned_center = loc + cv.carla_rotation_matrix(*rot) @ bbox_loc
    assert np.allclose(spawned_center, cv.S @ center)


def test_carla_euler_inverts_carla_matrix():
    rng = np.random.default_rng(1)
    for _ in range(500):
        p, y, r = rng.uniform(-89, 89), rng.uniform(-179, 179), rng.uniform(-179, 179)
        R = cv.carla_rotation_matrix(p, y, r)
        assert np.allclose(R @ R.T, np.eye(3)) and np.linalg.det(R) == pytest.approx(1)
        assert np.allclose(cv.carla_euler(R), (p, y, r))


# ---------- convert_scene on a stub dataset ----------

CATALOG = {
    "car": [
        {"id": "vehicle.b.big", "extent": [2.5, 1.0, 0.8], "location": [0.1, 0, 0.8]},
        {"id": "vehicle.a.small", "extent": [1.8, 0.8, 0.7], "location": [0, 0, 0.7]},
    ],
}


class StubNusc:
    def __init__(self):
        ego_rot = yaw_quat(90)
        self.tables = {
            "scene": {"sc": {"first_sample_token": "s1", "last_sample_token": "s2"}},
            "sample": {
                "s1": {"timestamp": 1_000_000, "next": "s2", "anns": ["a1", "a2"],
                       "data": {"LIDAR_TOP": "sd1"}},
                "s2": {"timestamp": 1_500_000, "next": "", "anns": ["a3", "a4"],
                       "data": {"LIDAR_TOP": "sd2"}},
            },
            "sample_data": {"sd1": {"ego_pose_token": "e1", "timestamp": 1_000_000, "next": "sd2"},
                            "sd2": {"ego_pose_token": "e2", "timestamp": 1_500_000, "next": "sd3"},
                            "sd3": {"ego_pose_token": "e2", "timestamp": 1_550_000, "next": ""}},
            "ego_pose": {"e1": {"translation": [100, 200, 0], "rotation": ego_rot},
                         "e2": {"translation": [100, 205, 0], "rotation": ego_rot}},
            "sample_annotation": {
                # nuScenes size = [width, length, height]; this car is ~5 m long -> "big"
                "a1": {"instance_token": "car1", "category_name": "vehicle.car",
                       "translation": [100, 210, 1], "rotation": ego_rot, "size": [2.0, 5.0, 1.6]},
                "a2": {"instance_token": "dog", "category_name": "animal",
                       "translation": [90, 200, 0.3], "rotation": ID, "size": [0.3, 0.8, 0.5]},
                "a3": {"instance_token": "car1", "category_name": "vehicle.car",
                       "translation": [100, 212, 1], "rotation": ego_rot, "size": [2.0, 5.0, 1.6]},
                "a4": {"instance_token": "dog", "category_name": "animal",
                       "translation": [90, 201, 0.3], "rotation": ID, "size": [0.3, 0.8, 0.5]},
            },
        }

    def get(self, table, token):
        return self.tables[table][token]


def test_convert_scene_pilot():
    tracks, dropped = cv.convert_scene(StubNusc(), "sc", CATALOG, match_size=True)
    assert list(tracks) == ["car1"]
    assert dropped == [{"instance_token": "dog", "category": "animal", "reason": "no blueprint"}]

    (t1, c1, q1, size, cat, bp), (t2, c2, *_rest) = tracks["car1"]
    assert (t1, t2) == (0.0, 0.5)
    assert (size, cat, bp) == ([2.0, 5.0, 1.6], "vehicle.car", "vehicle.b.big")
    # ego0 faces global +y, car is 10 m then 12 m ahead of it, same heading
    assert np.allclose(c1, [10, 0, 1]) and np.allclose(c2, [12, 0, 1])
    assert np.allclose(cv.quat_to_matrix(q1), np.eye(3))


def test_convert_scene_baseline_uses_default_blueprint():
    tracks, _ = cv.convert_scene(StubNusc(), "sc", CATALOG, match_size=False)
    assert {f[5] for f in tracks["car1"]} == {"vehicle.a.small"}


# ---------- barrier: nuScenes long side is box y, CARLA long side is actor x ----------

def test_barrier_long_axis_follows_box_width():
    # barrier 2 m wide (along box y), 0.6 m deep; box yawed 30 deg in ego0
    quat, size, bbox_loc = yaw_quat(30), [2.0, 0.6, 1.0], [0.1, 0.0, 0.5]
    off = cv.yaw_offset("movable_object.barrier")
    assert off == 90 and cv.yaw_offset("vehicle.car") == 0

    loc, rot = cv.to_carla([5, 2, 0.5], quat, bbox_loc, off)
    actor_x = cv.carla_rotation_matrix(*rot)[:, 0]             # CARLA barrier's long axis, world
    box_y = cv.S @ cv.quat_to_matrix(quat)[:, 1]                # nuScenes box's long axis, in CARLA axes
    assert np.allclose(actor_x, box_y)

    c, q = cv.from_carla(loc, rot, bbox_loc, off)               # round trip gives back the GT box
    assert np.allclose(c, [5, 2, 0.5])
    assert np.allclose(cv.quat_to_matrix(q), cv.quat_to_matrix(quat))


def test_barrier_size_match_uses_width_as_length():
    catalog = {"barrier": [{"id": "static.prop.long", "extent": [1.0, 0.25, 0.5], "location": [0, 0, 0.5]},
                           {"id": "static.prop.deep", "extent": [0.3, 1.0, 0.5], "location": [0, 0, 0.5]}]}
    bp = cv.pick_blueprint("movable_object.barrier", [2.0, 0.6, 1.0], catalog, True)
    assert bp["id"] == "static.prop.long"


# ---------- Phase 2: interpolation, anchor, ego track ----------

def test_slerp_takes_short_path_across_sign_flip():
    q0 = yaw_quat(170)
    q1 = -np.array(yaw_quat(-170))           # same as yaw -170 deg but in the other hemisphere
    mid = cv.slerp(q0, q1, 0.5)
    # short way from 170 to -170 crosses 180, not 0
    assert abs(abs(math.degrees(2 * math.atan2(mid[3], mid[0]))) - 180) < 1e-6


def test_pose_at_interpolates_and_holds():
    track = [(0.0, [0, 0, 0], yaw_quat(0)), (1.0, [10, 0, 0], yaw_quat(90))]
    c, q = cv.pose_at(track, 0.5)
    assert np.allclose(c, [5, 0, 0])
    assert np.allclose(cv.quat_to_matrix(q), cv.quat_to_matrix(yaw_quat(45)))
    c, _ = cv.pose_at(track, 0.5, interpolate=False)       # baseline holds the last keyframe
    assert np.allclose(c, [0, 0, 0])
    c, _ = cv.pose_at(track, 1.0)                          # exactly on a keyframe
    assert np.allclose(c, [10, 0, 0])
    assert cv.pose_at(track, -0.1) is None and cv.pose_at(track, 1.1) is None


def test_anchor_round_trip():
    rng = np.random.default_rng(2)
    for _ in range(200):
        origin, euler = rng.uniform(-50, 50, 3), tuple(rng.uniform([-30, -179, -30], [30, 179, 30]))
        anchor, ayaw = rng.uniform(-200, 200, 3), rng.uniform(-180, 180)
        wl, we = cv.local_to_world(origin, euler, anchor, ayaw)
        lo, le = cv.world_to_local(wl, we, anchor, ayaw)
        assert np.allclose(lo, origin)
        assert np.allclose(cv.carla_rotation_matrix(*le), cv.carla_rotation_matrix(*euler))


def test_anchor_yaw_turns_local_forward():
    wl, (_, yaw, _) = cv.local_to_world([10, 0, 0], (0, 0, 0), [100, 50, 0], 90)
    assert np.allclose(wl, [100, 60, 0]) and yaw == pytest.approx(90)  # CARLA yaw 90 = +y


def test_level_keeps_yaw_drops_pitch_roll():
    # yaw 30, then pitch, then roll (body axes): the forward axis still heads 30 deg on the ground
    tilt = cv.matrix_to_quat(cv.quat_to_matrix(yaw_quat(30)) @ cv.quat_to_matrix([math.cos(0.005), 0.0, 0.005, 0.0])
                             @ cv.quat_to_matrix([math.cos(0.01), 0.01, 0.0, 0.0]))
    assert np.allclose(cv.quat_to_matrix(cv.level(tilt)), cv.quat_to_matrix(yaw_quat(30)))
    # a box on level ground 20 m ahead keeps its height in the level ego0 frame
    c, _ = cv.global_to_ego0([20 * math.cos(math.radians(30)), 20 * math.sin(math.radians(30)), 0.8], ID,
                             [0, 0, 0], cv.level(tilt))
    assert c[2] == pytest.approx(0.8) and c[0] == pytest.approx(20)


def test_ego_track_starts_at_origin_and_moves_forward():
    track = cv.ego_track(StubNusc(), "sc")
    assert [round(t, 2) for t, *_ in track] == [0.0, 0.5]   # sd3 is after the last sample
    assert np.allclose(track[0][1], 0) and np.allclose(track[1][1], [5, 0, 0])


def test_missing_group_is_dropped():
    assert cv.pick_blueprint("vehicle.truck", [2.5, 8, 3], CATALOG, True) is None
    assert cv.pick_blueprint("vehicle.trailer", [2.5, 8, 3], CATALOG, True) is None


def test_pick_blueprint_spreads_same_size_walkers_by_token():
    same = [0.35, 0.27, 0.92]  # three models with one size, as walker 0036-0038
    catalog = {"pedestrian": [{"id": f"walker.{i}", "extent": same, "location": [0, 0, 0]} for i in range(3)]
               + [{"id": "walker.big", "extent": [0.6, 0.6, 1.2], "location": [0, 0, 0]}]}
    size = [0.6, 0.7, 1.8]
    tokens = [f"{i:032x}" for i in range(60)]
    picks = [cv.pick_blueprint("human.pedestrian.adult", size, catalog, True, key=t)["id"] for t in tokens]
    assert set(picks) == {"walker.0", "walker.1", "walker.2"}  # variety, and never the badly sized one
    assert picks == [cv.pick_blueprint("human.pedestrian.adult", size, catalog, True, key=t)["id"] for t in tokens]
    assert cv.pick_blueprint("human.pedestrian.adult", size, catalog, True)["id"] == "walker.0"  # no key: best fit


def test_bev_iou():
    a = ([0.0, 0.0, 0.0], ID, [2.0, 4.0, 1.5])
    assert cv.bev_iou(a, a) == pytest.approx(1.0)
    assert cv.bev_iou(a, ([2.0, 0.0, 0.0], ID, [2.0, 4.0, 1.5])) == pytest.approx(1 / 3)  # half length shift
    assert cv.bev_iou(a, ([0.0, 0.0, 0.0], yaw_quat(90), [2.0, 4.0, 1.5])) == pytest.approx(4 / 12)
    assert cv.bev_iou(a, ([10.0, 0.0, 0.0], ID, [2.0, 4.0, 1.5])) == 0.0


def test_overlaps_needs_bev_and_height():
    box = lambda x, z: ([x, 0.0, z], ID, [2.0, 4.0, 1.5])
    o = cv.overlaps({"a": box(0, 0), "b": box(3, 0), "c": box(0, 3), "d": box(20, 0)})
    assert set(o) == {("a", "b")} and o[("a", "b")] == pytest.approx(0.25)  # c is above a, d far away


def test_blueprint_size_barrier_swaps_length():
    bp = {"extent": [1.0, 0.25, 0.5]}
    assert cv.blueprint_size(bp) == [0.5, 2.0, 1.0]
    assert cv.blueprint_size(bp, 90.0) == [2.0, 0.5, 1.0]


def test_lane_grid_and_anchor_score():
    # one straight lane along world x, 0..50 m, 4 m wide
    xs = np.arange(0.5, 50, 1.0)
    origin, grid = cv.lane_grid([[x, 0.0] for x in xs], [0.0] * len(xs), [4.0] * len(xs), 1.0)
    assert cv.on_grid(origin, grid, [[10.0, 0.0], [10.0, 1.8], [10.0, 3.0], [-5.0, 0.0], [60.0, 0.0]]).tolist() == \
        [True, True, False, False, False]
    path = np.array([[x, 0.0] for x in range(0, 30, 3)])  # 27 m straight ahead
    w = np.full(len(path), 1 / len(path))
    assert cv.anchor_score(origin, grid, path, w, [5.0, 0.0], 0.0) == pytest.approx(1.0)
    assert cv.anchor_score(origin, grid, path, w, [5.0, 0.0], 90.0) == pytest.approx(0.1)  # only the start
    # a lane along world y is matched by anchor yaw 90 (CARLA yaw turns x toward y)
    o2, g2 = cv.lane_grid([[0.0, y] for y in xs], [90.0] * len(xs), [4.0] * len(xs), 1.0)
    assert cv.anchor_score(o2, g2, path, w, [0.0, 5.0], 90.0) == pytest.approx(1.0)


def test_best_shift_finds_the_lane_near_the_prior():
    # a 4 m wide lane along x, 6 m off to +y; the path along x from the prior (0, 0) misses it
    xs = np.arange(-40.0, 41.0)
    origin, grid = cv.lane_grid([[x, 6.0] for x in xs], [0.0] * len(xs), [4.0] * len(xs), 1.0)
    path = np.c_[np.arange(0.0, 20.0), np.zeros(20)]
    pts, w = cv.anchor_points(path, np.zeros((0, 2)))
    assert cv.anchor_score(origin, grid, pts, w, [0.0, 0.0], 0.0) == 0.0
    score, xy, yaw = cv.best_shift(origin, grid, pts, w, (0.0, 0.0), 0.0, radius=10.0)
    assert score == pytest.approx(1.0) and yaw == 0 and xy[0] == 0.0 and 4.0 <= xy[1] <= 7.0  # smallest move wins
    p2, w2 = cv.anchor_points(path, path[:5])
    assert len(p2) == 25 and w2[:20].sum() == pytest.approx(0.5) and w2[20:].sum() == pytest.approx(0.5)
