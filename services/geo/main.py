"""Geo: builds the georeferenced 3D scene of each circuit (OSM, terrain, satellite) and serves it over HTTP.

Side service without Kafka: reads session.json cached by the replayer in DATA_DIR/<session>/,
builds the scene once and serves it from disk. Endpoints: /health, /scene.json, /satellite*.jpg, /buildings.glb.
"""

import gzip
import io
import json
import math
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import numpy as np
from PIL import Image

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

state = {"scenes": {}, "errors": {}}  # per session: client payload bytes / error message


# ---------- geometry ----------
def umeyama(src, dst, scale=None, lim=(0.09, 0.11)):
    """Similarity (s, R, t) minimizing |s R src + t - dst|^2; scale clamped to `lim` because partial matches make ICP shrink the track."""
    ms, md = src.mean(0), dst.mean(0)
    a, b = src - ms, dst - md
    U, S, Vt = np.linalg.svd(b.T @ a / len(src))
    D = np.diag([1, np.sign(np.linalg.det(U @ Vt))])
    R = U @ D @ Vt
    s = scale if scale else float(np.clip(np.trace(np.diag(S) @ D) / a.var(0).sum(), *lim))
    return s, R, md - s * R @ ms


def nearest(p, q):
    """Nearest point of q for each point of p (index, distance), in blocks to bound memory."""
    idx, dist = np.empty(len(p), int), np.empty(len(p))
    for i in range(0, len(p), 256):
        d = ((p[i : i + 256, None, :] - q[None, :, :]) ** 2).sum(-1)
        idx[i : i + 256] = d.argmin(1)
        dist[i : i + 256] = np.sqrt(d.min(1))
    return idx, dist


def rot(deg):
    a = math.radians(deg)
    return np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])


def coarse(src, dst, s0, sigma=3.0):
    """Global FFT cross-correlation over rotations/mirroring to seed ICP; returns candidates (score, R, t, m) best first."""
    lo = dst.min(0) - 300
    span = np.ptp(src, 0).max() * s0
    res = max(4.0, (np.ptp(dst, 0).max() + 600 + span) / 1024)  # grid of at most ~1024 px
    H, W = (np.ceil((dst.max(0) + 300 - lo) / res) + span / res).astype(int)[::-1]
    occ = np.zeros((H, W))
    px = ((dst - lo) / res).astype(int)
    occ[px[:, 1], px[:, 0]] = 1
    gy, gx = np.fft.fftfreq(H)[:, None] * H, np.fft.fftfreq(W)[None, :] * W
    kernel = np.exp(-(gx**2 + gy**2) / (2 * sigma**2))
    F = np.fft.rfft2(occ) * np.fft.rfft2(kernel)  # closeness-to-raceways field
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
    """Trimmed ICP from the 3 best coarse candidates (worst 20% ignored, as dst may hold other tracks); returns (err, s, R, t, m)."""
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
    """F1 units <-> local metres (equirectangular around lat0/lon0) <-> lat/lon; s, R, t, m are set after ICP."""

    def __init__(self, lat0, lon0):
        self.lat0, self.lon0 = lat0, lon0
        self.kx, self.ky = 111320 * math.cos(math.radians(lat0)), 110540
        self.s = self.R = self.t = self.m = None

    def ll2m(self, lat, lon):
        return np.stack([(np.asarray(lon) - self.lon0) * self.kx, (np.asarray(lat) - self.lat0) * self.ky], -1)

    def m2ll(self, p):
        return p[..., 1] / self.ky + self.lat0, p[..., 0] / self.kx + self.lon0

    def f2m(self, f):
        """F1 -> metres: mirror, scale, rotate, translate."""
        return self.s * (np.asarray(f, float) * self.m) @ self.R.T + self.t

    def m2f(self, p):
        return ((np.asarray(p) - self.t) @ self.R / self.s) * self.m


