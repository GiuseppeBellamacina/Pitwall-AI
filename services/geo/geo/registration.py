"""Aligns the circuit outline (F1 units) with the real road geometry: coarse FFT search, then ICP refinement."""

import numpy as np

from geo.geometry import nearest, rot, umeyama


def coarse(src, dst, s0, sigma=3.0):
    """Global FFT cross-correlation over rotations/mirroring to seed ICP; returns candidates (score, R, t, m) best first."""
    lo = dst.min(0) - 300
    span = np.ptp(src, 0).max() * s0
    res = max(4.0, (np.ptp(dst, 0).max() + 600 + span) / 1024)  # grid of at most ~1024 px
    H, W = (np.ceil((dst.max(0) + 300 - lo) / res) + span / res).astype(int)[::-1]
    occ = np.zeros((H, W))
    px = ((dst - lo) / res).astype(int)
    occ[px[:, 1], px[:, 0]] = 1
    gy, gx = np.fft.fftfreq(H)[:, None] * H, np.fft.fftfreq(W)[None, :] * W
    kernel = np.exp(-(gx**2 + gy**2) / (2 * sigma**2))
    F = np.fft.rfft2(occ) * np.fft.rfft2(kernel)  # closeness-to-raceways field
    out = []
    for mirror in (1, -1):
        m = np.array([1, mirror])
        for deg in np.arange(0, 360, 7.5):
            R = rot(deg)
            q = s0 * (src * m) @ R.T
            c = q.mean(0)
            pts = np.unique(np.round((q - c) / res).astype(int), axis=0)
            S = np.zeros((H, W))
            S[pts[:, 1] % H, pts[:, 0] % W] = 1
            C = np.fft.irfft2(F * np.conj(np.fft.rfft2(S)), s=(H, W))
            k = C.argmax()
            ty, tx = divmod(k, W)
            t = lo + np.array([tx, ty]) * res - c
            out.append((C.flat[k] / len(pts), R, t, m))
    return sorted(out, key=lambda o: -o[0])


def icp(src, dst, s0=0.1, iters=30):
    """Trimmed ICP from the 3 best coarse candidates (worst 20% ignored, as dst may hold other tracks); returns (err, s, R, t, m)."""
    best = None
    sub = src[:: max(1, len(src) // 300)]
    for _, R, t, m in coarse(src, dst, s0)[:3]:
        s = s0
        for k in range(iters):
            j, d = nearest(s * (sub * m) @ R.T + t, dst)
            keep = d <= np.quantile(d, 0.8)
            s, R, t = umeyama((sub * m)[keep], dst[j[keep]], scale=s0 if k < iters // 2 else None)
        err = float(np.median(nearest(s * (src * m) @ R.T + t, dst)[1]))
        if best is None or err < best[0]:
            best = (err, s, R, t, m)
    return best
