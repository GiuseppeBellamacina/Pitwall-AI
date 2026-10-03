"""Replayer: downloads OpenF1 races, caches them on disk and replays a playlist to Kafka in a loop.

Role in the architecture: the only producer of raw race data and the conductor of the race
lifecycle. It acts as an Adapter / Anti-Corruption Layer between OpenF1 and the internal schema:
every event gets a `type` field, `date` is the instant the data becomes known, and dirty values
such as "+1 LAP" become None.

Output topics: f1.drivers, f1.timing (lap, stint, pit, interval, position), f1.race_control,
f1.weather, f1.location, f1.telemetry, plus the control topic f1.session, which announces the
phases every other service follows (event choreography):

    session_start -> (spark-stream) processor_ready -> race_start -> session_end -> next race...

Downloads are cached (Cache-Aside on CACHE_DIR/<session>); the sources of a race are merged in
time order with a k-way merge and paced by SPEED.
"""
import gzip, heapq, json, os, sys, time, uuid
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from confluent_kafka import OFFSET_END, Consumer, Producer, TopicPartition

API = "https://api.openf1.org/v1"
KAFKA = os.getenv("KAFKA", "kafka:9092")
RACES = [int(x) for x in os.getenv("RACES", "9523,9590,9515").split(",") if x.strip()]
SPEED = float(os.getenv("SPEED", "5"))
START_AT_MIN = float(os.getenv("START_AT_MIN", "0"))  # race minutes to fast-forward after lights out
PRE_START = float(os.getenv("PRE_START", "30"))        # seconds of pre-race (race card, start lights)
INTERMISSION = float(os.getenv("INTERMISSION", "45"))  # seconds between races (winner screen)
AFTER_FLAG = timedelta(minutes=2)                      # race time kept after the chequered flag
RED_KEEP = timedelta(seconds=30)                       # race time kept at both ends of a red-flag suspension
DATA = Path(os.getenv("CACHE_DIR", "/data"))
CHUNK = timedelta(minutes=5)

SMALL = ["drivers", "laps", "stints", "pit", "intervals", "position", "race_control", "weather"]
BIG = {"location": "f1.location", "car_data": "f1.telemetry"}  # downloaded in time chunks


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


def get(endpoint: str, query: str) -> list[dict]:
    """Fetch one OpenF1 endpoint, with rate limiting and retries.

    Requests are spaced 2.1 s apart (free tier: 30 requests/minute) and retried with
    linear backoff on non-200 responses.

    Args:
        endpoint: OpenF1 endpoint name (e.g. "laps").
        query: Raw query string (e.g. "session_key=9590&date>2024-..."). It is appended
            verbatim because OpenF1 rejects the URL-encoded `date%3E=` that httpx would produce.

    Returns:
        The decoded JSON rows, or an empty list on HTTP 404.

    Raises:
        RuntimeError: If the endpoint still fails after 5 attempts.
    """
    global _last
    for attempt in range(5):
        time.sleep(max(0, 2.1 - (time.time() - _last)))
        _last = time.time()
        r = httpx.get(f"{API}/{endpoint}?{query}", timeout=60)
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


def download(session: int) -> dict:
    """Download every endpoint of a session that is not cached yet.

    Small endpoints are fetched in one request; the high-frequency ones (location, car_data)
    in CHUNK-sized time windows between session start and end. Session and meeting metadata
    are cached as JSON.

    Args:
        session: OpenF1 session key.

    Returns:
        The OpenF1 session metadata, with the meeting's name merged in (`meeting_name`).
    """
    cache = DATA / str(session)
    cache.mkdir(parents=True, exist_ok=True)
    for ep in SMALL:
        p = cache / f"{ep}.jsonl.gz"
        if not p.exists():
            print(f"[{session}] download {ep}", flush=True)
            save(p, [get(ep, f"session_key={session}")])
    if not (cache / "session.json").exists():
        (cache / "session.json").write_text(json.dumps(get("sessions", f"session_key={session}")[0]))
    meta = json.loads((cache / "session.json").read_text())
    if not (cache / "meeting.json").exists():
        rows = get("meetings", f"meeting_key={meta['meeting_key']}")
        (cache / "meeting.json").write_text(json.dumps(rows[0] if rows else {}))
    meeting = json.loads((cache / "meeting.json").read_text())
    for ep in BIG:
        p = cache / f"{ep}.jsonl.gz"
        if not p.exists():
            save(p, chunks(session, ep, ts(meta["date_start"]), ts(meta["date_end"])))
    return {**meta, "meeting_name": meeting.get("meeting_name"), "meeting_official_name": meeting.get("meeting_official_name")}


