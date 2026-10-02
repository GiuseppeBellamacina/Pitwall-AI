"""Replayer: downloads an OpenF1 session, caches it on disk and republishes it to Kafka in "real time".

Role in the architecture: the only producer of raw race data. It acts as an Adapter /
Anti-Corruption Layer between OpenF1 and the internal schema: every event gets a `type` field,
`date` is the instant the data becomes known, and dirty values such as "+1 LAP" become None.

Output topics: f1.drivers, f1.timing (lap, stint, pit, interval, position), f1.race_control,
f1.weather, f1.location, f1.telemetry. Downloads are cached (Cache-Aside on CACHE_DIR/<session>)
and all sources are merged in time order with a k-way merge, then paced by SPEED.
"""
import gzip, heapq, json, os, sys, time
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from confluent_kafka import Producer

API = "https://api.openf1.org/v1"
SESSION = int(os.getenv("SESSION_KEY", "9590"))
SPEED = float(os.getenv("SPEED", "5"))
START_AT_MIN = float(os.getenv("START_AT_MIN", "0"))  # race minutes to fast-forward
CACHE = Path(os.getenv("CACHE_DIR", "/data")) / str(SESSION)
CHUNK = timedelta(minutes=5)

SMALL = ["drivers", "laps", "stints", "pit", "intervals", "position", "race_control", "weather"]
BIG = {"location": "f1.location", "car_data": "f1.telemetry"}  # downloaded in time chunks
TIMING = {"laps": "lap", "stints": "stint", "pit": "pit", "intervals": "interval", "position": "position"}


def ts(s: str) -> datetime:
    """Parse an ISO 8601 timestamp.

    Args:
        s: ISO 8601 string as returned by OpenF1.

    Returns:
        The corresponding (timezone-aware) datetime.
    """
    return datetime.fromisoformat(s)


def num(v):
    """Keep numeric values, drop everything else.

    Args:
        v: Raw OpenF1 value (e.g. 3.2 or "+1 LAP").

    Returns:
        `v` if it is an int or float, otherwise None.
    """
    return v if isinstance(v, (int, float)) else None


# ---------- download + cache ----------
_last = 0.0


def get(endpoint: str, filters: str = "") -> list[dict]:
    """Fetch one OpenF1 endpoint for the current session, with rate limiting and retries.

    Requests are spaced 2.1 s apart (free tier: 30 requests/minute) and retried with
    linear backoff on non-200 responses.

    Args:
        endpoint: OpenF1 endpoint name (e.g. "laps").
        filters: Raw query-string suffix (e.g. "&date>2024-..."). It is appended verbatim
            because OpenF1 rejects the URL-encoded `date%3E=` that httpx would produce.

    Returns:
        The decoded JSON rows, or an empty list on HTTP 404.

    Raises:
        RuntimeError: If the endpoint still fails after 5 attempts.
    """
    global _last
    for attempt in range(5):
        time.sleep(max(0, 2.1 - (time.time() - _last)))
        _last = time.time()
        r = httpx.get(f"{API}/{endpoint}?session_key={SESSION}{filters}", timeout=60)
        if r.status_code == 200:
            return r.json()
        if r.status_code == 404:
            return []
        print(f"{endpoint}: HTTP {r.status_code}, retry {attempt}", flush=True)
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"OpenF1 {endpoint} unreachable")


def save(path: Path, chunks):
    """Write row chunks to a gzipped JSONL file, sorting each chunk by `date`.

    Chunks must already be in time order relative to each other. The file is written to a
    temporary path and renamed, so an existing cache file always means a complete download.

    Args:
        path: Destination `.jsonl.gz` path.
        chunks: Iterable of row lists.
    """
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt") as f:
        for rows in chunks:
            for r in sorted(rows, key=lambda r: r.get("date") or ""):
                f.write(json.dumps(r) + "\n")
    tmp.rename(path)


def download():
    """Download every endpoint of the session that is not cached yet.

    Small endpoints are fetched in one request; the high-frequency ones (location,
    car_data) are fetched in CHUNK-sized time windows between session start and end.

    Returns:
        The OpenF1 session metadata (dict from the `sessions` endpoint).
    """
    CACHE.mkdir(parents=True, exist_ok=True)
    for ep in SMALL:
        p = CACHE / f"{ep}.jsonl.gz"
        if not p.exists():
            print(f"download {ep}", flush=True)
            save(p, [get(ep)])
    if not (CACHE / "session.json").exists():
        (CACHE / "session.json").write_text(json.dumps(get("sessions")[0]))
    session = json.loads((CACHE / "session.json").read_text())
    for ep in BIG:
        p = CACHE / f"{ep}.jsonl.gz"
        if not p.exists():
            save(p, chunks(ep, ts(session["date_start"]), ts(session["date_end"])))
    return session


def chunks(ep, t, end):
    """Lazily download a high-frequency endpoint in consecutive time windows.

    Args:
        ep: OpenF1 endpoint name.
        t: Start of the first window.
        end: End of the session.

    Yields:
        The rows of each (t, t + CHUNK] window.
    """
    while t < end:
        print(f"download {ep} {t:%H:%M}", flush=True)
        yield get(ep, f"&date>{t:%Y-%m-%dT%H:%M:%S}&date<={t + CHUNK:%Y-%m-%dT%H:%M:%S}")
        t += CHUNK


def read(ep: str):
    """Stream the cached rows of an endpoint.

    Args:
        ep: OpenF1 endpoint name.

    Yields:
        One decoded row per line of the cache file.
    """
    with gzip.open(CACHE / f"{ep}.jsonl.gz", "rt") as f:
        for line in f:
            yield json.loads(line)


