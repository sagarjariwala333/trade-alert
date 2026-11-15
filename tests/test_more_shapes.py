"""Batch E: Broadening, Diamond, Inverted Cup and Handle, Cypher, 5-0, Three Drives."""
import numpy as np
from helpers import *
from app.patterns import more_shapes as M, bigpatterns as BP
from test_no_lookahead import synth
from test_big import closes_to_rows, RAMP_DOWN


def flip(rows, k=220.0):
    return [(k - o, k - l, k - h, k - c) for (o, h, l, c) in rows]


def run(fn, rows):
    ctx = ctx_from(rows)
    out = {}
    for i in range(ctx.n):
        for r in fn(ctx, i):
            out.setdefault(r[0], []).append((i, r))
    return out


# ---------------------------------------------------------------- broadening
BROAD = [(0, 60), (40, 100), (55, 94), (75, 108), (95, 88), (115, 118), (125, 100), (150, 75)]


def test_broadening_top_and_bottom():
    f = run(M.broadening, path_rows(BROAD))
    assert list(f) == ["Broadening Top Breakout (down)"] and len(f["Broadening Top Breakout (down)"]) == 1
    assert f["Broadening Top Breakout (down)"][0][1][1] == "bearish"
    up = run(M.broadening, flip(path_rows(BROAD)))
    assert list(up) == ["Broadening Bottom Breakout (up)"] and up["Broadening Bottom Breakout (up)"][0][1][1] == "bullish"


def test_broadening_conditions():
    narrowing = [(0, 60), (40, 100), (55, 94), (75, 98), (95, 90), (115, 96), (125, 92), (150, 75)]
    assert run(M.broadening, path_rows(narrowing)) == {}
    flat_start = [(0, 98), (40, 100)] + BROAD[2:]
    assert run(M.broadening, path_rows(flat_start)) == {}                      # no up trend before
    inside = BROAD[:-2] + [(125, 100), (150, 100)]
    assert run(M.broadening, path_rows(inside)) == {}                          # never closes below the last low
    up_break = BROAD[:-2] + [(125, 112), (150, 140)]
    assert run(M.broadening, path_rows(up_break)) == {}                        # tops break down, not up
    lows_not_lower = [(0, 60), (40, 100), (55, 90), (75, 108), (95, 92), (115, 118), (125, 100), (150, 75)]
    assert run(M.broadening, path_rows(lows_not_lower)) == {}


# ---------------------------------------------------------------- diamond
DIAMOND = [(0, 70), (40, 110), (52, 102), (70, 118), (88, 96), (104, 112), (116, 104), (124, 108.5), (150, 80)]


def test_diamond_top_and_bottom():
    f = run(M.diamond, path_rows(DIAMOND))
    assert list(f) == ["Diamond Top Breakout (down)"], f
    b = run(M.diamond, flip(path_rows(DIAMOND)))
    assert list(b) == ["Diamond Bottom Breakout (up)"], b


def test_diamond_needs_trend_before_and_right_direction():
    flat = [(0, 108), (40, 110)] + DIAMOND[2:]
    assert run(M.diamond, path_rows(flat)) == {}
    up_break = DIAMOND[:-2] + [(124, 108.5), (150, 135)]
    assert run(M.diamond, path_rows(up_break)) == {}


def test_diamond_needs_expanding_then_contracting():
    straight = [(0, 70), (40, 110), (52, 102), (70, 112), (88, 104), (104, 114), (116, 106), (124, 110), (150, 80)]
    assert run(M.diamond, path_rows(straight)) == {}


# ---------------------------------------------------------------- inverted cup and handle
def test_inverted_cup_and_handle():
    left = [120 - 30 * ((x - 50) / 50) ** 2 for x in range(0, 51)]
    right = [120 - 29.9 * ((x - 50) / 50) ** 2 for x in range(51, 101)]
    handle = list(np.linspace(90.1, 96, 8)) + list(np.linspace(96, 91.5, 6)) + list(np.linspace(91.5, 87, 6))
    closes = RAMP_DOWN + left + right + handle
    ctx = ctx_from(closes_to_rows(closes))
    got = [i for i in range(ctx.n) if "Inverted Cup and Handle" in [r[0] for r in BP.rounding_cup(ctx, i)]]
    assert got
    assert not [i for i in range(ctx.n) if "Rounding Top" in [r[0] for r in BP.rounding_cup(ctx, i)]]
    r = [x for x in BP.rounding_cup(ctx, got[0]) if x[0] == "Inverted Cup and Handle"][0]
    assert r[1] == "bearish"


