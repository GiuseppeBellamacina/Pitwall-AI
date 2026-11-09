"""Where the pit lane is, learned from the cars themselves: their positions while they were in the pit lane in the real race.

The outline of a circuit says nothing about the pit lane, and it is on the left of the track at some circuits and on the right at others.
Result: the side, how far from the track centre line the cars drive (`inner` .. `outer`, metres) and the outline indices it spans.
"""

import gzip
import json
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

UNIT_M = 0.1  # OpenF1 and MultiViewer coordinates are decimetres
MIN_OFFSET = 7.0  # metres from the centre line: closer than this is the track itself (the pit entry/exit merge into it)
MIN_SAMPLES = 50
MIN_LENGTH = 250.0  # metres
REACH = 450.0  # metres before/after the finish line where the pit lane can be


def pit_lane_from_samples(outline: np.ndarray, samples: np.ndarray, around: int | None = None) -> dict | None:
    """Pit lane from car positions (F1 units) recorded in the pit lane: side, inner/outer offset in metres, outline index range.

    `side` is +1 when the lane is on the right of the direction of the outline (increasing index), -1 on the left.
    `around` is the finish line index: the pit lane runs along the main straight, so samples farther than REACH metres from it
    (a car parked after a crash, a red flag...) are not the lane.
    """
    m = len(outline)
    a, b = outline, np.roll(outline, -1, axis=0)
    ab = b - a
    ab2 = (ab**2).sum(1) + 1e-9
    # nearest outline segment of every sample (samples x segments distance matrix, in chunks)
    idx, off = [], []
    for chunk in np.array_split(samples, max(1, len(samples) // 400)):
        rel = chunk[:, None, :] - a[None, :, :]
        u = np.clip((rel * ab[None]).sum(-1) / ab2[None], 0, 1)
        d = rel - ab[None] * u[..., None]
        dist = np.hypot(d[..., 0], d[..., 1])
        i = dist.argmin(1)
        r = np.arange(len(chunk))
        cross = ab[i, 0] * rel[r, i, 1] - ab[i, 1] * rel[r, i, 0]  # > 0: left of the direction of travel
        idx.append(i)
        off.append(np.sign(cross) * dist[r, i] * UNIT_M)
    idx, off = np.concatenate(idx), np.concatenate(off)
    far = np.abs(off) > MIN_OFFSET
    if far.sum() < MIN_SAMPLES:
        return None
    left = np.median(off[far]) > 0
    keep = far & ((off > 0) == left) & (np.abs(off) < 25)
    if around is not None:
        reach = REACH / (np.hypot(*ab.T).sum() * UNIT_M / m)  # metres -> outline points
        near_line = np.abs((idx - around + m / 2) % m - m / 2) <= reach
        if (keep & near_line).sum() >= MIN_SAMPLES:
            keep &= near_line
    idx, mag = idx[keep], np.abs(off[keep])
    if len(idx) < MIN_SAMPLES:
        return None
    # the lane usually crosses the finish line (index 0), so the outline is treated as a circle: smooth the histogram of the
    # indices and take the contiguous stretch around its peak that holds at least a quarter of the peak density
    counts = np.bincount(idx, minlength=m).astype(float)
    k = 4
    smooth = np.convolve(np.concatenate([counts[-k:], counts, counts[:k]]), np.ones(2 * k + 1) / (2 * k + 1), mode="valid")
    peak = int(smooth.argmax())
    floor = smooth[peak] * 0.25
    lo = hi = 0
    while lo > -m // 2 and smooth[(peak + lo - 1) % m] >= floor:
        lo -= 1
    while hi < m // 2 and smooth[(peak + hi + 1) % m] >= floor:
        hi += 1
    per_point = np.hypot(*ab.T).sum() * UNIT_M / m
    short = MIN_LENGTH / per_point - (hi - lo)  # a few stops leave a thin histogram: never build less than a real pit lane
    if short > 0:
        lo, hi = lo - int(np.ceil(short / 2)), hi + int(np.ceil(short / 2))
    inside = np.abs((idx - peak + m / 2) % m - m / 2) <= max(-lo, hi)
    mag = mag[inside]
    return {
        "side": -1 if left else 1,
        "inner": round(float(np.percentile(mag, 5)), 1),
        "outer": round(float(np.percentile(mag, 95)), 1),
        "start": (peak + lo) % m,
        "end": (peak + hi) % m,
    }


def finish_index(outline: np.ndarray, samples: np.ndarray) -> int | None:
    """Outline index of the finish line: where the cars were when each lap started (circular median of their nearest outline index)."""
    if len(samples) < 10:
        return None
    m = len(outline)
    near = np.hypot(*(samples[:, None, :] - outline[None, :, :]).transpose(2, 0, 1)).argmin(1)
    ang = near / m * 2 * np.pi
    return int(round(np.arctan2(np.sin(ang).mean(), np.cos(ang).mean()) / (2 * np.pi) * m)) % m


def pit_lane(cache: Path, outline: np.ndarray) -> dict | None:
    """Reads the cached race (`pit`, `laps` and `location` of the replayer): pit lane and finish line; None without enough data.

    The result is the pit lane (see `pit_lane_from_samples`) plus `finish`, the outline index of the start/finish line.
    """
    ts = datetime.fromisoformat
    windows: dict[int, list[tuple[datetime, datetime]]] = {}
    with gzip.open(cache / "pit.jsonl.gz", "rt") as f:
        for line in f:
            p = json.loads(line)
            if p.get("lane_duration") and p["lane_duration"] < 120:  # a long one is a red flag, not a stop
                t = ts(p["date"])
                windows.setdefault(p["driver_number"], []).append((t - timedelta(seconds=p["lane_duration"] + 8), t + timedelta(seconds=8)))
    laps: dict[int, list[datetime]] = {}  # lap starts after the first one: the cars are crossing the finish line
    with gzip.open(cache / "laps.jsonl.gz", "rt") as f:
        for line in f:
            r = json.loads(line)
            if (r.get("lap_number") or 0) >= 2 and r.get("date_start"):
                laps.setdefault(r["driver_number"], []).append(ts(r["date_start"]))
    for v in laps.values():
        v.sort()
    samples, crossings = [], []
    with gzip.open(cache / "location.jsonl.gz", "rt") as f:
        for line in f:
            r = json.loads(line)
            if r.get("x") is None:
                continue
            n, t = r["driver_number"], None
            w = windows.get(n)
            if w:
                t = ts(r["date"])
                if any(s <= t <= e for s, e in w):
                    samples.append((r["x"], r["y"]))
            pending = laps.get(n)
            if pending:
                t = t or ts(r["date"])
                if t >= pending[0]:
                    crossings.append((r["x"], r["y"]))
                    pending.pop(0)
    finish = finish_index(outline, np.array(crossings, float)) if crossings else None
    lane = pit_lane_from_samples(outline, np.array(samples, float), finish) if len(samples) >= MIN_SAMPLES else None
    if lane is None and finish is None:
        return None
    return {**(lane or {}), "finish": finish}


def pit_lane_line(outline: np.ndarray, lane: dict | None) -> np.ndarray:
    """The pit lane as a line in F1 units: the stretch of the outline it spans, moved sideways to where the cars drive in it."""
    if not lane or any(lane.get(k) is None for k in ("side", "inner", "outer", "start", "end")):
        return np.empty((0, 2))
    m = len(outline)
    idx = (lane["start"] + np.arange((lane["end"] - lane["start"]) % m + 1)) % m
    d = outline[(idx + 1) % m] - outline[(idx - 1) % m]
    right = np.stack([d[:, 1], -d[:, 0]], -1) / (np.hypot(d[:, 0], d[:, 1])[:, None] + 1e-9)
    return outline[idx] + right * ((lane["inner"] + lane["outer"]) / 2) * lane["side"] / UNIT_M