# ---------- normalization (adapter) ----------
def clean(r: dict, **extra) -> dict:
    """Drop fields not needed downstream and merge extra fields.

    Args:
        r: Raw OpenF1 row.
        **extra: Fields to add or override (e.g. `type`, `date`).

    Returns:
        A new dict without `meeting_key`, updated with `extra`.
    """
    r = {k: v for k, v in r.items() if k not in ("meeting_key",)}
    return {**r, **extra}


def timing_events(laps, stints, pits, intervals, positions):
    """Normalize the timing endpoints into typed f1.timing events.

    Each event's `date` is the moment its data becomes known: a lap is dated at its END
    (start + duration), a stint at the start of its first lap.

    Args:
        laps: OpenF1 `laps` rows.
        stints: OpenF1 `stints` rows.
        pits: OpenF1 `pit` rows.
        intervals: OpenF1 `intervals` rows (non-numeric gaps become None).
        positions: OpenF1 `position` rows.

    Returns:
        The events sorted by `date`.
    """
    lap_start = {(l["driver_number"], l["lap_number"]): l["date_start"] for l in laps if l.get("date_start")}
    out = []
    for l in laps:
        if not l.get("date_start"):
            continue
        end = ts(l["date_start"]) + timedelta(seconds=l.get("lap_duration") or 0)
        out.append(clean(l, type="lap", date=end.isoformat()))
    for s in stints:
        d = lap_start.get((s["driver_number"], s["lap_start"]))
        if d:
            out.append(clean(s, type="stint", date=d))
    out += [clean(p, type="pit") for p in pits]
    out += [clean(i, type="interval", interval=num(i["interval"]), gap_to_leader=num(i["gap_to_leader"])) for i in intervals]
    out += [clean(p, type="position") for p in positions]
    return sorted(out, key=lambda e: e["date"])


def tagged(topic, rows):
    """Pair every row with its destination topic.

    A function rather than an inline generator expression, so `topic` is bound per call
    instead of late-bound inside a loop.

    Args:
        topic: Kafka topic name.
        rows: Iterable of rows.

    Returns:
        A generator of (topic, cleaned row) tuples.
    """
    return ((topic, clean(e)) for e in rows)


def stream():
    """Build the time-ordered event stream of the whole session.

    Uses a k-way merge (heapq.merge) over sources that are each already sorted, so memory
    stays constant even with millions of telemetry rows.

    Returns:
        A tuple (drivers, events): the driver rows and an iterator of (topic, event)
        tuples ordered by `date`.
    """
    small = {ep: list(read(ep)) for ep in SMALL}
    timing = timing_events(small["laps"], small["stints"], small["pit"], small["intervals"], small["position"])
    sources = [
        tagged("f1.timing", timing),
        tagged("f1.race_control", small["race_control"]),
        tagged("f1.weather", small["weather"]),
        *[tagged(topic, read(ep)) for ep, topic in BIG.items()],
    ]
    return small["drivers"], heapq.merge(*sources, key=lambda te: te[1]["date"])


# ---------- publish ----------
def main():
    """Download the session, then replay it to Kafka paced by SPEED.

    Events before START_AT_MIN are published without waiting so downstream state (laps,
    tyres, positions) is rebuilt, but telemetry and location are skipped. When the replay
    ends the process stays alive so the container does not enter a restart loop.
    """
    session = download()
    drivers, events = stream()
    p = Producer({"bootstrap.servers": os.getenv("KAFKA", "kafka:9092"), "linger.ms": 20})
    for d in drivers:
        p.produce("f1.drivers", key=str(d["driver_number"]), value=json.dumps(clean(d)))
    p.flush()

    start = ts(session["date_start"]) + timedelta(minutes=START_AT_MIN)
    t0 = d0 = None
    sent = 0
    print(f"replay session {SESSION} ({session['circuit_short_name']}) x{SPEED} from {start}", flush=True)
    for topic, e in events:
        d = ts(e["date"])
        if d < start:
            if topic in ("f1.location", "f1.telemetry"):
                continue
        else:
            if t0 is None:
                t0, d0 = time.monotonic(), d
            wait = t0 + (d - d0).total_seconds() / SPEED - time.monotonic()
            if wait > 0:
                time.sleep(wait)
        p.produce(topic, key=str(e.get("driver_number") or ""), value=json.dumps(e))
        sent += 1
        if sent % 5000 == 0:
            p.poll(0)
            print(f"sent {sent} @ {e['date']}", flush=True)
    p.flush()
    print("replay finished", flush=True)
    while True:
        time.sleep(3600)


def selftest():
    """Check timing normalization: ordering, lap END date and "+1 LAP" -> None.

    Raises:
        AssertionError: If a check fails.
    """
    laps = [{"driver_number": 1, "lap_number": 1, "date_start": "2024-01-01T13:00:00+00:00", "lap_duration": 90.0}]
    stints = [{"driver_number": 1, "lap_start": 1, "lap_end": 20, "compound": "SOFT", "tyre_age_at_start": 0}]
    iv = [{"driver_number": 1, "date": "2024-01-01T13:00:30+00:00", "interval": "+1 LAP", "gap_to_leader": 3.2}]
    ev = timing_events(laps, stints, [], iv, [])
    assert [e["type"] for e in ev] == ["stint", "interval", "lap"], ev
    assert ev[1]["interval"] is None and ev[1]["gap_to_leader"] == 3.2
    assert ev[2]["date"].startswith("2024-01-01T13:01:30")
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