def chunks(session, ep, t, end):
    """Lazily download a high-frequency endpoint in consecutive time windows.

    Args:
        session: OpenF1 session key.
        ep: OpenF1 endpoint name.
        t: Start of the first window.
        end: End of the session.

    Yields:
        The rows of each (t, t + CHUNK] window.
    """
    while t < end:
        print(f"[{session}] download {ep} {t:%H:%M}", flush=True)
        yield get(ep, f"session_key={session}&date>{t:%Y-%m-%dT%H:%M:%S}&date<={t + CHUNK:%Y-%m-%dT%H:%M:%S}")
        t += CHUNK


def read(session: int, ep: str):
    """Stream the cached rows of an endpoint.

    Args:
        session: OpenF1 session key.
        ep: OpenF1 endpoint name.

    Yields:
        One decoded row per line of the cache file.
    """
    with gzip.open(DATA / str(session) / f"{ep}.jsonl.gz", "rt") as f:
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


def stream(session: int, small: dict):
    """Build the time-ordered event stream of a whole race.

    Uses a k-way merge (heapq.merge) over sources that are each already sorted, so memory
    stays constant even with millions of telemetry rows.

    Args:
        session: OpenF1 session key.
        small: The small endpoints already loaded in memory ({endpoint: rows}).

    Returns:
        An iterator of (topic, event) tuples ordered by `date`.
    """
    timing = timing_events(small["laps"], small["stints"], small["pit"], small["intervals"], small["position"])
    sources = [
        tagged("f1.timing", timing),
        tagged("f1.race_control", small["race_control"]),
        tagged("f1.weather", small["weather"]),
        *[tagged(topic, read(session, ep)) for ep, topic in BIG.items()],
    ]
    return heapq.merge(*sources, key=lambda te: te[1]["date"])


# ---------- race lifecycle (pure functions) ----------
def race_window(meta: dict, race_control: list[dict]) -> tuple[datetime, datetime | None]:
    """Lights-out time and replay end time of a race.

    Lights out is the "SESSION STARTED" race-control message (the formation lap comes before
    it); the replay stops AFTER_FLAG of race time after the chequered flag, skipping the
    cool-down lap.

    Args:
        meta: OpenF1 session metadata (fallback start: `date_start`).
        race_control: The race-control rows.

    Returns:
        (lights_out, stop_at); stop_at is None when there is no chequered flag.
    """
    started = next((ts(r["date"]) for r in race_control if r.get("message") == "SESSION STARTED"), ts(meta["date_start"]))
    flag = next((ts(r["date"]) for r in race_control if "CHEQUERED" in (r.get("message") or "")), None)
    return started, (flag + AFTER_FLAG) if flag else None


def suspensions(race_control: list[dict]) -> list[tuple[datetime, datetime]]:
    """Red-flag suspensions to fast-forward: from RED FLAG to the restart (SESSION STARTED/RESUMED).

    A suspension can last 40 minutes (Monaco 2024): replayed at pace the cars would sit in the pit
    lane and the UI would look frozen. RED_KEEP is kept at both ends so the flag and the restart are seen.

    Args:
        race_control: The race-control rows, sorted by date.

    Returns:
        [(cut_from, cut_to)] race-time intervals that are skipped.
    """
    cuts, red = [], None
    for r in race_control:
        if red is None and r.get("flag") == "RED":
            red = ts(r["date"])
        elif red is not None and r.get("message") in ("SESSION STARTED", "SESSION RESUMED"):
            a, b = red + RED_KEEP, ts(r["date"]) - RED_KEEP
            if b > a:
                cuts.append((a, b))
            red = None
    return cuts


