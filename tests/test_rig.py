import json
import math
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import convert as cv  # noqa: E402
import rig  # noqa: E402

META = os.path.join(os.path.dirname(__file__), "..", "data", "nuscenes", "v1.0-mini")
CAMS = {"CAM_FRONT", "CAM_FRONT_LEFT", "CAM_FRONT_RIGHT", "CAM_BACK", "CAM_BACK_LEFT", "CAM_BACK_RIGHT"}


def real_cameras():
    if not os.path.exists(os.path.join(META, "calibrated_sensor.json")):
        pytest.skip("nuScenes mini metadata not found")
    with open(os.path.join(META, "sensor.json")) as f:
        channel = {s["token"]: s["channel"] for s in json.load(f)}
    with open(os.path.join(META, "calibrated_sensor.json")) as f:
        return [(channel[c["sensor_token"]], c) for c in json.load(f) if channel[c["sensor_token"]] in CAMS]


def test_all_six_cameras_project_like_nuscenes():
    """For every real camera calibration: the CARLA mount (S R_cam B, fov from fx) projects ego points to
    the same pixels as the nuScenes pinhole with the principal point moved to the image center."""
    cams = real_cameras()
    assert {ch for ch, _ in cams} == CAMS
    rng = np.random.default_rng(0)
    W, H = 1600, 900
    for ch, cs in cams:
        m = rig.camera_mount(cs["translation"], cs["rotation"], cs["camera_intrinsic"], W)
        R = cv.carla_rotation_matrix(*m["rotation"])
        assert np.allclose(R, cv.S @ cv.quat_to_matrix(cs["rotation"]) @ rig.B, atol=1e-9), ch  # euler round trip
        K = np.array(cs["camera_intrinsic"], float)
        Kc = np.array([[K[0, 0], 0, W / 2], [0, K[0, 0], H / 2], [0, 0, 1]])
        # points 3-40 m in front of this camera, in the nuScenes ego frame
        cam_pts = np.c_[rng.uniform(-5, 5, 50), rng.uniform(-2, 2, 50), rng.uniform(3, 40, 50)]
        ego = cam_pts @ cv.quat_to_matrix(cs["rotation"]).T + cs["translation"]
        uv_n, _ = rig.project_nuscenes(ego, cs["translation"], cs["rotation"], Kc)
        cam_M = rig.transform_matrix(m["location"], m["rotation"])  # ego frame = world here
        uv_c, depth = rig.project_carla(ego @ cv.S, cam_M, W, H, m["fov"])
        assert (depth > 0).all()
        assert np.abs(uv_c - uv_n).max() < 1e-6, ch


def test_front_camera_looks_forward():
    cams = dict(real_cameras())
    m = rig.camera_mount(cams["CAM_FRONT"]["translation"], cams["CAM_FRONT"]["rotation"],
                         cams["CAM_FRONT"]["camera_intrinsic"], 1600)
    assert abs(m["rotation"][1]) < 2 and abs(m["rotation"][0]) < 3  # yaw, pitch ~0
    assert 60 < m["fov"] < 70  # nuScenes front camera: fx ~1266 px for 1600 px


def test_ego0_world_round_trip_and_frame_mount():
    pts = np.random.default_rng(1).uniform(-50, 50, (20, 3))
    w = rig.ego0_to_world(pts, [10.0, -4.0, 0.3], 37.0)
    assert np.allclose(rig.world_to_ego0(w, [10.0, -4.0, 0.3], 37.0), pts)
    # a sensor facing left in nuScenes (yaw +90 about z) faces -90 in CARLA
    m = rig.frame_mount([1.0, 0.5, 1.8], [math.cos(math.pi / 4), 0, 0, math.sin(math.pi / 4)])
    assert m["location"] == [1.0, -0.5, 1.8] and abs(m["rotation"][1] + 90) < 1e-9


def test_decode_and_mask_boxes():
    a = np.zeros((4, 6, 4), np.uint8)
    a[1:3, 2:5, 1], a[1:3, 2:5, 0], a[1:3, 2:5, 2] = 16, 18, 14  # actor 16 + 256*18 = 4624, tag 14
    tag, ids = rig.decode_instance(a)
    assert tag[1, 2] == 14 and ids[1, 2] == 4624
    assert rig.mask_boxes(ids, {4624}, min_px=1) == {4624: (6, (2.0, 1.0, 5.0, 3.0))}
    d = np.zeros((1, 1, 4), np.uint8)
    d[0, 0, 2] = 255
    assert rig.decode_depth(d)[0, 0] == pytest.approx(1000 * 255 / (256 ** 3 - 1))


def test_dominant_id_skips_background():
    ids = np.array([[7, 7, 7], [7, 3, 3], [5, 3, 7]])  # 7 = sky, 3 = the actor, 5 = a stray pixel
    assert rig.dominant_id(ids, {7}) == 3
    assert rig.dominant_id(np.full((2, 2), 7), {7}) is None


def test_bbox2d_and_iou2d():
    assert rig.iou2d((0, 0, 2, 2), (1, 0, 3, 2)) == pytest.approx(1 / 3)
    uv = np.array([[-10.0, 5.0], [50.0, 20.0]])
    assert rig.bbox2d(uv, np.array([5.0, 5.0]), 40, 30) == (0.0, 5.0, 40.0, 20.0)
    assert rig.bbox2d(uv, np.array([5.0, -1.0]), 40, 30) is None


def test_radar_xyz():
    det = np.array([[0.0, math.radians(30), 0.0, 10.0]])
    assert np.allclose(rig.radar_xyz(det), [[10 * math.cos(math.radians(30)), 5.0, 0.0]])
