"""Geo: builds the georeferenced 3D scene of each circuit (OSM, terrain, satellite) and serves it over HTTP.

Side service without Kafka: reads session.json cached by the replayer in DATA_DIR/<session>/,
builds the scene once and serves it from disk. Endpoints: /health, /scene.json, /satellite*.jpg, /buildings.glb.
"""

import threading
from http.server import ThreadingHTTPServer

from geo.server import Handler, worker

if __name__ == "__main__":
    threading.Thread(target=worker, daemon=True).start()
    print("geo on :8000", flush=True)
    ThreadingHTTPServer(("", 8000), Handler).serve_forever()
