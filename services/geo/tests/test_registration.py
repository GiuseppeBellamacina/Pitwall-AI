"""geo.registration: the outline is aligned with the real road geometry."""

import numpy as np

from geo.geometry import densify, rot
from geo.registration import icp


def test_a_rotated_scaled_translated_track_is_recovered_among_unrelated_roads():
    t = np.linspace(0, 2 * np.pi, 300, endpoint=False)
    src = np.stack([3000 * np.cos(t) + 900 * np.cos(3 * t), 2000 * np.sin(t)], -1)
    R = rot(37)
    dst = 0.1 * src @ R.T + np.array([120, -340]) + np.random.default_rng(0).normal(0, 1.5, src.shape)
    oval = np.stack([500 * np.cos(t), 150 * np.sin(t)], -1) + np.array([600, 200])
    err, s, R2, t2, m = icp(src, np.concatenate([densify(dst, 2.0), densify(oval, 2.0)]))
    assert err < 5 and abs(s - 0.1) < 0.002 and np.allclose(R2, R, atol=0.01), (err, s, R2)