def race_elapsed(d: datetime, d0: datetime, cuts: list[tuple[datetime, datetime]]) -> float:
    """Race seconds from `d0` to `d` to replay at pace, excluding the skipped suspensions.

    Args:
        d: Event time.
        d0: Time replayed at lights out.
        cuts: Skipped intervals from `suspensions()`.

    Returns:
        Elapsed seconds; constant inside a cut, so its events are sent without waiting.
    """
    skipped = sum(((min(d, b) - a).total_seconds() for a, b in cuts if d > a), 0.0)
    return (d - d0).total_seconds() - skipped


def weather_at(weather: list[dict], when: datetime) -> dict | None:
    """Weather reading valid at `when` (the latest one not after it, else the first).

    Args:
        weather: OpenF1 weather rows, sorted by date.
        when: Instant of interest.

    Returns:
        A dict with air/track temperature, humidity, wind and rainfall, or None.
    """
    if not weather:
        return None
    w = next((r for r in reversed(weather) if ts(r["date"]) <= when), weather[0])
    keys = ("air_temperature", "track_temperature", "humidity", "wind_speed", "wind_direction", "rainfall")
    return {k: w.get(k) for k in keys}


def race_card(session: int, meta: dict, small: dict) -> dict:
    """Race description shown before the start and between races (place, date, weather).

    Args:
        session: OpenF1 session key.
        meta: Session metadata from `download()`.
        small: The race's small endpoints ({endpoint: rows}).

    Returns:
        A JSON-serializable dict: names, place, UTC start, GMT offset, laps and weather at the start.
    """
    lights_out, _ = race_window(meta, small["race_control"])
    return {
        "session_key": session, "meeting_name": meta.get("meeting_name"), "official_name": meta.get("meeting_official_name"),
        "circuit": meta.get("circuit_short_name"), "location": meta.get("location"), "country": meta.get("country_name"),
        "country_code": meta.get("country_code"), "date_start": lights_out.isoformat(), "gmt_offset": meta.get("gmt_offset"),
        "laps": max((l["lap_number"] for l in small["laps"]), default=None), "year": meta.get("year"),
        "weather": weather_at(small["weather"], lights_out),
    }


def final_results(positions: dict, drivers: list[dict], best_laps: dict) -> dict:
    """Final classification from the last known position of every driver.

    Args:
        positions: {driver_number: last position} as replayed until the end.
        drivers: OpenF1 driver rows (names, team, colour).
        best_laps: {driver_number: best lap time in s}.

    Returns:
        {"classification": [{position, driver_number, name, acronym, team, colour}, ...],
         "fastest_lap": {driver_number, acronym, time} or None}.
    """
    info = {d["driver_number"]: d for d in drivers}
    row = lambda n, pos: {"position": pos, "driver_number": n, "name": info.get(n, {}).get("full_name"),
                          "last_name": info.get(n, {}).get("last_name"), "acronym": info.get(n, {}).get("name_acronym"),
                          "team": info.get(n, {}).get("team_name"), "colour": info.get(n, {}).get("team_colour")}
    classification = [row(n, p) for n, p in sorted(positions.items(), key=lambda kv: kv[1])]
    fastest = min(best_laps.items(), key=lambda kv: kv[1], default=None)
    return {"classification": classification,
            "fastest_lap": {"driver_number": fastest[0], "acronym": info.get(fastest[0], {}).get("name_acronym"),
                            "time": fastest[1]} if fastest else None}


# ---------- publish ----------
GLOBAL_TOPICS = ("f1.race_control", "f1.weather", "f1.session")


