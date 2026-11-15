"""Textbook targets (info only). Expected values are worked out by hand from the raw candles
(highs / lows around the waypoints), not copied from the detector."""
import numpy as np
import pytest
from helpers import *
from test_big import closes_to_rows, RAMP_UP, RAMP_DOWN
from app.patterns import chartpatterns as CP, bigpatterns as BP


def get(ctx, fn, name, nth=0):
    hits = [(i, r) for i in range(ctx.n) for r in fn(ctx, i) if r[0] == name]
    assert len(hits) > nth, (name, [h[1][0] for h in hits])
    i, r = hits[nth]
    assert len(r) == 4 and r[3], r
    return i, r[3]


def one(t):
    assert len(t) == 1 and t[0][0] == "target"
    return t[0][1]


# ---------------------------------------------------------------- double / triple
def test_double_bottom_target():
    ctx = ctx_from(path_rows([(0, 180), (50, 120), (65, 135), (80, 119.8), (100, 145)]))
    neck = max(ctx.h[60:71])
    low = min(min(ctx.l[45:56]), min(ctx.l[75:86]))
    _, t = get(ctx, CP.double_triple, "Double Bottom")
    assert one(t) == pytest.approx(neck + (neck - low))          # 135.2 + (135.2 - 119.6) = 150.8
    assert one(t) == pytest.approx(150.8)


def test_double_top_target():
    ctx = ctx_from(path_rows([(0, 60), (50, 120), (65, 105), (80, 120.3), (100, 95)]))
    neck = min(ctx.l[60:71])
    high = max(max(ctx.h[45:56]), max(ctx.h[75:86]))
    _, t = get(ctx, CP.double_triple, "Double Top")
    assert one(t) == pytest.approx(neck - (high - neck))          # 104.8 - (120.5 - 104.8) = 89.1
    assert one(t) == pytest.approx(89.1)


def test_triple_top_target():
    ctx = ctx_from(path_rows([(0, 60), (50, 120), (62, 105), (74, 120.2), (86, 105.5), (98, 119.8), (125, 90)]))
    neck = min(min(ctx.l[57:68]), min(ctx.l[81:92]))
    high = max(max(ctx.h[45:56]), max(ctx.h[69:80]), max(ctx.h[93:104]))
    _, t = get(ctx, CP.double_triple, "Triple Top")
    assert one(t) == pytest.approx(neck - (high - neck))
    assert one(t) == pytest.approx(89.2)


def test_triple_bottom_target():
    ctx = ctx_from(path_rows([(0, 180), (50, 120), (62, 135), (74, 119.8), (86, 134.5), (98, 120.2), (125, 150)]))
    neck = max(max(ctx.h[57:68]), max(ctx.h[81:92]))
    low = min(min(ctx.l[45:56]), min(ctx.l[69:80]), min(ctx.l[93:104]))
    _, t = get(ctx, CP.double_triple, "Triple Bottom")
    assert one(t) == pytest.approx(neck + (neck - low))


# ---------------------------------------------------------------- head and shoulders
def test_head_shoulders_target():
    ctx = ctx_from(path_rows([(0, 80), (50, 100), (60, 90), (80, 115), (100, 90), (115, 100), (150, 70)]))
    neck = min(min(ctx.l[55:66]), min(ctx.l[95:106]))            # 89.8 (flat neckline)
    head = max(ctx.h[75:86])                                       # 115.2
    _, t = get(ctx, CP.head_shoulders, "Head and Shoulders")
    assert one(t) == pytest.approx(neck - (head - neck))           # 89.8 - 25.4 = 64.4
    assert one(t) == pytest.approx(64.4)


def test_inverse_head_shoulders_target():
    ctx = ctx_from(path_rows([(0, 140), (50, 120), (60, 130), (80, 105), (100, 130), (115, 120), (150, 150)]))
    neck = max(max(ctx.h[55:66]), max(ctx.h[95:106]))            # 130.2
    head = min(ctx.l[75:86])                                       # 104.8
    _, t = get(ctx, CP.head_shoulders, "Inverse Head and Shoulders")
    assert one(t) == pytest.approx(neck + (neck - head))
    assert one(t) == pytest.approx(155.6)


