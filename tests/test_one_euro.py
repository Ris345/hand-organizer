from src.gestures.filters import OneEuro


def test_first_sample_passes_through():
    f = OneEuro(min_cutoff=1.0, beta=0.0)
    assert f(5.0, 0.0) == 5.0


def test_steady_signal_converges():
    f = OneEuro(min_cutoff=1.0, beta=0.0)
    t = 0.0
    for _ in range(200):
        y = f(10.0, t)
        t += 1 / 60.0
    assert abs(y - 10.0) < 1e-3


def test_moves_toward_target():
    f = OneEuro(min_cutoff=1.0, beta=0.01)
    t = 0.0
    f(0.0, t); t += 1/60.0
    y1 = f(10.0, t); t += 1/60.0
    y2 = f(10.0, t)
    assert 0.0 < y1 < 10.0
    assert y1 < y2 <= 10.0
