"""Geo: builds the georeferenced 3D scene of the circuit and serves it over HTTP.

Role in the architecture: a side service (no Kafka) used by the web UI through the gateway.
It reads the session metadata cached by the replayer (DATA_DIR/<session>/session.json) and
applies Cache-Aside on the same folder: the scene is built once, then served from disk.

1. Track outline, corners and pit loss from MultiViewer (same coordinates as OpenF1 telemetry).
2. Georeferencing: FFT coarse search + ICP + Umeyama align the F1 outline to the OpenStreetMap
   `highway=raceway` ways.
3. Buildings, woods, water (OSM), elevation (Terrarium) and satellite imagery (Esri), all
   converted to F1 coordinates.

Endpoints: GET /health, /scene.json (503 while building), /satellite.jpg, /satellite-low.jpg, /buildings.glb.
"""
import gzip, io, json, math, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from pathlib import Path

import httpx
import numpy as np
from PIL import Image

DATA = Path(os.getenv("DATA_DIR", "/data"))
RACES = [x.strip() for x in os.getenv("RACES", "9523,9590,9515").split(",") if x.strip()]
UA = {"User-Agent": "pitwall-tap-unict/1.0 (progetto universitario)"}
OVERPASS = ["https://maps.mail.ru/osm/tools/overpass/api/interpreter", "https://overpass-api.de/api/interpreter",
            "https://overpass.private.coffee/api/interpreter"]
MARGIN = 800      # metres of context around the track
SAT_ZOOM = 17     # ~1 m/pixel
ELEV = 2          # terrain height exaggeration; sent to the client so both use the same value
GRID = 96         # terrain grid resolution
ATTRIBUTION = "Tracciato © MultiViewer · mappa © OpenStreetMap contributors · rilievo Mapzen Terrarium · satellite © Esri, Maxar, Earthstar Geographics"

state = {"scenes": {}, "errors": {}}  # per session: client payload bytes / error message


# ---------- geometry ----------
def umeyama(src, dst, scale=None, lim=(0.09, 0.11)):
    """Estimate the similarity (s, R, t) minimizing |s R src + t - dst|² (Umeyama 1991).

    The scale is clamped to `lim`: with partial correspondences ICP tends to shrink the track.

    Args:
        src: (N, 2) source points.
        dst: (N, 2) corresponding destination points.
        scale: Fixed scale; if given only R and t are estimated.
        lim: (min, max) bounds for the estimated scale.

    Returns:
        A tuple (s, R, t): scale, 2x2 rotation matrix and translation vector.
    """
    ms, md = src.mean(0), dst.mean(0)
    a, b = src - ms, dst - md
    U, S, Vt = np.linalg.svd(b.T @ a / len(src))
    D = np.diag([1, np.sign(np.linalg.det(U @ Vt))])
    R = U @ D @ Vt
    s = scale if scale else float(np.clip(np.trace(np.diag(S) @ D) / a.var(0).sum(), *lim))
    return s, R, md - s * R @ ms


def nearest(p, q):
    """Find, for every point of p, the nearest point of q.

    Brute force in blocks of 256 rows to bound memory.

    Args:
        p: (N, 2) query points.
        q: (M, 2) reference points.

    Returns:
        A tuple (idx, dist): index into q and Euclidean distance, both of length N.
    """
    idx, dist = np.empty(len(p), int), np.empty(len(p))
    for i in range(0, len(p), 256):
        d = ((p[i:i + 256, None, :] - q[None, :, :]) ** 2).sum(-1)
        idx[i:i + 256] = d.argmin(1)
        dist[i:i + 256] = np.sqrt(d.min(1))
    return idx, dist


def rot(deg):
    """Build a 2D rotation matrix.

    Args:
        deg: Counter-clockwise angle in degrees.

    Returns:
        The 2x2 rotation matrix.
    """
    a = math.radians(deg)
    return np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])


