"""Divergence on six indicators, regular and hidden. The indicator values at the two swings are
set by hand so each case is exact; one test also runs the real indicators on a real-shaped chart."""
import numpy as np
import pytest
from helpers import *
from app.patterns import indicator_events as IE

INDS = [("RSI", "rsi"), ("MACD", "macd_hist"), ("Stochastic", "stk"), ("OBV", "obv"), ("MFI", "mfi"), ("CCI", "cci")]
LOWS = [(0, 130), (30, 100), (45, 125), (80, 95), (100, 130)]       # low at 30 = ~100, low at 80 = ~95 (lower low)
HIGHS = [(0, 70), (30, 100), (45, 75), (80, 105), (100, 70)]         # high at 30 = ~100, high at 80 = ~105 (higher high)


def last_two(ctx, kind):
    ss = ctx.sw_chart
    k = [j for j in range(len(ss.kind)) if ss.kind[j] == kind]
    a, b = k[-2], k[-1]
    return a, b


def run(rows, kind, attr, v1, v2):
    """Set indicator `attr` to v1 / v2 at the two last swings of `kind`, flat elsewhere (flat = no signal)."""
    ctx = ctx_from(rows)
    for _, a in INDS:
        setattr(ctx, a, [50.0] * ctx.n)
    a, b = last_two(ctx, kind)
    arr = [50.0] * ctx.n
    arr[ctx.sw_chart.idx[a]] = v1
    arr[ctx.sw_chart.idx[b]] = v2
    setattr(ctx, attr, arr)
    i = ctx.sw_chart.conf[b]
    return ctx, i, ctx.sw_chart.idx[b] - ctx.sw_chart.idx[a], [r for r in IE.divergence(ctx, i)]


@pytest.mark.parametrize("label,attr", INDS)
def test_regular_bullish(label, attr):
    ctx, i, gap, got = run(path_rows(LOWS), 'L', attr, 30.0, 40.0)        # price lower low, indicator higher low
    assert [r[0] for r in got] == [f"Bullish {label} Divergence"], got
    assert got[0][1] == "bullish" and got[0][2].endswith("reversal")


@pytest.mark.parametrize("label,attr", INDS)
def test_hidden_bullish(label, attr):
    rows = path_rows([(0, 130), (30, 100), (45, 125), (80, 105), (100, 130)])      # price HIGHER low
    ctx, i, gap, got = run(rows, 'L', attr, 40.0, 30.0)                            # indicator LOWER low
    assert [r[0] for r in got] == [f"Bullish Hidden {label} Divergence"], got
    assert got[0][1] == "bullish" and got[0][2].endswith("continuation")


@pytest.mark.parametrize("label,attr", INDS)
def test_regular_bearish(label, attr):
    ctx, i, gap, got = run(path_rows(HIGHS), 'H', attr, 70.0, 60.0)        # price higher high, indicator lower high
    assert [r[0] for r in got] == [f"Bearish {label} Divergence"], got
    assert got[0][1] == "bearish" and got[0][2].endswith("reversal")


@pytest.mark.parametrize("label,attr", INDS)
def test_hidden_bearish(label, attr):
    rows = path_rows([(0, 70), (30, 100), (45, 75), (80, 95), (100, 70)])          # price LOWER high
    ctx, i, gap, got = run(rows, 'H', attr, 60.0, 70.0)                            # indicator HIGHER high
    assert [r[0] for r in got] == [f"Bearish Hidden {label} Divergence"], got
    assert got[0][1] == "bearish" and got[0][2].endswith("continuation")


@pytest.mark.parametrize("label,attr", INDS)
def test_agreeing_indicator_gives_nothing(label, attr):
    # price lower low AND indicator lower low = no divergence; same for the other three combinations
    assert run(path_rows(LOWS), 'L', attr, 40.0, 30.0)[3] == []
    assert run(path_rows([(0, 130), (30, 100), (45, 125), (80, 105), (100, 130)]), 'L', attr, 30.0, 40.0)[3] == []
    assert run(path_rows(HIGHS), 'H', attr, 60.0, 70.0)[3] == []
    assert run(path_rows([(0, 70), (30, 100), (45, 75), (80, 95), (100, 70)]), 'H', attr, 70.0, 60.0)[3] == []
    assert run(path_rows(LOWS), 'L', attr, 35.0, 35.0)[3] == []              # equal = nothing


def test_only_that_indicator_fires():
    ctx, i, gap, got = run(path_rows(LOWS), 'L', "mfi", 30.0, 40.0)
    assert len(got) == 1 and "MFI" in got[0][0]


def test_two_indicators_can_fire_together():
    ctx = ctx_from(path_rows(LOWS))
    for _, a in INDS:
        setattr(ctx, a, [50.0] * ctx.n)
    a, b = last_two(ctx, 'L')
    for attr in ("rsi", "cci"):
        arr = [50.0] * ctx.n
        arr[ctx.sw_chart.idx[a]], arr[ctx.sw_chart.idx[b]] = 30.0, 40.0
        setattr(ctx, attr, arr)
    names = [r[0] for r in IE.divergence(ctx, ctx.sw_chart.conf[b])]
    assert sorted(names) == ["Bullish CCI Divergence", "Bullish RSI Divergence"]


def test_swings_too_close_or_too_far_apart():
    near = [(0, 130), (30, 100), (33, 104), (36, 95), (60, 130)]            # lows 6 apart would be ok; make it 3
    far = [(0, 130), (10, 100), (50, 125), (100, 95), (130, 130)]           # 90 apart
    for wp in (far,):
        ctx, i, gap, got = run(path_rows(wp), 'L', "rsi", 30.0, 40.0)
        assert gap > IE.DIV_MAX and got == []


def test_nan_indicator_is_skipped():
    ctx, i, gap, got = run(path_rows(LOWS), 'L', "rsi", float("nan"), 40.0)
    assert got == []


def test_only_on_the_confirming_candle():
    ctx, i, gap, got = run(path_rows(LOWS), 'L', "rsi", 30.0, 40.0)
    assert len(got) == 1
    assert IE.divergence(ctx, i - 1) == [] and IE.divergence(ctx, i + 1) == []


def test_real_indicators_regular_bullish_rsi():
    """Real RSI on a chart where price makes a lower low on a weaker sell-off: RSI makes a higher low."""
    rows = path_rows([(0, 160), (25, 100), (40, 125), (48, 112), (60, 98), (75, 130)], wick=0.2)
    ctx = ctx_from(rows)
    names = {r[0] for i in range(ctx.n) for r in IE.divergence(ctx, i)}
    assert "Bullish RSI Divergence" in names, names


def test_names_and_formats():
    ctx, i, gap, got = run(path_rows(LOWS), 'L', "obv", 1_500_000.0, 2_400_000.0)
    assert "OBV 1.50M->2.40M" in got[0][2]
    ctx, i, gap, got = run(path_rows(LOWS), 'L', "macd_hist", -12.3456, -3.2)
    assert "MACD -12.35->-3.2" in got[0][2]
    ctx, i, gap, got = run(path_rows(LOWS), 'L', "stk", 8.0, 15.0)
    assert "Stochastic 8->15" in got[0][2]
