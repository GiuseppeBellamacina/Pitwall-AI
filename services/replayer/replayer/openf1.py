"""OpenF1 download (rate limited) and the on-disk cache (gzip JSONL) of every race."""

import gzip
import json
import time
from pathlib import Path

import httpx

from replayer.clock import nap, ts
from replayer.config import API, BIG, CHUNK, DATA, SMALL

_last = 0.0


def get(endpoint: str, query: str) -> list[dict]:
    """Fetch an OpenF1 endpoint at most every 2.1 s (free tier: 30 req/min), retrying with linear backoff."""
    global _last
    for attempt in range(5):
        nap(max(0, 2.1 - (time.time() - _last)))
        _last = time.time()
        # query is appended verbatim: OpenF1 rejects the URL-encoded `date%3E=` httpx would build
        r = httpx.get(f"{API}/{endpoint}?{query}", timeout=60)
        if r.status_code == 200:
            return r.json()
        if r.status_code == 404:
            return []
        print(f"{endpoint}: HTTP {r.status_code}, retry {attempt}", flush=True)
        nap(5 * (attempt + 1))
    raise RuntimeError(f"OpenF1 {endpoint} unreachable")


def write_atomic(path: Path, text: str):
    """tmp + rename, so a crash never leaves a half-written cache file."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    tmp.replace(path)


def save(path: Path, chunks):
    """Write chunks (already in time order) to gzip JSONL via tmp + rename, so a cache file is always complete."""
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt") as f:
        for rows in chunks:
            for r in sorted(rows, key=lambda r: r.get("date") or ""):
                f.write(json.dumps(r) + "\n")
    tmp.rename(path)


def download(session: int) -> dict:
    cache = DATA / str(session)
    cache.mkdir(parents=True, exist_ok=True)
    for ep in SMALL:
        p = cache / f"{ep}.jsonl.gz"
        if not p.exists():
            print(f"[{session}] download {ep}", flush=True)
            save(p, [get(ep, f"session_key={session}")])
    if not (cache / "session.json").exists():
        write_atomic(cache / "session.json", json.dumps(get("sessions", f"session_key={session}")[0]))
    meta = json.loads((cache / "session.json").read_text())
    if not (cache / "meeting.json").exists():
        rows = get("meetings", f"meeting_key={meta['meeting_key']}")
        write_atomic(cache / "meeting.json", json.dumps(rows[0] if rows else {}))
    meeting = json.loads((cache / "meeting.json").read_text())
    for ep in BIG:
        p = cache / f"{ep}.jsonl.gz"
        if not p.exists():
            save(p, chunks(session, ep, ts(meta["date_start"]), ts(meta["date_end"])))
    return {**meta, "meeting_name": meeting.get("meeting_name"), "meeting_official_name": meeting.get("meeting_official_name")}


def chunks(session, ep, t, end):
    while t < end:
        print(f"[{session}] download {ep} {t:%H:%M}", flush=True)
        yield get(ep, f"session_key={session}&date>{t:%Y-%m-%dT%H:%M:%S}&date<={t + CHUNK:%Y-%m-%dT%H:%M:%S}")
        t += CHUNK


def read(session: int, ep: str):
    with gzip.open(DATA / str(session) / f"{ep}.jsonl.gz", "rt") as f:
        for line in f:
            yield json.loads(line)
