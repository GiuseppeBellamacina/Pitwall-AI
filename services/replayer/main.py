"""Replayer: downloads OpenF1 races, caches them in CACHE_DIR and replays the playlist to Kafka in a loop.
Adapter/ACL over OpenF1 and conductor of the lifecycle on f1.session:
session_start -> processor_ready (spark-stream) -> countdown -> race_start -> session_end.
"""

import gzip
import heapq
import json
import os
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from confluent_kafka import OFFSET_END, Consumer, Producer, TopicPartition

API = "https://api.openf1.org/v1"
KAFKA = os.getenv("KAFKA", "kafka:9092")
RACES = [int(x) for x in os.getenv("RACES", "9590,9515,9523").split(",") if x.strip()]
SPEED = float(os.getenv("SPEED", "5"))
START_AT_MIN = float(os.getenv("START_AT_MIN", "0"))
PRE_START = float(os.getenv("PRE_START", "30"))  # seconds of countdown + start lights, counted once everything is ready
GATEWAY = os.getenv("GATEWAY", "http://gateway:3000")
BASIC_AUTH = os.getenv("BASIC_AUTH", "")  # same credentials as the gateway
if BASIC_AUTH and ":" not in BASIC_AUTH:
    raise SystemExit("BASIC_AUTH must be user:password")
GATEWAY_AUTH = tuple(BASIC_AUTH.split(":", 1)) if BASIC_AUTH else None
WAIT_UI = os.getenv("WAIT_UI", "true").lower() == "true"  # hold every race until a UI is connected
INTERMISSION = float(os.getenv("INTERMISSION", "45"))  # seconds between races (winner screen)
AFTER_FLAG = timedelta(minutes=2)  # race time kept after the chequered flag
RED_KEEP = timedelta(seconds=30)  # race time kept at both ends of a red-flag suspension
DATA = Path(os.getenv("CACHE_DIR", "/data"))
CHUNK = timedelta(minutes=5)
HEARTBEAT = Path("/tmp/alive")  # touched by nap(): the container healthcheck checks it is fresh

SMALL = ["drivers", "laps", "stints", "pit", "intervals", "position", "race_control", "weather"]
BIG = {"location": "f1.location", "car_data": "f1.telemetry"}  # downloaded in time chunks


def nap(seconds: float):
    """Sleep in 1 s slices touching the heartbeat, so the healthcheck sees a live process."""
    end = time.monotonic() + seconds
    HEARTBEAT.touch()
    while (left := end - time.monotonic()) > 0:
        time.sleep(min(1.0, left))
        HEARTBEAT.touch()


def ts(s: str) -> datetime:
    return datetime.fromisoformat(s)


def num(v):
    return v if isinstance(v, (int, float)) else None


# ---------- download + cache ----------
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


# ---------- normalization (adapter) ----------
def clean(r: dict, **extra) -> dict:
    r = {k: v for k, v in r.items() if k not in ("meeting_key",)}
    return {**r, **extra}


def timing_events(laps, stints, pits, intervals, positions):
    """`date` is when the data becomes known: a lap at its end, a stint at the start of its first lap."""
    lap_start = {(lp["driver_number"], lp["lap_number"]): lp["date_start"] for lp in laps if lp.get("date_start")}
    out = []
    for lp in laps:
        if not lp.get("date_start"):
            continue
        end = ts(lp["date_start"]) + timedelta(seconds=lp.get("lap_duration") or 0)
        out.append(clean(lp, type="lap", date=end.isoformat()))
    for s in stints:
        d = lap_start.get((s["driver_number"], s["lap_start"]))
        if d:
            out.append(clean(s, type="stint", date=d))
    out += [clean(p, type="pit") for p in pits]
    out += [clean(i, type="interval", interval=num(i["interval"]), gap_to_leader=num(i["gap_to_leader"])) for i in intervals]
    out += [clean(p, type="position") for p in positions]
    return sorted(out, key=lambda e: e["date"])


def tagged(topic, rows):
    """Bind `topic` per call (a generator expression in a loop would late-bind it)."""
    return ((topic, clean(e)) for e in rows)


