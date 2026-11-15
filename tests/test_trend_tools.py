"""Batch A signals: more indicators + VWAP / Volume Profile."""
import numpy as np
from helpers import *
from app import scan
from app.patterns import trend_tools as T
from test_no_lookahead import synth

NAMES = [
    "Supertrend Flip Up", "Supertrend Flip Down", "Parabolic SAR Flip Up", "Parabolic SAR Flip Down",
    "Ichimoku Cloud Break (up)", "Ichimoku Cloud Break (down)", "Ichimoku TK Cross (bullish)", "Ichimoku TK Cross (bearish)",
    "Squeeze Release (up)", "Squeeze Release (down)", "Donchian Breakout (up)", "Donchian Breakout (down)",
    "Stochastic RSI Bullish Cross (oversold)", "Stochastic RSI Bearish Cross (overbought)",
    "Williams %R leaves oversold (-80)", "Williams %R leaves overbought (-20)",
    "Awesome Oscillator crosses above zero", "Awesome Oscillator crosses below zero",
    "RSI Trendline Break (up)", "RSI Trendline Break (down)",
    "Anchored VWAP Bounce (from swing low)", "Anchored VWAP Rejection (from swing high)",
    "Anchored VWAP Break (up)", "Anchored VWAP Break (down)",
    "POC Cross (up)", "POC Cross (down)", "Value Area Breakout (up)", "Value Area Breakout (down)",
    "Value Area Low Bounce", "Value Area High Rejection",
]


def all_fires(ctx):
    out = {}
    for i in range(ctx.n):
        for fn in (T.more_indicators, T.vwap_profile):
            for r in fn(ctx, i):
                out.setdefault(r[0], []).append(i)
    return out


def test_every_name_fires_on_some_data_and_bias_is_right():
    seen = set()
    for seed in (1, 2, 3, 4):
        ctx = ctx_from(synth(4000, seed))
        for i in range(ctx.n):
            for fn in (T.more_indicators, T.vwap_profile):
                for name, bias, _ in fn(ctx, i):
                    seen.add(name)
                    low = name.lower()
                    if "(up)" in low or "bullish" in low or "above" in low or "flip up" in low or "bounce" in low or "oversold" in low:
                        assert bias == "bullish", name
                    if "(down)" in low or "bearish" in low or "below" in low or "flip down" in low or "rejection" in low or "overbought" in low:
                        assert bias == "bearish", name
    missing = [n for n in NAMES if n not in seen and n not in ("Squeeze Release (up)", "Squeeze Release (down)")]
    assert not missing, missing


def test_no_lookahead_many_seeds():
    total = 0
    for seed in (11, 12, 13):
        rows = synth(1800, seed)
        full = ctx_from(rows)
        ref = {i: sorted((r[0], r[1], r[2]) for fn in (T.more_indicators, T.vwap_profile) for r in fn(full, i))
               for i in range(len(rows))}
        for m in (500, 777, 1100, 1500, 1799):
            part = ctx_from(rows[:m])
            for i in range(max(0, m - 40), m):
                got = sorted((r[0], r[1], r[2]) for fn in (T.more_indicators, T.vwap_profile) for r in fn(part, i))
                total += len(got)
                assert got == ref[i], (seed, m, i, got, ref[i])
    assert total > 20


def test_supertrend_flips_up_after_down_trend_reverses():
    rows = trend_prefix(-1, 80, 300, 1.0) + trend_prefix(1, 60, 220, 2.0)
    f = all_fires(ctx_from(rows))
    assert any(i >= 80 for i in f.get("Supertrend Flip Up", []))
    assert not any(i < 40 for i in f.get("Supertrend Flip Up", []))


def test_donchian_breakout_up_only_when_close_above_prior_20_highs():
    rows = [(100, 101, 99, 100)] * 60 + [(100, 103, 100, 102.5)]
    ctx = ctx_from(rows)
    assert "Donchian Breakout (up)" in names_at(ctx, 60, T.more_indicators)
    rows2 = [(100, 101, 99, 100)] * 60 + [(100, 100.9, 100, 100.5)]
    assert "Donchian Breakout (up)" not in names_at(ctx_from(rows2), 60, T.more_indicators)


