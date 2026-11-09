"""Downloads from public services (MultiViewer, Overpass, tile servers), with retries and a disk cache for Overpass."""

import json
import time
from pathlib import Path

import httpx

from geo.config import OVERPASS, UA
from geo.sources.cache import write_atomic


def get(url, **kw):
    for attempt in range(3):
        try:
            r = httpx.get(url, headers=UA, timeout=60, follow_redirects=True, **kw)
            if r.status_code == 200:
                return r
        except httpx.HTTPError:
            pass
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"download failed: {url}")


def overpass(query, cache: Path, name: str):
    """Overpass query cached on disk; public mirrors often answer 504, so retry across them."""
    f = cache / f"osm_{name}.json"
    if f.exists():
        return json.loads(f.read_text())
    for round_ in range(3):
        for url in OVERPASS:
            try:
                r = httpx.post(url, data={"data": f"[out:json][timeout:90];{query}"}, headers=UA, timeout=120)
                if r.status_code == 200 and r.text.startswith("{"):
                    write_atomic(f, json.dumps(els := r.json()["elements"]))
                    return els
                print(f"overpass {url.split('/')[2]}: HTTP {r.status_code}", flush=True)
            except httpx.HTTPError as e:
                print(f"overpass {url.split('/')[2]}: {e!r}", flush=True)
        time.sleep(15 * (round_ + 1))
    raise RuntimeError("Overpass unreachable")
