"""LiDAR corruptions of Robo3D nuScenes-C (Kong et al., ICCV 2023; github.com/ldkong1205/Robo3D, create/nuscenes_c),
ported from whole-dataset scripts to one cloud in memory, for detect.py --corrupt.

A cloud is float32 [x, y, z, intensity 0-255, ring] in the LIDAR_TOP frame. The same seed is used for the sim and
the real cloud of a keyframe, so both get the same fog density and the same dropped beams.
Severities are the ones in the Robo3D scripts (comment or default next to each).
CARLA intensity (median ~248) is far from the real scale (~9), but fog compares a response and an attenuated
intensity that both scale with the point's intensity, so the scale cancels: matching sim intensity to the real
distribution changed the share of fogged points by < 0.02 (scene-0061, 2026-12-10).
Not ported: snow (needs precomputed snowflake patterns), wet ground, crosstalk (nuScenes levels not given),
incomplete echo (needs per-point semantic labels).
"""
import os
import sys

import numpy as np

ROBO3D = os.environ.get("ROBO3D", "/workspace/Robo3D")
SEVERITY = {
    "fog": {"light": 0.008, "moderate": 0.05, "heavy": 0.2},          # backscattering beta, fog_simulation.py
    "motion_blur": {"light": 0.2, "moderate": 0.25, "heavy": 0.3},    # trans_std; semantickitti_c (nuscenes_c: 0.2 default)
    "beam_missing": {"light": 8, "moderate": 16, "heavy": 24},        # beams dropped, gen_beam_missing.py
    "cross_sensor": {"light": 8, "moderate": 16, "heavy": 24},        # beams dropped + every 2nd point, gen_cross_sensor.py
}
FOG_ALPHAS = [0.0, 0.005, 0.01, 0.02, 0.03, 0.06]  # fog_simulation.py draws one per scan
_fog = {}


def sim_ring(p, upper=10.0, lower=-30.0, channels=32):
    """Ring index of CARLA points from their elevation (rig.LIDAR_ATTRS: evenly spaced channels)."""
    elev = np.degrees(np.arctan2(p[:, 2], np.hypot(p[:, 0], p[:, 1])))
    return np.clip(np.round((elev - lower) / (upper - lower) * (channels - 1)), 0, channels - 1)


def _fog_module(beta):
    if beta not in _fog:
        d = os.path.join(ROBO3D, "create", "nuscenes_c", "fog")
        sys.path.insert(0, d)
        import fog_simulation as fs
        sys.path.pop(0)
        level = {v: k for k, v in SEVERITY["fog"].items()}[beta]
        from pathlib import Path
        _fog[beta] = (fs, Path(d) / f"integral_lookup_tables_seg_{level}_{beta}beta" / "original")
    return _fog[beta]


def fog(p, beta, rng):
    fs, path = _fog_module(beta)
    fs.INTEGRAL_PATH = path  # module global the script sets in __main__
    alpha = rng.choice(FOG_ALPHAS)
    out, _, _, _, _ = fs.simulate_fog(fs.ParameterSet(alpha=alpha, gamma=0.000001, beta=beta), p.copy(),
                                      np.zeros((len(p), 1), np.uint8), 10)
    return out.astype(np.float32)


def motion_blur(p, std, rng):
    p = p.copy()
    p[:, :3] += rng.normal(0, std, 3)
    for k, s in ((0, 0.1), (1, 0.1), (2, 0.05)):
        p[:, k] += np.clip(rng.normal(0, std * s, len(p)), -3 * std, 3 * std)
    return p


def beam_missing(p, n, rng):
    drop = rng.choice(np.arange(2, 29), n)  # with replacement, as in the script
    return p[~np.isin(p[:, 4].astype(int), drop)]


def cross_sensor(p, n, rng):
    """The script drops beams, then keeps every 2nd point. A real nuScenes scan is stored firing by firing (rings
    0..31 each), so that keeps every 2nd remaining ring; CARLA stores ring by ring, where [::2] would thin each
    ring instead. Picking the rings directly gives the real-scan result for both."""
    drop = {8: np.arange(1, 32, 4), 16: np.arange(1, 32, 2), 24: np.arange(1, 32, 1.33).astype(int)}[n]
    keep = [r for r in range(32) if r not in drop][::2]
    return p[np.isin(p[:, 4].astype(int), keep)]


def corrupt(p, spec, rng):
    """spec 'name:severity', e.g. 'fog:moderate'."""
    name, level = spec.split(":")
    return globals()[name](p, SEVERITY[name][level], rng)
