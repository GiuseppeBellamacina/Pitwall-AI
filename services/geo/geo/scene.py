"""Builds the scene of a circuit: outline, corners, georeference on OSM/terrain/satellite, and the payload for the browser."""

import gzip
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

from geo.buildings import building_height, buildings_glb
from geo.clearing import clear_trees
from geo.config import ATTRIBUTION, ELEV, GRID, MARGIN, SAT_ZOOM
from geo.geometry import Frame, densify, nearest
from geo.registration import icp
from geo.sources.cache import save_jpeg, write_atomic
from geo.sources.tiles import sample_tiles, terrarium
from geo.sources.web import get, overpass
from geo.trees import tree_spots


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
            buildings.append({"pts": to_f(w), "h": building_height(t), "kind": t["building"]})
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
            trees=clear_trees(scene, tree_spots(scene["geo"])),
            buildingsUrl=f"/api/buildings.glb?{q}",
            satellite=f"/api/satellite.jpg?{q}",
            satelliteLow=f"/api/satellite-low.jpg?{q}",
        )
    return json.dumps({**scene, "geo": geo} if geo else scene).encode()
