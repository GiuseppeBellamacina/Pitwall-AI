"""Keeps what the scene adds off the road: OSM buildings and trees that the georeference puts on the asphalt or in the pit lane are dropped."""

import numpy as np
import shapely
from shapely.geometry import LineString

from geo.pitlane import pit_lane_line

TRACK_HALF_M = 6.0  # half of the asphalt width drawn by the client (TRACK_W)
BUILDING_MARGIN_M = 1.0  # a building may not come closer to the asphalt edge than this (Monaco has real ones just behind the barriers)
TREE_MARGIN_M = 2.5


def road_corridor(scene: dict, margin_m: float):
    """Polygon of the road: the track outline and the pit lane, widened by the road half width and a margin (F1 units)."""
    s = scene["geo"]["scale"]  # metres per F1 unit
    o = np.array(scene["circuit"]["outline"], float)
    shapes = [LineString(np.vstack([o, o[:1]])).buffer((TRACK_HALF_M + margin_m) / s)]
    lane = scene["circuit"].get("pitLane")
    line = pit_lane_line(o, lane)
    if len(line) > 1:
        shapes.append(LineString(line).buffer(((lane["outer"] - lane["inner"]) / 2 + 1.5 + margin_m) / s))
    return shapely.union_all(shapes)


def clear_buildings(scene: dict) -> list:
    """The buildings of the scene that do not touch the road."""
    corridor = road_corridor(scene, BUILDING_MARGIN_M)
    shapely.prepare(corridor)
    return [
        b for b in scene["geo"]["buildings"] if len(b["pts"]) < 3 or not corridor.intersects(shapely.make_valid(shapely.Polygon(b["pts"])))
    ]


def clear_trees(scene: dict, trees: list) -> list:
    """The trees that do not stand on the road."""
    if not trees:
        return trees
    inside = shapely.contains_xy(road_corridor(scene, TREE_MARGIN_M), [t[0] for t in trees], [t[1] for t in trees])
    return [t for t, hit in zip(trees, inside, strict=True) if not hit]