# ---------------------------------------------------------------- harmonic
def harm(rows, name):
    ctx = ctx_from(rows)
    hits = [(i, r) for i in range(ctx.n) for r in (M.xabcd_extra(ctx, i) + M.three_drives(ctx, i)) if r[0] == name]
    return hits


def cypher_points(X=100.0, xa=40.0, b=0.5, c=1.34, d=0.786):
    A = X + xa
    B = A - b * xa
    C = X + c * xa
    D = C - d * (C - X)
    return [(0, 130), (45, X), (75, A), (105, B), (135, C), (165, D), (190, D + 24)]


def test_bullish_and_bearish_cypher():
    hits = harm(path_rows(cypher_points()), "Bullish Cypher")
    assert len(hits) == 1 and hits[0][1][1] == "bullish"
    bear = harm(flip(path_rows(cypher_points())), "Bearish Cypher")
    assert len(bear) == 1 and bear[0][1][1] == "bearish"


def test_cypher_ratio_checks():
    assert harm(path_rows(cypher_points(b=0.75)), "Bullish Cypher") == []        # B too deep
    assert harm(path_rows(cypher_points(b=0.3)), "Bullish Cypher") == []         # B too shallow
    assert harm(path_rows(cypher_points(c=1.1)), "Bullish Cypher") == []         # C does not reach far enough
    assert harm(path_rows(cypher_points(c=1.6)), "Bullish Cypher") == []         # too far
    assert harm(path_rows(cypher_points(d=0.62)), "Bullish Cypher") == []        # D at the wrong place
    assert harm(path_rows(cypher_points(d=0.9)), "Bullish Cypher") == []


def five0_points(xa=30.0, ab=1.4, bc=1.9, cd=0.5):
    X = 120.0
    A = X + xa
    B = A - ab * xa
    C = B + bc * (A - B)
    D = C - cd * (C - B)
    return [(0, 160), (45, X), (75, A), (105, B), (140, C), (175, D), (200, D + 25)]


def test_five_zero():
    hits = harm(path_rows(five0_points()), "Bullish 5-0")
    assert len(hits) == 1 and hits[0][1][1] == "bullish"
    bear = harm(flip(path_rows(five0_points()), 300.0), "Bearish 5-0")
    assert len(bear) == 1 and bear[0][1][1] == "bearish"


def test_five_zero_ratio_checks():
    assert harm(path_rows(five0_points(ab=1.0)), "Bullish 5-0") == []             # B does not go beyond X enough
    assert harm(path_rows(five0_points(ab=1.9)), "Bullish 5-0") == []
    assert harm(path_rows(five0_points(bc=1.4)), "Bullish 5-0") == []
    assert harm(path_rows(five0_points(bc=2.6)), "Bullish 5-0") == []
    assert harm(path_rows(five0_points(cd=0.382)), "Bullish 5-0") == []
    assert harm(path_rows(five0_points(cd=0.618)), "Bullish 5-0") == []


def drives_points(r1=0.618, e2=1.272, r2=0.618, e3=1.272):
    P0, D1 = 150.0, 130.0
    C1 = D1 + r1 * (P0 - D1)
    D2 = C1 - e2 * (C1 - D1)
    C2 = D2 + r2 * (C1 - D2)
    D3 = C2 - e3 * (C2 - D2)
    return [(0, 110), (40, P0), (80, D1), (120, C1), (160, D2), (200, C2), (240, D3), (280, D3 + 16)]


def test_three_drives():
    hits = harm(path_rows(drives_points()), "Bullish Three Drives")
    assert len(hits) == 1 and hits[0][1][1] == "bullish"
    bear = harm(flip(path_rows(drives_points()), 260.0), "Bearish Three Drives")
    assert len(bear) == 1 and bear[0][1][1] == "bearish"
    assert harm(path_rows(drives_points(e2=1.618, e3=1.618)), "Bullish Three Drives")


def test_three_drives_ratio_checks():
    assert harm(path_rows(drives_points(r1=0.3)), "Bullish Three Drives") == []
    assert harm(path_rows(drives_points(r2=0.9)), "Bullish Three Drives") == []
    assert harm(path_rows(drives_points(e2=0.9)), "Bullish Three Drives") == []
    assert harm(path_rows(drives_points(e3=2.0)), "Bullish Three Drives") == []


