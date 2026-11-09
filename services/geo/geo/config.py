"""Settings (environment) and constants of the scene builder."""

import os
from pathlib import Path

DATA = Path(os.getenv("DATA_DIR", "/data"))


RACES = [x.strip() for x in os.getenv("RACES", "9590,9515,9523").split(",") if x.strip()]


UA = {"User-Agent": "pitwall-tap-unict/1.0 (progetto universitario)"}


OVERPASS = [
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]


MARGIN = 800  # metres of context around the track


SAT_ZOOM = 17  # ~1 m/pixel


ELEV = 2  # terrain height exaggeration; sent to the client so both use the same value


GRID = 96  # terrain grid resolution


ATTRIBUTION = "Tracciato © MultiViewer · mappa © OpenStreetMap contributors · rilievo Mapzen Terrarium · satellite © Esri, Maxar, Earthstar Geographics"


RETRY = 300  # seconds before a failed scene is built again (public map services often fail once)
