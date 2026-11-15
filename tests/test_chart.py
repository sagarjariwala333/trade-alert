from helpers import *
from app.patterns import chartpatterns as CP


def test_double_top():
    rows = path_rows([(0, 60), (50, 120), (65, 105), (80, 120.3), (100, 95)])
    ctx = ctx_from(rows)
    got = fires(ctx, CP.double_triple, "Double Top")
    assert len(got) == 1, got
    i = got[0]
    assert ctx.c[i] < 105 <= ctx.c[i - 1]
    assert i > 80                      # only after the neckline broke


def test_double_bottom():
    rows = path_rows([(0, 180), (50, 120), (65, 135), (80, 119.8), (100, 145)])
    ctx = ctx_from(rows)
    got = fires(ctx, CP.double_triple, "Double Bottom")
    assert len(got) == 1, got


def test_triple_top():
    rows = path_rows([(0, 60), (50, 120), (62, 105), (74, 120.2), (86, 105.5), (98, 119.8), (125, 90)])
    ctx = ctx_from(rows)
    assert len(fires(ctx, CP.double_triple, "Triple Top")) == 1
    assert fires(ctx, CP.double_triple, "Double Top") == []


def test_head_shoulders():
    rows = path_rows([(0, 80), (50, 100), (60, 90), (80, 115), (100, 90), (115, 100), (150, 70)])
    ctx = ctx_from(rows)
    got = fires(ctx, CP.head_shoulders, "Head and Shoulders")
    assert len(got) == 1, got
    assert got[0] > 115


def test_inverse_head_shoulders():
    rows = path_rows([(0, 140), (50, 120), (60, 130), (80, 105), (100, 130), (115, 120), (150, 150)])
    ctx = ctx_from(rows)
    got = fires(ctx, CP.head_shoulders, "Inverse Head and Shoulders")
    assert len(got) == 1, got


def test_ascending_triangle_breakout():
    rows = path_rows([(0, 90), (20, 110), (35, 96), (50, 110), (62, 102), (74, 110), (95, 130)])
    ctx = ctx_from(rows)
    got = fires(ctx, CP.converging_patterns, "Ascending Triangle Breakout (up)")
    assert len(got) == 1, got
    assert got[0] > 74


def test_descending_triangle_breakout():
    rows = path_rows([(0, 130), (20, 110), (35, 124), (50, 110), (62, 118), (74, 110), (95, 90)])
    ctx = ctx_from(rows)
    got = fires(ctx, CP.converging_patterns, "Descending Triangle Breakout (down)")
    assert len(got) == 1, got


def test_symmetrical_triangle():
    rows = path_rows([(0, 100), (15, 130), (30, 105), (45, 124), (58, 110), (68, 119), (76, 113), (100, 135)])
    ctx = ctx_from(rows)
    names = {r[0] for i in range(ctx.n) for r in CP.converging_patterns(ctx, i)}
    assert "Symmetrical Triangle Breakout (up)" in names, names


def test_rising_wedge_down():
    rows = path_rows([(0, 100), (15, 120), (28, 108), (42, 128), (54, 118), (66, 133), (74, 127), (100, 100)])
    ctx = ctx_from(rows)
    names = {r[0] for i in range(ctx.n) for r in CP.converging_patterns(ctx, i)}
    assert "Rising Wedge Breakout (down)" in names, names


def test_rectangle():
    rows = path_rows([(0, 100), (15, 120), (30, 100.2), (45, 120.1), (60, 99.9), (75, 119.9), (82, 105), (92, 100.3), (110, 80)])
    ctx = ctx_from(rows)
    names = {r[0] for i in range(ctx.n) for r in CP.converging_patterns(ctx, i)}
    assert any(n.startswith("Rectangle") for n in names), names


def test_no_lookahead_chart():
    rows = path_rows([(0, 60), (50, 120), (65, 105), (80, 120.3), (100, 95), (120, 70)])
    full = ctx_from(rows)
    for m in (70, 88, 95):
        part = ctx_from(rows[:m])
        for i in range(m - 12, m):
            for fn in (CP.double_triple, CP.head_shoulders, CP.converging_patterns, CP.flags):
                assert fn(part, i) == fn(full, i)


def test_bull_bear_flag():
    rows = path_rows([(0, 60), (40, 80), (52, 110), (58, 101), (63, 108), (68, 100), (72, 105), (80, 125)])
    ctx = ctx_from(rows)
    assert fires(ctx, CP.flags, "Bull Flag Breakout") == [73]
    rows = path_rows([(0, 160), (40, 140), (52, 110), (58, 119), (63, 112), (68, 120), (72, 115), (80, 95)])
    ctx = ctx_from(rows)
    assert fires(ctx, CP.flags, "Bear Flag Breakout") == [73]
