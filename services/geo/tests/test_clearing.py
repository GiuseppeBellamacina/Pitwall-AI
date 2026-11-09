"""geo.clearing: no building or tree on the road."""

from geo.clearing import clear_buildings, clear_trees

# a straight road along x, 1 unit = 0.1 m
SCENE = {
    "circuit": {"outline": [[i * 100, 0] for i in range(40)], "pitLane": None},
    "geo": {"scale": 0.1, "buildings": []},
}


def square(cx, cy, half=100):
    return [[cx - half, cy - half], [cx + half, cy - half], [cx + half, cy + half], [cx - half, cy + half]]


def test_a_building_on_the_asphalt_is_dropped_and_one_beside_the_road_stays():
    on_road = {"pts": square(1000, 0), "h": 10}
    edge = {"pts": square(1000, 90), "h": 10}  # 9 m from the centre line, 20 m wide: reaches 4 m into the road corridor
    beside = {"pts": square(1000, 600), "h": 10}  # 50 m away
    scene = {**SCENE, "geo": {**SCENE["geo"], "buildings": [on_road, edge, beside]}}
    assert clear_buildings(scene) == [beside]


def test_a_pit_lane_is_kept_clear_too():
    lane = {"side": 1, "inner": 12.0, "outer": 20.0, "start": 5, "end": 25}  # right of the direction of travel: y < 0
    in_lane = {"pts": square(1000, -160, 20), "h": 6}  # 16 m to the right: where the cars drive in the pit lane
    far_side = {"pts": square(1000, 160, 20), "h": 6}  # the same distance on the other side
    scene = {"circuit": {**SCENE["circuit"], "pitLane": lane}, "geo": {**SCENE["geo"], "buildings": [in_lane, far_side]}}
    assert clear_buildings(scene) == [far_side]


def test_trees_on_the_road_are_dropped():
    trees = [
        [1000, 0, 1, 0.3, 0.2],
        [1000, 80, 1, 0.3, 0.2],
        [1000, 500, 1, 0.3, 0.2],
    ]  # on the asphalt, 8 m away (inside 6 + 2.5), 50 m away
    assert clear_trees(SCENE, trees) == [trees[2]]
