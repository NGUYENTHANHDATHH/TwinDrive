import numpy as np

import convert as cv
import detect


def test_ego_lidar_round_trip(tmp_path):
    # real-looking LIDAR_TOP mount: ~90 deg yaw, 1.84 m up
    q = [np.cos(-np.pi / 4), 0, 0, np.sin(-np.pi / 4)]
    R, t = cv.quat_to_matrix(q), np.array([0.94, 0.0, 1.84])
    ego = np.array([[10.0, 2.0, 0.8, 0.9], [-5.0, -3.0, 1.0, 0.8]], np.float32)
    np.save(tmp_path / "LIDAR_TOP.npy", ego)
    pts = detect.sim_points(tmp_path / "LIDAR_TOP.npy", R, t)
    assert np.allclose(pts[:, :3] @ R.T + t, ego[:, :3], atol=1e-5)
    assert np.allclose(pts[:, 3], ego[:, 3] * 255) and pts[:, 4].min() >= 0
    assert not detect.model_points(pts.copy(), None, "tok")[:, 4].any()  # ring -> time lag 0
    # a box detected at the first point (bottom 0.75 m below it), heading along lidar x
    x, y, z = pts[0, :3]
    pred = {"bboxes_3d": [[x, y, z - 0.75, 4.5, 1.9, 1.5, 0.0, 0, 0]], "scores_3d": [0.9], "labels_3d": [0]}
    det = detect.to_ego(pred, ["car"], R, t, 0.1)[0]
    assert np.allclose(det["center"], ego[0, :3], atol=1e-3)
    assert det["size"] == [1.9, 4.5, 1.5]
    assert np.allclose(cv.quat_to_matrix(det["rotation"])[:, 0], R[:, 0], atol=1e-4)  # lidar x expressed in ego