def test_donchian_breakout_down():
    rows = [(100, 101, 99, 100)] * 60 + [(100, 100, 97, 97.5)]
    assert "Donchian Breakout (down)" in names_at(ctx_from(rows), 60, T.more_indicators)


def test_williams_r_leaves_oversold():
    rows = trend_prefix(-1, 60, 300, 1.0) + trend_prefix(1, 30, 240, 1.5)
    f = all_fires(ctx_from(rows))
    assert f.get("Williams %R leaves oversold (-80)")


def test_awesome_oscillator_zero_cross_up():
    rows = trend_prefix(-1, 70, 300, 1.0) + trend_prefix(1, 70, 230, 1.5)
    f = all_fires(ctx_from(rows))
    assert f.get("Awesome Oscillator crosses above zero")


def test_ichimoku_tk_cross_bullish_in_recovery():
    rows = trend_prefix(-1, 70, 300, 1.0) + trend_prefix(1, 50, 230, 1.5)
    f = all_fires(ctx_from(rows))
    assert f.get("Ichimoku TK Cross (bullish)")


def test_psar_flips_with_trend_change():
    rows = trend_prefix(1, 50, 100, 1.0) + trend_prefix(-1, 40, 150, 1.5)
    f = all_fires(ctx_from(rows))
    assert any(i >= 50 for i in f.get("Parabolic SAR Flip Down", []))


def test_squeeze_release_up():
    flat = [(100 + (0.05 if k % 2 else -0.05), 100.15, 99.85, 100 + (0.05 if k % 2 else -0.05)) for k in range(120)]
    # noisy start so ATR is big, then very quiet (bands inside keltner), then a push up
    noisy = [(100, 102, 98, 100 + (1 if k % 2 else -1)) for k in range(60)]
    rows = noisy + flat[:40] + [(100, 103, 100, 102.5), (102.5, 105, 102.4, 104.5)]
    f = all_fires(ctx_from(rows))
    assert f.get("Squeeze Release (up)")


def test_squeeze_needs_min_length():
    noisy = [(100, 102, 98, 100 + (1 if k % 2 else -1)) for k in range(60)]
    quiet = [(100, 100.1, 99.9, 100.02)] * 3
    rows = noisy + quiet + [(100, 103, 100, 102.5)]
    assert not all_fires(ctx_from(rows)).get("Squeeze Release (up)")


def test_stoch_rsi_cross_only_in_extreme_zone():
    ctx = ctx_from(synth(3000, 1))
    n_hit = 0
    for i in range(ctx.n):
        for name, _, _ in T.more_indicators(ctx, i):
            if name.startswith("Stochastic RSI"):
                n_hit += 1
    assert n_hit > 0
    flat = ctx_from([(100, 101, 99, 100)] * 120)
    assert not any(n.startswith("Stochastic RSI") for i in range(120) for n, _, _ in T.more_indicators(flat, i))


def test_value_area_breakout_up_needs_profile():
    # a profile exists only after VP_WINDOW candles
    rows = synth(90, 3)
    assert not any(n.startswith(("POC", "Value Area")) for i in range(90) for n, _, _ in T.vwap_profile(ctx_from(rows), i))


def test_poc_cross_up_on_synthetic_profile():
    # 100 candles of heavy volume at 100, then price below, then closes back above
    base = [(100, 100.5, 99.5, 100, 1000)] * 100
    dip = [(100, 100, 96, 96.5, 10)] + [(96.5, 97, 96, 96.5, 10)] * 9
    up = [(96.5, 101, 96.5, 100.8, 10)]
    rows = base + dip + up
    ctx = ctx_from(rows)
    got = [i for i in range(ctx.n) if "POC Cross (up)" in names_at(ctx, i, T.vwap_profile)]
    assert got and got[0] >= 110


def test_profile_value_area_share():
    h = np.array([101.0] * 100)
    l = np.array([99.0] * 100)
    v = np.ones(100)
    poc, vah, val = T._profile(h, l, v, 99)
    assert val < poc < vah
    assert abs((vah - val) - 2 * 0.70) < 0.2


def test_profile_none_when_flat():
    assert T._profile(np.full(100, 5.0), np.full(100, 5.0), np.ones(100), 99) is None