def densify(line, step=5.0):
    out = [line[0]]
    for a, b in zip(line[:-1], line[1:], strict=True):
        n = max(1, int(np.linalg.norm(b - a) // step))
        out += [a + (b - a) * k / n for k in range(1, n + 1)]
    return np.array(out)


# ---------- download ----------
def write_atomic(path: Path, data: bytes | str):
    """tmp + rename, so a container stopped mid-write never leaves a corrupt cache file that later builds trust."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data) if isinstance(data, bytes) else tmp.write_text(data)
    tmp.replace(path)


def save_jpeg(img, path: Path, quality: int):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    write_atomic(path, buf.getvalue())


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


def tiles(lat_s, lat_n, lon_w, lon_e, z):
    """Slippy-map tile index ranges covering a bbox, plus lon/lat -> fractional tile functions."""
    n = 2**z
    tx = lambda lon: (lon + 180) / 360 * n
    ty = lambda lat: (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return tx, ty, range(int(tx(lon_w)), int(tx(lon_e)) + 1), range(int(ty(lat_n)), int(ty(lat_s)) + 1)


def terrarium(img):
    """Decode Terrarium tiles to metres: R*256 + G + B/256 - 32768."""
    a = np.asarray(img.convert("RGB"), float)
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768


# ---------- scene construction ----------
def build(cache: Path):
    session = json.loads((cache / "session.json").read_text())
    key, year = session["circuit_key"], session["year"]
    cache.mkdir(parents=True, exist_ok=True)
    mv = get(f"https://api.multiviewer.app/api/v1/circuits/{key}/{year}").json()
    outline = np.array([mv["x"], mv["y"]], float).T
    corners = [
        {"number": c["number"], "x": c["trackPosition"]["x"], "y": c["trackPosition"]["y"], "angle": c["angle"]} for c in mv["corners"]
    ]
    circuit = {
        "name": f"{mv['meetingName']} · {mv['circuitName']}",
        "key": key,
        "rotation": mv["rotation"],
        "outline": outline.round().astype(int).tolist(),
        "corners": corners,
        "pitLoss": {k: float(v) for k, v in mv["pitLoss"].items()},
    }
    seg = np.linalg.norm(np.diff(outline, axis=0), axis=1).sum()
    circuit["lapMeters"] = round(seg * 0.1)  # estimate until aligned
    scene = {"circuit": circuit}
    try:
        scene["geo"] = georef(session, outline, circuit, cache)
    except Exception as e:
        print(f"geo unavailable: {e!r}", flush=True)
    circuit["raceLaps"] = race_laps(cache, circuit["lapMeters"])
    return scene


def race_laps(cache: Path, lap_meters: float) -> int:
    """Race laps from cached lap data, else the 305 km rule (Monaco is an exception, hence data first)."""
    laps = cache / "laps.jsonl.gz"
    if laps.exists():
        with gzip.open(laps, "rt") as f:
            return max((json.loads(line).get("lap_number") or 0) for line in f)
    # 0.1-lap tolerance: the MultiViewer polyline is ~1% shorter than the real track
    return math.ceil(305_000 / lap_meters - 0.1)


def way_m(fr, way):
    """Local metres of an OSM way geometry."""
    return fr.ll2m([g["lat"] for g in way["geometry"]], [g["lon"] for g in way["geometry"]])


def georef(session, outline, circuit, cache):
    """Align the outline to OSM, name corners, fetch buildings/woods/water/terrain/satellite in F1 coordinates."""
    place = get(
        "https://nominatim.openstreetmap.org/search",
        params={"q": f"{session['location']}, {session['country_name']}", "format": "json", "limit": 1},
    ).json()[0]
    lat0, lon0 = float(place["lat"]), float(place["lon"])
    ways = overpass(f'way["highway"="raceway"](around:8000,{lat0},{lon0});out geom;', cache, "raceway")
    fr = Frame(lat0, lon0)
    lines = [(w.get("tags", {}).get("name"), way_m(fr, w)) for w in ways]
    race = np.concatenate([densify(line, 2.0) for _, line in lines])
    err, fr.s, fr.R, fr.t, fr.m = icp(outline, race)
    print(f"alignment on raceways: median error {err:.1f} m, scale {fr.s:.4f} m/unit", flush=True)
    if err > 15:
        # street circuits (Monaco) are only partly tagged raceway: retry with roads, then require the raceways to land on the track
        c_lat, c_lon = fr.m2ll(race.mean(0))
        roads = overpass(
            'way["highway"~"^(trunk|primary|secondary|tertiary|unclassified|residential|living_street|service)$"]'
            f"(around:1800,{float(c_lat)},{float(c_lon)});out geom;",
            cache,
            "roads",
        )
        road_pts = [densify(way_m(fr, w), 2.0) for w in roads]
        err, fr.s, fr.R, fr.t, fr.m = icp(outline, np.concatenate([race, *road_pts]))
        check = float(np.median(nearest(race, densify(fr.f2m(outline), 2.0))[1]))
        print(f"alignment on raceways + {len(roads)} roads: median error {err:.1f} m, raceway check {check:.1f} m", flush=True)
        if check > 15:
            err = max(err, check)
    if err > 25:
        raise RuntimeError(f"unreliable alignment ({err:.0f} m)")
    circuit["lapMeters"] = round(np.linalg.norm(np.diff(fr.f2m(outline), axis=0), axis=1).sum())

    # corner names from named OSM segments on the GP layout (not ovals, straights, pit lane)
    track_m = densify(fr.f2m(outline))
    straight = ("rettifilo di", "rettilineo", "straight", "pit lane", "corsia box")
    on_track = [
        (n, line) for n, line in lines if n and not any(w in n.lower() for w in straight) and np.median(nearest(line, track_m)[1]) < 15
    ]
    for c in circuit["corners"]:
        p = fr.f2m([[c["x"], c["y"]]])
        best = min(((nearest(p, densify(line))[1][0], n) for n, line in on_track), default=(1e9, None))
        if best[0] < 60:
            c["name"] = best[1]

    # the terrain grid is aligned to the track, not to north
    f_lo, f_hi = outline.min(0) - MARGIN / fr.s, outline.max(0) + MARGIN / fr.s
    fx, fy = np.linspace(f_lo[0], f_hi[0], GRID), np.linspace(f_lo[1], f_hi[1], GRID)
    lat_c, lon_c = fr.m2ll(fr.f2m([[x, y] for x in (fx[0], fx[-1]) for y in (fy[0], fy[-1])]))
    lat_s, lat_n, lon_w, lon_e = lat_c.min(), lat_c.max(), lon_c.min(), lon_c.max()
    bbox = f"({lat_s},{lon_w},{lat_n},{lon_e})"
    els = overpass(
        f'(way["building"]{bbox};way["natural"="wood"]{bbox};way["landuse"="forest"]{bbox};way["natural"="water"]{bbox};);out geom;',
        cache,
        "features",
    )
    to_f = lambda w: fr.m2f(way_m(fr, w)).round().astype(int)[:-1].tolist()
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

    gx, gy = np.meshgrid(fx, fy)
    glat, glon = fr.m2ll(fr.f2m(np.stack([gx.ravel(), gy.ravel()], -1)))
    heights = sample_tiles(
        lat_s,
        lat_n,
        lon_w,
        lon_e,
        glat,
        glon,
        14,
        "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png",
        terrarium,
        cache,
    )[0]
    heights -= heights.min()
    _, uv, sat = sample_tiles(
        lat_s,
        lat_n,
        lon_w,
        lon_e,
        glat,
        glon,
        SAT_ZOOM,
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        None,
        cache,
    )
    sat.thumbnail((4096, 4096))
    save_jpeg(sat.convert("RGB"), cache / "satellite.jpg", 85)
    # east/north in the F1 frame (for the sun)
    east, north = (fr.R * fr.m).round(5).tolist()
    return {
        "lat": lat0,
        "lon": lon0,
        "scale": round(float(fr.s), 5),
        "alignError": round(err, 1),
        "east": east,
        "north": north,
        "terrain": {
            "minX": float(fx[0]),
            "maxX": float(fx[-1]),
            "minY": float(fy[0]),
            "maxY": float(fy[-1]),
            "cols": GRID,
            "rows": GRID,
            "heights": heights.round(1).tolist(),
            "uvs": uv.round(5).ravel().tolist(),
        },
        "satellite": "/api/satellite.jpg",
        "buildings": buildings,
        "woods": woods,
        "water": water,
        "attribution": ATTRIBUTION,
    }


def height(t):
    """Building height from OSM tags: height, then levels x 3.2 m, then a default per type."""
    try:
        return float(str(t["height"]).split()[0])
    except (KeyError, ValueError):
        pass
    try:
        return float(t["building:levels"]) * 3.2
    except (KeyError, ValueError):
        return {"grandstand": 12, "house": 7, "garage": 3, "shed": 3, "apartments": 15, "industrial": 10}.get(t.get("building"), 8)


def tile(url, z, x, y, cache: Path):
    f = cache / "tiles" / f"{url.split('/')[2].split('.')[0]}_{z}_{x}_{y}"
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(f, get(url.format(z=z, x=x, y=y)).content)
    return Image.open(io.BytesIO(f.read_bytes())).convert("RGB")


def sample_tiles(lat_s, lat_n, lon_w, lon_e, glat, glon, z, url, decode, cache: Path):
    """Stitch tiles over the bbox; sample decoded values at the grid points, or return satellite UVs (v up, as three.js) and crop."""
    tx, ty, xs, ys = tiles(lat_s, lat_n, lon_w, lon_e, z)
    mosaic = Image.new("RGB", (256 * len(xs), 256 * len(ys)))
    for i, x in enumerate(xs):
        for j, y in enumerate(ys):
            mosaic.paste(tile(url, z, x, y, cache), (256 * i, 256 * j))
    px = (np.array([tx(g) for g in glon]) - xs[0]) * 256
    py = (np.array([ty(g) for g in glat]) - ys[0]) * 256
    if decode:
        a = decode(mosaic)
        return a[np.clip(py.astype(int), 0, a.shape[0] - 1), np.clip(px.astype(int), 0, a.shape[1] - 1)], None, None
    x0, x1, y0, y1 = px.min(), px.max(), py.min(), py.max()
    crop = mosaic.crop((int(x0), int(y0), int(math.ceil(x1)), int(math.ceil(y1))))
    uv = np.stack([(px - int(x0)) / crop.width, 1 - (py - int(y0)) / crop.height], -1)
    return None, uv, crop


# ---------- HTTP service ----------
def height_at(terrain: dict, x, y):
    """Exaggerated terrain height at F1 coordinates; mirrors the client sampler so server geometry sits on the client mesh."""
    h = np.asarray(terrain["heights"], float).reshape(terrain["rows"], terrain["cols"])
    fx = np.clip((np.asarray(x, float) - terrain["minX"]) / (terrain["maxX"] - terrain["minX"]), 0, 1) * (terrain["cols"] - 1)
    fy = np.clip((np.asarray(y, float) - terrain["minY"]) / (terrain["maxY"] - terrain["minY"]), 0, 1) * (terrain["rows"] - 1)
    i, j = np.minimum(fx.astype(int), terrain["cols"] - 2), np.minimum(fy.astype(int), terrain["rows"] - 2)
    u, v = fx - i, fy - j
    h00, h10, h01, h11 = h[j, i], h[j, i + 1], h[j + 1, i], h[j + 1, i + 1]
    # the client draws each cell as two triangles: interpolate on those, not bilinearly, or things sink into the mesh on slopes
    lower = h00 + u * (h10 - h00) + v * (h01 - h00)
    upper = h11 + (1 - u) * (h01 - h11) + (1 - v) * (h10 - h11)
    return np.where(u + v <= 1, lower, upper) * ELEV


def buildings_glb(geo: dict) -> bytes:
    """Extrude all buildings into one GLB (world coords x*S, h, -y*S; no normals, client uses flat shading)."""
    import shapely
    import trimesh

    s, parts, items = geo["scale"], [], []
    to_world = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], float)  # (x, y, z) -> (x, z, -y)
    for b in geo["buildings"]:
        if len(b["pts"]) < 3:
            continue
        poly = shapely.make_valid(shapely.Polygon(np.asarray(b["pts"], float) * s))
        for p in [poly] if poly.geom_type == "Polygon" else [g for g in getattr(poly, "geoms", []) if g.geom_type == "Polygon"]:
            if p.area >= 1:
                items.append((p, max(b["h"], 3.0), np.asarray(b["pts"], float)))  # some OSM tags say height=0
    # OSM often duplicates buildings (outline + parts): drop footprints mostly covered by a taller one
    tree = shapely.STRtree([it[0] for it in items])
    drop = set()
    for i, (p, h, _) in enumerate(items):
        for j in tree.query(p):
            if j != i and j not in drop and (items[j][1], -j) > (h, -i) and p.intersection(items[j][0]).area > 0.6 * p.area:
                drop.add(i)
                break
    for i, (p, h, pts) in enumerate(items):
        if i in drop:
            continue
        # base on the lowest ground under the footprint, reaching the highest (sloped sites like Monaco)
        ground = height_at(geo["terrain"], pts[:, 0], pts[:, 1])
        base, rise = (
            float(ground.min()) - 2.0,
            min(float(ground.max() - ground.min()), 15.0),
        )  # buried 2 m: client reshapes terrain near roads
        m = trimesh.creation.extrude_polygon(p, h + rise + 2.0)
        m.apply_transform(to_world)
        m.apply_translation([0, base, 0])
        parts.append(m)
    mesh = trimesh.util.concatenate(parts)
    return trimesh.Scene({"buildings": mesh}).export(file_type="glb", include_normals=False)


def tree_spots(geo: dict, limit=7000, per_m2=120.0) -> list:
    """Seeded random tree positions inside the woods: [x, y, scale, hue, lightness]."""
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
        for x, y in zip(xs[keep], ys[keep], strict=True):
            out.append(
                [
                    round(float(x)),
                    round(float(y)),
                    round(float(rng.uniform(0.7, 1.3)), 2),
                    round(float(rng.uniform(0.28, 0.34)), 3),
                    round(float(rng.uniform(0.2, 0.28)), 3),
                ]
            )
    return out[:limit]


def client_payload(scene: dict, cache: Path) -> bytes:
    """scene.json for the browser: builds GLB and low-res satellite once, swaps raw polygons for URLs and trees."""
    geo = scene.get("geo")
    if geo:
        glb = cache / "buildings.glb"
        if not glb.exists():
            write_atomic(glb, buildings_glb(geo))
        low = cache / "satellite-low.jpg"
        if not low.exists() and (cache / "satellite.jpg").exists():
            img = Image.open(cache / "satellite.jpg")
            img.thumbnail((2048, 2048))
            save_jpeg(img, low, 82)
        q = f"session={cache.name}&v={int(glb.stat().st_mtime)}"  # v busts caches
        geo = {k: v for k, v in geo.items() if k not in ("buildings", "woods")}
        geo.update(
            elev=ELEV,
            trees=tree_spots(scene["geo"]),
            buildingsUrl=f"/api/buildings.glb?{q}",
            satellite=f"/api/satellite.jpg?{q}",
            satelliteLow=f"/api/satellite-low.jpg?{q}",
        )
    return json.dumps({**scene, "geo": geo} if geo else scene).encode()


RETRY = 300  # seconds before a failed scene is built again (public map services often fail once)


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


if __name__ == "__main__":
    threading.Thread(target=worker, daemon=True).start()
    print("geo on :8000", flush=True)
    ThreadingHTTPServer(("", 8000), Handler).serve_forever()