def coarse(src, dst, s0, sigma=3.0):
    """Global search for the initial alignment, used to seed ICP.

    ICP only converges locally, so for every rotation (7.5° steps) and mirroring an FFT
    cross-correlation between the rasterized F1 track and the blurred OSM raceways gives the
    best translation in one shot.

    Args:
        src: (N, 2) F1 outline.
        dst: (M, 2) densified OSM raceway points in local metres.
        s0: Initial scale (metres per F1 unit).
        sigma: Gaussian blur radius in grid cells.

    Returns:
        Candidates (score, R, t, m) sorted by decreasing score, where m is the mirror vector.
    """
    lo = dst.min(0) - 300
    span = np.ptp(src, 0).max() * s0
    res = max(4.0, (np.ptp(dst, 0).max() + 600 + span) / 1024)  # grid of at most ~1024 px
    H, W = (np.ceil((dst.max(0) + 300 - lo) / res) + span / res).astype(int)[::-1]
    occ = np.zeros((H, W))
    px = ((dst - lo) / res).astype(int)
    occ[px[:, 1], px[:, 0]] = 1
    gy, gx = np.fft.fftfreq(H)[:, None] * H, np.fft.fftfreq(W)[None, :] * W
    kernel = np.exp(-(gx ** 2 + gy ** 2) / (2 * sigma ** 2))
    F = np.fft.rfft2(occ) * np.fft.rfft2(kernel)  # "closeness to OSM raceways" field
    out = []
    for mirror in (1, -1):
        m = np.array([1, mirror])
        for deg in np.arange(0, 360, 7.5):
            R = rot(deg)
            q = s0 * (src * m) @ R.T
            c = q.mean(0)
            pts = np.unique(np.round((q - c) / res).astype(int), axis=0)
            S = np.zeros((H, W))
            S[pts[:, 1] % H, pts[:, 0] % W] = 1
            C = np.fft.irfft2(F * np.conj(np.fft.rfft2(S)), s=(H, W))
            k = C.argmax()
            ty, tx = divmod(k, W)
            t = lo + np.array([tx, ty]) * res - c
            out.append((C.flat[k] / len(pts), R, t, m))
    return sorted(out, key=lambda o: -o[0])


