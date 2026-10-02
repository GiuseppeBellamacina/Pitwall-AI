"""Geo: costruisce la scena georeferenziata del circuito e la serve via HTTP (Cache-Aside su data/<sessione>/).

1. tracciato + curve + pit loss da MultiViewer (stesse coordinate della telemetria OpenF1)
2. georeferenziazione: ICP + Umeyama allineano il tracciato F1 alle `highway=raceway` di OpenStreetMap
3. edifici, boschi, acqua (OSM), rilievo (Terrarium), satellite (Esri) -> tutto convertito in coordinate F1
"""
import io, json, math, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import numpy as np
from PIL import Image

DATA = Path(os.getenv("DATA_DIR", "/data"))
SESSION = os.getenv("SESSION_KEY", "9590")
UA = {"User-Agent": "pitwall-tap-unict/1.0 (progetto universitario)"}
OVERPASS = ["https://maps.mail.ru/osm/tools/overpass/api/interpreter", "https://overpass-api.de/api/interpreter",
            "https://overpass.private.coffee/api/interpreter"]
MARGIN = 800      # metri di contesto attorno alla pista
SAT_ZOOM = 17     # ~1 m/pixel
GRID = 96         # risoluzione della griglia del terreno
ATTRIBUTION = "Tracciato © MultiViewer · mappa © OpenStreetMap contributors · rilievo Mapzen Terrarium · satellite © Esri, Maxar, Earthstar Geographics"

state = {"scene": None, "error": None}


# ---------- geometria ----------
def umeyama(src, dst, scale=None, lim=(0.09, 0.11)):
    """Similitudine (s, R, t) che minimizza |s R src + t - dst|² (Umeyama 1991). Con `scale` dato: solo R, t.
    La scala è limitata: con corrispondenze parziali l'ICP tende a "rimpicciolire" la pista."""
    ms, md = src.mean(0), dst.mean(0)
    a, b = src - ms, dst - md
    U, S, Vt = np.linalg.svd(b.T @ a / len(src))
    D = np.diag([1, np.sign(np.linalg.det(U @ Vt))])
    R = U @ D @ Vt
    s = scale if scale else float(np.clip(np.trace(np.diag(S) @ D) / a.var(0).sum(), *lim))
    return s, R, md - s * R @ ms


def nearest(p, q):
    """Per ogni punto di p: indice e distanza del punto più vicino in q (brute force a blocchi)."""
    idx, dist = np.empty(len(p), int), np.empty(len(p))
    for i in range(0, len(p), 256):
        d = ((p[i:i + 256, None, :] - q[None, :, :]) ** 2).sum(-1)
        idx[i:i + 256] = d.argmin(1)
        dist[i:i + 256] = np.sqrt(d.min(1))
    return idx, dist


def rot(deg):
    a = math.radians(deg)
    return np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])


def coarse(src, dst, s0, sigma=3.0):
    """Ricerca globale: per ogni rotazione/specchiatura una correlazione FFT tra la pista F1 rasterizzata e le
    piste OSM sfocate dà la traslazione migliore. Restituisce i candidati (punteggio, R, t, m) ordinati."""
    lo = dst.min(0) - 300
    span = np.ptp(src, 0).max() * s0
    res = max(4.0, (np.ptp(dst, 0).max() + 600 + span) / 1024)  # griglia al massimo ~1024 px
    H, W = (np.ceil((dst.max(0) + 300 - lo) / res) + span / res).astype(int)[::-1]
    occ = np.zeros((H, W))
    px = ((dst - lo) / res).astype(int)
    occ[px[:, 1], px[:, 0]] = 1
    gy, gx = np.fft.fftfreq(H)[:, None] * H, np.fft.fftfreq(W)[None, :] * W
    kernel = np.exp(-(gx ** 2 + gy ** 2) / (2 * sigma ** 2))
    F = np.fft.rfft2(occ) * np.fft.rfft2(kernel)  # campo "vicinanza alle piste OSM"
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
    """Georeferenziazione: ricerca globale FFT + ICP 'trimmed' sui 3 candidati migliori.
    dst può contenere altre piste (es. l'ovale): il 20% peggiore delle corrispondenze viene ignorato."""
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
    """Coordinate F1 <-> metri locali <-> lat/lon (proiezione equirettangolare attorno a lat0/lon0)."""

    def __init__(self, lat0, lon0):
        self.lat0, self.lon0 = lat0, lon0
        self.kx, self.ky = 111320 * math.cos(math.radians(lat0)), 110540
        self.s = self.R = self.t = self.m = None

    def ll2m(self, lat, lon):
        return np.stack([(np.asarray(lon) - self.lon0) * self.kx, (np.asarray(lat) - self.lat0) * self.ky], -1)

    def m2ll(self, p):
        return p[..., 1] / self.ky + self.lat0, p[..., 0] / self.kx + self.lon0

    def f2m(self, f):
        return self.s * (np.asarray(f, float) * self.m) @ self.R.T + self.t

    def m2f(self, p):
        return ((np.asarray(p) - self.t) @ self.R / self.s) * self.m