def stream(session: int, small: dict):
    """k-way merge of already sorted sources: constant memory even with millions of telemetry rows."""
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
    """Lights out is "SESSION STARTED" (the formation lap precedes it); stop AFTER_FLAG after the chequered flag."""
    started = next((ts(r["date"]) for r in race_control if r.get("message") == "SESSION STARTED"), ts(meta["date_start"]))
    flag = next((ts(r["date"]) for r in race_control if "CHEQUERED" in (r.get("message") or "")), None)
    return started, (flag + AFTER_FLAG) if flag else None


def suspensions(race_control: list[dict]) -> list[tuple[datetime, datetime]]:
    """Red-flag intervals to skip, keeping RED_KEEP at both ends (Monaco 2024 had a 40 min one)."""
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
    """Race seconds to replay at pace; constant inside a cut, so its events go out without waiting."""
    skipped = sum(((min(d, b) - a).total_seconds() for a, b in cuts if d > a), 0.0)
    return (d - d0).total_seconds() - skipped


def weather_at(weather: list[dict], when: datetime) -> dict | None:
    if not weather:
        return None
    w = next((r for r in reversed(weather) if ts(r["date"]) <= when), weather[0])
    keys = ("air_temperature", "track_temperature", "humidity", "wind_speed", "wind_direction", "rainfall")
    return {k: w.get(k) for k in keys}


def race_card(session: int, meta: dict, small: dict) -> dict:
    lights_out, _ = race_window(meta, small["race_control"])
    return {
        "session_key": session,
        "meeting_name": meta.get("meeting_name"),
        "official_name": meta.get("meeting_official_name"),
        "circuit": meta.get("circuit_short_name"),
        "location": meta.get("location"),
        "country": meta.get("country_name"),
        "country_code": meta.get("country_code"),
        "date_start": lights_out.isoformat(),
        "gmt_offset": meta.get("gmt_offset"),
        "laps": max((lp["lap_number"] for lp in small["laps"]), default=None),
        "year": meta.get("year"),
        "weather": weather_at(small["weather"], lights_out),
    }


def final_results(positions: dict, drivers: list[dict], best_laps: dict) -> dict:
    info = {d["driver_number"]: d for d in drivers}
    row = lambda n, pos: {
        "position": pos,
        "driver_number": n,
        "name": info.get(n, {}).get("full_name"),
        "last_name": info.get(n, {}).get("last_name"),
        "acronym": info.get(n, {}).get("name_acronym"),
        "team": info.get(n, {}).get("team_name"),
        "colour": info.get(n, {}).get("team_colour"),
    }
    classification = [row(n, p) for n, p in sorted(positions.items(), key=lambda kv: kv[1])]
    fastest = min(best_laps.items(), key=lambda kv: kv[1], default=None)
    return {
        "classification": classification,
        "fastest_lap": {"driver_number": fastest[0], "acronym": info.get(fastest[0], {}).get("name_acronym"), "time": fastest[1]}
        if fastest
        else None,
    }


# ---------- publish ----------
GLOBAL_TOPICS = ("f1.race_control", "f1.weather", "f1.session")


def partition_key(topic: str, event: dict) -> str:
    """Race-wide topics share one key (one partition, total order); per-driver topics key by driver."""
    return "race" if topic in GLOBAL_TOPICS else str(event.get("driver_number") or "")


class Race:
    """Everything needed to replay one race: metadata, small endpoints, card and time window."""

    def __init__(self, session: int):
        self.session = session
        self.meta = download(session)
        self.small = {ep: list(read(session, ep)) for ep in SMALL}
        self.card = race_card(session, self.meta, self.small)
        self.lights_out, self.stop_at = race_window(self.meta, self.small["race_control"])
        self.cuts = suspensions(self.small["race_control"])


