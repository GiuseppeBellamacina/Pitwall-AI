"""Slippy-map tiles: Terrarium elevation and satellite imagery over the circuit bounding box."""

import io
import math
from pathlib import Path

import numpy as np
from PIL import Image

from geo.sources.cache import write_atomic
from geo.sources.web import get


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
