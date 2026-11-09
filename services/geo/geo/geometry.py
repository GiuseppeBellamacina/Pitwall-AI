"""Geometry of the georeferencing: similarity fit (Umeyama), rotation, nearest points, the F1 <-> metres <-> lat/lon frame."""

import math

import numpy as np


def umeyama(src, dst, scale=None, lim=(0.09, 0.11)):
    """Similarity (s, R, t) minimizing |s R src + t - dst|^2; scale clamped to `lim` because partial matches make ICP shrink the track."""
    ms, md = src.mean(0), dst.mean(0)
    a, b = src - ms, dst - md
    U, S, Vt = np.linalg.svd(b.T @ a / len(src))
    D = np.diag([1, np.sign(np.linalg.det(U @ Vt))])
    R = U @ D @ Vt
    s = scale if scale else float(np.clip(np.trace(np.diag(S) @ D) / a.var(0).sum(), *lim))
    return s, R, md - s * R @ ms


def nearest(p, q):
    """Nearest point of q for each point of p (index, distance), in blocks to bound memory."""
    idx, dist = np.empty(len(p), int), np.empty(len(p))
    for i in range(0, len(p), 256):
        d = ((p[i : i + 256, None, :] - q[None, :, :]) ** 2).sum(-1)
        idx[i : i + 256] = d.argmin(1)
        dist[i : i + 256] = np.sqrt(d.min(1))
    return idx, dist


def rot(deg):
    a = math.radians(deg)
    return np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])


class Frame:
    """F1 units <-> local metres (equirectangular around lat0/lon0) <-> lat/lon; s, R, t, m are set after ICP."""

    def __init__(self, lat0, lon0):
        self.lat0, self.lon0 = lat0, lon0
        self.kx, self.ky = 111320 * math.cos(math.radians(lat0)), 110540
        self.s = self.R = self.t = self.m = None

    def ll2m(self, lat, lon):
        return np.stack([(np.asarray(lon) - self.lon0) * self.kx, (np.asarray(lat) - self.lat0) * self.ky], -1)

    def m2ll(self, p):
        return p[..., 1] / self.ky + self.lat0, p[..., 0] / self.kx + self.lon0

    def f2m(self, f):
        """F1 -> metres: mirror, scale, rotate, translate."""
        return self.s * (np.asarray(f, float) * self.m) @ self.R.T + self.t

    def m2f(self, p):
        return ((np.asarray(p) - self.t) @ self.R / self.s) * self.m


def densify(line, step=5.0):
    out = [line[0]]
    for a, b in zip(line[:-1], line[1:], strict=True):
        n = max(1, int(np.linalg.norm(b - a) // step))
        out += [a + (b - a) * k / n for k in range(1, n + 1)]
    return np.array(out)
