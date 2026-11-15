import numpy as np
from helpers import *
from app.patterns import bigpatterns as BP


def closes_to_rows(closes, wick=0.2):
    rows, prev = [], closes[0]
    for c in closes:
        rows.append((prev, max(prev, c) + wick, min(prev, c) - wick, c))
        prev = c
    return rows


RAMP_UP = list(np.linspace(60, 110, 100)[:-1])      # lead-in so the 200-candle window has the left rim
RAMP_DOWN = list(np.linspace(150, 90, 100)[:-1])


def first_cross(closes, level, up=True, start=0):
    for k in range(start, len(closes)):
        if (closes[k] > level) if up else (closes[k] < level):
            return k


def test_rounding_bottom():
    left = [80 + 30 * ((x - 50) / 50) ** 2 for x in range(0, 51)]
    right = [80 + 28 * ((x - 50) / 50) ** 2 for x in range(51, 101)]
    climb = list(np.linspace(108.5, 113, 12))
    closes = RAMP_UP + left + right + climb
    ctx = ctx_from(closes_to_rows(closes))
    k = first_cross(closes, 110.0, True, start=len(RAMP_UP) + 60)
    assert k in fires(ctx, BP.rounding_cup, "Rounding Bottom")
    assert fires(ctx, BP.rounding_cup, "Cup and Handle") == []


def test_cup_and_handle():
    left = [80 + 30 * ((x - 50) / 50) ** 2 for x in range(0, 51)]
    right = [80 + 29.9 * ((x - 50) / 50) ** 2 for x in range(51, 101)]
    handle = list(np.linspace(109.9, 104, 8)) + list(np.linspace(104, 108.5, 6)) + list(np.linspace(108.5, 113, 6))
    closes = RAMP_UP + left + right + handle
    ctx = ctx_from(closes_to_rows(closes))
    k = first_cross(closes, 110.0, True, start=len(RAMP_UP) + 60)
    assert k in fires(ctx, BP.rounding_cup, "Cup and Handle")


def test_rounding_top():
    left = [120 - 30 * ((x - 50) / 50) ** 2 for x in range(0, 51)]
    right = [120 - 28 * ((x - 50) / 50) ** 2 for x in range(51, 101)]
    drop = list(np.linspace(91.5, 87, 12))
    closes = RAMP_DOWN + left + right + drop
    ctx = ctx_from(closes_to_rows(closes))
    k = first_cross(closes, 90.0, False, start=len(RAMP_DOWN) + 60)
    assert k in fires(ctx, BP.rounding_cup, "Rounding Top")


def test_no_rounding_in_straight_trend():
    closes = list(np.linspace(60, 200, 400))
    ctx = ctx_from(closes_to_rows(closes))
    assert [i for i in range(ctx.n) if BP.rounding_cup(ctx, i)] == []


def test_elliott_impulse_up():
    rows = path_rows([(0, 100), (20, 120), (30, 112), (60, 150), (72, 138), (90, 160), (110, 135)])
    ctx = ctx_from(rows)
    got = fires(ctx, BP.elliott, "Elliott 5-Wave Impulse Complete (up)")
    assert len(got) == 1, got
    assert got[0] > 90                      # only after the top is confirmed


def test_elliott_rejects_overlap():
    # wave 4 falls back under the top of wave 1: not an impulse
    rows = path_rows([(0, 100), (20, 120), (30, 112), (60, 150), (72, 115), (90, 160), (110, 135)])
    ctx = ctx_from(rows)
    assert fires(ctx, BP.elliott, "Elliott 5-Wave Impulse Complete (up)") == []


def test_harmonic_gartley_bullish():
    rows = path_rows([(0, 130), (20, 100), (50, 140), (70, 115.28), (85, 127.64), (103, 108.56), (125, 135)])
    ctx = ctx_from(rows)
    got = fires(ctx, BP.harmonic, "Bullish Gartley")
    assert len(got) == 1, got


def test_harmonic_wrong_ratio_not_fired():
    rows = path_rows([(0, 130), (20, 100), (50, 140), (70, 120.0), (85, 130), (103, 100.5), (125, 135)])
    ctx = ctx_from(rows)
    names = {r[0] for i in range(ctx.n) for r in BP.harmonic(ctx, i)}
    assert not any("Gartley" in n for n in names), names


def test_big_no_lookahead():
    rows = path_rows([(0, 100), (20, 120), (30, 112), (60, 150), (72, 138), (90, 160), (110, 135), (130, 120)])
    full = ctx_from(rows)
    for m in (80, 96, 120):
        part = ctx_from(rows[:m])
        for i in range(m - 15, m):
            for fn in (BP.elliott, BP.harmonic, BP.rounding_cup):
                assert fn(part, i) == fn(full, i)
