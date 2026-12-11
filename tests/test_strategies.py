"""Common Strategy: the strategies (single and mixes), their editable numbers, and the limits of those numbers."""
import json

import numpy as np
import pytest

from helpers import make_candles
from app import indicators as I, scan, strat_math as M, strategies as S
from app.engine import Ctx

CT = 1_800_000_000_000
NEW = {"crt", "silver_bullet", "power_of_3"}          # tested in test_strategies_price_action.py
REUSED = {"golden_cross", "stoch_rsi", "bollinger_bounce", "bollinger_squeeze", "donchian", "ichimoku", "supertrend", "parabolic_sar",
          "williams_r", "awesome", "anchored_vwap", "value_area", "ttm_squeeze"}


def regime_series(n=1500, seed=7):
    r = np.random.default_rng(seed)
    k = n // 3
    ret = np.concatenate([r.normal(0.0004, 0.01, k), r.normal(-0.0004, 0.012, k), r.normal(0, 0.006, n - 2 * k)])
    c = 20000 * np.exp(np.cumsum(ret))
    o = np.concatenate(([c[0]], c[:-1]))
    h = np.maximum(o, c) * (1 + abs(r.normal(0, 0.004, n)))
    l = np.minimum(o, c) * (1 - abs(r.normal(0, 0.004, n)))
    v = abs(r.normal(1000, 300, n)) + 50
    return np.column_stack([o, h, l, c, v])


@pytest.fixture(scope="module")
def big():
    return Ctx(make_candles(regime_series()), "1h")


def flat_ctx(n=300):
    rows = [(100.0, 100.5, 99.5, 100.0, 100.0)] * n
    return Ctx(make_candles(rows), "1h")


def P(key, **kw):
    return S.clean_params(key, kw)


# ---------------------------------------------------------------- the list
def test_the_list_is_what_we_say_it_is():
    assert len(S.SPECS) == 63 == len(S.KEYS) == len(set(S.KEYS)) and len(S.SINGLE_KEYS) == 44 and len(S.MIX_KEYS) == 19
    cat = S.catalog()
    assert [c["key"] for c in cat] == S.KEYS
    assert {c["group"] for c in cat} == {"single", "mix"} and sum(c["group"] == "mix" for c in cat) == 19
    for c in cat:
        assert c["name"].strip() and 10 < len(c["text"]) <= 220 and c["text"].endswith((".", ")"))
        assert c["params"], c["key"]                                   # every strategy has numbers to change
    assert len({c["name"] for c in cat}) == 63
    assert S.NAME["ema_9_21"] == "EMA Cross 9/21" and S.KEYS[0] == "ema_price" and S.KEYS[-1] == "mix_sweep_fvg"
    assert all(k.startswith("mix_") for k in S.MIX_KEYS) and not any(k.startswith("mix_") for k in S.SINGLE_KEYS)
    assert S.SINGLE_KEYS + S.MIX_KEYS == S.KEYS


# ---------------------------------------------------------------- helper functions
def test_cross_helpers():
    a, b = [1, 2, 3, 2, 1], [2, 2, 2, 2, 2]
    assert S.cx(a, b).tolist() == [0, 0, 1, 0, -1]                  # touching (2 vs 2) is not a cross; 3 above after 2 is
    assert S.cx([1, 2, 3], 2).tolist() == [0, 0, 1]
    assert S.cx([np.nan, 1, 3], [1, 2, 2]).tolist() == [0, 0, 1]
    assert S.flip([0, 1, 1, -1, -1, 1, 0, -1]).tolist() == [0, 0, 0, -1, 0, 1, 0, 0]
    assert S.newly([0, 1, 1, 0, 0, 0], [0, 0, 0, 0, 1, 1]).tolist() == [0, 1, 0, 0, -1, 0]
    assert S.levels([25, 31, 40, 69, 71, 69], 30, 70).tolist() == [0, 1, 0, 0, 0, -1]
    assert S.both_ways([1, 1, 0, 0], [0, 1, 1, 0]).tolist() == [1, 0, -1, 0]


def test_levels_exact():
    assert S.levels([29, 31], 30, 70).tolist() == [0, 1]
    assert S.levels([30, 31], 30, 70).tolist() == [0, 1]            # from exactly 30 up counts as climbing back
    assert S.levels([31, 29], 30, 70).tolist() == [0, 0]            # falling through 30 is not a signal
    assert S.levels([71, 69], 30, 70).tolist() == [0, -1]
    assert S.levels([70, 69], 30, 70).tolist() == [0, -1]
    assert S.levels([69, 71], 30, 70).tolist() == [0, 0]


# ---------------------------------------------------------------- the numbers: limits, checks, saved form
def test_every_setting_is_sane():
    for k in S.KEYS:
        spec = S.SPECS[k]
        names = [p.name for p in spec["params"]]
        assert len(names) == len(set(names)), k
        for p in spec["params"]:
            assert p.label.strip() and p.kind in ("int", "float")
            assert p.lo < p.hi, (k, p.name)
            assert p.lo <= p.default <= p.hi, (k, p.name)
            assert isinstance(p.default, int) == (p.kind == "int")
            if p.kind == "int":
                assert p.hi <= 500 and (p.lo >= 1 or p.hi < 0 or (k, p.name) == ("silver_bullet", "start")), (k, p.name)     # a length can never be 0 or huge (only the negative Williams levels go below 1)
        d = S.defaults(k)
        assert S.clean_params(k, {}) == d == S.clean_params(k, None) == S.clean_params(k, d)    # the defaults pass their own checks
        assert json.loads(S.canon(d)) == d


def test_the_limits_are_in_the_catalog():
    cat = {c["key"]: c for c in S.catalog()}
    f = {p["name"]: p for p in cat["ema_9_21"]["params"]}
    assert f["fast"] == {"name": "fast", "label": "Fast", "default": 9, "min": 2, "max": 400, "kind": "int"}
    json.dumps(S.catalog())


def test_clean_params_fills_rounds_and_refuses():
    assert P("ema_9_21", fast=5) == {"fast": 5, "slow": 21}
    assert P("ema_9_21", fast=5.0)["fast"] == 5 and isinstance(P("ema_9_21", fast=5.0)["fast"], int)
    assert P("supertrend", mult=2.55556)["mult"] == 2.5556                          # four decimals
    assert P("supertrend", mult=3)["mult"] == 3.0 and isinstance(P("supertrend", mult=3)["mult"], float)
    for bad in (dict(fast=True), dict(fast="5"), dict(fast=None), dict(fast=float("nan")), dict(fast=float("inf")), dict(fast=-float("inf")),
                dict(fast=5.5), dict(fast=[5]), dict(fast={}), dict(nope=1), dict(fast=5, nope=1)):
        with pytest.raises(ValueError):
            P("ema_9_21", **bad)
    for raw in ([], "x", 5, [("fast", 5)]):
        with pytest.raises(ValueError):
            S.clean_params("ema_9_21", raw)
    with pytest.raises(ValueError, match="no such strategy"):
        S.clean_params("nope", {})
    with pytest.raises(ValueError):
        S.clean_params(None, {})