def test_scan_speed():
    import time
    ctx = ctx_from(synth(6000, 9))
    t = time.time()
    for i in range(ctx.n):
        T.more_indicators(ctx, i)
        T.vwap_profile(ctx, i)
    assert time.time() - t < 6


def _ref_vwap(ctx, a, i):
    pv = vv = 0.0
    for k in range(a, i + 1):
        pv += (ctx.h[k] + ctx.l[k] + ctx.c[k]) / 3 * ctx.v[k]
        vv += ctx.v[k]
    return pv / vv


def _ref_vwap_fires(ctx):
    """Independent re-calculation of the four VWAP signals, straight from the definition."""
    sw = ctx.sw_chart
    out = {"low": [], "high": [], "bu": [], "bd": []}
    for i in range(1, ctx.n):
        if not ctx.ok(i):
            continue
        lows = [sw.idx[j] for j in range(len(sw.idx)) if sw.kind[j] == 'L' and sw.conf[j] <= i]
        highs = [sw.idx[j] for j in range(len(sw.idx)) if sw.kind[j] == 'H' and sw.conf[j] <= i]
        if lows and lows[-1] <= i - 1:
            a = lows[-1]
            w, wp = _ref_vwap(ctx, a, i), _ref_vwap(ctx, a, i - 1)
            if ctx.l[i] <= w and ctx.c[i] > w and ctx.c[i] > ctx.o[i] and ctx.c[i - 1] > wp:
                out["low"].append(i)
            elif ctx.c[i] < w and ctx.c[i - 1] >= wp:
                out["bd"].append(i)
        if highs and highs[-1] <= i - 1:
            a = highs[-1]
            w, wp = _ref_vwap(ctx, a, i), _ref_vwap(ctx, a, i - 1)
            if ctx.h[i] >= w and ctx.c[i] < w and ctx.c[i] < ctx.o[i] and ctx.c[i - 1] < wp:
                out["high"].append(i)
            elif ctx.c[i] > w and ctx.c[i - 1] <= wp:
                out["bu"].append(i)
    return out


def test_anchored_vwap_matches_independent_calculation():
    ctx = ctx_from(synth(900, 7))
    ref = _ref_vwap_fires(ctx)
    f = all_fires(ctx)
    assert f.get("Anchored VWAP Bounce (from swing low)", []) == ref["low"]
    assert f.get("Anchored VWAP Rejection (from swing high)", []) == ref["high"]
    assert f.get("Anchored VWAP Break (up)", []) == ref["bu"]
    assert f.get("Anchored VWAP Break (down)", []) == ref["bd"]
    assert sum(len(v) for v in ref.values()) > 20


def test_squeeze_release_always_after_min_length():
    n = 0
    for seed in (1, 2, 3, 4, 5):
        ctx = ctx_from(synth(6000, seed))
        for i in range(ctx.n):
            for name, _, d in T.more_indicators(ctx, i):
                if name.startswith("Squeeze Release"):
                    n += 1
                    assert int(d.split()[2]) >= 6, d
    assert n > 0


def test_poc_uses_profile_of_the_last_refresh_candle_only():
    ctx = ctx_from(synth(1500, 3))
    checked = 0
    for i in range(ctx.n):
        for name, _, d in T.vwap_profile(ctx, i):
            if name.startswith("POC Cross"):
                s = (i // T.VP_STEP) * T.VP_STEP
                poc = T._profile(ctx.np_h, ctx.np_l, ctx.np_v, s)[0]
                assert d == f"poc {poc:.2f}", (i, d, poc)
                checked += 1
    assert checked > 10


def test_rsi_trendline_break_uses_two_pivots_at_least_5_apart():
    n = 0
    for seed in (1, 2):
        ctx = ctx_from(synth(2500, seed))
        hi, lo = T._pivots(list(ctx.rsi), 3)
        for i in range(ctx.n):
            for name, _, _ in T.more_indicators(ctx, i):
                if name.startswith("RSI Trendline Break"):
                    piv = hi if "(up)" in name else lo
                    known = [p for p in piv if p[2] <= i]
                    assert len(known) >= 2 and known[-1][0] - known[-2][0] >= 5, (name, i)
                    n += 1
    assert n > 10
