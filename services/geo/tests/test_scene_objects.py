"""geo.buildings and geo.trees: the geometry built on the server."""

from geo.buildings import buildings_glb
from geo.trees import tree_spots

GEO = {
    "scale": 0.1,
    "terrain": {"minX": 0, "maxX": 10, "minY": 0, "maxY": 10, "cols": 2, "rows": 2, "heights": [0, 10, 0, 10]},
    "buildings": [{"pts": [[0, 0], [200, 0], [200, 200], [0, 200]], "h": 12}],
    "woods": [[[0, 0], [1000, 0], [1000, 1000], [0, 1000]]],
}


def test_buildings_are_extruded_into_one_glb():
    assert buildings_glb(GEO)[:4] == b"glTF"


def test_trees_stay_inside_the_woods_and_are_deterministic():
    trees = tree_spots(GEO)
    assert 0 < len(trees) <= 7000 and all(0 <= t[0] <= 1000 for t in trees) and trees == tree_spots(GEO)