def test_limits_are_exact_for_every_number():
    """Smallest and largest allowed pass, one step outside fails, for each number of each strategy (the cross checks are held aside)."""
    for k in S.KEYS:
        for p in S.SPECS[k]["params"]:
            step = 1 if p.kind == "int" else 0.0001
            assert p.clean(p.lo) == p.lo and p.clean(p.hi) == p.hi
            with pytest.raises(ValueError):
                p.clean(p.lo - step)
            with pytest.raises(ValueError):
                p.clean(p.hi + step)


def test_cross_checks():
    for key, bad in (("ema_9_21", dict(fast=21)), ("ema_9_21", dict(fast=30)), ("macd_signal", dict(macd_fast=26)), ("macd_zero", dict(macd_fast=40)),
                     ("rsi_levels", dict(low=70)), ("rsi_levels", dict(low=80)), ("stochastic", dict(low=80)), ("stoch_rsi", dict(low=90)),
                     ("ichimoku", dict(tenkan=26)), ("ichimoku", dict(kijun=52)), ("parabolic_sar", dict(max=0.01)),
                     ("williams_r", dict(low=-20)), ("awesome", dict(fast=34)), ("kama", dict(fast=30)), ("ma_ribbon", dict(l3=13)),
                     ("alligator", dict(lips=8)), ("alligator", dict(teeth=13)), ("schaff", dict(fast=50)), ("schaff", dict(low=75)),
                     ("connors_rsi", dict(low=90)), ("mfi", dict(low=80)), ("mix_ema_rsi", dict(fast=21)), ("mix_macd_rsi", dict(macd_fast=26)),
                     ("mix_bollinger_rsi", dict(rsi_low=70)), ("mix_stoch_macd", dict(low=80)), ("mix_stoch_macd", dict(macd_fast=26)),
                     ("mix_ichimoku_rsi", dict(tenkan=26)), ("mix_sar_adx", dict(max=0.01)), ("mix_ribbon_macd", dict(l2=8)),
                     ("mix_ribbon_macd", dict(macd_fast=26))):
        with pytest.raises(ValueError):
            P(key, **bad)
    P("ema_9_21", fast=8, slow=9)
    P("rsi_levels", low=69)
    P("ichimoku", tenkan=2, kijun=3, senkou=4)
    P("parabolic_sar", start=0.2, step=0.2, max=0.2)


def test_canon_is_stable_and_json():
    a = S.canon({"slow": 21, "fast": 9})
    assert a == S.canon({"fast": 9, "slow": 21}) == '{"fast":9,"slow":21}'
    assert S.describe("ema_9_21", S.defaults("ema_9_21")) == ""
    assert S.describe("ema_9_21", P("ema_9_21", fast=5)) == "Fast 5"
    assert S.describe("ema_9_21", P("ema_9_21", fast=5, slow=34)) == "Fast 5, Slow 34"


# ---------------------------------------------------------------- every single strategy against a plain loop (default numbers)
def lst(x):
    return [float(v) for v in x]


def r_cross(a, b):
    out = [0] * len(a)
    for i in range(1, len(a)):
        if a[i - 1] <= b[i - 1] and a[i] > b[i]:
            out[i] = 1
        elif a[i - 1] >= b[i - 1] and a[i] < b[i]:
            out[i] = -1
    return out


def r_levels(x, up, dn):
    out = [0] * len(x)
    for i in range(1, len(x)):
        if x[i - 1] <= up and x[i] > up:
            out[i] = 1
        elif x[i - 1] >= dn and x[i] < dn:
            out[i] = -1
    return out


def r_flip(d):
    out = [0] * len(d)
    for i in range(1, len(d)):
        if d[i] != d[i - 1] and d[i] != 0 and d[i - 1] != 0:
            out[i] = d[i]
    return out


def r_newly(up, dn):
    out = [0] * len(up)
    for i in range(1, len(up)):
        if up[i] and not up[i - 1]:
            out[i] = 1
        elif dn[i] and not dn[i - 1]:
            out[i] = -1
    return out


