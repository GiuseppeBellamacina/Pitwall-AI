"""geo.sources.tiles and geo.terrain: elevation decoding and height sampling."""

from PIL import Image

from geo.config import ELEV
from geo.sources.tiles import terrarium
from geo.terrain import height_at


def test_terrarium_decodes_metres():
    assert terrarium(Image.new("RGB", (1, 1), (128, 0, 0)))[0, 0] == 0  # (128, 0, 0) = 0 m


def test_height_is_interpolated_on_the_triangles_the_client_draws():
    terrain = {"minX": 0, "maxX": 10, "minY": 0, "maxY": 10, "cols": 2, "rows": 2, "heights": [0, 10, 0, 10]}
    assert abs(float(height_at(terrain, 5, 5)) - 5 * ELEV) < 1e-9
    assert abs(float(height_at(terrain, 9, 9)) - 9 * ELEV) < 1e-9  # upper triangle of the cell