def icp(src, dst, s0=0.1, iters=30):
    """Georeference the F1 outline: FFT coarse search, then trimmed ICP on the 3 best candidates.

    `dst` may contain other tracks (e.g. an oval), so the worst 20% of correspondences are
    ignored at every iteration. The scale is fixed to `s0` for the first half of the
    iterations and estimated afterwards.

    Args:
        src: (N, 2) F1 outline.
        dst: (M, 2) densified OSM raceway points in local metres.
        s0: Initial scale (metres per F1 unit).
        iters: ICP iterations per candidate.

    Returns:
        A tuple (err, s, R, t, m) for the best candidate, where err is the median distance in metres.
    """
    best = None
    sub = src[:: max(1, len(src) // 300)]
    for _, R, t, m in coarse(src, dst, s0)[:3]:
        s = s0
        for k in range(iters):
            j, d = nearest(s * (sub * m) @ R.T + t, dst)
            keep = d <= np.quantile(d, 0.8)
            s, R, t = umeyama((sub * m)[keep], dst[j[keep]], scale=s0 if k < iters // 2 else None)
        err = float(np.median(nearest(s * (src * m) @ R.T + t, dst)[1]))
        if best is None or err < best[0]:
            best = (err, s, R, t, m)
    return best


class Frame:
    """Coordinate conversions: F1 units <-> local metres <-> lat/lon.

    Uses an equirectangular projection around (lat0, lon0). The F1 -> metres transform is
    mirrored (m), scaled (s), rotated (R) and translated (t); these are set after ICP.

    Args:
        lat0: Latitude of the projection origin.
        lon0: Longitude of the projection origin.
    """

    def __init__(self, lat0, lon0):
        """Initialize the projection around (lat0, lon0).

        Args:
            lat0: Latitude of the projection origin.
            lon0: Longitude of the projection origin.
        """
        self.lat0, self.lon0 = lat0, lon0
        self.kx, self.ky = 111320 * math.cos(math.radians(lat0)), 110540
        self.s = self.R = self.t = self.m = None

    def ll2m(self, lat, lon):
        """Convert lat/lon to local metres.

        Args:
            lat: Latitude(s).
            lon: Longitude(s).

        Returns:
            Array of (x east, y north) metres.
        """
        return np.stack([(np.asarray(lon) - self.lon0) * self.kx, (np.asarray(lat) - self.lat0) * self.ky], -1)

    def m2ll(self, p):
        """Convert local metres to lat/lon.

        Args:
            p: Array of (x, y) metres.

        Returns:
            A tuple (lat, lon) of arrays.
        """
        return p[..., 1] / self.ky + self.lat0, p[..., 0] / self.kx + self.lon0

    def f2m(self, f):
        """Convert F1 coordinates to local metres (mirror, scale, rotate, translate).

        Args:
            f: Array of (x, y) F1 coordinates.

        Returns:
            Array of (x, y) metres.
        """
        return self.s * (np.asarray(f, float) * self.m) @ self.R.T + self.t

    def m2f(self, p):
        """Convert local metres to F1 coordinates (inverse of `f2m`).

        Args:
            p: Array of (x, y) metres.

        Returns:
            Array of (x, y) F1 coordinates.
        """
        return ((np.asarray(p) - self.t) @ self.R / self.s) * self.m


def densify(line, step=5.0):
    """Resample a polyline so consecutive points are at most `step` apart.

    Args:
        line: (N, 2) polyline.
        step: Maximum spacing, in the polyline's units.

    Returns:
        The densified (M, 2) polyline, including the original vertices.
    """
    out = [line[0]]
    for a, b in zip(line[:-1], line[1:]):
        n = max(1, int(np.linalg.norm(b - a) // step))
        out += [a + (b - a) * k / n for k in range(1, n + 1)]
    return np.array(out)


# ---------- download ----------
def get(url, **kw):
    """HTTP GET with 3 attempts and linear backoff.

    Args:
        url: URL to fetch.
        **kw: Extra arguments for httpx.get (e.g. params).

    Returns:
        The successful (HTTP 200) response.

    Raises:
        RuntimeError: If all attempts fail.
    """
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
    """Run an Overpass QL query, caching the elements on disk.

    Public Overpass servers often answer 504, so several mirrors are tried for up to 3 rounds.

    Args:
        query: Overpass QL body (without the `[out:json]` header).
        cache: Session cache directory.
        name: Cache file suffix (osm_<name>.json).

    Returns:
        The list of OSM elements.

    Raises:
        RuntimeError: If no mirror answers.
    """
    f = cache / f"osm_{name}.json"
    if f.exists():
        return json.loads(f.read_text())
    for round_ in range(3):
        for url in OVERPASS:
            try:
                r = httpx.post(url, data={"data": f"[out:json][timeout:90];{query}"}, headers=UA, timeout=120)
                if r.status_code == 200 and r.text.startswith("{"):
                    f.write_text(json.dumps(els := r.json()["elements"]))
                    return els
                print(f"overpass {url.split('/')[2]}: HTTP {r.status_code}", flush=True)
            except httpx.HTTPError as e:
                print(f"overpass {url.split('/')[2]}: {e!r}", flush=True)
        time.sleep(15 * (round_ + 1))
    raise RuntimeError("Overpass unreachable")


def tiles(lat_s, lat_n, lon_w, lon_e, z):
    """Compute the Web Mercator (slippy map) tiles covering a bounding box.

    Args:
        lat_s: South latitude.
        lat_n: North latitude.
        lon_w: West longitude.
        lon_e: East longitude.
        z: Zoom level.

    Returns:
        A tuple (tx, ty, xs, ys): functions mapping lon/lat to fractional tile coordinates,
        and the ranges of tile x and y indices.
    """
    n = 2 ** z
    tx = lambda lon: (lon + 180) / 360 * n
    ty = lambda lat: (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return tx, ty, range(int(tx(lon_w)), int(tx(lon_e)) + 1), range(int(ty(lat_n)), int(ty(lat_s)) + 1)


def terrarium(img):
    """Decode a Terrarium elevation image: height = R*256 + G + B/256 - 32768.

    Args:
        img: PIL image of Terrarium tiles.

    Returns:
        A 2D float array of elevations in metres.
    """
    a = np.asarray(img.convert("RGB"), float)
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768


# ---------- scene construction ----------
def build(cache: Path):
    """Build the full scene for the current session.

    Georeferencing is best-effort: if it fails the scene still contains the circuit and the
    UI uses its fallback rendering.

    Args:
        cache: Session cache directory.

    Returns:
        The scene dict: `circuit` (outline, corners, pit loss, lap length, race laps) and,
        when available, `geo`.
    """
    session = json.loads((cache / "session.json").read_text())
    key, year = session["circuit_key"], session["year"]
    cache.mkdir(parents=True, exist_ok=True)
    mv = get(f"https://api.multiviewer.app/api/v1/circuits/{key}/{year}").json()
    outline = np.array([mv["x"], mv["y"]], float).T
    corners = [{"number": c["number"], "x": c["trackPosition"]["x"], "y": c["trackPosition"]["y"], "angle": c["angle"]} for c in mv["corners"]]
    circuit = {"name": f"{mv['meetingName']} · {mv['circuitName']}", "key": key, "rotation": mv["rotation"],
               "outline": outline.round().astype(int).tolist(), "corners": corners,
               "pitLoss": {k: float(v) for k, v in mv["pitLoss"].items()}}
    seg = np.linalg.norm(np.diff(outline, axis=0), axis=1).sum()
    circuit["lapMeters"] = round(seg * 0.1)  # estimate, refined after alignment
    scene = {"circuit": circuit}
    try:
        scene["geo"] = georef(session, outline, circuit, cache)
    except Exception as e:
        print(f"geo unavailable: {e!r}", flush=True)
    circuit["raceLaps"] = race_laps(cache, circuit["lapMeters"])
    return scene


def race_laps(cache: Path, lap_meters: float) -> int:
    """Number of race laps: from the replayed race's lap data when cached, else the 305 km rule.

    The data wins because the rule has exceptions (Monaco runs 78 laps, about 260 km).

    Args:
        cache: Session cache directory (laps.jsonl.gz is written by the replayer).
        lap_meters: Track length in meters.

    Returns:
        The number of laps.
    """
    laps = cache / "laps.jsonl.gz"
    if laps.exists():
        with gzip.open(laps, "rt") as f:
            return max((json.loads(line).get("lap_number") or 0) for line in f)
    # 0.1-lap tolerance: the MultiViewer polyline cuts corners and is ~1% shorter than the real track
    return math.ceil(305_000 / lap_meters - 0.1)


def georef(session, outline, circuit, cache):
    """Georeference the circuit and collect its surroundings in F1 coordinates.

    Aligns the outline to OSM raceways, names corners from named OSM track segments, then
    downloads buildings, woods, water, elevation and satellite imagery for a box around the
    track. Updates `circuit["lapMeters"]` and corner names in place.

    Args:
        session: OpenF1 session metadata.
        outline: (N, 2) MultiViewer outline in F1 coordinates.
        circuit: Circuit dict, updated in place.
        cache: Session cache directory.

    Returns:
        The `geo` dict: origin, scale, alignment error, east/north directions, terrain grid
        with satellite UVs, buildings, woods, water and attribution.

    Raises:
        RuntimeError: If the alignment error exceeds 25 m or a download fails.
    """
    place = get("https://nominatim.openstreetmap.org/search",
                params={"q": f"{session['location']}, {session['country_name']}", "format": "json", "limit": 1}).json()[0]
    lat0, lon0 = float(place["lat"]), float(place["lon"])
    ways = overpass(f'way["highway"="raceway"](around:8000,{lat0},{lon0});out geom;', cache, "raceway")
    fr = Frame(lat0, lon0)
    lines = [(w.get("tags", {}).get("name"), fr.ll2m([g["lat"] for g in w["geometry"]], [g["lon"] for g in w["geometry"]])) for w in ways]
    race = np.concatenate([densify(l, 2.0) for _, l in lines])
    err, fr.s, fr.R, fr.t, fr.m = icp(outline, race)
    print(f"alignment on raceways: median error {err:.1f} m, scale {fr.s:.4f} m/unit", flush=True)
    if err > 15:
        # Street circuits (e.g. Monaco) are only partly tagged as raceway in OSM: the rest are public
        # roads. Align on raceways + roads, then accept only if the raceway segments independently
        # land on the aligned track (a dense road grid alone could match a wrong placement).
        c_lat, c_lon = fr.m2ll(race.mean(0))
        roads = overpass('way["highway"~"^(trunk|primary|secondary|tertiary|unclassified|residential|living_street|service)$"]'
                         f'(around:1800,{float(c_lat)},{float(c_lon)});out geom;', cache, "roads")
        road_pts = [densify(fr.ll2m([g["lat"] for g in w["geometry"]], [g["lon"] for g in w["geometry"]]), 2.0) for w in roads]
        err, fr.s, fr.R, fr.t, fr.m = icp(outline, np.concatenate([race, *road_pts]))
        check = float(np.median(nearest(race, densify(fr.f2m(outline), 2.0))[1]))
        print(f"alignment on raceways + {len(roads)} roads: median error {err:.1f} m, raceway check {check:.1f} m", flush=True)
        if check > 15:
            err = max(err, check)
    if err > 25:
        raise RuntimeError(f"unreliable alignment ({err:.0f} m)")
    circuit["lapMeters"] = round(np.linalg.norm(np.diff(fr.f2m(outline), axis=0), axis=1).sum())

    # corner names: named OSM segments lying on the GP layout (not the oval, straights or pit lane)
    track_m = densify(fr.f2m(outline))
    straight = ("rettifilo di", "rettilineo", "straight", "pit lane", "corsia box")
    on_track = [(n, l) for n, l in lines if n and not any(w in n.lower() for w in straight) and np.median(nearest(l, track_m)[1]) < 15]
    for c in circuit["corners"]:
        p = fr.f2m([[c["x"], c["y"]]])
        best = min(((nearest(p, densify(l))[1][0], n) for n, l in on_track), default=(1e9, None))
        if best[0] < 60:
            c["name"] = best[1]

    # working box in F1 coordinates (the terrain grid is aligned to the track, not to north)
    f_lo, f_hi = outline.min(0) - MARGIN / fr.s, outline.max(0) + MARGIN / fr.s
    fx, fy = np.linspace(f_lo[0], f_hi[0], GRID), np.linspace(f_lo[1], f_hi[1], GRID)
    lat_c, lon_c = fr.m2ll(fr.f2m([[x, y] for x in (fx[0], fx[-1]) for y in (fy[0], fy[-1])]))
    lat_s, lat_n, lon_w, lon_e = lat_c.min(), lat_c.max(), lon_c.min(), lon_c.max()
    bbox = f"({lat_s},{lon_w},{lat_n},{lon_e})"
    els = overpass(f'(way["building"]{bbox};way["natural"="wood"]{bbox};way["landuse"="forest"]{bbox};way["natural"="water"]{bbox};);out geom;', cache, "features")
    to_f = lambda w: fr.m2f(fr.ll2m([g["lat"] for g in w["geometry"]], [g["lon"] for g in w["geometry"]])).round().astype(int)[:-1].tolist()
    buildings, woods, water = [], [], []
    for w in els:
        t = w.get("tags", {})
        if len(w.get("geometry", [])) < 4:
            continue
        if "building" in t:
            buildings.append({"pts": to_f(w), "h": height(t), "kind": t["building"]})
        elif t.get("natural") == "water":
            water.append(to_f(w))
        else:
            woods.append(to_f(w))

    # terrain grid (F1 coordinates) + UVs on the satellite image
    gx, gy = np.meshgrid(fx, fy)
    glat, glon = fr.m2ll(fr.f2m(np.stack([gx.ravel(), gy.ravel()], -1)))
    heights = sample_tiles(lat_s, lat_n, lon_w, lon_e, glat, glon, 14,
                           "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png", terrarium, cache)[0]
    heights -= heights.min()
    _, uv, sat = sample_tiles(lat_s, lat_n, lon_w, lon_e, glat, glon, SAT_ZOOM,
                              "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", None, cache)
    sat.thumbnail((4096, 4096))
    sat.convert("RGB").save(cache / "satellite.jpg", quality=85)
    # geographic east/north in the F1 frame (for the sun): inverse of rotation + mirroring only
    east, north = ((np.array([[1.0, 0], [0, 1.0]]) @ fr.R) * fr.m).round(5).tolist()
    return {"lat": lat0, "lon": lon0, "scale": round(float(fr.s), 5), "alignError": round(err, 1), "east": east, "north": north,
            "terrain": {"minX": float(fx[0]), "maxX": float(fx[-1]), "minY": float(fy[0]), "maxY": float(fy[-1]),
                        "cols": GRID, "rows": GRID, "heights": heights.round(1).tolist(), "uvs": uv.round(5).ravel().tolist()},
            "satellite": "/api/satellite.jpg", "buildings": buildings, "woods": woods, "water": water, "attribution": ATTRIBUTION}


def height(t):
    """Estimate a building's height from its OSM tags.

    Uses `height`, then `building:levels` x 3.2 m, then a default per building type.

    Args:
        t: OSM tags of the building.

    Returns:
        The height in metres.
    """
    try:
        return float(str(t["height"]).split()[0])
    except (KeyError, ValueError):
        pass
    try:
        return float(t["building:levels"]) * 3.2
    except (KeyError, ValueError):
        return {"grandstand": 12, "house": 7, "garage": 3, "shed": 3, "apartments": 15, "industrial": 10}.get(t.get("building"), 8)


def tile(url, z, x, y, cache: Path):
    """Load one map tile, downloading it into the cache on first use.

    Args:
        url: Tile URL template with {z}, {x}, {y} placeholders.
        z: Zoom level.
        x: Tile x index.
        y: Tile y index.
        cache: Session cache directory.

    Returns:
        The tile as an RGB PIL image.
    """
    f = cache / "tiles" / f"{url.split('/')[2].split('.')[0]}_{z}_{x}_{y}"
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(get(url.format(z=z, x=x, y=y)).content)
    return Image.open(io.BytesIO(f.read_bytes())).convert("RGB")


def sample_tiles(lat_s, lat_n, lon_w, lon_e, glat, glon, z, url, decode, cache: Path):
    """Stitch the tiles covering the box and sample or project the grid points onto them.

    Args:
        lat_s: South latitude.
        lat_n: North latitude.
        lon_w: West longitude.
        lon_e: East longitude.
        glat: Latitudes of the grid points.
        glon: Longitudes of the grid points.
        z: Zoom level.
        url: Tile URL template.
        decode: Function turning the mosaic into a value array (e.g. `terrarium`), or None
            for imagery.
        cache: Session cache directory.

    Returns:
        With `decode`: (values at the grid points, None, None). Without: (None, UVs, cropped
        image), with UVs in 0..1 and v pointing up as in three.js.
    """
    tx, ty, xs, ys = tiles(lat_s, lat_n, lon_w, lon_e, z)
    mosaic = Image.new("RGB", (256 * len(xs), 256 * len(ys)))
    for i, x in enumerate(xs):
        for j, y in enumerate(ys):
            mosaic.paste(tile(url, z, x, y, cache), (256 * i, 256 * j))
    px = (np.array([tx(l) for l in glon]) - xs[0]) * 256
    py = (np.array([ty(l) for l in glat]) - ys[0]) * 256
    if decode:
        a = decode(mosaic)
        return a[np.clip(py.astype(int), 0, a.shape[0] - 1), np.clip(px.astype(int), 0, a.shape[1] - 1)], None, None
    x0, x1, y0, y1 = px.min(), px.max(), py.min(), py.max()
    crop = mosaic.crop((int(x0), int(y0), int(math.ceil(x1)), int(math.ceil(y1))))
    uv = np.stack([(px - int(x0)) / crop.width, 1 - (py - int(y0)) / crop.height], -1)
    return None, uv, crop


# ---------- HTTP service ----------
def height_at(terrain: dict, x, y):
    """Bilinear terrain height (meters, exaggerated by ELEV) at F1 coordinates.

    Mirrors the client's sampler so server-built geometry sits exactly on the client terrain.

    Args:
        terrain: The scene's terrain grid (bounds, cols, rows, row-major heights).
        x: F1 x coordinate(s).
        y: F1 y coordinate(s).

    Returns:
        Height(s) in meters.
    """
    h = np.asarray(terrain["heights"], float).reshape(terrain["rows"], terrain["cols"])
    fx = np.clip((np.asarray(x, float) - terrain["minX"]) / (terrain["maxX"] - terrain["minX"]), 0, 1) * (terrain["cols"] - 1)
    fy = np.clip((np.asarray(y, float) - terrain["minY"]) / (terrain["maxY"] - terrain["minY"]), 0, 1) * (terrain["rows"] - 1)
    i, j = np.minimum(fx.astype(int), terrain["cols"] - 2), np.minimum(fy.astype(int), terrain["rows"] - 2)
    u, v = fx - i, fy - j
    return ((h[j, i] * (1 - u) + h[j, i + 1] * u) * (1 - v) + (h[j + 1, i] * (1 - u) + h[j + 1, i + 1] * u) * v) * ELEV


def buildings_glb(geo: dict) -> bytes:
    """Extrude and triangulate all OSM buildings into a single binary glTF mesh.

    Done on the server so the browser only uploads ready-made geometry to the GPU instead of
    triangulating thousands of footprints (about 2 s of main-thread work on a laptop).
    Vertices are in three.js world coordinates: (x·S, height, -y·S). No normals are stored:
    the client uses flat shading, which derives face normals in the shader (smaller file).

    Args:
        geo: The scene's `geo` section (scale, terrain, buildings).

    Returns:
        GLB bytes containing one mesh node named "buildings".
    """
    import shapely
    import trimesh

    s, parts = geo["scale"], []
    to_world = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], float)  # (x, y, z) -> (x, z, -y)
    for b in geo["buildings"]:
        if len(b["pts"]) < 3:
            continue
        poly = shapely.make_valid(shapely.Polygon(np.asarray(b["pts"], float) * s))
        polys = [poly] if poly.geom_type == "Polygon" else [g for g in getattr(poly, "geoms", []) if g.geom_type == "Polygon"]
        base = float(height_at(geo["terrain"], b["pts"][0][0], b["pts"][0][1])) - 0.5
        for p in polys:
            if p.area < 1:
                continue
            m = trimesh.creation.extrude_polygon(p, max(b["h"], 3.0))  # some OSM tags say height=0
            m.apply_transform(to_world)
            m.apply_translation([0, base, 0])
            parts.append(m)
    mesh = trimesh.util.concatenate(parts)
    return trimesh.Scene({"buildings": mesh}).export(file_type="glb", include_normals=False)


def tree_spots(geo: dict, limit=7000, per_m2=120.0) -> list:
    """Sample tree positions inside the OSM woods (deterministic, seeded).

    Args:
        geo: The scene's `geo` section (scale, woods).
        limit: Maximum number of trees.
        per_m2: One tree every `per_m2` square meters of bounding box.

    Returns:
        List of [x, y, scale, hue, lightness] in F1 coordinates, ready for an InstancedMesh.
    """
    import shapely

    rng, out, s = np.random.default_rng(7), [], geo["scale"]
    for pts in geo["woods"]:
        if len(pts) < 3 or len(out) >= limit:
            continue
        poly = shapely.make_valid(shapely.Polygon(pts))
        (x0, y0), (x1, y1) = np.min(pts, 0), np.max(pts, 0)
        n = min(int((x1 - x0) * (y1 - y0) * s * s / per_m2), limit - len(out))
        xs, ys = rng.uniform(x0, x1, n), rng.uniform(y0, y1, n)
        keep = shapely.contains_xy(poly, xs, ys)
        for x, y in zip(xs[keep], ys[keep]):
            out.append([round(float(x)), round(float(y)), round(float(rng.uniform(0.7, 1.3)), 2),
                        round(float(rng.uniform(0.28, 0.34)), 3), round(float(rng.uniform(0.2, 0.28)), 3)])
    return out[:limit]


def client_payload(scene: dict, cache: Path) -> bytes:
    """Prepare everything the browser needs, doing all heavy geometry work on the server.

    Creates (once, cached) buildings.glb and satellite-low.jpg, replaces the raw building and
    wood polygons with the GLB URL and the sampled tree list, and exposes ELEV so client and
    server share one value.

    Args:
        scene: The full scene as stored in scene.json.
        cache: Session cache directory.

    Returns:
        JSON bytes served at /scene.json.
    """
    geo = scene.get("geo")
    if geo:
        glb = cache / "buildings.glb"
        if not glb.exists():
            glb.write_bytes(buildings_glb(geo))
        low = cache / "satellite-low.jpg"
        if not low.exists() and (cache / "satellite.jpg").exists():
            img = Image.open(cache / "satellite.jpg")
            img.thumbnail((2048, 2048))
            img.save(low, quality=82)
        q = f"session={cache.name}&v={int(glb.stat().st_mtime)}"  # session selects the race, v busts caches
        geo = {k: v for k, v in geo.items() if k not in ("buildings", "woods")}
        geo.update(elev=ELEV, trees=tree_spots(scene["geo"]), buildingsUrl=f"/api/buildings.glb?{q}",
                   satellite=f"/api/satellite.jpg?{q}", satelliteLow=f"/api/satellite-low.jpg?{q}")
    return json.dumps({**scene, "geo": geo} if geo else scene).encode()


def worker():
    """Build every race's scene in the background (Cache-Aside) and load the client payloads.

    A scene is built only if its scene.json is missing (the replayer must have downloaded the
    race first: geo waits for session.json), written via a temporary file and an atomic rename.
    Failures are stored per session in `state["errors"]`.
    """
    for session in RACES:
        cache = DATA / session
        f = cache / "scene.json"
        try:
            while not (cache / "session.json").exists():  # the replayer downloads the race metadata
                time.sleep(5)
            if not f.exists():
                print(f"[{session}] building the scene…", flush=True)
                tmp = f.with_suffix(".tmp")
                tmp.write_text(json.dumps(build(cache)))
                tmp.rename(f)
            state["scenes"][session] = client_payload(json.loads(f.read_text()), cache)
            print(f"[{session}] scene ready ({len(state['scenes'][session]) // 1024} KB)", flush=True)
        except Exception as e:
            state["errors"][session] = repr(e)
            print(f"[{session}] scene unavailable: {e!r}", flush=True)


class Handler(BaseHTTPRequestHandler):
    """HTTP handler serving the health check, the scene and the satellite image."""

    def do_GET(self):
        """Serve /health, /scene.json?session=K (503 while building, 404 on failure) and the assets.

        `session` defaults to the first race of the playlist; `v` is only a cache-busting version.
        """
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
        """Send a complete response.

        Args:
            code: HTTP status code.
            body: Response body bytes.
            ctype: Content-Type header value.
        """
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        """Silence the default per-request logging."""
        pass


def selftest():
    """Check ICP on a synthetic track with a distractor oval, and Terrarium decoding.

    Raises:
        AssertionError: If a check fails.
    """
    # a rotated/scaled/translated synthetic track plus an unrelated "oval" must be recovered
    t = np.linspace(0, 2 * np.pi, 300, endpoint=False)
    src = np.stack([3000 * np.cos(t) + 900 * np.cos(3 * t), 2000 * np.sin(t)], -1)
    R = rot(37)
    dst = 0.1 * src @ R.T + np.array([120, -340]) + np.random.default_rng(0).normal(0, 1.5, src.shape)
    oval = np.stack([500 * np.cos(t), 150 * np.sin(t)], -1) + np.array([600, 200])
    err, s, R2, t2, m = icp(src, np.concatenate([densify(dst, 2.0), densify(oval, 2.0)]))
    assert err < 5 and abs(s - 0.1) < 0.002 and np.allclose(R2, R, atol=0.01), (err, s, R2)
    # Terrarium: (128, 0, 0) = 0 m
    assert terrarium(Image.new("RGB", (1, 1), (128, 0, 0)))[0, 0] == 0
    # client assets: terrain sampler, building GLB, tree sampling
    terrain = {"minX": 0, "maxX": 10, "minY": 0, "maxY": 10, "cols": 2, "rows": 2, "heights": [0, 10, 0, 10]}
    assert abs(float(height_at(terrain, 5, 5)) - 5 * ELEV) < 1e-9
    geo = {"scale": 0.1, "terrain": terrain, "buildings": [{"pts": [[0, 0], [200, 0], [200, 200], [0, 200]], "h": 12}],
           "woods": [[[0, 0], [1000, 0], [1000, 1000], [0, 1000]]]}
    assert buildings_glb(geo)[:4] == b"glTF"
    trees = tree_spots(geo)
    assert 0 < len(trees) <= 7000 and all(0 <= t[0] <= 1000 for t in trees) and trees == tree_spots(geo)  # deterministic
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        threading.Thread(target=worker, daemon=True).start()
        print("geo on :8000", flush=True)
        ThreadingHTTPServer(("", 8000), Handler).serve_forever()