def refs(ctx):
    c, h, l, v = lst(ctx.np_c), lst(ctx.np_h), lst(ctx.np_l), lst(ctx.np_v)
    e = lambda n: lst(I.ema(ctx.np_c, n))    # noqa: E731
    R = {}
    R["ema_price"] = r_cross(c, e(20))
    R["ema_9_21"] = r_cross(e(9), e(21))
    R["ema_20_50"] = r_cross(e(20), e(50))
    R["macd_signal"] = r_cross(lst(ctx.macd), lst(ctx.macd_sig))
    R["macd_zero"] = r_cross(lst(ctx.macd), [0.0] * len(c))
    R["rsi_levels"] = r_levels(lst(ctx.rsi), 30, 70)
    cr = r_cross(lst(ctx.stk), lst(ctx.std))
    R["stochastic"] = [1 if x == 1 and k < 20 else -1 if x == -1 and k > 80 else 0 for x, k in zip(cr, lst(ctx.stk))]
    m, up, lo = M.keltner(ctx.np_h, ctx.np_l, ctx.np_c)
    R["keltner"] = [0] + [1 if c[i - 1] <= up[i - 1] and c[i] > up[i] else -1 if c[i - 1] >= lo[i - 1] and c[i] < lo[i] else 0 for i in range(1, len(c))]
    dc = r_cross(lst(ctx.pdi), lst(ctx.mdi))
    R["adx_di"] = [0 if np.isnan(a) else x for x, a in zip(dc, ctx.adx)]
    R["cci"] = r_levels(lst(ctx.cci), -100, 100)
    R["mfi"] = r_levels(lst(ctx.mfi), 20, 80)
    au, ad = M.aroon(ctx.np_h, ctx.np_l, 25)
    R["aroon"] = r_cross(lst(au), lst(ad))
    hm = lst(M.hull(ctx.np_c, 21))
    R["hull"] = [0, 0] + [1 if hm[i] > hm[i - 1] and hm[i - 1] <= hm[i - 2] else -1 if hm[i] < hm[i - 1] and hm[i - 1] >= hm[i - 2] else 0 for i in range(2, len(c))]
    R["kama"] = r_cross(c, lst(M.kama(ctx.np_c, 10, 2, 30)))
    es = [e(n) for n in (8, 13, 21, 34, 55, 89)]
    R["ma_ribbon"] = r_newly([all(es[k][i] > es[k + 1][i] for k in range(5)) for i in range(len(c))],
                             [all(es[k][i] < es[k + 1][i] for k in range(5)) for i in range(len(c))])
    jaw, teeth, lips = (lst(x) for x in M.alligator(ctx.np_h, ctx.np_l))
    R["alligator"] = r_newly([lips[i] > teeth[i] > jaw[i] for i in range(len(c))], [lips[i] < teeth[i] < jaw[i] for i in range(len(c))])
    R["chandelier"] = r_flip(M.chandelier(ctx.np_h, ctx.np_l, ctx.np_c, 22, 3.0).tolist())
    f, tr = M.fisher(ctx.np_h, ctx.np_l, 9)
    fc = r_cross(lst(f), lst(tr))
    R["fisher"] = [1 if x == 1 and t < -1 else -1 if x == -1 and t > 1 else 0 for x, t in zip(fc, lst(tr))]
    R["schaff"] = r_levels(lst(M.stc(ctx.np_c)), 25, 75)
    R["connors_rsi"] = r_levels(lst(M.connors(ctx.np_c)), 10, 90)
    w1, w2 = M.wavetrend(ctx.np_h, ctx.np_l, ctx.np_c)
    wc = r_cross(lst(w1), lst(w2))
    R["wavetrend"] = [1 if x == 1 and a < -53 else -1 if x == -1 and a > 53 else 0 for x, a in zip(wc, lst(w1))]
    R["qqe"] = r_flip(M.qqe(ctx.np_c).tolist())
    ob = lst(ctx.obv)
    R["obv"] = r_cross(ob, lst(I.sma(np.array(ob), 20)))
    R["pivot"] = r_cross(c, lst(M.day_pivot(ctx.t, ctx.np_h, ctx.np_l, ctx.np_c)))
    R["vwap"] = r_cross(c, lst(M.session_vwap(ctx.t, ctx.np_h, ctx.np_l, ctx.np_c, ctx.np_v)))
    R["atr_stop"] = r_flip(M.trail_stop(ctx.np_c, ctx.np_atr, 3.0).tolist())
    R["renko"] = M.renko(ctx.np_c, ctx.np_atr).tolist()
    R["squeeze_momentum"] = r_cross(lst(M.squeeze_momentum(ctx.np_h, ctx.np_l, ctx.np_c, 20)), [0.0] * len(c))
    return R


def masked(ctx, ref):
    return [x if (j >= 1 and ctx.ok(j)) else 0 for j, x in enumerate(ref)]


def got(ctx, key, p=None):
    return [S.ev(ctx, key, j, p) for j in range(ctx.n)]


def test_each_calculated_strategy_matches_a_plain_loop(big):
    R = refs(big)
    for key, ref in R.items():
        want = masked(big, ref)
        g = got(big, key)
        assert g == want, (key, [j for j in range(big.n) if g[j] != want[j]][:5])
    assert set(R) == set(S.SINGLE_KEYS) - REUSED - NEW


def test_every_single_strategy_fires_both_ways_on_a_long_series(big):
    for k in S.SINGLE_KEYS:
        if k in NEW:                                       # price-action and time ones: tested on built candles in test_strategies_price_action.py
            continue
        evs = got(big, k)
        assert 1 in evs and -1 in evs, k


def test_vwap_does_nothing_on_the_daily_chart():
    rows = regime_series(400)
    ctx = Ctx(make_candles(rows, tf_ms=86_400_000), "1d")
    assert all(S.ev(ctx, "vwap", j) == 0 for j in range(ctx.n))
    assert not any(S.mix_true(ctx, k, 300, b) for k in ("mix_vwap_ema", "mix_vwap_rsi") for b in (1, -1))
    ctx2 = Ctx(make_candles(rows), "1h")
    assert any(S.ev(ctx2, "vwap", j) for j in range(ctx2.n))
    assert not any(S.ev(ctx2, "vwap", j, P("vwap", hours=1)) for j in range(ctx2.n))          # as long as the 1-hour VWAP's own period


# ---------------------------------------------------------------- the 13 that follow the app's own signals at the default numbers
SIG_CASES = {
    "golden_cross": (["Golden Cross (EMA 50/200)"], ["Death Cross (EMA 50/200)"]),
    "stoch_rsi": (["Stochastic RSI Bullish Cross (oversold)"], ["Stochastic RSI Bearish Cross (overbought)"]),
    "bollinger_bounce": (["Lower Bollinger Band Rejection"], ["Upper Bollinger Band Rejection"]),
    "bollinger_squeeze": (["Bollinger Squeeze Breakout (up)"], ["Bollinger Squeeze Breakout (down)"]),
    "donchian": (["Donchian Breakout (up)"], ["Donchian Breakout (down)"]),
    "ichimoku": (["Ichimoku Cloud Break (up)", "Ichimoku TK Cross (bullish)"], ["Ichimoku Cloud Break (down)", "Ichimoku TK Cross (bearish)"]),
    "supertrend": (["Supertrend Flip Up"], ["Supertrend Flip Down"]),
    "parabolic_sar": (["Parabolic SAR Flip Up"], ["Parabolic SAR Flip Down"]),
    "williams_r": (["Williams %R leaves oversold (-80)"], ["Williams %R leaves overbought (-20)"]),
    "awesome": (["Awesome Oscillator crosses above zero"], ["Awesome Oscillator crosses below zero"]),
    "anchored_vwap": (["Anchored VWAP Bounce (from swing low)", "Anchored VWAP Break (up)"], ["Anchored VWAP Rejection (from swing high)", "Anchored VWAP Break (down)"]),
    "value_area": (["Value Area Breakout (up)"], ["Value Area Breakout (down)"]),
    "ttm_squeeze": (["Squeeze Release (up)"], ["Squeeze Release (down)"]),
}


def test_the_reused_ones_are_all_listed():
    assert set(SIG_CASES) == REUSED


@pytest.mark.parametrize("seed,tf", [(7, "1h"), (11, "15m"), (3, "4h")])
def test_the_reused_ones_agree_with_the_apps_own_signals_at_the_default_numbers(seed, tf):
    """Candle by candle, from the candle where the app's own detectors start (120): the same bullish / bearish answer."""
    ctx = Ctx(make_candles(regime_series(1500, seed)), tf)
    seen = {k: set() for k in SIG_CASES}
    for j in range(120, ctx.n):
        names = {(d["name"], d["bias"]) for d in scan.base_raw(ctx, j)}
        for key, (up, dn) in SIG_CASES.items():
            u = any((n, "bullish") in names for n in up)
            d = any((n, "bearish") in names for n in dn)
            want = 1 if u and not d else -1 if d and not u else 0
            have = S.ev(ctx, key, j)
            assert have == want, (key, j, have, want)
            seen[key].add(want)
    for key in ("bollinger_bounce", "donchian", "supertrend", "parabolic_sar", "awesome", "williams_r", "ichimoku", "golden_cross"):
        assert seen[key] >= {0} and len(seen[key]) >= 2, key           # the test did see real events, not only zeros


