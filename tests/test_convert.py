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
            "scene": {"sc": {"first_sample_token": "s1"}},
            "sample": {
                "s1": {"timestamp": 1_000_000, "next": "s2", "anns": ["a1", "a2"],
                       "data": {"LIDAR_TOP": "sd1"}},
                "s2": {"timestamp": 1_500_000, "next": "", "anns": ["a3", "a4"],
                       "data": {"LIDAR_TOP": "sd2"}},
            },
            "sample_data": {"sd1": {"ego_pose_token": "e1"}, "sd2": {"ego_pose_token": "e2"}},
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


def test_missing_group_is_dropped():
    assert cv.pick_blueprint("vehicle.truck", [2.5, 8, 3], CATALOG, True) is None
    assert cv.pick_blueprint("vehicle.trailer", [2.5, 8, 3], CATALOG, True) is None