def densify(line, step=5.0):
    out = [line[0]]
    for a, b in zip(line[:-1], line[1:]):
        n = max(1, int(np.linalg.norm(b - a) // step))
        out += [a + (b - a) * k / n for k in range(1, n + 1)]
    return np.array(out)


# ---------- download ----------
def get(url, **kw):
    for attempt in range(3):
        try:
            r = httpx.get(url, headers=UA, timeout=60, follow_redirects=True, **kw)
            if r.status_code == 200:
                return r
        except httpx.HTTPError:
            pass
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"download fallito: {url}")


def overpass(query, cache: Path, name: str):
    """I server Overpass pubblici vanno spesso in 504: più mirror, più giri, e cache su disco della risposta."""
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
    raise RuntimeError("Overpass non raggiungibile")


def tiles(lat_s, lat_n, lon_w, lon_e, z):
    n = 2 ** z
    tx = lambda lon: (lon + 180) / 360 * n
    ty = lambda lat: (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return tx, ty, range(int(tx(lon_w)), int(tx(lon_e)) + 1), range(int(ty(lat_n)), int(ty(lat_s)) + 1)


def terrarium(img):
    a = np.asarray(img.convert("RGB"), float)
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768


# ---------- costruzione scena ----------
def build(cache: Path):
    session = json.loads((DATA / SESSION / "session.json").read_text())
    key, year = session["circuit_key"], session["year"]
    cache.mkdir(parents=True, exist_ok=True)
    mv = get(f"https://api.multiviewer.app/api/v1/circuits/{key}/{year}").json()
    outline = np.array([mv["x"], mv["y"]], float).T
    corners = [{"number": c["number"], "x": c["trackPosition"]["x"], "y": c["trackPosition"]["y"], "angle": c["angle"]} for c in mv["corners"]]
    circuit = {"name": f"{mv['meetingName']} · {mv['circuitName']}", "key": key, "rotation": mv["rotation"],
               "outline": outline.round().astype(int).tolist(), "corners": corners,
               "pitLoss": {k: float(v) for k, v in mv["pitLoss"].items()}}
    seg = np.linalg.norm(np.diff(outline, axis=0), axis=1).sum()
    circuit["lapMeters"] = round(seg * 0.1)  # stima, corretta dopo l'allineamento
    scene = {"circuit": circuit}
    try:
        scene["geo"] = georef(session, outline, circuit, cache)
    except Exception as e:  # senza geo la UI usa il fallback: la scena resta valida
        print(f"geo non disponibile: {e!r}", flush=True)
    # tolleranza 0.1 giri: il tracciato MultiViewer è ~1% più corto del reale (angoli tagliati dalla polilinea)
    circuit["raceLaps"] = math.ceil(305_000 / circuit["lapMeters"] - 0.1)
    return scene


def georef(session, outline, circuit, cache):
    place = get("https://nominatim.openstreetmap.org/search",
                params={"q": f"{session['location']}, {session['country_name']}", "format": "json", "limit": 1}).json()[0]
    lat0, lon0 = float(place["lat"]), float(place["lon"])
    ways = overpass(f'way["highway"="raceway"](around:8000,{lat0},{lon0});out geom;', cache, "raceway")
    fr = Frame(lat0, lon0)
    lines = [(w.get("tags", {}).get("name"), fr.ll2m([g["lat"] for g in w["geometry"]], [g["lon"] for g in w["geometry"]])) for w in ways]
    dst = np.concatenate([densify(l, 2.0) for _, l in lines])
    err, fr.s, fr.R, fr.t, fr.m = icp(outline, dst)
    print(f"allineamento: errore mediano {err:.1f} m, scala {fr.s:.4f} m/unità", flush=True)
    if err > 25:
        raise RuntimeError(f"allineamento non affidabile ({err:.0f} m)")
    circuit["lapMeters"] = round(np.linalg.norm(np.diff(fr.f2m(outline), axis=0), axis=1).sum())

    # nomi delle curve: tratti OSM con nome che stanno sul tracciato GP (non ovale ecc.)
    track_m = densify(fr.f2m(outline))
    straight = ("rettifilo di", "rettilineo", "straight", "pit lane", "corsia box")
    on_track = [(n, l) for n, l in lines if n and not any(w in n.lower() for w in straight) and np.median(nearest(l, track_m)[1]) < 15]
    for c in circuit["corners"]:
        p = fr.f2m([[c["x"], c["y"]]])
        best = min(((nearest(p, densify(l))[1][0], n) for n, l in on_track), default=(1e9, None))
        if best[0] < 60:
            c["name"] = best[1]

    # riquadro di lavoro, in coordinate F1 (la griglia del terreno è allineata alla pista, non al nord)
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

    # griglia del terreno (coordinate F1) + UV sull'immagine satellitare
    gx, gy = np.meshgrid(fx, fy)
    glat, glon = fr.m2ll(fr.f2m(np.stack([gx.ravel(), gy.ravel()], -1)))
    heights = sample_tiles(lat_s, lat_n, lon_w, lon_e, glat, glon, 14,
                           "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png", terrarium, cache)[0]
    heights -= heights.min()
    _, uv, sat = sample_tiles(lat_s, lat_n, lon_w, lon_e, glat, glon, SAT_ZOOM,
                              "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", None, cache)
    sat.thumbnail((4096, 4096))
    sat.convert("RGB").save(cache / "satellite.jpg", quality=85)
    # direzioni geografiche nel sistema F1 (per il sole): inversa della sola rotazione/specchiatura
    east, north = ((np.array([[1.0, 0], [0, 1.0]]) @ fr.R) * fr.m).round(5).tolist()
    return {"lat": lat0, "lon": lon0, "scale": round(float(fr.s), 5), "alignError": round(err, 1), "east": east, "north": north,
            "terrain": {"minX": float(fx[0]), "maxX": float(fx[-1]), "minY": float(fy[0]), "maxY": float(fy[-1]),
                        "cols": GRID, "rows": GRID, "heights": heights.round(1).tolist(), "uvs": uv.round(5).ravel().tolist()},
            "satellite": "/api/satellite.jpg", "buildings": buildings, "woods": woods, "water": water, "attribution": ATTRIBUTION}


def height(t):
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
        f.write_bytes(get(url.format(z=z, x=x, y=y)).content)
    return Image.open(io.BytesIO(f.read_bytes())).convert("RGB")


def sample_tiles(lat_s, lat_n, lon_w, lon_e, glat, glon, z, url, decode, cache: Path):
    """Scarica (o legge dalla cache) le tile del riquadro, le cuce, e campiona/proietta i punti della griglia."""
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
    # ritaglia al riquadro e restituisce UV (0..1, v verso l'alto come in three.js)
    x0, x1, y0, y1 = px.min(), px.max(), py.min(), py.max()
    crop = mosaic.crop((int(x0), int(y0), int(math.ceil(x1)), int(math.ceil(y1))))
    uv = np.stack([(px - int(x0)) / crop.width, 1 - (py - int(y0)) / crop.height], -1)
    return None, uv, crop


# ---------- servizio HTTP ----------
def worker():
    cache = DATA / SESSION
    f = cache / "scene.json"
    try:
        if not f.exists():  # cache-aside: si scarica solo la prima volta
            print("costruisco la scena…", flush=True)
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(build(cache)))
            tmp.rename(f)
        state["scene"] = f.read_bytes()
        print(f"scena pronta ({len(state['scene']) // 1024} KB)", flush=True)
    except Exception as e:
        state["error"] = repr(e)
        print(f"scena non disponibile: {e!r}", flush=True)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        cache = DATA / SESSION
        if self.path == "/health":
            return self.reply(200, b"ok", "text/plain")
        if self.path == "/scene.json":
            if state["scene"]:
                return self.reply(200, state["scene"], "application/json")
            return self.reply(503 if not state["error"] else 404, json.dumps({"error": state["error"] or "in costruzione"}).encode(), "application/json")
        if self.path == "/satellite.jpg" and (cache / "satellite.jpg").exists():
            return self.reply(200, (cache / "satellite.jpg").read_bytes(), "image/jpeg")
        self.reply(404, b"not found", "text/plain")

    def reply(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def selftest():
    # ICP: una pista sintetica ruotata/scalata/traslata + un "ovale" estraneo deve essere ritrovata
    t = np.linspace(0, 2 * np.pi, 300, endpoint=False)
    src = np.stack([3000 * np.cos(t) + 900 * np.cos(3 * t), 2000 * np.sin(t)], -1)
    R = rot(37)
    dst = 0.1 * src @ R.T + np.array([120, -340]) + np.random.default_rng(0).normal(0, 1.5, src.shape)
    oval = np.stack([500 * np.cos(t), 150 * np.sin(t)], -1) + np.array([600, 200])
    err, s, R2, t2, m = icp(src, np.concatenate([densify(dst, 2.0), densify(oval, 2.0)]))
    assert err < 5 and abs(s - 0.1) < 0.002 and np.allclose(R2, R, atol=0.01), (err, s, R2)
    # decodifica Terrarium: (128, 0, 0) = 0 m
    assert terrarium(Image.new("RGB", (1, 1), (128, 0, 0)))[0, 0] == 0
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        threading.Thread(target=worker, daemon=True).start()
        print("geo su :8000", flush=True)
        ThreadingHTTPServer(("", 8000), Handler).serve_forever()