def test_the_reused_ones_start_late_not_early(big):
    for k in REUSED:
        assert all(S.ev(big, k, j) == 0 for j in range(0, 40)), k


# ---------------------------------------------------------------- the numbers really change the answer: plain loops with other numbers
def test_custom_numbers_match_plain_loops(big):
    ctx = big
    c, h, l, o = lst(ctx.np_c), lst(ctx.np_h), lst(ctx.np_l), lst(ctx.np_o)
    e = lambda n: lst(I.ema(ctx.np_c, n))    # noqa: E731
    n = ctx.n
    cases = []
    cases.append(("ema_price", dict(length=50), r_cross(c, e(50))))
    cases.append(("ema_9_21", dict(fast=5, slow=13), r_cross(e(5), e(13))))
    cases.append(("ema_20_50", dict(fast=10, slow=100), r_cross(e(10), e(100))))
    cases.append(("golden_cross", dict(fast=30, slow=100), r_cross(e(30), e(100))))
    m, sg, _ = I.macd(ctx.np_c, 5, 35, 5)
    cases.append(("macd_signal", dict(macd_fast=5, macd_slow=35, macd_signal=5), r_cross(lst(m), lst(sg))))
    cases.append(("macd_zero", dict(macd_fast=5, macd_slow=35), r_cross(lst(m), [0.0] * n)))
    cases.append(("rsi_levels", dict(length=7, low=25, high=75), r_levels(lst(I.rsi(ctx.np_c, 7)), 25, 75)))
    cases.append(("cci", dict(length=14, level=150), r_levels(lst(I.cci(ctx.np_h, ctx.np_l, ctx.np_c, 14)), -150, 150)))
    cases.append(("mfi", dict(length=10, low=15, high=85), r_levels(lst(I.mfi(ctx.np_h, ctx.np_l, ctx.np_c, ctx.np_v, 10)), 15, 85)))
    k_, d_ = I.stochastic(ctx.np_h, ctx.np_l, ctx.np_c, 10, 5)
    cr = r_cross(lst(k_), lst(d_))
    cases.append(("stochastic", dict(k_len=10, d_len=5, low=30, high=70), [1 if x == 1 and k < 30 else -1 if x == -1 and k > 70 else 0 for x, k in zip(cr, lst(k_))]))
    adx, pdi, mdi = I.adx(ctx.np_h, ctx.np_l, ctx.np_c, 20)
    cases.append(("adx_di", dict(length=20), [0 if np.isnan(a) else x for x, a in zip(r_cross(lst(pdi), lst(mdi)), adx)]))
    dn_ = [0] * n
    for i in range(10, n):
        dn_[i] = 1 if c[i] > max(h[i - 10:i]) else -1 if c[i] < min(l[i - 10:i]) else 0
    cases.append(("donchian", dict(length=10), dn_))
    au, ad = M.aroon(ctx.np_h, ctx.np_l, 14)
    cases.append(("aroon", dict(length=14), r_cross(lst(au), lst(ad))))
    med = (ctx.np_h + ctx.np_l) / 2
    cases.append(("awesome", dict(fast=3, slow=21), r_cross(lst(I.sma(med, 3) - I.sma(med, 21)), [0.0] * n)))
    wr = []
    for i in range(n):
        if i < 9:
            wr.append(float("nan"))
            continue
        hh, ll = max(h[i - 9:i + 1]), min(l[i - 9:i + 1])
        wr.append(-100 * (hh - c[i]) / (hh - ll) if hh > ll else -50.0)
    cases.append(("williams_r", dict(length=10, low=-70, high=-30), r_levels(wr, -70, -30)))
    cases.append(("kama", dict(length=14, fast=3, slow=40), r_cross(c, lst(M.kama(ctx.np_c, 14, 3, 40)))))
    hm = lst(M.hull(ctx.np_c, 30))
    cases.append(("hull", dict(length=30), [0, 0] + [1 if hm[i] > hm[i - 1] and hm[i - 1] <= hm[i - 2] else -1 if hm[i] < hm[i - 1] and hm[i - 1] >= hm[i - 2] else 0 for i in range(2, n)]))
    ls = (5, 9, 15, 25, 40, 70)
    es = [e(x) for x in ls]
    cases.append(("ma_ribbon", dict(zip(("l1", "l2", "l3", "l4", "l5", "l6"), ls)),
                  r_newly([all(es[k][i] > es[k + 1][i] for k in range(5)) for i in range(n)], [all(es[k][i] < es[k + 1][i] for k in range(5)) for i in range(n)])))
    cases.append(("chandelier", dict(length=10, mult=2.0), r_flip(M.chandelier(ctx.np_h, ctx.np_l, ctx.np_c, 10, 2.0).tolist())))
    f, tr = M.fisher(ctx.np_h, ctx.np_l, 14)
    fc = r_cross(lst(f), lst(tr))
    cases.append(("fisher", dict(length=14, extreme=0.5), [1 if x == 1 and t < -0.5 else -1 if x == -1 and t > 0.5 else 0 for x, t in zip(fc, lst(tr))]))
    cases.append(("schaff", dict(fast=12, slow=26, cycle=8, low=20, high=80), r_levels(lst(M.stc(ctx.np_c, 12, 26, 8)), 20, 80)))
    cases.append(("connors_rsi", dict(rsi_len=4, streak_len=3, rank_len=50, low=15, high=85), r_levels(lst(M.connors(ctx.np_c, 4, 3, 50)), 15, 85)))
    w1, w2 = M.wavetrend(ctx.np_h, ctx.np_l, ctx.np_c, 8, 16)
    wc = r_cross(lst(w1), lst(w2))
    cases.append(("wavetrend", dict(n1=8, n2=16, level=40), [1 if x == 1 and a < -40 else -1 if x == -1 and a > 40 else 0 for x, a in zip(wc, lst(w1))]))
    cases.append(("qqe", dict(rsi_len=10, smooth=3, factor=3.0), r_flip(M.qqe(ctx.np_c, 10, 3, 3.0).tolist())))
    ob = np.array(lst(ctx.obv))
    cases.append(("obv", dict(length=10), r_cross(lst(ob), lst(I.sma(ob, 10)))))
    cases.append(("pivot", dict(days=2), r_cross(c, lst(M.day_pivot_n(ctx.t, ctx.np_h, ctx.np_l, ctx.np_c, 2)))))
    cases.append(("vwap", dict(hours=12), r_cross(c, lst(M.session_vwap_h(ctx.t, ctx.np_h, ctx.np_l, ctx.np_c, ctx.np_v, 12)))))
    cases.append(("atr_stop", dict(length=10, mult=2.0), r_flip(M.trail_stop(ctx.np_c, I.atr(ctx.np_h, ctx.np_l, ctx.np_c, 10), 2.0).tolist())))
    cases.append(("renko", dict(length=10, mult=2.0), M.renko(ctx.np_c, I.atr(ctx.np_h, ctx.np_l, ctx.np_c, 10) * 2.0).tolist()))
    cases.append(("squeeze_momentum", dict(length=30), r_cross(lst(M.squeeze_momentum(ctx.np_h, ctx.np_l, ctx.np_c, 30)), [0.0] * n)))
    mm, up, lo = M.keltner(ctx.np_h, ctx.np_l, ctx.np_c, 30, 5, 1.5)
    cases.append(("keltner", dict(ema_len=30, atr_len=5, mult=1.5),
                  [0] + [1 if c[i - 1] <= up[i - 1] and c[i] > up[i] else -1 if c[i - 1] >= lo[i - 1] and c[i] < lo[i] else 0 for i in range(1, n)]))
    jw, tt, lp = I.rma(med, 21), I.rma(med, 13), I.rma(med, 8)
    jaw, teeth, lips = lst(M.shift(jw, 8)), lst(M.shift(tt, 5)), lst(M.shift(lp, 3))
    cases.append(("alligator", dict(jaw=21, teeth=13, lips=8), r_newly([lips[i] > teeth[i] > jaw[i] for i in range(n)], [lips[i] < teeth[i] < jaw[i] for i in range(n)])))
    # Bollinger bounce with other numbers
    mid, bu, bl = I.bollinger(ctx.np_c, 10, 1.5)
    bb = [0] * n
    for i in range(120, n):
        if np.isnan(bu[i]) or np.isnan(bu[i - 1]) or np.isnan(bl[i]) or np.isnan(bl[i - 1]) or np.isnan(mid[i - 1]) or not mid[i - 1] > 0:
            continue
        u = l[i] < bl[i] and c[i] > bl[i] and c[i] > o[i]
        d = h[i] > bu[i] and c[i] < bu[i] and c[i] < o[i]
        bb[i] = 1 if u and not d else -1 if d and not u else 0
    cases.append(("bollinger_bounce", dict(length=10, mult=1.5), bb))
    for key, kw, ref in cases:
        p = P(key, **kw)
        want = masked(ctx, ref)
        g = got(ctx, key, p)
        assert g == want, (key, kw, [j for j in range(n) if g[j] != want[j]][:5])
        assert any(want), key                                             # the case really has events
        assert g != got(ctx, key), (key, "other numbers must give other answers")