def test_head_shoulders_sloped_neckline_measures_at_the_head():
    # neckline runs 91.8 (candle 60) -> 95.8 (candle 100): 93.8 under the head (candle 80), 97.9 at the break (candle 121)
    ctx = ctx_from(path_rows([(0, 80), (50, 102), (60, 92), (80, 118), (100, 96), (115, 102), (150, 75)]))
    i, t = get(ctx, CP.head_shoulders, "Head and Shoulders")
    assert i == 121
    assert one(t) == pytest.approx(97.9 - (118.2 - 93.8))         # 73.5, height taken under the head
    assert one(t) == pytest.approx(73.5)


def test_inverse_head_shoulders_sloped_neckline():
    ctx = ctx_from(path_rows([(0, 140), (50, 118), (60, 128), (80, 102), (100, 124), (115, 118), (150, 145)]))
    i, t = get(ctx, CP.head_shoulders, "Inverse Head and Shoulders")
    assert i == 121
    assert one(t) == pytest.approx(122.1 + (126.2 - 101.8))       # 146.5
    assert one(t) == pytest.approx(146.5)


# ---------------------------------------------------------------- triangles, rectangle, channel, wedge
def _line(p1, p2):
    (x1, y1), (x2, y2) = p1, p2
    return lambda x: y1 + (y2 - y1) * (x - x1) / (x2 - x1)


def test_ascending_triangle_target():
    ctx = ctx_from(path_rows([(0, 90), (20, 110), (35, 96), (50, 110), (62, 102), (74, 110), (95, 130)]))
    i, t = get(ctx, CP.converging_patterns, "Ascending Triangle Breakout (up)")
    low = _line((35, min(ctx.l[30:41])), (62, min(ctx.l[57:68])))
    widest = max(ctx.h[15:26]) - low(20)                         # widest part = where the pattern starts (candle 20)
    line = float(CP.converging_patterns(ctx, i)[0][2].split()[1].rstrip(","))
    assert one(t) - line == pytest.approx(widest, abs=0.3)
    assert 17 < widest < 18.5


def test_descending_triangle_target():
    ctx = ctx_from(path_rows([(0, 130), (20, 110), (35, 124), (50, 110), (62, 118), (74, 110), (95, 90)]))
    i, t = get(ctx, CP.converging_patterns, "Descending Triangle Breakout (down)")
    up = _line((35, max(ctx.h[30:41])), (62, max(ctx.h[57:68])))
    widest = up(20) - min(ctx.l[15:26])
    line = float([r for r in CP.converging_patterns(ctx, i) if r[0].startswith("Descending")][0][2].split()[1].rstrip(","))
    assert line - one(t) == pytest.approx(widest, abs=0.3)


def test_rectangle_target_is_height():
    ctx = ctx_from(path_rows([(0, 100), (15, 120), (30, 100.2), (45, 120.1), (60, 99.9), (75, 119.9), (82, 105), (92, 100.3), (110, 80)]))
    i, t = get(ctx, CP.converging_patterns, "Rectangle Breakout (down)")
    row = [r for r in CP.converging_patterns(ctx, i) if r[0] == "Rectangle Breakout (down)"][0]
    line = float(row[2].split()[1].rstrip(","))
    height = 120.3 - 99.7                                         # top 120.3 to bottom 99.7 (with wicks)
    assert line - one(t) == pytest.approx(height, abs=1.0)


def test_rising_channel_target_is_width():
    ctx = ctx_from(path_rows([(0, 100), (15, 127.5), (30, 115), (45, 142.5), (60, 130), (75, 157.5), (90, 145), (110, 190)]))
    i, t = get(ctx, CP.converging_patterns, "Rising Channel Breakout (up)")
    row = [r for r in CP.converging_patterns(ctx, i) if r[0] == "Rising Channel Breakout (up)"][0]
    line = float(row[2].split()[1].rstrip(","))
    assert one(t) - line == pytest.approx(20.4, abs=0.3)          # upper line is 20 above the lower line (+0.4 wicks)


