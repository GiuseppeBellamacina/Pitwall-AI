"""HTTP side: builds each race scene in the background and serves scene.json, the satellite images and buildings.glb."""

import json
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

from geo.config import DATA, RACES, RETRY
from geo.scene import build, client_payload
from geo.sources.cache import write_atomic

state = {"scenes": {}, "errors": {}}  # per session: client payload bytes / error message


def worker():
    """Build each race scene in background if scene.json is missing (atomic write); failed ones are retried until they work."""
    todo = list(RACES)
    while todo:
        for session in list(todo):
            cache = DATA / session
            f = cache / "scene.json"
            try:
                while not (cache / "session.json").exists():  # written by the replayer
                    time.sleep(5)
                if not f.exists():
                    print(f"[{session}] building the scene…", flush=True)
                    write_atomic(f, json.dumps(build(cache)))
                state["scenes"][session] = client_payload(json.loads(f.read_text()), cache)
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