def test_changing_a_number_changes_the_answer_for_the_other_strategies_too(big):
    """Not a loop reference, but every strategy must react to its numbers (some number, set to its far end, changes the answers)."""
    reacts, tried = {}, {}
    for k in S.SINGLE_KEYS:
        if k in NEW:
            continue
        base = got(big, k)
        for p in S.SPECS[k]["params"]:
            for edge in (p.lo, p.hi):
                try:
                    cp = S.clean_params(k, {p.name: edge})
                except ValueError:
                    continue
                tried.setdefault(k, set()).add(p.name)
                if got(big, k, cp) != base:
                    reacts.setdefault(k, set()).add(p.name)
    missing = {k: [p.name for p in S.SPECS[k]["params"]] for k in S.SINGLE_KEYS if k not in reacts and k not in NEW}
    assert not missing, missing
    for k in S.SINGLE_KEYS:                                                  # and each number matters (some are tied to a level that never trips; list them)
        dead = tried.get(k, set()) - reacts.get(k, set())
        assert len(dead) <= 2, (k, dead)


# ---------------------------------------------------------------- mixes (the events and states are scripted, so each mix is tested by itself)
I0 = 250
EV_KERNEL = {"ema_9_21": "e_ema_cross", "macd_signal": "e_macd_cross", "supertrend": "e_supertrend", "stochastic": "e_stoch", "ichimoku": "e_ichimoku",
             "vwap": "e_vwap", "parabolic_sar": "e_psar", "ma_ribbon": "e_ribbon", "bollinger_bounce": "e_boll_bounce", "bollinger_squeeze": "e_boll_squeeze",
             "donchian": "e_donchian", "atr_stop": "e_atr_stop", "obv": "e_obv", "ttm_squeeze": "e_ttm", "volume": "e_volbreak"}


class Script:
    """Scripted events and state arrays, so each mix is tested by itself."""
    def __init__(self, monkeypatch):
        self.ctx = flat_ctx()
        n = self.ctx.n
        self.ctx.np_c = self.ctx.np_c.copy()
        self.arr = {k: np.zeros(n, int) for k in set(EV_KERNEL.values())}
        self.st = {"rsi": np.full(n, 50.0), "adx": np.full(n, 20.0), "hist": np.zeros(n), "ema": np.full(n, 100.0), "sqm": np.zeros(n)}
        self.calls = {}
        for kn in self.arr:
            monkeypatch.setattr(S, kn, (lambda name: lambda ctx, *a: (self.calls.setdefault(name, []).append(a), self.arr[name])[1])(kn))
        monkeypatch.setattr(S, "rsi_", lambda ctx, nn: (self.calls.setdefault("rsi_", []).append(nn), self.st["rsi"])[1])
        monkeypatch.setattr(S, "adx_", lambda ctx, nn: (self.calls.setdefault("adx_", []).append(nn), self.st["adx"])[1])
        monkeypatch.setattr(S, "macd_", lambda ctx, f, s, g: (self.calls.setdefault("macd_", []).append((f, s, g)), (np.zeros(n), np.zeros(n), self.st["hist"]))[1])
        monkeypatch.setattr(S, "ema_", lambda ctx, nn: (self.calls.setdefault("ema_", []).append(nn), self.st["ema"])[1])
        monkeypatch.setattr(S, "sqmom_", lambda ctx, nn: (self.calls.setdefault("sqmom_", []).append(nn), self.st["sqm"])[1])
        self.fake = {}
        monkeypatch.setattr(S.scan, "base_raw", lambda ctx, j: [dict(family=f, name=n_, bias=b, scale="chart", detail="", target=None) for f, n_, b in self.fake.get(j, [])])

    def put(self, name, value, at=I0):
        if name == "c":
            self.ctx.np_c[at] = value
        else:
            self.st[name][at] = value

    def fire(self, key, b, j=I0):
        self.arr[EV_KERNEL[key]][j] = b

    def clear(self):
        for a in self.arr.values():
            a[:] = 0


