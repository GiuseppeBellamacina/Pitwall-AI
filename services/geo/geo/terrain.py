"""Terrain height sampling, identical to the client's so server geometry sits on the client mesh."""

import numpy as np

from geo.config import ELEV


def height_at(terrain: dict, x, y):
    """Exaggerated terrain height at F1 coordinates; mirrors the client sampler so server geometry sits on the client mesh."""
    h = np.asarray(terrain["heights"], float).reshape(terrain["rows"], terrain["cols"])
    fx = np.clip((np.asarray(x, float) - terrain["minX"]) / (terrain["maxX"] - terrain["minX"]), 0, 1) * (terrain["cols"] - 1)
    fy = np.clip((np.asarray(y, float) - terrain["minY"]) / (terrain["maxY"] - terrain["minY"]), 0, 1) * (terrain["rows"] - 1)
    i, j = np.minimum(fx.astype(int), terrain["cols"] - 2), np.minimum(fy.astype(int), terrain["rows"] - 2)
    u, v = fx - i, fy - j
    h00, h10, h01, h11 = h[j, i], h[j, i + 1], h[j + 1, i], h[j + 1, i + 1]
    # the client draws each cell as two triangles: interpolate on those, not bilinearly, or things sink into the mesh on slopes
    lower = h00 + u * (h10 - h00) + v * (h01 - h00)
    upper = h11 + (1 - u) * (h01 - h11) + (1 - v) * (h10 - h11)
    return np.where(u + v <= 1, lower, upper) * ELEV
