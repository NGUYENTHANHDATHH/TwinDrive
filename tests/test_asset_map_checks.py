import asset_sizes
import map_check


def test_asset_table_orients_and_scores():
    catalog = {"barrier": [{"id": "static.prop.barrier", "extent": [0.5, 1.0, 0.5]}]}  # 1 x 2 x 1 m
    # nuScenes barrier [w, l, h]: long side along w (the yaw offset case)
    rows = [("barrier", "static.prop.barrier", [2.4, 0.5, 1.0]), ("barrier", "static.prop.barrier", [2.0, 0.5, 1.0])]
    r = asset_sizes.table(rows, catalog, {"AP_real": {"barrier": 0.5}, "AP_sim": {"barrier": 0.05}})["barrier"]
    assert r["nuscenes_lwh"] == [2.2, 0.5, 1.0] and r["blueprint_lwh"] == [2.0, 1.0, 1.0]
    assert r["abs_err_lwh"] == [0.2, 0.5, 0.0] and r["blueprints_used"] == 1 and r["AP_sim"] == 0.05


def test_off_share():
    assert map_check.off_share({}) == 0.0
    assert map_check.off_share({"a": "Driving", "b": "Parking", "c": "Sidewalk", "d": None}) == 0.5
