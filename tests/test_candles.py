from helpers import *
from app.patterns import candles as C


def run(direction, extra, fn):
    pre = trend_prefix(direction)
    L = pre[-1][3]
    rows = pre + [e(L) for e in extra]
    ctx = ctx_from(rows)
    return names_at(ctx, len(rows) - 1, fn), ctx, L


def T(o, h, l, c):
    return lambda L: (L + o, L + h, L + l, L + c)


def test_hammer_down():
    got, *_ = run(-1, [T(0, 0.65, -2.0, 0.6)], C.single)
    assert got == ["Hammer"]

def test_hanging_man_up():
    got, *_ = run(+1, [T(0, 0.65, -2.0, 0.6)], C.single)
    assert got == ["Hanging Man"]

def test_hammer_needs_trend():
    got, *_ = run(0, [T(0, 0.65, -2.0, 0.6)], C.single)
    assert got == []

def test_shooting_star_and_inverted_hammer():
    got, *_ = run(+1, [T(0, 2.0, -0.05, -0.6)], C.single)
    assert got == ["Shooting Star"]
    got, *_ = run(-1, [T(0, 2.0, -0.05, -0.6)], C.single)
    assert got == ["Inverted Hammer"]

def test_doji_family():
    assert run(0, [T(0, 1, -1, 0.05)], C.single)[0] == ["Long-Legged Doji"]
    assert run(0, [T(0, 0.05, -1.5, 0.05)], C.single)[0] == ["Dragonfly Doji"]
    assert run(0, [T(0, 1.5, -0.05, 0.05)], C.single)[0] == ["Gravestone Doji"]
    assert run(0, [T(0, 0.5, -0.45, 0.02)], C.single)[0] == ["Long-Legged Doji"]

def test_marubozu():
    assert run(0, [T(0, 2.0, 0, 2.0)], C.single)[0] == ["Bullish Marubozu"]
    assert run(0, [T(0, 0, -2.0, -2.0)], C.single)[0] == ["Bearish Marubozu"]

def test_tiny_candle_ignored():
    assert run(-1, [T(0, 0.2, -0.2, 0.1)], C.single)[0] == []

def test_engulfing():
    got, *_ = run(-1, [T(0, 0.2, -1.2, -1.0), T(-1.1, 0.4, -1.6, 0.3)], C.double)
    assert got == ["Bullish Engulfing"]
    got, *_ = run(+1, [T(0, 1.2, -0.2, 1.0), T(1.1, 1.6, -0.4, -0.3)], C.double)
    assert got == ["Bearish Engulfing"]

def test_engulfing_needs_trend():
    got, *_ = run(0, [T(0, 0.2, -1.2, -1.0), T(-1.1, 0.4, -1.2, 0.3)], C.double)
    assert got == []

def test_harami():
    got, *_ = run(-1, [T(0, 0.1, -2.6, -2.5), T(-2.2, -1.1, -2.3, -1.2)], C.double)
    assert got == ["Bullish Harami"]
    got, *_ = run(+1, [T(0, 2.6, -0.1, 2.5), T(2.2, 2.3, 1.1, 1.2)], C.double)
    assert got == ["Bearish Harami"]

def test_piercing_dark_cloud():
    got, *_ = run(-1, [T(0, 0.1, -2.6, -2.5), T(-2.5, -0.9, -2.6, -1.0)], C.double)
    assert "Piercing Line" in got   # also a harami by shape: both names are true
    got, *_ = run(+1, [T(0, 2.6, -0.1, 2.5), T(2.5, 2.6, 0.9, 1.0)], C.double)
    assert "Dark Cloud Cover" in got

def test_tweezers():
    got, *_ = run(-1, [T(0, 0.1, -1.5, -1.3), T(-1.3, -0.2, -1.5, -0.4)], C.double)
    assert "Tweezer Bottom" in got
    got, *_ = run(+1, [T(0, 1.5, -0.1, 1.3), T(1.3, 1.5, 0.2, 0.4)], C.double)
    assert "Tweezer Top" in got

def test_morning_evening_star():
    got, *_ = run(-1, [T(0, 0.1, -2.6, -2.5), T(-2.5, -2.2, -2.9, -2.6), T(-2.6, -0.3, -2.7, -0.4)], C.triple)
    assert got == ["Morning Star"]
    got, *_ = run(+1, [T(0, 2.6, -0.1, 2.5), T(2.5, 2.9, 2.2, 2.6), T(2.6, 2.7, 0.3, 0.4)], C.triple)
    assert got == ["Evening Star"]
    got, *_ = run(-1, [T(0, 0.1, -2.6, -2.5), T(-2.5, -2.2, -2.9, -2.52), T(-2.6, -0.3, -2.7, -0.4)], C.triple)
    assert got == ["Morning Doji Star"]

def test_soldiers_crows():
    got, *_ = run(0, [T(0, 1.1, -0.1, 1.0), T(1.0, 2.1, 0.9, 2.0), T(2.0, 3.1, 1.9, 3.0)], C.triple)
    assert got == ["Three White Soldiers"]
    got, *_ = run(0, [T(0, 0.1, -1.1, -1.0), T(-1.0, -0.9, -2.1, -2.0), T(-2.0, -1.9, -3.1, -3.0)], C.triple)
    assert got == ["Three Black Crows"]

def test_three_inside_outside():
    got, *_ = run(-1, [T(0, 0.1, -2.6, -2.5), T(-2.2, -1.1, -2.3, -1.2), T(-1.2, 0.2, -1.3, 0.1)], C.triple)
    assert got == ["Three Inside Up"]
    got, *_ = run(-1, [T(0, 0.2, -1.2, -1.0), T(-1.1, 0.4, -1.2, 0.3), T(0.3, 1.2, 0.2, 1.1)], C.triple)
    assert got == ["Three Outside Up"]

def test_three_methods():
    rows = [T(0, 2.6, -0.1, 2.5), T(2.5, 2.6, 1.9, 2.0), T(2.0, 2.4, 1.6, 1.7), T(1.7, 2.1, 1.3, 1.5), T(1.5, 3.2, 1.4, 3.0)]
    got, *_ = run(+1, rows, C.three_methods)
    assert got == ["Rising Three Methods"]