# ---------------------------------------------------------------- general
def test_no_lookahead_and_speed():
    import time
    t = time.time()
    for seed in (41, 42, 43):
        rows = synth(2200, seed)
        full = ctx_from(rows)
        def allr(ctx, i):
            return sorted((r[0], r[1], r[2]) for fn in (M.broadening, M.diamond, M.xabcd_extra, M.three_drives) for r in fn(ctx, i))
        ref = {i: allr(full, i) for i in range(len(rows))}
        for m in (700, 1300, 1900, 2199):
            part = ctx_from(rows[:m])
            for i in range(max(0, m - 40), m):
                assert allr(part, i) == ref[i], (seed, m, i)
    assert time.time() - t < 20


def test_diamond_with_a_bounce_swing_before_the_break():
    path = [(0, 70), (40, 110), (52, 102), (70, 118), (88, 96), (104, 114), (116, 100), (124, 106), (135, 104), (150, 78)]
    f = run(M.diamond, path_rows(path))
    assert list(f) == ["Diamond Top Breakout (down)"] and len(f["Diamond Top Breakout (down)"]) == 1
    # the swing after the third low is known by the time of the break
    ctx = ctx_from(path_rows(path))
    i = f["Diamond Top Breakout (down)"][0][0]
    from app.patterns import chartpatterns as CP
    assert [x[0] for x in CP._swings(ctx, i)][-2:] == ['L', 'H']


def test_diamond_only_the_first_close_through_counts():
    path = [(0, 70), (40, 110), (52, 102), (70, 118), (88, 96), (104, 114), (116, 100), (124, 106), (128, 99.5), (134, 104), (140, 100), (150, 78)]
    f = run(M.diamond, path_rows(path))
    assert len(f.get("Diamond Top Breakout (down)", [])) == 1


def test_broadening_only_the_first_close_through_counts():
    path = BROAD[:-2] + [(120, 86), (123, 89.5), (126, 84), (140, 70)]
    f = run(M.broadening, path_rows(path))
    assert len(f.get("Broadening Top Breakout (down)", [])) == 1


def test_harmonics_complete_only_on_the_candle_the_last_swing_is_confirmed():
    for pts, name in ((cypher_points(), "Bullish Cypher"), (five0_points(), "Bullish 5-0"), (drives_points(), "Bullish Three Drives")):
        rows = path_rows(pts)
        ctx = ctx_from(rows)
        hits = [i for i, _ in harm(rows, name)]
        assert len(hits) == 1
        ss = ctx.sw_chart
        assert hits[0] in ss.conf


def test_broadening_bottom_needs_down_trend_before():
    flat_start = [(0, 98), (40, 100)] + BROAD[2:]
    assert run(M.broadening, flip(path_rows(flat_start))) == {}


def test_diamond_ignored_after_the_lines_have_met():
    path = [(0, 70), (40, 110), (52, 102), (70, 118), (88, 96), (104, 112), (116, 103), (124, 109), (140, 109.3), (150, 95)]
    ctx = ctx_from(path_rows(path))
    assert [i for i in range(ctx.n) if M.diamond(ctx, i)] == []


def test_diamond_apex_guard_on_known_random_cases():
    """On these (seed, candle) pairs the two lines have already crossed; a close 'through' them is not a breakout."""
    for seed, i in ((8, 1456), (13, 1725), (14, 410), (22, 864), (26, 1000), (31, 983), (43, 2014), (49, 1699)):
        ctx = ctx_from(synth(3000, seed))
        assert M.diamond(ctx, i) == [], (seed, i)


def test_targets_only_where_the_textbook_has_one():
    """Diamond: its height. Cypher / 5-0 / Three Drives: the usual 38.2% / 61.8% bounce. Broadening: none."""
    f = run(M.broadening, path_rows(BROAD))
    assert all(len(r[1]) == 3 for v in f.values() for r in v)               # (name, bias, detail) only
    d = run(M.diamond, path_rows(DIAMOND))["Diamond Top Breakout (down)"][0][1]
    assert d[3][0][0] == "target" and d[3][0][1] < 96
    h = harm(path_rows(cypher_points()), "Bullish Cypher")[0][1]
    assert [x[0] for x in h[3]] == ["38.2%", "61.8%"]
    assert h[3][0][1] < h[3][1][1]                                           # bullish: the 38.2% bounce is the nearer one