def tru(sc, key, b, i=I0, p=None):
    return S.mix_true(sc.ctx, key, i, b, p)


# (mix key, events it needs, state name, value that is OK for bullish, for bearish, value that fails for bullish, for bearish)
STATE_MIXES = [
    ("mix_ema_rsi", ["ema_9_21"], "rsi", 60, 40, 40, 60),
    ("mix_ema_adx", ["ema_9_21"], "adx", 25.01, 25.01, 25.0, 25.0),             # exactly 25 is not above 25
    ("mix_macd_rsi", ["macd_signal"], "rsi", 60, 40, 40, 60),
    ("mix_supertrend_rsi", ["supertrend"], "rsi", 60, 40, 40, 60),
    ("mix_stoch_macd", ["stochastic"], "hist", 1.0, -1.0, -1.0, 1.0),
    ("mix_ichimoku_rsi", ["ichimoku"], "rsi", 60, 40, 40, 60),
    ("mix_vwap_rsi", ["vwap"], "rsi", 60, 40, 40, 60),
    ("mix_sar_adx", ["parabolic_sar"], "adx", 25.01, 25.01, 25.0, 25.0),
    ("mix_ribbon_macd", ["ma_ribbon"], "hist", 1.0, -1.0, -1.0, 1.0),
]


@pytest.mark.parametrize("key,evs,state,ok_b,ok_s,bad_b,bad_s", STATE_MIXES)
def test_event_plus_state_mixes(monkeypatch, key, evs, state, ok_b, ok_s, bad_b, bad_s):
    for b, ok, bad in ((1, ok_b, bad_b), (-1, ok_s, bad_s)):
        sc = Script(monkeypatch)
        for e in evs:
            sc.fire(e, b)
        sc.put(state, ok)
        assert tru(sc, key, b), (key, b)
        assert not tru(sc, key, -b)                                   # the other direction is not met
        sc.put(state, bad)
        assert not tru(sc, key, b), "the state must agree"
        sc.put(state, ok)
        for e in evs:                                                 # the event 2 candles ago still counts, 3 candles ago does not
            sc.clear(); sc.fire(e, b, I0 - 2)
        assert tru(sc, key, b)
        for e in evs:
            sc.clear(); sc.fire(e, b, I0 - 3)
        assert not tru(sc, key, b)
        sc.clear()
        for e in evs:
            sc.fire(e, -b)
        assert not tru(sc, key, b)                                    # an opposite event is no help


PRICE_MIXES = [("mix_macd_ema200", "macd_signal"), ("mix_supertrend_ema", "supertrend"), ("mix_vwap_ema", "vwap")]


@pytest.mark.parametrize("key,ev_key", PRICE_MIXES)
def test_event_plus_price_against_an_average(monkeypatch, key, ev_key):
    for b in (1, -1):
        sc = Script(monkeypatch)
        sc.fire(ev_key, b)
        sc.put("c", 100.0)
        sc.put("ema", 90.0 if b == 1 else 110.0)
        assert tru(sc, key, b) and not tru(sc, key, -b)
        sc.put("ema", 110.0 if b == 1 else 90.0)
        assert not tru(sc, key, b)
        sc.put("ema", 100.0)                                             # exactly on the average is neither above nor below
        assert not tru(sc, key, b)


def test_bollinger_plus_rsi(monkeypatch):
    for b, low, high in ((1, 25, 55), (-1, 75, 45)):
        sc = Script(monkeypatch)
        sc.fire("bollinger_bounce", b)
        assert not tru(sc, "mix_bollinger_rsi", b)                     # no stretched RSI
        sc.put("rsi", low, I0 - 2)
        assert tru(sc, "mix_bollinger_rsi", b) and not tru(sc, "mix_bollinger_rsi", -b)
        sc.put("rsi", 50, I0 - 2)
        sc.put("rsi", low, I0 - 3)                                     # 4 candles ago is outside the 3 candles
        assert not tru(sc, "mix_bollinger_rsi", b)
        sc.put("rsi", low, I0)
        assert tru(sc, "mix_bollinger_rsi", b)
        sc.put("rsi", 50, I0)
        sc.put("rsi", 30.5 if b == 1 else 69.5, I0 - 1)                # just short of 30 / 70
        assert not tru(sc, "mix_bollinger_rsi", b)
        sc.put("rsi", 30.0 if b == 1 else 70.0, I0 - 1)                # exactly 30 / 70 counts
        assert tru(sc, "mix_bollinger_rsi", b)
    sc = Script(monkeypatch)
    sc.fire("bollinger_bounce", 1)
    sc.st["rsi"][:] = np.nan
    assert not tru(sc, "mix_bollinger_rsi", 1)


def test_squeeze_plus_volume(monkeypatch):
    for b in (1, -1):
        sc = Script(monkeypatch)
        sc.fire("bollinger_squeeze", b)
        assert not tru(sc, "mix_squeeze_volume", b)
        sc.fire("volume", b, I0 - 1)
        assert tru(sc, "mix_squeeze_volume", b) and not tru(sc, "mix_squeeze_volume", -b)
        sc.arr["e_volbreak"][:] = 0
        sc.fire("volume", b, I0 - 3)
        assert not tru(sc, "mix_squeeze_volume", b)                    # too old
        sc.arr["e_volbreak"][:] = 0
        sc.fire("volume", -b, I0)
        assert not tru(sc, "mix_squeeze_volume", b)                    # the wrong way
        sc.arr["e_volbreak"][:] = 0
        sc.fire("volume", b, I0)
        sc.arr["e_boll_squeeze"][:] = 0
        assert not tru(sc, "mix_squeeze_volume", b)                    # the volume without the squeeze breakout is no help


def test_ttm_plus_momentum(monkeypatch):
    for b in (1, -1):
        sc = Script(monkeypatch)
        sc.fire("ttm_squeeze", b)
        sc.put("sqm", 2.0 * b)
        assert tru(sc, "mix_ttm_momentum", b)
        sc.put("sqm", -2.0 * b)
        assert not tru(sc, "mix_ttm_momentum", b)
        sc.put("sqm", 0.0)
        assert not tru(sc, "mix_ttm_momentum", b)


def test_the_momentum_is_calculated_when_not_given():
    ctx = flat_ctx()
    assert S.mix_true(ctx, "mix_ttm_momentum", 250, 1) is False       # a flat chart: no release, no momentum