def partition_key(topic: str, event: dict) -> str:
    """Kafka key that preserves the order consumers rely on.

    Kafka orders messages only within a partition. Per-driver topics are keyed by driver number
    (each driver's events stay in order). Race-wide topics use one constant key, so the whole
    sequence lives in a single partition: otherwise a blue flag for car 18 and "CHEQUERED FLAG"
    could be read back in the wrong order (wrong latest message, wrong safety-car state).

    Args:
        topic: Destination topic.
        event: Normalized event.

    Returns:
        The message key.
    """
    return "race" if topic in GLOBAL_TOPICS else str(event.get("driver_number") or "")


class Race:
    """Everything needed to replay one race: metadata, small endpoints, card and time window."""

    def __init__(self, session: int):
        """Load (downloading if needed) a race and precompute its card and window.

        Args:
            session: OpenF1 session key.
        """
        self.session = session
        self.meta = download(session)
        self.small = {ep: list(read(session, ep)) for ep in SMALL}
        self.card = race_card(session, self.meta, self.small)
        self.lights_out, self.stop_at = race_window(self.meta, self.small["race_control"])
        self.cuts = suspensions(self.small["race_control"])


class Conductor:
    """Publishes race data and lifecycle events; waits for the stream processor's handshake."""

    def __init__(self):
        """Create the Kafka producer and a consumer pinned to the end of f1.session."""
        self.p = Producer({"bootstrap.servers": KAFKA, "linger.ms": 20})
        self.c = Consumer({"bootstrap.servers": KAFKA, "group.id": f"replayer-{uuid.uuid4()}", "enable.auto.commit": False})
        self.c.assign([TopicPartition("f1.session", 0, OFFSET_END)])  # only replies sent from now on

    def send(self, topic: str, event: dict):
        """Produce one event with the order-preserving key.

        Args:
            topic: Destination topic.
            event: JSON-serializable event.
        """
        self.p.produce(topic, key=partition_key(topic, event), value=json.dumps(event))

    def phase(self, event: dict):
        """Publish a lifecycle event on f1.session and flush immediately (it drives the UI).

        Args:
            event: Event with at least `type` and `session_key`.
        """
        self.send("f1.session", event)
        self.p.flush()
        print(f"session event: {event['type']} {event['session_key']}", flush=True)

    def wait_ready(self, session: int, timeout: float = 150.0):
        """Wait until spark-stream confirms it restarted its queries for `session`.

        Args:
            session: Session the processor must be ready for.
            timeout: Seconds after which the race starts anyway.
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            m = self.c.poll(1.0)
            if m and not m.error():
                v = json.loads(m.value())
                if v.get("type") == "processor_ready" and v.get("session_key") == session:
                    print(f"processor ready for {session}", flush=True)
                    return
        print(f"processor not confirmed for {session} after {timeout:.0f} s: starting anyway", flush=True)

    def run(self, race: Race, next_race: Race):
        """Replay one race through its whole lifecycle.

        Pre-race state (grid, tyres) is fast-forwarded right after `session_start`; the handshake
        comes after it and means Spark has computed it, so the tower is filled before lights out; telemetry and positions are skipped until lights out.

        Args:
            race: Race to replay.
            next_race: Race announced at the end (may be the same one).
        """
        s = race.session
        start_wall = time.time() + PRE_START
        self.phase({"type": "session_start", "session_key": s, "card": race.card, "start_in": PRE_START})
        # after session_start: consumers drop messages older than the announcement (previous playlist laps)
        for d in race.small["drivers"]:
            self.send("f1.drivers", clean(d))
        self.p.flush()

        start = race.lights_out + timedelta(minutes=START_AT_MIN)
        positions, best = {}, {}
        t0 = d0 = None
        started = False
        sent = 0
        for topic, e in stream(s, race.small):
            d = ts(e["date"])
            if race.stop_at and d > race.stop_at:
                break
            # fast-forward (pre-start state, red-flag suspensions): high-frequency data is skipped
            if (d < start or any(a < d < b for a, b in race.cuts)) and topic in ("f1.location", "f1.telemetry"):
                continue
            if d >= start:
                if not started:
                    # the whole pre-start state has been sent: Spark answers once it has computed it (grid on screen)
                    self.p.flush()
                    self.wait_ready(s)
                    time.sleep(max(0.0, start_wall - time.time()))  # let the countdown and lights finish
                    self.phase({"type": "race_start", "session_key": s})
                    started, t0, d0 = True, time.monotonic(), d
                wait = t0 + race_elapsed(d, d0, race.cuts) / SPEED - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
            if topic == "f1.timing" and e.get("type") == "position":
                positions[e["driver_number"]] = e["position"]
            if topic == "f1.timing" and e.get("type") == "lap" and e.get("lap_duration"):
                n = e["driver_number"]
                best[n] = min(best.get(n, 1e9), e["lap_duration"])
            self.send(topic, e)
            sent += 1
            if sent % 5000 == 0:
                self.p.poll(0)
                print(f"[{s}] sent {sent} @ {e['date']}", flush=True)
        self.p.flush()
        results = final_results(positions, race.small["drivers"], best)
        self.phase({"type": "session_end", "session_key": s, "card": race.card, **results,
                    "next": next_race.card, "next_in": INTERMISSION})
        time.sleep(INTERMISSION)


def main():
    """Download every race of the playlist, then replay them in an endless loop."""
    races = [Race(s) for s in RACES]
    print("playlist: " + ", ".join(f"{r.session} {r.meta['circuit_short_name']}" for r in races) + f" | x{SPEED}", flush=True)
    conductor = Conductor()
    i = 0
    while True:
        conductor.run(races[i % len(races)], races[(i + 1) % len(races)])
        i += 1


def selftest():
    """Check normalization, partition keys and the race-lifecycle helpers.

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
    # race-wide topics share one key (one partition, total order); driver topics keep per-driver keys
    assert partition_key("f1.race_control", {"driver_number": 18}) == partition_key("f1.session", {}) == "race"
    assert partition_key("f1.timing", {"driver_number": 16}) == "16"
    # lifecycle: lights out at SESSION STARTED, stop two minutes after the chequered flag
    rc = [{"date": "2024-01-01T13:03:34+00:00", "message": "SESSION STARTED"}, {"date": "2024-01-01T14:30:00+00:00", "message": "CHEQUERED FLAG"}]
    start, stop = race_window({"date_start": "2024-01-01T13:00:00+00:00"}, rc)
    assert start.minute == 3 and stop == ts("2024-01-01T14:32:00+00:00")
    # red flag from 13:10 to the restart at 13:50: 39 minutes skipped (30 s kept at both ends)
    rc = [{"date": "2024-01-01T13:10:00+00:00", "flag": "RED", "message": "RED FLAG"}, {"date": "2024-01-01T13:50:00+00:00", "message": "SESSION STARTED"}]
    cuts = suspensions(rc)
    assert cuts == [(ts("2024-01-01T13:10:30+00:00"), ts("2024-01-01T13:49:30+00:00"))], cuts
    d0 = ts("2024-01-01T13:00:00+00:00")
    assert race_elapsed(ts("2024-01-01T13:30:00+00:00"), d0, cuts) == race_elapsed(ts("2024-01-01T13:40:00+00:00"), d0, cuts) == 630
    assert race_elapsed(ts("2024-01-01T13:51:00+00:00"), d0, cuts) == 51 * 60 - 39 * 60
    w = [{"date": "2024-01-01T12:00:00+00:00", "air_temperature": 20}, {"date": "2024-01-01T13:00:00+00:00", "air_temperature": 22}]
    assert weather_at(w, start)["air_temperature"] == 22 and weather_at(w, ts("2024-01-01T11:00:00+00:00"))["air_temperature"] == 20
    drivers = [{"driver_number": 16, "full_name": "Charles LECLERC", "last_name": "Leclerc", "name_acronym": "LEC", "team_name": "Ferrari", "team_colour": "E80020"},
               {"driver_number": 81, "name_acronym": "PIA"}]
    res = final_results({81: 2, 16: 1}, drivers, {16: 84.1, 81: 83.9})
    assert [r["acronym"] for r in res["classification"]] == ["LEC", "PIA"] and res["fastest_lap"]["acronym"] == "PIA"
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
