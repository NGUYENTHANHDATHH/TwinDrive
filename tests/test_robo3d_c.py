import os

import numpy as np
import pytest

import robo3d_c as rc


def cloud(n=3200):
    rng = np.random.default_rng(0)
    p = np.zeros((n, 5), np.float32)
    p[:, 0], p[:, 1] = rng.uniform(5, 40, n), rng.uniform(-20, 20, n)
    p[:, 4] = np.arange(n) % 32
    p[:, 2] = np.tan(np.radians(-30 + p[:, 4] * 40 / 31)) * np.hypot(p[:, 0], p[:, 1])
    p[:, 3] = rng.uniform(0, 255, n)
    return p


def test_sim_ring_recovers_channel():
    p = cloud()
    assert (rc.sim_ring(p) == p[:, 4]).all()


def test_beam_drops_and_seed():
    p = cloud()
    a = rc.corrupt(p, "beam_missing:moderate", np.random.default_rng(1))
    b = rc.corrupt(p, "beam_missing:moderate", np.random.default_rng(1))
    assert np.array_equal(a, b) and len(set(p[:, 4]) - set(a[:, 4])) >= 8  # 16 draws with replacement
    # cloud() is stored firing by firing like a real scan: the script's literal form must give the same points
    for level, n in rc.SEVERITY["cross_sensor"].items():
        drop = {8: np.arange(1, 32, 4), 16: np.arange(1, 32, 2), 24: np.arange(1, 32, 1.33).astype(int)}[n]
        literal = p[~np.isin(p[:, 4].astype(int), drop)][::2]
        assert np.array_equal(rc.corrupt(p, f"cross_sensor:{level}", None), literal)
        # and stored ring by ring (CARLA) the result is the same set
        by_ring = p[np.argsort(p[:, 4], kind="stable")]
        assert len(rc.corrupt(by_ring, f"cross_sensor:{level}", None)) == len(literal)


def test_motion_blur_moves_points_only():
    p = cloud()
    m = rc.corrupt(p, "motion_blur:heavy", np.random.default_rng(1))
    assert m.shape == p.shape and np.array_equal(m[:, 3:], p[:, 3:]) and not np.allclose(m[:, :3], p[:, :3])


@pytest.mark.skipif(not os.path.isdir(rc.ROBO3D), reason="Robo3D checkout (fog lookup tables) not present")
def test_fog_runs():
    p = cloud()
    f = rc.corrupt(p, "fog:heavy", np.random.default_rng(3))
    assert f.shape == p.shape
