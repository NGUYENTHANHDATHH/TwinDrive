import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import refine as rf  # noqa: E402

SIZE = [2.0, 4.0, 1.5]
YAW30 = [math.cos(math.radians(15)), 0.0, 0.0, math.sin(math.radians(15))]
# only the rear face and the right side are visible: the point centroid is far from the box center
_g = np.linspace(-0.5, 0.5, 6)
LOCAL = np.array([[-2.0, y * 2, z] for y in _g for z in _g + 0.3] + [[x * 4, -1.0, z] for x in _g for z in _g + 0.3])


def true_x(t):
    return 2 * t * t  # 4 m/s^2: lerp between keyframes is 0.125 m off in the middle


def frames(quat):
    R = rf.cv.quat_to_matrix(quat)
    for k in range(11):
        t = k * 0.05
        c = R @ np.array([true_x(t), 0.0, 0.0])
        yield t, LOCAL @ R.T + c + np.array([0.0, 0.0, 0.75])


def track(quat):
    R = rf.cv.quat_to_matrix(quat)
    return {"a": [(t, R @ [true_x(t), 0.0, 0.0] + [0, 0, 0.75], quat, SIZE, "vehicle.car", "bp") for t in (0.0, 0.5)]}


def test_refine_moves_toward_true_position_and_keeps_keyframes():
    for quat in ([1.0, 0, 0, 0], YAW30):
        tracks = track(quat)
        offs = rf.refine_offsets(frames(quat), tracks, rf.keyframe_bias(frames(quat), tracks), max_step=5.0)
        refined = rf.apply_offsets(tracks["a"], offs["a"])
        R = rf.cv.quat_to_matrix(quat)
        for t in (0.2, 0.25, 0.3):
            truth = (R @ [true_x(t), 0, 0])[:2]
            e_i = np.linalg.norm(rf.cv.pose_at(tracks["a"], t)[0][:2] - truth)
            e_r = np.linalg.norm(rf.cv.pose_at(refined, t)[0][:2] - truth)
            assert e_r < 0.5 * e_i, (quat, t, e_i, e_r)
        for f in tracks["a"]:
            assert np.allclose(rf.cv.pose_at(refined, f[0])[0], f[1])


def test_refine_step_is_clamped():
    tracks = track([1.0, 0, 0, 0])
    q = [1.0, 0, 0, 0]
    offs = rf.refine_offsets(frames(q), tracks, rf.keyframe_bias(frames(q), tracks), max_step=0.05)
    assert offs["a"] and max(np.linalg.norm(d) for _, d in offs["a"]) <= 0.05 + 1e-9


def test_no_points_no_change():
    tracks = track([1.0, 0, 0, 0])
    empty = [(k * 0.05, np.zeros((0, 3))) for k in range(11)]
    assert rf.refine_offsets(empty, tracks, rf.keyframe_bias(empty, tracks)) == {}


def test_static_gap_keeps_lerp():
    q = [1.0, 0, 0, 0]
    tracks = {"a": [(t, np.array([0.0, 0.0, 0.75]), q, SIZE, "vehicle.car", "bp") for t in (0.0, 0.5)]}
    still = [(k * 0.05, LOCAL + [0.0, 0.0, 0.75]) for k in range(11)]
    assert rf.refine_offsets(still, tracks, rf.keyframe_bias(still, tracks)) == {}


def test_track_velocity_one_sided_at_ends():
    tr = [(t, np.array([3.0 * t, 0.0, 0.0]), [1.0, 0, 0, 0]) for t in (0.0, 0.5, 1.0)]
    for t in (0.0, 0.5, 1.0):
        assert np.allclose(rf.track_velocity(tr, t), [3.0, 0.0])
    assert rf.track_velocity(tr[:1], 0.0) is None
