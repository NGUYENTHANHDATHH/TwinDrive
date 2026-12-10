import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import convert as cv  # noqa: E402
import export  # noqa: E402
import hazards  # noqa: E402

ID = np.array([1.0, 0.0, 0.0, 0.0])
CAR = {"category": "vehicle.car", "size": [1.9, 4.6, 1.6], "blueprint": "car"}
WALKER = {"category": "human.pedestrian.adult", "size": [0.5, 0.5, 1.8], "blueprint": "walker"}
TRUCK = {"category": "vehicle.truck", "size": [2.5, 7.0, 3.5], "blueprint": "truck"}


def straight_ego(v=10.0, T=20.0):
    """Rear axle on the ground driving along +x at v m/s, 20 Hz."""
    return [(round(t, 2), np.array([v * t, 0.0, 0.0]), ID) for t in np.arange(0, T + 1e-9, 0.05)]


def box_track(raw):
    return [(t, c + [1.38, 0.0, 0.78], q) for t, c, q in raw]


def test_rle_round_trip():
    rng = np.random.default_rng(0)
    for first in (False, True):
        m = rng.random((9, 13)) > 0.6
        m[0, 0] = first
        r = export.rle(m)
        assert sum(r["counts"]) == m.size
        assert (export.rle_decode(r) == m).all()


def test_surface_points_on_box_faces():
    box = (np.array([5.0, 1.0, 0.8]), cv.matrix_to_quat(cv._rot_z(30)), [2.0, 4.0, 1.6])
    p = export.surface_points(box, n=5)
    assert p.shape == (150, 3)
    local = (p - box[0]) @ cv.quat_to_matrix(box[1])
    half = np.array([2.0, 1.0, 0.8])  # l/2, w/2, h/2 along box x, y, z
    assert (np.abs(local) <= half + 1e-9).all()
    assert np.isclose(np.abs(local) / half, 1.0).any(axis=1).all()  # every point is on a face


def test_static_hazard_touches_ego_front_at_t_hit():
    raw = straight_ego()
    hz = hazards.static(raw, 10.0, CAR)["hazard:static"]
    assert hz[-1][0] < 10.0 and hz[0][0] == 2.0
    rear = hz[0][1][0] - CAR["size"][1] / 2
    assert np.isclose(rear, 10.0 * 10 + hazards.EGO_FRONT)
    assert np.isclose(hz[0][1][2], 0.8) and np.isclose(hz[0][1][1], 0.0)


def test_ped_reaches_path_at_t_hit_from_curb_side():
    raw = straight_ego()
    hz = hazards.ped(raw, 10.0, WALKER, TRUCK, side=1.0, lateral=3.0, walk_speed=1.5)
    w = hz["hazard:walker"]
    assert np.isclose(w[0][1][1], -3.0)  # starts on the right (nuScenes y < 0)
    assert np.isclose(w[1][0], 10.0 - 3.0 / 1.5)  # starts walking 2 s before t_hit
    assert abs(w[-1][1][1]) < 0.1  # on the path at the end
    o = hz["hazard:occluder"][0][1]
    assert o[0] + TRUCK["size"][1] / 2 < w[0][1][0]  # truck ends before the walker (hides them)
    left = hazards.ped(raw, 10.0, WALKER, TRUCK, side=-1.0)["hazard:walker"]
    assert left[0][1][1] > 0


def test_select_skips_overlaps_and_off_road():
    raw = straight_ego()
    ego = box_track(raw)
    keyframes = [round(t, 2) for t in np.arange(0, 20.01, 0.5)]
    # a parked car where the first candidate would put the obstacle
    first = hazards.static(raw, 4.0, CAR)["hazard:static"][0][1]
    tracks = {"parked": [(t, first, ID, [1.9, 4.6, 1.6], "vehicle.car", "car") for t in keyframes]}
    hz, meta = hazards.select("static", raw, ego, [1.73, 4.08, 1.56], tracks, keyframes, {"static": CAR}, lambda k, p: True)
    assert meta["t_hit"] > 4.0
    assert not hazards.overlapping(hz, tracks, ego, [1.73, 4.08, 1.56], keyframes)
    assert hazards.select("static", raw, ego, [1.73, 4.08, 1.56], {}, keyframes, {"static": CAR}, lambda k, p: False) is None


def test_plan_label_pass_first_and_day_only():
    cfg = {"weathers": {"clear": {}, "rain": {}, "night": {"day_only": True}},
           "runs": [{"rig": "nuscenes", "hazard": "none", "weathers": ["clear", "rain", "night"]}]}
    day = export.plan(cfg, night=False)
    assert [v[0] for v in day] == ["nuscenes-none-clear", "nuscenes-none-rain", "nuscenes-none-night"]
    assert day[0][1] is None and day[1][1] == "nuscenes-none-clear"
    assert len(export.plan(cfg, night=True)) == 2


def test_run_skips_weather_pass_of_failed_label_pass_and_survives_failed_restart(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    import pytest
    nus = pytest.importorskip("nuscenes.nuscenes")
    monkeypatch.setattr(nus, "NuScenes", lambda **kw: SimpleNamespace(scene=[{"name": "scene-1", "description": "day"}]))
    (tmp_path / "v.yaml").write_text(
        "catalog: c.json\nscenes: [scene-1]\nweathers: {clear: {}, rain: {}}\nrigs: {nuscenes: {}}\n"
        "hazards: {none: null}\nruns: [{rig: nuscenes, hazard: none, weathers: [clear, rain]}]\n")
    restarts, replays = [1, 0], []  # the first restart fails (server not up), the second works
    monkeypatch.setattr(export.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=restarts.pop(0)))
    monkeypatch.setattr(export.subprocess, "call", lambda cmd, **k: replays.append(cmd[cmd.index("--variant") + 1]) or 1)
    export.run(SimpleNamespace(variants=str(tmp_path / "v.yaml"), out=str(tmp_path / "out"), dataroot="d",
                               version="v1.0-mini", scenes=None, restart="restart.sh"))
    assert replays == ["nuscenes-none-clear"]  # attempt 1 lost to the failed restart, attempt 2 ran and failed
    assert "label pass nuscenes-none-clear failed" in capsys.readouterr().out
    assert not (tmp_path / "out" / "scene-1" / "nuscenes-none-rain").exists()