def test_rising_wedge_target_is_wedge_start():
    ctx = ctx_from(path_rows([(0, 100), (15, 120), (28, 108), (42, 128), (54, 118), (66, 133), (74, 127), (100, 100)]))
    i, t = get(ctx, CP.converging_patterns, "Rising Wedge Breakout (down)")
    assert one(t) == pytest.approx(107.8)                         # first low of the wedge (candle 28)
    i, t = get(ctx, CP.converging_patterns, "Rising Wedge Breakout (down)", nth=1)
    assert one(t) == pytest.approx(99.8)                          # the 6-swing wedge starts at the low of candle 0


def test_falling_wedge_target_is_wedge_start():
    ctx = ctx_from(path_rows([(0, 140), (15, 120), (28, 132), (42, 112), (54, 122), (66, 107), (74, 113), (100, 140)]))
    i, t = get(ctx, CP.converging_patterns, "Falling Wedge Breakout (up)")
    assert one(t) == pytest.approx(132.2)                         # first high of the wedge (candle 28)


def test_wedge_has_no_target_against_its_textbook_direction():
    highs, lows = [(0, 160.0), (10, 170.0)], [(5, 100.0), (15, 120.0)]
    # rising wedge: only a break DOWN has a target (back to the first low); a break up has none
    assert CP._converge_target("Rising Wedge", True, 20, 5, 150.0, 140.0, highs, lows) is None
    assert CP._converge_target("Rising Wedge", False, 20, 5, 150.0, 140.0, highs, lows) == [("target", 100.0)]
    # falling wedge: only a break UP has a target (back to the first high); a break down has none
    assert CP._converge_target("Falling Wedge", False, 20, 5, 150.0, 140.0, highs, lows) is None
    assert CP._converge_target("Falling Wedge", True, 20, 5, 150.0, 140.0, highs, lows) == [("target", 160.0)]
    # a target that would sit on the wrong side of the break is dropped
    assert CP._converge_target("Rising Wedge", False, 20, 5, 150.0, 90.0, highs, lows) is None


# ---------------------------------------------------------------- flags
def test_bull_flag_target_is_pole():
    ctx = ctx_from(path_rows([(0, 60), (40, 80), (52, 110), (58, 101), (63, 108), (68, 100), (72, 105), (80, 125)]))
    i, t = get(ctx, CP.flags, "Bull Flag Breakout")
    row = [r for r in CP.flags(ctx, i) if r[0] == "Bull Flag Breakout"][0]
    line = float(row[2].split()[1].rstrip(","))
    pole = ctx.h[52] - min(ctx.l[37:52])                          # 110.2 - 77.8 = 32.4
    assert one(t) - line == pytest.approx(pole, abs=0.01)     # the line is printed with 2 decimals
    assert pole == pytest.approx(32.4)


def test_bear_flag_target_is_pole():
    ctx = ctx_from(path_rows([(0, 160), (40, 140), (52, 110), (58, 119), (63, 112), (68, 120), (72, 115), (80, 95)]))
    i, t = get(ctx, CP.flags, "Bear Flag Breakout")
    row = [r for r in CP.flags(ctx, i) if r[0] == "Bear Flag Breakout"][0]
    line = float(row[2].split()[1].rstrip(","))
    pole = max(ctx.h[37:52]) - ctx.l[52]
    assert line - one(t) == pytest.approx(pole, abs=0.01)


# ---------------------------------------------------------------- rounding / cup
def test_rounding_bottom_target_is_depth():
    left = [80 + 30 * ((x - 50) / 50) ** 2 for x in range(0, 51)]
    right = [80 + 28 * ((x - 50) / 50) ** 2 for x in range(51, 101)]
    closes = RAMP_UP + left + right + list(np.linspace(108.5, 113, 12))
    ctx = ctx_from(closes_to_rows(closes))
    hits = [(i, r) for i in range(ctx.n) for r in BP.rounding_cup(ctx, i)
            if r[0] == "Rounding Bottom" and "200-candle" in r[2]]
    assert hits
    assert one(hits[0][1][3]) == pytest.approx(140.0)             # rim 110 + depth (110 - 80)


