import numpy as np

import anchor_search
import convert as cv


def test_best_matches_object_anchor_loop():
    rng = np.random.default_rng(0)
    # a few straight lane pieces in different directions, and a scene of ego + vehicle points
    xy = rng.uniform(-50, 50, (300, 2))
    yaws = rng.choice([0.0, 90.0, 180.0, -90.0, 30.0], 300)
    widths = np.full(300, 3.5)
    origin, grid = cv.lane_grid(xy, yaws, widths, 1.0)
    core = cv.lane_grid(xy, yaws, widths / 2, 1.0)
    ego = np.c_[np.arange(0, 20, 2.0), np.zeros(10)]
    veh = rng.uniform(-10, 10, (40, 2))
    pts, wts = cv.anchor_points(ego, veh)
    ref = max((cv.anchor_score(origin, grid, pts, wts, xy[i], yaws[i]), i) for i in range(len(xy)))
    s, i = anchor_search.best(origin, grid, core, ego, veh, xy, yaws, center=False)
    assert i == ref[1] and abs(s - ref[0]) < 1e-9
    # the center score never exceeds the plain one for the same anchor (core grid is inside the lane grid)
    s_c, _ = anchor_search.best(origin, grid, core, ego, veh, xy, yaws, center=True)
    assert s_c <= s + 1e-9