def test_rsi_divergence_plus_support_resistance(monkeypatch):
    for b, w in ((1, "bullish"), (-1, "bearish")):
        sc = Script(monkeypatch)
        div = ("Divergence", f"{w.capitalize()} RSI Divergence", w)
        sr = ("Support & Resistance", "Support Bounce" if b == 1 else "Resistance Rejection", w)
        sc.fake[I0 - 2] = [div]
        assert not tru(sc, "mix_rsidiv_sr", b)
        sc.fake[I0] = [sr]
        assert tru(sc, "mix_rsidiv_sr", b) and not tru(sc, "mix_rsidiv_sr", -b)
        sc.fake[I0 - 2] = [("Divergence", f"{w.capitalize()} MACD Divergence", w)]
        assert not tru(sc, "mix_rsidiv_sr", b)                         # it has to be the RSI one
        sc.fake[I0 - 2] = [("Candlestick", "RSI Divergence", w)]
        assert not tru(sc, "mix_rsidiv_sr", b)                         # and from the Divergence family
        sc.fake[I0 - 2] = [div]
        sc.fake[I0] = [("Support & Resistance", "Support Bounce", "bearish" if b == 1 else "bullish")]
        assert not tru(sc, "mix_rsidiv_sr", b)
        sc.fake[I0] = [sr]
        sc.fake[I0 - 3] = sc.fake.pop(I0 - 2)
        assert not tru(sc, "mix_rsidiv_sr", b)                         # too old
        assert tru(sc, "mix_rsidiv_sr", b, p=P("mix_rsidiv_sr", window=4))        # a longer window lets it in


def test_donchian_plus_atr_stop(monkeypatch):
    for b in (1, -1):
        sc = Script(monkeypatch)
        sc.fire("donchian", b)
        assert not tru(sc, "mix_donchian_atr", b)
        sc.fire("atr_stop", b, I0 - 1)
        assert tru(sc, "mix_donchian_atr", b) and not tru(sc, "mix_donchian_atr", -b)
        sc.clear()
        sc.fire("atr_stop", -b); sc.fire("donchian", b)
        assert not tru(sc, "mix_donchian_atr", b)


def test_obv_plus_trendline_break(monkeypatch):
    for b, w, nm in ((1, "bullish", "Falling Trendline Break"), (-1, "bearish", "Rising Trendline Break")):
        sc = Script(monkeypatch)
        sc.fire("obv", b)
        assert not tru(sc, "mix_obv_trend", b)
        sc.fake[I0] = [("Trendline & Channels", nm, w)]
        assert tru(sc, "mix_obv_trend", b) and not tru(sc, "mix_obv_trend", -b)
        sc.fake[I0] = [("Trendline & Channels", "Rising Trendline Bounce", w)]
        assert not tru(sc, "mix_obv_trend", b)                         # a bounce is not a break
        sc.fake[I0] = [("Chart Pattern", nm, w)]
        assert not tru(sc, "mix_obv_trend", b)                         # must be a trendline


def test_every_mix_has_a_test():
    covered = {m[0] for m in STATE_MIXES} | {m[0] for m in PRICE_MIXES} | {
        "mix_bollinger_rsi", "mix_squeeze_volume", "mix_ttm_momentum", "mix_rsidiv_sr", "mix_donchian_atr", "mix_obv_trend",
        "mix_sweep_fvg"}              # (this one in test_strategies_price_action.py)
    assert covered == set(S.MIX_KEYS)


def test_a_mix_fires_once_on_the_candle_where_it_first_holds(monkeypatch):
    K = ("mix_ema_rsi", "bullish")
    sc = Script(monkeypatch)
    sc.fire("ema_9_21", 1, I0)
    sc.put("rsi", 40, I0)
    sc.put("rsi", 60, I0 + 1)
    sc.put("rsi", 60, I0 + 2)
    assert K not in S.at(sc.ctx, I0)                                   # the event came, the RSI did not agree yet
    assert K in S.at(sc.ctx, I0 + 1)                                   # it holds for the first time
    assert K not in S.at(sc.ctx, I0 + 2)                               # still true, but not new
    sc = Script(monkeypatch)
    sc.fire("ema_9_21", 1, I0)
    for k, v in ((I0, 60), (I0 + 1, 40), (I0 + 2, 60)):
        sc.put("rsi", v, k)
    assert K in S.at(sc.ctx, I0) and K not in S.at(sc.ctx, I0 + 1)
    assert K in S.at(sc.ctx, I0 + 2)                                   # lost, then back inside the window: a new start


def test_a_broken_mix_does_not_stop_the_others(monkeypatch):
    sc = Script(monkeypatch)
    sc.fire("ema_9_21", 1)
    sc.put("rsi", 60)
    sc.put("adx", 30)

    def boom(ctx, i, b, p):
        raise ValueError("x")
    monkeypatch.setitem(S.SPECS["mix_ema_rsi"], "fn", boom)
    got_ = S.at(sc.ctx, I0)
    assert ("mix_ema_adx", "bullish") in got_ and not any(k == "mix_ema_rsi" for k, _ in got_)


def test_at_gives_nothing_early_or_before_warm_up():
    ctx = flat_ctx()
    assert S.at(ctx, 0) == [] and S.at(ctx, 1) == [] and S.at(ctx, 10) == []
    assert S.at(ctx, 299) == []                                      # a flat chart: no strategy fires


# ---------------------------------------------------------------- the numbers of the mixes
def test_a_mix_uses_its_own_numbers_not_the_defaults(monkeypatch):
    sc = Script(monkeypatch)
    sc.fire("ema_9_21", 1)
    sc.put("rsi", 55)
    assert tru(sc, "mix_ema_rsi", 1)                                   # 55 is above the default 50
    assert not tru(sc, "mix_ema_rsi", 1, p=P("mix_ema_rsi", rsi_level=60))
    assert tru(sc, "mix_ema_rsi", 1, p=P("mix_ema_rsi", rsi_level=54))
    sc.calls.clear()
    tru(sc, "mix_ema_rsi", 1, p=P("mix_ema_rsi", fast=5, slow=34, rsi_len=7))
    assert sc.calls["e_ema_cross"][0] == (5, 34) and sc.calls["rsi_"][0] == 7           # the numbers reach the calculations
    sc.calls.clear()
    tru(sc, "mix_ema_rsi", 1)
    assert sc.calls["e_ema_cross"][0] == (9, 21) and sc.calls["rsi_"][0] == 14


