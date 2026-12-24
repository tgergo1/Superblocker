from shapely.geometry import LineString

from app.services.network.junction_delay import JunctionDelays, is_signalised, street_bearings

NORTH, EAST, WEST = 0.0, 90.0, 270.0


def seconds(bearing_out, *, rank_in=1, top_rank=4, signalised=False, legs=6):
    return JunctionDelays().seconds(
        NORTH, bearing_out, rank_in=rank_in, top_rank=top_rank, signalised=signalised, legs=legs
    )


def test_the_side_street_gives_way_and_turning_left_takes_longest():
    assert seconds(NORTH, rank_in=4) == 0.0
    assert 0 < seconds(WEST, rank_in=4) < seconds(EAST) < seconds(WEST)
    assert seconds(EAST, signalised=True) < seconds(NORTH, signalised=True)
    assert seconds(NORTH, signalised=True) < seconds(WEST, signalised=True)


def test_a_bend_is_not_a_junction():
    assert seconds(WEST, legs=2) == 0.0


def test_lights_are_tagged_or_guessed_where_big_roads_cross():
    crossing = [("Main", 4), ("Main", 4), ("Other", 3), ("Other", 3)]
    assert is_signalised(None, 4, crossing)
    assert not is_signalised(None, 2, crossing)
    assert not is_signalised(None, 4, [("Main", 4), ("Main", 4), ("Side", 1)])
    assert is_signalised("traffic_signals", 2, [])


def test_bearings_follow_the_shape_whichever_way_it_was_drawn():
    # East, then north.
    line = LineString([(19.0, 47.5), (19.01, 47.5), (19.01, 47.51)])
    ends = (19.0, 47.5), (19.01, 47.51)
    for shape in (line, line.reverse()):
        start, end = street_bearings({"geometry": shape}, *ends)
        assert round(start) == 90
        assert round(end) % 360 == 0
