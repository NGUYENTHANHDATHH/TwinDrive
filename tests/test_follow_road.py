from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("carla")  # replay.py imports carla at the top
import replay  # noqa: E402


class SlopeMap:  # road rising 4 % along world x
    def get_waypoint(self, loc):
        return SimpleNamespace(transform=SimpleNamespace(location=SimpleNamespace(z=100.0 + 0.04 * loc.x)))


def test_follow_road_lifts_poses_by_the_road_height():
    track = [(t, np.array([10.0 * t, 0.0, 1.0]), "q") for t in range(5)]
    out = replay.follow_road(SlopeMap(), track, (0.0, 0.0, 100.0), 0.0)
    assert [round(f[1][2], 6) for f in out] == [1.0 + 0.4 * t for t in range(5)]
    assert all(f[2] == "q" for f in out)