def test_cup_and_handle_target_is_depth():
    left = [80 + 30 * ((x - 50) / 50) ** 2 for x in range(0, 51)]
    right = [80 + 29.9 * ((x - 50) / 50) ** 2 for x in range(51, 101)]
    handle = list(np.linspace(109.9, 104, 8)) + list(np.linspace(104, 108.5, 6)) + list(np.linspace(108.5, 113, 6))
    ctx = ctx_from(closes_to_rows(RAMP_UP + left + right + handle))
    i, t = get(ctx, BP.rounding_cup, "Cup and Handle")
    assert one(t) == pytest.approx(140.0)


def test_rounding_top_target_is_depth():
    left = [120 - 30 * ((x - 50) / 50) ** 2 for x in range(0, 51)]
    right = [120 - 28 * ((x - 50) / 50) ** 2 for x in range(51, 101)]
    ctx = ctx_from(closes_to_rows(RAMP_DOWN + left + right + list(np.linspace(91.5, 87, 12))))
    hits = [(i, r) for i in range(ctx.n) for r in BP.rounding_cup(ctx, i)
            if r[0] == "Rounding Top" and "200-candle" in r[2]]
    assert hits
    assert one(hits[0][1][3]) == pytest.approx(60.0)              # rim 90 - depth (120 - 90)


# ---------------------------------------------------------------- harmonic
def test_gartley_targets_38_and_61():
    ctx = ctx_from(path_rows([(0, 130), (20, 100), (50, 140), (70, 115.28), (85, 127.64), (103, 108.56), (125, 135)]))
    A, D = max(ctx.h[45:56]), min(ctx.l[98:108])
    i, t = get(ctx, BP.harmonic, "Bullish Gartley")
    assert [x[0] for x in t] == ["38.2%", "61.8%"]
    assert t[0][1] == pytest.approx(D + 0.382 * (A - D))          # 108.36 + 0.382 x 31.84
    assert t[1][1] == pytest.approx(D + 0.618 * (A - D))
    assert t[0][1] == pytest.approx(120.52, abs=0.01) and t[1][1] == pytest.approx(128.04, abs=0.01)


def test_bearish_gartley_targets_go_down():
    ctx = ctx_from(path_rows([(0, 70), (20, 100), (50, 60), (70, 84.72), (85, 72.36), (103, 91.44), (125, 65)]))
    A, D = min(ctx.l[45:56]), max(ctx.h[98:108])
    i, t = get(ctx, BP.harmonic, "Bearish Gartley")
    assert t[0][1] == pytest.approx(D + 0.382 * (A - D)) and t[0][1] < D
    assert t[1][1] == pytest.approx(D + 0.618 * (A - D)) and t[1][1] < t[0][1]


def test_abcd_targets():
    ctx = ctx_from(path_rows([(0, 120), (20, 140), (45, 100), (65, 125), (90, 85), (110, 110)]))
    A, D = max(ctx.h[15:26]), min(ctx.l[85:96])
    i, t = get(ctx, BP.harmonic, "Bullish ABCD")
    assert t[0][1] == pytest.approx(D + 0.382 * (A - D)) and t[1][1] == pytest.approx(D + 0.618 * (A - D))
    ctx = ctx_from(path_rows([(0, 120), (20, 100), (45, 140), (65, 115), (90, 155), (110, 130)]))
    A, D = min(ctx.l[15:26]), max(ctx.h[85:96])
    i, t = get(ctx, BP.harmonic, "Bearish ABCD")
    assert t[0][1] == pytest.approx(D + 0.382 * (A - D)) and t[0][1] < D


# ---------------------------------------------------------------- the target travels through the pipeline
def test_target_in_scan_output_and_json():
    import json
    from app import scan
    ctx = ctx_from(path_rows([(0, 180), (50, 120), (65, 135), (80, 119.8), (100, 145)]))
    got = [d for i in range(ctx.n) for d in scan.detect_raw(ctx, i) if d["name"] == "Double Bottom"]
    assert len(got) == 1 and got[0]["target"] == [["target", pytest.approx(150.8)]]
    json.dumps(got[0])                                            # must be storable in the analyses table


def test_patterns_without_a_textbook_target_have_none():
    from app import scan
    rows = trend_prefix(1, 60) + [(260, 261, 259, 259.5)]
    ctx = ctx_from(rows)
    for i in range(ctx.n):
        for d in scan.detect_raw(ctx, i):
            if d["family"] in ("Candlestick",):
                assert d["target"] is None
