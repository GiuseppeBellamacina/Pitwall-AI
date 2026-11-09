"""HTTP side: builds each race scene in the background and serves scene.json, the satellite images and buildings.glb."""

import json
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

import numpy as np

from geo.clearing import clear_buildings
from geo.config import DATA, RACES, RETRY
from geo.pitlane import pit_lane
from geo.scene import build, client_payload
from geo.sources.cache import write_atomic

state = {"scenes": {}, "errors": {}}  # per session: client payload bytes / error message


def wait_for(cache, *names):
    """The replayer downloads a race file by file: wait until the ones we need are complete (they appear by atomic rename)."""
    while not all((cache / n).exists() for n in names):
        time.sleep(5)


def worker():
    """Build each race scene in background if scene.json is missing (atomic write); failed ones are retried until they work."""
    todo = list(RACES)
    while todo:
        for session in list(todo):
            cache = DATA / session
            f = cache / "scene.json"
            try:
                wait_for(cache, "session.json")  # written by the replayer
                if not f.exists():
                    print(f"[{session}] building the scene…", flush=True)
                    write_atomic(f, json.dumps(build(cache)))
                scene = json.loads(f.read_text())
                if "pitLane" not in scene["circuit"]:  # also for scenes cached before the pit lane was learned
                    wait_for(cache, "pit.jsonl.gz", "laps.jsonl.gz", "location.jsonl.gz")
                    scene["circuit"]["pitLane"] = pit_lane(cache, np.array(scene["circuit"]["outline"], float))
                    write_atomic(f, json.dumps(scene))
                if scene.get("geo") and not scene["geo"].get("cleared"):  # buildings on the asphalt or in the pit lane are dropped, once
                    before = len(scene["geo"]["buildings"])
                    scene["geo"]["buildings"] = clear_buildings(scene)
                    print(
                        f"[{session}] {before - len(scene['geo']['buildings'])} of {before} buildings were on the road: removed", flush=True
                    )
                    scene["geo"]["cleared"] = True
                    (cache / "buildings.glb").unlink(missing_ok=True)  # rebuilt from the cleaned list
                    write_atomic(f, json.dumps(scene))
                state["scenes"][session] = client_payload(scene, cache)
                state["errors"].pop(session, None)
                todo.remove(session)
                print(f"[{session}] scene ready ({len(state['scenes'][session]) // 1024} KB)", flush=True)
            except Exception as e:
                state["errors"][session] = repr(e)
                print(f"[{session}] scene unavailable, retry in {RETRY} s: {e!r}", flush=True)
        if todo:
            time.sleep(RETRY)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        session = parse_qs(url.query).get("session", [RACES[0]])[0]
        if url.path == "/health":
            return self.reply(200, b"ok", "text/plain")
        if session not in RACES:
            return self.reply(404, b"unknown session", "text/plain")
        if url.path == "/scene.json":
            if session in state["scenes"]:
                return self.reply(200, state["scenes"][session], "application/json")
            err = state["errors"].get(session)
            return self.reply(404 if err else 503, json.dumps({"error": err or "building"}).encode(), "application/json")
        assets = {"/satellite.jpg": "image/jpeg", "/satellite-low.jpg": "image/jpeg", "/buildings.glb": "model/gltf-binary"}
        file = DATA / session / url.path[1:]
        if url.path in assets and file.exists():
            return self.reply(200, file.read_bytes(), assets[url.path])
        self.reply(404, b"not found", "text/plain")

    def reply(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass
