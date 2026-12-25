from src.coords import dead_zone_map as _dead_zone_map


def test_center_maps_to_center():
    x, y = _dead_zone_map(0.5, 0.5, 1000, 800)
    assert x == 500
    assert y == 400


def test_dead_zone_clamps():
    x, y = _dead_zone_map(0.0, 0.0, 1000, 800)
    assert x == 0
    assert y == 0
    x, y = _dead_zone_map(1.0, 1.0, 1000, 800)
    assert x == 1000
    assert y == 800


def test_monotonic():
    prev = -1
    for i in range(0, 101):
        nx = i / 100.0
        x, _ = _dead_zone_map(nx, 0.5, 1000, 800)
        assert x >= prev
        prev = x
