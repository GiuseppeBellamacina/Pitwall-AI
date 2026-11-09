"""geo.pitlane: the pit lane is learned from where the cars were in it."""

import numpy as np

from geo.pitlane import finish_index, pit_lane_from_samples

# a long oval, one point every 5 m (50 units), driven in the direction of increasing index
T = np.linspace(0, 2 * np.pi, 400, endpoint=False)
OUTLINE = np.stack([4000 * np.cos(T), 1500 * np.sin(T)], -1)


def _right_of(i, metres):
    """F1 point `metres` to the right of the direction of travel at outline index i."""
    a, b = OUTLINE[i], OUTLINE[(i + 1) % len(OUTLINE)]
    d = (b - a) / np.linalg.norm(b - a)
    return a + np.array([d[1], -d[0]]) * metres / 0.1


def test_the_pit_lane_side_distance_and_extent_come_from_the_samples():
    rng = np.random.default_rng(1)
    lane = [_right_of(i % 400, 16 + rng.normal(0, 1)) for i in range(390, 410) for _ in range(5)]  # crosses index 0
    on_track = [_right_of(i, 1.0) for i in range(100, 120)]  # near the centre line: not the lane
    got = pit_lane_from_samples(OUTLINE, np.array(lane + on_track, float))
    assert got["side"] == 1  # right of the direction of travel
    assert 12 < got["inner"] < got["outer"] < 20
    assert got["start"] > 350 and got["end"] < 50  # wraps around the finish line, padded to a minimum length


def test_a_lane_on_the_left_is_reported_as_such():
    lane = [_right_of(i, -16) for i in range(200, 220) for _ in range(5)]
    assert pit_lane_from_samples(OUTLINE, np.array(lane, float))["side"] == -1


def test_too_few_samples_give_no_pit_lane():
    assert pit_lane_from_samples(OUTLINE, np.array([_right_of(0, 16)] * 3, float)) is None


def test_finish_line_is_where_the_cars_were_when_the_laps_started():
    crossings = [OUTLINE[3] + np.array([2.0, 1.0]) for _ in range(12)]
    assert finish_index(OUTLINE, np.array(crossings, float)) == 3