class Conductor:
    """Publishes race data and lifecycle events; waits for the stream processor's handshake."""

    def __init__(self):
        self.p = Producer({"bootstrap.servers": KAFKA, "linger.ms": 20})
        self.c = Consumer({"bootstrap.servers": KAFKA, "group.id": f"replayer-{uuid.uuid4()}", "enable.auto.commit": False})
        self.c.assign([TopicPartition("f1.session", 0, OFFSET_END)])  # only replies sent from now on

    def send(self, topic: str, event: dict):
        self.p.produce(topic, key=partition_key(topic, event), value=json.dumps(event))

    def phase(self, event: dict):
        """Publish a lifecycle event and flush at once (it drives the UI)."""
        self.send("f1.session", event)
        self.p.flush()
        print(f"session event: {event['type']} {event['session_key']}", flush=True)

    def wait_ready(self, session: int, timeout: float = 150.0):
        """Wait for spark-stream's processor_ready for `session`; start anyway after `timeout`."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            HEARTBEAT.touch()
            m = self.c.poll(1.0)
            if m and not m.error():
                v = json.loads(m.value())
                if v.get("type") == "processor_ready" and v.get("session_key") == session:
                    print(f"processor ready for {session}", flush=True)
                    return
        print(f"processor not confirmed for {session} after {timeout:.0f} s: starting anyway", flush=True)

    def wait_ui(self):
        """Block until the gateway reports a connected UI, so nobody joins a race in progress."""
        shown = False
        while WAIT_UI:
            try:
                if httpx.get(f"{GATEWAY}/ui", timeout=3, auth=GATEWAY_AUTH).json()["clients"] > 0:
                    return
            except Exception:
                pass  # gateway not up yet
            if not shown:
                print("system ready: waiting for a UI to connect before starting the race", flush=True)
                shown = True
            nap(1)

    def run(self, race: Race, next_race: Race):
        """Pre-race state is sent right after session_start; the handshake means Spark computed it, so the tower is filled before lights out."""
        s = race.session
        self.wait_ui()
        # no start time yet: the UI shows "preparing" until `countdown`
        self.phase({"type": "session_start", "session_key": s, "card": race.card})
        # sent after session_start: consumers drop anything older than the announcement
        for d in race.small["drivers"]:
            self.send("f1.drivers", clean(d))
        self.p.flush()

        start = race.lights_out + timedelta(minutes=START_AT_MIN)
        positions, best, grid = {}, {}, {}
        t0 = d0 = None
        started = False
        sent = 0
        for topic, e in stream(s, race.small):
            d = ts(e["date"])
            if race.stop_at and d > race.stop_at:
                break
            if d < start and e.get("type") == "interval":
                continue  # formation-lap gaps (up to a minute) would show on the grid before lights out
            # high-frequency data is skipped before lights out and inside red-flag cuts
            if (d < start or any(a < d < b for a, b in race.cuts)) and topic in ("f1.location", "f1.telemetry"):
                if topic == "f1.location" and d < start:
                    grid[e["driver_number"]] = e  # cars sit on the grid during the countdown
                continue
            if d >= start:
                if not started:
                    self.p.flush()
                    self.wait_ready(s)
                    for g in grid.values():
                        self.send("f1.location", g)
                    self.p.flush()
                    self.phase({"type": "countdown", "session_key": s, "start_in": PRE_START})
                    nap(PRE_START)  # countdown and start lights
                    self.wait_ui()  # nobody watching (page reload): hold the start
                    self.phase({"type": "race_start", "session_key": s})
                    started, t0, d0 = True, time.monotonic(), d
                wait = t0 + race_elapsed(d, d0, race.cuts) / SPEED - time.monotonic()
                if wait > 0:
                    nap(wait)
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
        self.phase({"type": "session_end", "session_key": s, "card": race.card, **results, "next": next_race.card, "next_in": INTERMISSION})
        nap(INTERMISSION)


def main():
    races = [Race(s) for s in RACES]
    print("playlist: " + ", ".join(f"{r.session} {r.meta['circuit_short_name']}" for r in races) + f" | x{SPEED}", flush=True)
    conductor = Conductor()
    i = 0
    while True:
        conductor.run(races[i % len(races)], races[(i + 1) % len(races)])
        i += 1


if __name__ == "__main__":
    main()
