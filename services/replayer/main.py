"""Replayer: scarica una sessione OpenF1, la mette in cache e la ripubblica su Kafka in "tempo reale".

Adapter / Anti-Corruption Layer: OpenF1 -> schema interno (campo `type`, `date` = istante in cui il dato
diventa noto, numeri sporchi tipo "+1 LAP" -> None).
"""
import gzip, heapq, json, os, sys, time
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from confluent_kafka import Producer

API = "https://api.openf1.org/v1"
SESSION = int(os.getenv("SESSION_KEY", "9590"))
SPEED = float(os.getenv("SPEED", "5"))
START_AT_MIN = float(os.getenv("START_AT_MIN", "0"))  # minuti di gara da saltare (fast-forward)
CACHE = Path(os.getenv("CACHE_DIR", "/data")) / str(SESSION)
CHUNK = timedelta(minutes=5)

SMALL = ["drivers", "laps", "stints", "pit", "intervals", "position", "race_control", "weather"]
BIG = {"location": "f1.location", "car_data": "f1.telemetry"}  # scaricati a chunk temporali
TIMING = {"laps": "lap", "stints": "stint", "pit": "pit", "intervals": "interval", "position": "position"}


def ts(s: str) -> datetime:
    return datetime.fromisoformat(s)


def num(v):
    return v if isinstance(v, (int, float)) else None


# ---------- download + cache ----------
_last = 0.0


def get(endpoint: str, filters: str = "") -> list[dict]:
    """`filters` è raw (es. "&date>2024-...") perché OpenF1 non accetta `date%3E=` codificato da httpx."""
    global _last
    for attempt in range(5):
        time.sleep(max(0, 2.1 - (time.time() - _last)))  # free tier: 30 req/min
        _last = time.time()
        r = httpx.get(f"{API}/{endpoint}?session_key={SESSION}{filters}", timeout=60)
        if r.status_code == 200:
            return r.json()
        if r.status_code == 404:
            return []
        print(f"{endpoint}: HTTP {r.status_code}, retry {attempt}", flush=True)
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"OpenF1 {endpoint} non raggiungibile")


def save(path: Path, chunks):
    """Scrive chunk già ordinati tra loro; ogni chunk viene ordinato per date. Rename atomico = download completo."""
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt") as f:
        for rows in chunks:
            for r in sorted(rows, key=lambda r: r.get("date") or ""):
                f.write(json.dumps(r) + "\n")
    tmp.rename(path)


def download():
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
    while t < end:
        print(f"download {ep} {t:%H:%M}", flush=True)
        yield get(ep, f"&date>{t:%Y-%m-%dT%H:%M:%S}&date<={t + CHUNK:%Y-%m-%dT%H:%M:%S}")
        t += CHUNK


def read(ep: str):
    with gzip.open(CACHE / f"{ep}.jsonl.gz", "rt") as f:
        for line in f:
            yield json.loads(line)


# ---------- normalizzazione (adapter) ----------
def clean(r: dict, **extra) -> dict:
    r = {k: v for k, v in r.items() if k not in ("meeting_key",)}
    return {**r, **extra}


def timing_events(laps, stints, pits, intervals, positions):
    """Restituisce eventi f1.timing ordinati per `date` = momento in cui il dato è noto."""
    lap_start = {(l["driver_number"], l["lap_number"]): l["date_start"] for l in laps if l.get("date_start")}
    out = []
    for l in laps:
        if not l.get("date_start"):
            continue
        end = ts(l["date_start"]) + timedelta(seconds=l.get("lap_duration") or 0)  # il giro si conosce a fine giro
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
    return ((topic, clean(e)) for e in rows)  # funzione, non genexpr inline: evita il late binding di `topic`


def stream():
    """Merge k-way (heapq) di tutte le sorgenti già ordinate: memoria costante anche con milioni di righe."""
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
        if d < start:  # fast-forward: lo stato (giri, gomme, posizioni) si costruisce, la telemetria si salta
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
    while True:  # resta vivo: il replay è finito ma il container non va in restart loop
        time.sleep(3600)


def selftest():
    laps = [{"driver_number": 1, "lap_number": 1, "date_start": "2024-01-01T13:00:00+00:00", "lap_duration": 90.0}]
    stints = [{"driver_number": 1, "lap_start": 1, "lap_end": 20, "compound": "SOFT", "tyre_age_at_start": 0}]
    iv = [{"driver_number": 1, "date": "2024-01-01T13:00:30+00:00", "interval": "+1 LAP", "gap_to_leader": 3.2}]
    ev = timing_events(laps, stints, [], iv, [])
    assert [e["type"] for e in ev] == ["stint", "interval", "lap"], ev
    assert ev[1]["interval"] is None and ev[1]["gap_to_leader"] == 3.2
    assert ev[2]["date"].startswith("2024-01-01T13:01:30")
    merged = list(heapq.merge([{"date": "a"}, {"date": "c"}], [{"date": "b"}], key=lambda e: e["date"]))
    assert [m["date"] for m in merged] == ["a", "b", "c"]
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