def test_the_window_number(monkeypatch):
    for key, ev_key, state, val in (("mix_ema_rsi", "ema_9_21", "rsi", 60), ("mix_supertrend_ema", "supertrend", "c", 0)):
        sc = Script(monkeypatch)
        sc.fire(ev_key, 1, I0 - 4)
        if state != "c":
            sc.put(state, val)
        else:
            sc.put("c", 101.0); sc.put("ema", 100.0)
        assert not tru(sc, key, 1)                                     # 5 candles back: out of the default 3
        assert not tru(sc, key, 1, p=P(key, window=4))
        assert tru(sc, key, 1, p=P(key, window=5))
        sc.clear(); sc.fire(ev_key, 1, I0)
        assert tru(sc, key, 1, p=P(key, window=1))
        sc.clear(); sc.fire(ev_key, 1, I0 - 1)
        assert not tru(sc, key, 1, p=P(key, window=1))


def test_the_mix_numbers_of_each_mix_reach_their_calculations(monkeypatch):
    sc = Script(monkeypatch)
    for k in S.MIX_KEYS:
        spec = S.SPECS[k]
        p = S.defaults(k)
        sc.calls.clear()
        S.mix_true(sc.ctx, k, I0, 1, p)
        assert sc.calls or k in ("mix_rsidiv_sr", "mix_sweep_fvg"), k


# ---------------------------------------------------------------- what fires with settings
def test_at_for_uses_each_persons_numbers():
    ctx = Ctx(make_candles(regime_series()), "1h")
    a = (("ema_9_21", S.canon(S.defaults("ema_9_21"))),)
    b = (("ema_9_21", S.canon(P("ema_9_21", fast=5, slow=13))),)
    seen_a = seen_b = 0
    for i in range(ctx.n):
        ra, rb = S.at_for(ctx, i, a), S.at_for(ctx, i, b)
        for k, bias, cn in ra:
            assert k == "ema_9_21" and cn == a[0][1] and bias in ("bullish", "bearish")
        for k, bias, cn in rb:
            assert cn == b[0][1]
        seen_a += len(ra); seen_b += len(rb)
    assert seen_a and seen_b and seen_a != seen_b
    both = S.at_for(ctx, 200, a + b)
    assert sorted(both) == sorted(S.at_for(ctx, 200, a) + S.at_for(ctx, 200, b))


def test_at_for_ignores_bad_input():
    ctx = Ctx(make_candles(regime_series(400)), "1h")
    assert S.at_for(ctx, 300, [("nope", "{}"), ("ema_9_21", "not json")]) == []
    assert S.at_for(ctx, 3, [("ema_9_21", S.canon(S.defaults("ema_9_21")))]) == []        # before warm-up
    assert S.at_for(ctx, 300, []) == []


def test_at_equals_at_for_with_the_defaults(big):
    wanted = [(k, S.canon(S.defaults(k))) for k in S.KEYS]
    for i in (300, 700, 1100, 1499):
        assert S.at(big, i) == [(k, b) for k, b, _ in S.at_for(big, i, wanted)]


# ---------------------------------------------------------------- no look-ahead, with the default and with other numbers
def other_numbers(k):
    """Another valid set of numbers: every number moved a little towards the middle of its range (if the cross checks allow)."""
    for factor in (0.5, 1.5, 0.7, 1.3):
        raw = {}
        for p in S.SPECS[k]["params"]:
            v = p.default * factor
            raw[p.name] = max(p.lo, min(p.hi, int(round(v)) if p.kind == "int" else round(v, 4)))
        try:
            return S.clean_params(k, raw)
        except ValueError:
            continue
    return S.defaults(k)


def test_a_cut_off_series_gives_the_same_answers(big):
    rows = regime_series()
    wanted = [(k, S.canon(S.defaults(k))) for k in S.KEYS] + [(k, S.canon(other_numbers(k))) for k in S.KEYS]
    for m in (320, 555, 801, 1100, 1499):
        part = Ctx(make_candles(rows[:m]), "1h")
        for j in (m - 1, m - 2, m - 3):
            assert S.at_for(big, j, wanted) == S.at_for(part, j, wanted), (m, j)


# ---------------------------------------------------------------- extremes: nothing breaks at the ends of the limits
def corner_sets(k):
    out = [S.defaults(k)]
    for p in S.SPECS[k]["params"]:
        for edge in (p.lo, p.hi):
            try:
                out.append(S.clean_params(k, {p.name: edge}))
            except ValueError:
                pass
    for which in ("lo", "hi"):
        try:
            out.append(S.clean_params(k, {p.name: getattr(p, which) for p in S.SPECS[k]["params"]}))
        except ValueError:
            pass
    return out


def test_the_ends_of_the_limits_do_not_break_anything():
    ctx = Ctx(make_candles(regime_series(600, 5)), "1h")
    tiny = Ctx(make_candles(regime_series(60, 5)), "1h")
    for k in S.KEYS:
        for p in corner_sets(k):
            for c in (ctx, tiny):
                if S.SPECS[k]["group"] == "single":
                    arr = S.SPECS[k]["fn"](c, p)
                    assert len(arr) == c.n and set(np.unique(arr)) <= {-1, 0, 1}, (k, p)
                else:
                    for i in range(max(1, c.n - 40), c.n):
                        assert S.fires(c, k, i, p) is not None
        assert len({S.canon(p) for p in corner_sets(k)}) >= 2, k


def test_the_slowest_numbers_stay_quick_enough():
    import time
    ctx = Ctx(make_candles(regime_series(1500, 9)), "1h")
    t0 = time.time()
    for k in S.KEYS:
        for p in corner_sets(k)[-2:]:
            S.fires(ctx, k, ctx.n - 1, p)
    assert time.time() - t0 < 30


# ---------------------------------------------------------------- small exact cases
def test_true_and_false_are_not_numbers():
    for key, name in (("stochastic", "d_len"), ("mix_ema_rsi", "window"), ("mfi", "length"), ("cci", "level")):
        with pytest.raises(ValueError):
            P(key, **{name: True})
        with pytest.raises(ValueError):
            P(key, **{name: False})
    P("stochastic", d_len=1)                                   # 1 itself is fine, only True is not


def test_donchian_needs_a_close_beyond_the_old_high_or_low_not_on_it():
    rows = [(100.0, 100.5, 99.5, 100.0, 100.0)] * 100
    on_high = rows + [(100.0, 100.5, 99.5, 100.5, 100.0)]          # closes exactly on the old 10-candle high
    on_low = rows + [(100.0, 100.5, 99.5, 99.5, 100.0)]
    above = rows + [(100.0, 101.0, 99.5, 100.6, 100.0)]
    below = rows + [(100.0, 100.5, 99.0, 99.4, 100.0)]
    for r, want in ((on_high, 0), (on_low, 0), (above, 1), (below, -1)):
        ctx = Ctx(make_candles(r), "1h")
        assert S.ev(ctx, "donchian", ctx.n - 1, P("donchian", length=10)) == want
