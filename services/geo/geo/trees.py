"""Deterministic tree placement inside the OSM woods."""

import numpy as np


def tree_spots(geo: dict, limit=7000, per_m2=120.0) -> list:
    """Seeded random tree positions inside the woods: [x, y, scale, hue, lightness]."""
    import shapely

    rng, out, s = np.random.default_rng(7), [], geo["scale"]
    for pts in geo["woods"]:
        if len(pts) < 3 or len(out) >= limit:
            continue
        poly = shapely.make_valid(shapely.Polygon(pts))
        (x0, y0), (x1, y1) = np.min(pts, 0), np.max(pts, 0)
        n = min(int((x1 - x0) * (y1 - y0) * s * s / per_m2), limit - len(out))
        xs, ys = rng.uniform(x0, x1, n), rng.uniform(y0, y1, n)
        keep = shapely.contains_xy(poly, xs, ys)
        for x, y in zip(xs[keep], ys[keep], strict=True):
            out.append(
                [
                    round(float(x)),
                    round(float(y)),
                    round(float(rng.uniform(0.7, 1.3)), 2),
                    round(float(rng.uniform(0.28, 0.34)), 3),
                    round(float(rng.uniform(0.2, 0.28)), 3),
                ]
            )
    return out[:limit]
