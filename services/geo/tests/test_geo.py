"""Logic checks for geo."""

import numpy as np
from main import ELEV, buildings_glb, densify, height_at, icp, rot, terrarium, tree_spots
from PIL import Image


def test_logic():
    # a rotated/scaled/translated synthetic track plus an unrelated "oval" must be recovered
    t = np.linspace(0, 2 * np.pi, 300, endpoint=False)
    src = np.stack([3000 * np.cos(t) + 900 * np.cos(3 * t), 2000 * np.sin(t)], -1)
    R = rot(37)
    dst = 0.1 * src @ R.T + np.array([120, -340]) + np.random.default_rng(0).normal(0, 1.5, src.shape)
    oval = np.stack([500 * np.cos(t), 150 * np.sin(t)], -1) + np.array([600, 200])
    err, s, R2, t2, m = icp(src, np.concatenate([densify(dst, 2.0), densify(oval, 2.0)]))
    assert err < 5 and abs(s - 0.1) < 0.002 and np.allclose(R2, R, atol=0.01), (err, s, R2)
    # Terrarium: (128, 0, 0) = 0 m
    assert terrarium(Image.new("RGB", (1, 1), (128, 0, 0)))[0, 0] == 0
    terrain = {"minX": 0, "maxX": 10, "minY": 0, "maxY": 10, "cols": 2, "rows": 2, "heights": [0, 10, 0, 10]}
    assert abs(float(height_at(terrain, 5, 5)) - 5 * ELEV) < 1e-9
    assert abs(float(height_at(terrain, 9, 9)) - 9 * ELEV) < 1e-9  # upper triangle of the cell
    geo = {
        "scale": 0.1,
        "terrain": terrain,
        "buildings": [{"pts": [[0, 0], [200, 0], [200, 200], [0, 200]], "h": 12}],
        "woods": [[[0, 0], [1000, 0], [1000, 1000], [0, 1000]]],
    }
    assert buildings_glb(geo)[:4] == b"glTF"
    trees = tree_spots(geo)
    assert 0 < len(trees) <= 7000 and all(0 <= t[0] <= 1000 for t in trees) and trees == tree_spots(geo)  # deterministic


def test_write_atomic_leaves_no_temp_file(tmp_path):
    from main import write_atomic

    write_atomic(tmp_path / "a.json", "[1]")
    write_atomic(tmp_path / "b.bin", b"\x00\x01")
    assert (tmp_path / "a.json").read_text() == "[1]" and (tmp_path / "b.bin").read_bytes() == b"\x00\x01"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.json", "b.bin"]
