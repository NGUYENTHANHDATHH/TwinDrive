import pytest

pytest.importorskip("nuscenes")
import evaluate  # noqa: E402


def test_perfect_detections_score_one():
    from nuscenes.eval.detection.config import config_factory
    evaluate.CFG = config_factory("detection_cvpr_2019")
    car = {"category": "vehicle.car", "lidar_pts": 12, "radar_pts": 0,
           "box": {"center": [10.0, 2.0, 0.8], "size": [1.9, 4.5, 1.5], "rotation": [1, 0, 0, 0]}}
    far = {**car, "box": {**car["box"], "center": [60.0, 0.0, 0.8]}}  # beyond the 50 m car range
    ped = {"category": "human.pedestrian.adult", "lidar_pts": 0, "radar_pts": 0,  # no points: not ground truth
           "box": {"center": [5.0, -1.0, 0.9], "size": [0.6, 0.6, 1.7], "rotation": [1, 0, 0, 0]}}
    gt = {"tok": evaluate.sim_gt("tok", {"objects": [car, far, ped]})}
    assert [b.detection_name for b in gt["tok"]] == ["car"]
    det = [{"label": "car", "score": 0.9, **car["box"]}, {"label": "car", "score": 0.8, **far["box"]}]
    pred = {"tok": evaluate.preds("tok", det)}
    assert len(pred["tok"]) == 1
    row = evaluate.score({"real": (gt, pred), "sim": (gt, pred)})
    assert row["classes"] == ["car"] and row["mAP_sim"] == 1.0 and row["gap"] == 0.0
