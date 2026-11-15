"""Indicators on the Chart tab: the 23 indicators against plain-loop versions, no look-ahead, the limits of every number,
the plan switches, the answer of the chart, saved layouts and the web calls."""
import json
import math
import os
import shutil
import sqlite3
from app import db as appdb
import subprocess

import numpy as np
import pytest

import dbq
from app import chart, chart_ind as CI, config, indicators as I, plans, strat_math as M, users, web
from app.patterns.trend_tools import _psar, _supertrend
from test_chart_tab import NODE, ROOT, person, put_candles, web_person
from test_live import db  # noqa: F401  (autouse fixture)
from test_strategies import regime_series

NAN = float("nan")
STEP_MS = 3_600_000


def make(n=1500, seed=3):
    r = regime_series(n, seed)
    t = (1_800_000_000_000 // STEP_MS * STEP_MS + np.arange(n) * STEP_MS).astype(np.int64)
    return t, r[:, 0], r[:, 1], r[:, 2], r[:, 3], r[:, 4]


DATA = make()
OVER = [k for k in CI.KEYS if CI.SPECS[k]["kind"] == CI.OVERLAY]
PANELS = [k for k in CI.KEYS if CI.SPECS[k]["kind"] == CI.PANEL]


def items(key, params=None):
    return [{"key": key, "params": CI.clean_params(key, params or {})}]


def result(key, params=None, d=None):
    d = d or DATA
    return CI.compute(items(key, params), *d, len(d[0]))[0]


def lines(key, params=None, d=None):
    return {ln["id"]: np.array([NAN if x is None else x for x in ln["v"]]) for ln in result(key, params, d)["lines"]}


def same(a, b, tol=1e-6):
    a, b = np.asarray(a, float), np.asarray(b, float)
    assert a.shape == b.shape
    assert (np.isnan(a) == np.isnan(b)).all(), "the empty places are not the same"
    m = ~np.isnan(a)
    np.testing.assert_allclose(a[m], b[m], rtol=tol, atol=tol)


# ---------------------------------------------------------------- the list
def test_the_list_is_the_52_that_were_promised():
    assert len(CI.KEYS) == 52 and len(set(CI.KEYS)) == 52
    assert OVER == ["ema", "sma", "wma", "hull", "bollinger", "keltner", "donchian", "supertrend", "psar", "ichimoku", "vwap", "pivots",
                    "dema", "tema", "vwma", "linreg", "envelope", "zigzag", "fractals", "avwap"]
    assert PANELS == ["rsi", "macd", "stochastic", "stoch_rsi", "adx", "atr", "cci", "mfi", "obv", "williams", "ao",
                      "aroon", "aroon_osc", "vortex", "trix", "chop", "roc", "momentum", "uo", "coppock", "kst", "fisher", "ppo",
                      "cmf", "ad", "chaikin_osc", "force", "vol_osc", "pctb", "bbw", "stdev", "hvol"]
    assert len({CI.SPECS[k]["name"] for k in CI.KEYS}) == 52
    assert CI.REPAINT == ("zigzag", "fractals", "avwap")


@pytest.mark.parametrize("key", CI.KEYS)
def test_the_shape_of_every_indicator(key):
    r = result(key)
    ids = [ln["id"] for ln in r["lines"]]
    assert ids and len(ids) == len(set(ids))
    assert r["kind"] in ("overlay", "panel") and r["name"] == CI.SPECS[key]["name"] and r["label"].startswith(r["name"])
    for ln in r["lines"]:
        assert ln["style"] in ("line", "seg", "dots", "hist", "histrise") and ln["tone"] in ("a", "b", "c", "up", "down")
        assert len(ln["v"]) == len(DATA[0]) and any(x is not None for x in ln["v"])
    for f in r["fill"]:
        assert f["a"] in ids and f["b"] in ids and f["mode"] in ("band", "cloud")
    assert all(isinstance(x, float) for x in r["levels"])
    assert (r["fixed"] is None) or (len(r["fixed"]) == 2 and r["fixed"][0] < r["fixed"][1])
    if r["kind"] == "overlay":
        assert r["fixed"] is None and r["levels"] == []                       # a panel's guides and scale belong to panels only


@pytest.mark.parametrize("key", CI.KEYS)
def test_the_output_is_plain_json_without_nan(key):
    json.dumps(result(key), allow_nan=False)


# ---------------------------------------------------------------- the numbers: limits, rules, none of them dead
@pytest.mark.parametrize("key", CI.KEYS)
def test_every_number_has_a_default_inside_its_limits_and_the_limits_work(key):
    d = CI.defaults(key)
    assert CI.clean_params(key, {}) == d and CI.clean_params(key, None) == d
    for p in CI.SPECS[key]["params"]:
        assert p.lo <= p.default <= p.hi and p.lo < p.hi
        assert p.clean(p.lo) == p.lo and p.clean(p.hi) == p.hi
        step = 1 if p.kind == "int" else 0.001
        for bad in (p.lo - step, p.hi + step):
            with pytest.raises(ValueError):
                p.clean(bad)
        for bad in (True, False, NAN, float("inf"), -float("inf"), "5", None, [5]):
            with pytest.raises(ValueError):
                p.clean(bad)
        if p.kind == "int":
            with pytest.raises(ValueError):
                p.clean(p.lo + 0.5)
        else:
            assert p.clean(p.default + 0.00004) == p.default                   # floats are kept to 4 decimals
    with pytest.raises(ValueError, match="does not exist"):
        CI.clean_params(key, {"nope": 1})
    with pytest.raises(ValueError):
        CI.clean_params(key, [1])
    with pytest.raises(ValueError):
        CI.clean_params(key, "x")


def test_a_number_that_breaks_a_rule_is_refused():
    bad = {"psar": [{"start": 0.3, "max": 0.2}, {"step": 0.4, "max": 0.3}], "ichimoku": [{"tenkan": 30}, {"kijun": 60}, {"tenkan": 26, "kijun": 26}],
           "macd": [{"fast": 30}, {"fast": 26}], "rsi": [{"low": 70}, {"low": 80}], "stochastic": [{"low": 80}, {"low": 90}],
           "stoch_rsi": [{"low": 80}], "mfi": [{"low": 80}], "williams": [{"low": -20}, {"low": -10}], "ao": [{"fast": 34}, {"fast": 40}]}
    for key, cases in bad.items():
        for raw in cases:
            with pytest.raises(ValueError):
                CI.clean_params(key, raw)
    CI.clean_params("psar", {"start": 0.2, "max": 0.2})                          # equal is fine for the SAR
    CI.clean_params("rsi", {"low": 10, "high": 90})
    for key in CI.KEYS:                                                          # any indicator with a low and a high level has a rule for them
        names = {p.name for p in CI.SPECS[key]["params"]}
        if {"low", "high"} <= names or {"fast", "slow"} <= names:
            assert CI.SPECS[key]["rule"] is not None, key


def test_no_number_is_dead():
    """Changing any one number must change what is drawn (a line, a guide or a fill)."""
    for key in CI.KEYS:
        base = result(key)
        for p in CI.SPECS[key]["params"]:
            cands = [p.lo, p.hi, p.kind == "int" and max(p.lo, min(p.hi, p.default * 2)) or round(p.default * 1.5, 4), max(p.lo, p.default // 2 if p.kind == "int" else p.default / 2)]
            tried = False
            for v in cands:
                if v == p.default:
                    continue
                try:
                    other = result(key, {p.name: v})
                except ValueError:
                    continue
                tried = True
                if other["lines"] != base["lines"] or other["levels"] != base["levels"]:
                    break
            else:
                pytest.fail(f"{key}.{p.name} changes nothing" if tried else f"{key}.{p.name}: no other value could be tried")


# ---------------------------------------------------------------- the calculations against plain loops
def ref_sma(x, n):
    return [NAN] * (n - 1) + [sum(x[i - n + 1:i + 1]) / n for i in range(n - 1, len(x))]


def ref_wma(x, n):
    return [NAN] * (n - 1) + [sum((k + 1) * x[i - n + 1 + k] for k in range(n)) / (n * (n + 1) / 2) for i in range(n - 1, len(x))]


def ref_ema(x, n):
    out = [NAN] * len(x)
    out[n - 1] = sum(x[:n]) / n
    a = 2 / (n + 1)
    for i in range(n, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def ref_atr(h, l, c, n):
    tr = [h[0] - l[0]] + [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(c))]
    out = [NAN] * len(c)
    out[n - 1] = sum(tr[:n]) / n
    for i in range(n, len(c)):
        out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out


def ref_rsi(c, n):
    d = [c[i] - c[i - 1] for i in range(1, len(c))]
    up, dn = [max(x, 0) for x in d], [max(-x, 0) for x in d]
    ru, rd = sum(up[:n]) / n, sum(dn[:n]) / n
    out = [NAN] * len(c)
    out[n] = 100.0 if rd == 0 else 100 - 100 / (1 + ru / rd)
    for i in range(n, len(d)):
        ru, rd = (ru * (n - 1) + up[i]) / n, (rd * (n - 1) + dn[i]) / n
        out[i + 1] = 100.0 if rd == 0 else 100 - 100 / (1 + ru / rd)
    return out


def test_moving_averages():
    t, o, h, l, c, v = DATA
    cl = list(c)
    same(lines("ema", {"length": 20})["ema"], ref_ema(cl, 20))
    same(lines("ema", {"length": 2})["ema"], ref_ema(cl, 2))
    same(lines("ema", {"length": 500})["ema"], ref_ema(cl, 500))
    same(lines("sma", {"length": 20})["sma"], ref_sma(cl, 20))
    same(lines("sma", {"length": 77})["sma"], ref_sma(cl, 77))
    same(lines("wma", {"length": 20})["wma"], ref_wma(cl, 20))
    same(lines("wma", {"length": 3})["wma"], ref_wma(cl, 3))
    for n in (21, 9, 2, 50):
        half, root = max(n // 2, 1), max(int(round(n ** 0.5)), 1)
        diff = [2 * a - b for a, b in zip(ref_wma(cl, half), ref_wma(cl, n))]
        same(lines("hull", {"length": n})["hull"], ref_wma(diff, root))


def test_the_moving_averages_by_hand():
    d = (np.arange(6) * STEP_MS + 1_800_000_000_000, *(np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0]),) * 4, np.ones(6))
    same(lines("sma", {"length": 3}, d)["sma"], [NAN, NAN, 2, 3, 4, 5])
    same(lines("wma", {"length": 3}, d)["wma"], [NAN, NAN, (1 + 4 + 9) / 6, (2 + 6 + 12) / 6, (3 + 8 + 15) / 6, (4 + 10 + 18) / 6])
    same(lines("ema", {"length": 3}, d)["ema"], [NAN, NAN, 2, 3, 4, 5])


def test_bollinger_keltner_donchian():
    t, o, h, l, c, v = DATA
    cl = list(c)
    for n, k in ((20, 2.0), (10, 1.5), (50, 3.0)):
        r = lines("bollinger", {"length": n, "mult": k})
        mid = ref_sma(cl, n)
        sd = [NAN] * (n - 1) + [float(np.std(cl[i - n + 1:i + 1])) for i in range(n - 1, len(cl))]
        same(r["mid"], mid)
        same(r["up"], [m + k * s for m, s in zip(mid, sd)])
        same(r["lo"], [m - k * s for m, s in zip(mid, sd)])
    r = lines("keltner", {"ema_len": 20, "atr_len": 10, "mult": 2.0})
    mid, a = ref_ema(cl, 20), ref_atr(list(h), list(l), cl, 10)
    same(r["mid"], mid)
    same(r["up"], [m + 2 * x for m, x in zip(mid, a)])
    same(r["lo"], [m - 2 * x for m, x in zip(mid, a)])
    for n in (20, 5, 100):
        r = lines("donchian", {"length": n})
        up = [NAN] * n + [max(h[i - n:i]) for i in range(n, len(c))]       # the n candles BEFORE this one, as the alert looks at them
        dn = [NAN] * n + [min(l[i - n:i]) for i in range(n, len(c))]
        same(r["up"], up)
        same(r["lo"], dn)
        same(r["mid"], [(a + b) / 2 for a, b in zip(up, dn)])


def test_donchian_matches_what_the_alert_looks_at():
    """The alert fires on a close above the high of the n candles before; the drawn upper line is that high."""
    from app import strategies as S
    from app.engine import Ctx
    from helpers import make_candles
    t, o, h, l, c, v = DATA
    ctx = Ctx(make_candles(np.column_stack([o, h, l, c, v])[:600]), "1h")
    up = lines("donchian", {"length": 20})["up"][:600]
    ev = S.e_donchian(ctx, 20)
    fired = np.where(ev == 1)[0]
    assert len(fired) > 5
    assert all(c[i] > up[i] for i in fired) and all(not c[i] > up[i] for i in range(21, 600) if ev[i] != 1)


def test_supertrend_is_the_same_walk_as_the_alert():
    t, o, h, l, c, v = DATA
    for an, mult in ((10, 3.0), (7, 1.5), (30, 5.0)):
        r = lines("supertrend", {"atr_len": an, "mult": mult})
        want = np.array(_supertrend(h, l, c, I.atr(h, l, c, an), mult))
        got = np.where(~np.isnan(r["up"]), 1, np.where(~np.isnan(r["down"]), -1, 0))
        assert (got == want).all()
        assert not (~np.isnan(r["up"]) & ~np.isnan(r["down"])).any()
        u, dn = ~np.isnan(r["up"]), ~np.isnan(r["down"])
        assert (r["up"][u] <= c[u] + 1e-6).all() and (r["down"][dn] >= c[dn] - 1e-6).all()      # the stop is under the price when up, over it when down
        assert u.sum() > 50 and dn.sum() > 50


def test_parabolic_sar_is_the_same_walk_as_the_alert():
    t, o, h, l, c, v = DATA
    for st, sp, mx in ((0.02, 0.02, 0.2), (0.01, 0.05, 0.5), (0.1, 0.1, 0.1)):
        r = lines("psar", {"start": st, "step": sp, "max": mx})
        want = np.array(_psar(h, l, st, sp, mx))
        below, above = ~np.isnan(r["below"]), ~np.isnan(r["above"])
        got = np.where(below, 1, np.where(above, -1, 0))
        assert (got[1:] == want[1:]).all() and got[0] == 0 and not (below & above).any()
        flip = np.zeros(len(c), bool)
        flip[1:] = want[1:] != want[:-1]
        ok = below & ~flip
        assert (r["below"][ok] <= l[ok] + 1e-6).all()                       # the dots are under the candle when up and over it when down
        ok = above & ~flip
        assert (r["above"][ok] >= h[ok] - 1e-6).all()
        assert below.sum() > 50 and above.sum() > 50


def test_ichimoku_against_plain_loops():
    t, o, h, l, c, v = DATA
    h_, l_ = list(h), list(l)

    def mid(n):
        return [NAN] * (n - 1) + [(max(h_[i - n + 1:i + 1]) + min(l_[i - n + 1:i + 1])) / 2 for i in range(n - 1, len(c))]
    for tn, kj, sb in ((9, 26, 52), (5, 10, 20)):
        r = lines("ichimoku", {"tenkan": tn, "kijun": kj, "senkou": sb})
        tk, kjl, sbl = mid(tn), mid(kj), mid(sb)
        same(r["tenkan"], tk)
        same(r["kijun"], kjl)
        sa = [(a + b) / 2 for a, b in zip(tk, kjl)]
        same(r["span_a"], [NAN] * kj + sa[:-kj])                            # the cloud of candle i was worked out k candles earlier
        same(r["span_b"], [NAN] * kj + sbl[:-kj])


def test_vwap_against_a_plain_loop():
    t, o, h, l, c, v = DATA
    for hours in (24, 8, 168, 1):
        r = lines("vwap", {"hours": hours})["vwap"]
        want, pv, vv, prev = [], 0.0, 0.0, None
        for i in range(len(c)):
            s = int(t[i]) // (hours * STEP_MS)
            if s != prev:
                pv = vv = 0.0
                prev = s
            tp = (h[i] + l[i] + c[i]) / 3
            pv += tp * v[i]
            vv += v[i]
            want.append(pv / vv if vv > 0 else NAN)
        same(r, want)


def test_pivots_against_a_plain_loop():
    t, o, h, l, c, v = DATA
    day = [int(x) // (24 * STEP_MS) for x in t]
    order = []
    for d in day:
        if not order or order[-1] != d:
            order.append(d)
    for days in (1, 2, 5):
        r = lines("pivots", {"days": days})
        want = {k: [NAN] * len(c) for k in ("pp", "r1", "r2", "s1", "s2")}
        for i in range(len(c)):
            k = order.index(day[i])
            if k < days:
                continue
            prev = order[k - days:k]
            idx = [j for j in range(len(c)) if day[j] in prev]
            hi, lo = max(h[j] for j in idx), min(l[j] for j in idx)
            cl = c[max(j for j in idx if day[j] == prev[-1])]
            pp = (hi + lo + cl) / 3
            for name, val in (("pp", pp), ("r1", 2 * pp - lo), ("r2", pp + hi - lo), ("s1", 2 * pp - hi), ("s2", pp - (hi - lo))):
                want[name][i] = val
        for name in want:
            same(r[name], want[name])
        ok = ~np.isnan(r["pp"])
        assert (r["s2"][ok] <= r["s1"][ok]).all() and (r["s1"][ok] <= r["pp"][ok]).all() and (r["pp"][ok] <= r["r1"][ok]).all() and (r["r1"][ok] <= r["r2"][ok]).all()
        assert ok.sum() > 1000


def test_pivot_helper_agrees_with_the_one_the_alert_uses():
    t, o, h, l, c, v = DATA
    for days in (1, 3):
        hi, lo, cl = M.day_hlc_n(t, h, l, c, days)
        same((hi + lo + cl) / 3, M.day_pivot_n(t, h, l, c, days))


def test_pivot_levels_break_where_the_day_changes():
    t, o, h, l, c, v = DATA
    ln = [x for x in result("pivots")["lines"] if x["id"] == "pp"][0]
    assert ln["style"] == "seg"                                              # the app does not join today's level to yesterday's


def test_the_oscillators():
    t, o, h, l, c, v = DATA
    cl = list(c)
    same(lines("rsi", {"length": 14})["rsi"], ref_rsi(cl, 14))
    same(lines("rsi", {"length": 5})["rsi"], ref_rsi(cl, 5))
    m = lines("macd", {"fast": 12, "slow": 26, "signal": 9})
    line = np.array(ref_ema(cl, 12)) - np.array(ref_ema(cl, 26))
    same(m["macd"], line)
    first = 25
    sig = ref_ema(list(line[first:]), 9)
    same(m["signal"], [NAN] * first + sig)
    same(m["hist"], line - np.array([NAN] * first + sig))
    same(lines("atr", {"length": 14})["atr"], ref_atr(list(h), list(l), cl, 14))
    obv = [0.0]
    for i in range(1, len(c)):
        obv.append(obv[-1] + (v[i] if c[i] > c[i - 1] else -v[i] if c[i] < c[i - 1] else 0))
    same(lines("obv")["obv"], obv)
    for n in (14, 5):
        wr = [NAN] * (n - 1)
        for i in range(n - 1, len(c)):
            hh, ll = max(h[i - n + 1:i + 1]), min(l[i - n + 1:i + 1])
            wr.append(-100 * (hh - c[i]) / (hh - ll) if hh > ll else -50.0)
        same(lines("williams", {"length": n})["wr"], wr)
    med = (h + l) / 2
    same(lines("ao", {"fast": 5, "slow": 34})["ao"], np.array(ref_sma(list(med), 5)) - np.array(ref_sma(list(med), 34)))
    same(lines("ao", {"fast": 3, "slow": 10})["ao"], np.array(ref_sma(list(med), 3)) - np.array(ref_sma(list(med), 10)))
    r = lines("stochastic", {"k_len": 14, "d_len": 3})
    k = [NAN] * 13
    for i in range(13, len(c)):
        hh, ll = max(h[i - 13:i + 1]), min(l[i - 13:i + 1])
        k.append(100 * (c[i] - ll) / (hh - ll) if hh > ll else 50.0)
    same(r["k"], k)
    kk = [50.0 if math.isnan(x) else x for x in k]
    same(r["d"], ref_sma(kk, 3))


def test_the_other_oscillators_are_the_ones_the_alerts_use():
    """MFI, CCI and ADX are wired straight to the app's own calculations (which have their own tests)."""
    t, o, h, l, c, v = DATA
    same(lines("mfi", {"length": 14})["mfi"], I.mfi(h, l, c, v, 14))
    same(lines("cci", {"length": 20})["cci"], I.cci(h, l, c, 20))
    a = lines("adx", {"length": 14})
    ax, pdi, mdi = I.adx(h, l, c, 14)
    same(a["adx"], ax)
    same(a["pdi"], pdi)
    same(a["mdi"], mdi)


def test_stochastic_rsi_against_a_plain_loop():
    t, o, h, l, c, v = DATA
    for rn, sn, ks, ds in ((14, 14, 3, 3), (5, 8, 2, 4), (20, 10, 1, 1)):
        r = lines("stoch_rsi", {"rsi_len": rn, "stoch_len": sn, "k_len": ks, "d_len": ds})
        rs = ref_rsi(list(c), rn)
        raw = [NAN] * len(c)
        for j in range(1, len(c)):
            if j - sn + 1 < 1:
                continue
            w = rs[j - sn + 1:j + 1]
            if any(math.isnan(x) for x in w):
                continue
            hh, ll = max(w), min(w)
            raw[j] = 100 * (rs[j] - ll) / (hh - ll) if hh > ll else 50.0
        k = [NAN] * len(c)
        for j in range(ks - 1, len(c)):
            w = raw[j - ks + 1:j + 1]
            k[j] = NAN if any(math.isnan(x) for x in w) else sum(w) / ks
        d = [NAN] * len(c)
        for j in range(ds - 1, len(c)):
            w = k[j - ds + 1:j + 1]
            d[j] = NAN if any(math.isnan(x) for x in w) else sum(w) / ds
        same(r["k"], k)
        same(r["d"], d)
        ok = ~np.isnan(r["k"])
        assert ((r["k"][ok] >= -1e-9) & (r["k"][ok] <= 100 + 1e-9)).all()


def test_stochastic_rsi_agrees_with_the_alert():
    """The Common Strategy alert crosses these same %K and %D below / above the levels."""
    from app import strategies as S
    from app.engine import Ctx
    from helpers import make_candles
    t, o, h, l, c, v = DATA
    n = 800
    ctx = Ctx(make_candles(np.column_stack([o, h, l, c, v])[:n]), "1h")
    r = lines("stoch_rsi", {"rsi_len": 14, "stoch_len": 14, "k_len": 3, "d_len": 3})
    k, d = r["k"][:n], r["d"][:n]
    ev = S.e_stoch_rsi(ctx, 14, 14, 3, 3, 20, 80)
    ups, dns = np.where(ev == 1)[0], np.where(ev == -1)[0]
    assert len(ups) + len(dns) > 3
    for i in ups:
        assert k[i] > d[i] and k[i - 1] <= d[i - 1] and k[i] < 20
    for i in dns:
        assert k[i] < d[i] and k[i - 1] >= d[i - 1] and k[i] > 80


def test_known_values_by_hand():
    d = (np.arange(4) * STEP_MS + 1_800_000_000_000, np.array([10.0, 11, 12, 13]), np.array([12.0, 14, 14, 15]), np.array([9.0, 10, 11, 12]), np.array([11.0, 13, 12, 14]), np.array([1.0, 2, 3, 4]))
    same(lines("obv", None, d)["obv"], [0, 2, -1, 3])                                      # up: +2, down: -3, up: +4
    # Williams %R 2: candle 1 has high 14 (of 12, 14) and low 9 (of 9, 10), close 13 -> -100 * (14 - 13) / (14 - 9) = -20
    same(lines("williams", {"length": 2}, d)["wr"], [NAN, -20.0, -100 * (15 - 12) / (15 - 10) * 1.0 if False else -100 * (14 - 12) / (14 - 10), -100 * (15 - 14) / (15 - 11)])


# ---------------------------------------------------------------- no look-ahead
def test_no_value_uses_a_later_candle():
    other = make(1500, 99)
    for cut in (700, 1100):
        d2 = tuple(np.concatenate([a[:cut], b[cut:]]) for a, b in zip(DATA, other))
        for key in CI.KEYS:
            if key in CI.REPAINT:                                              # worked out looking back from the newest candle (own tests)
                continue
            a, b = lines(key), lines(key, None, d2)
            for lid in a:
                same(a[lid][:cut], b[lid][:cut])


def test_each_candle_is_the_same_as_when_it_was_the_newest():
    """The value of candle i in the full run is the value a run that stopped at candle i gives."""
    for key in CI.KEYS:
        if key in CI.REPAINT:
            continue
        full = lines(key)
        for cut in (200, 333, 650):
            part = lines(key, None, tuple(a[:cut] for a in DATA))
            for lid in full:
                same(full[lid][:cut], part[lid])


# ---------------------------------------------------------------- odd data
@pytest.mark.parametrize("n", [0, 1, 2, 3, 5, 14, 30])
def test_short_data_gives_empty_places_and_no_error(n):
    d = make(max(n, 1), 4)
    d = tuple(a[:n] for a in d)
    its = [{"key": k, "params": CI.defaults(k)} for k in CI.KEYS]
    out = CI.compute(its, *d, max(n, 1))
    json.dumps(out, allow_nan=False)
    if n == 0:
        assert out == []                                                       # no candles, nothing to draw
    else:
        assert len(out) == 52 and all(len(ln["v"]) == n for r in out for ln in r["lines"])


def test_flat_prices_and_no_volume_give_no_error_and_no_nan_in_the_json():
    n = 400
    t = (1_800_000_000_000 + np.arange(n) * STEP_MS).astype(np.int64)
    flat = np.full(n, 100.0)
    d = (t, flat, flat, flat, flat, np.zeros(n))
    its = [{"key": k, "params": CI.defaults(k)} for k in CI.KEYS]
    json.dumps(CI.compute(its, *d, n), allow_nan=False)
    d = (t, flat, flat + 1, flat - 1, flat, np.zeros(n))
    json.dumps(CI.compute(its, *d, n), allow_nan=False)


def test_one_huge_jump_does_not_break_anything():
    t, o, h, l, c, v = (a.copy() for a in DATA)
    c[700:] *= 1000
    o[700:] *= 1000
    h[700:] *= 1000
    l[700:] *= 1000
    its = [{"key": k, "params": CI.defaults(k)} for k in CI.KEYS]
    json.dumps(CI.compute(its, t, o, h, l, c, v, len(c)), allow_nan=False)


def test_only_the_last_candles_are_given_back():
    its = items("ema") + items("rsi") + items("psar")
    full = CI.compute(its, *DATA, len(DATA[0]))
    part = CI.compute(its, *DATA, 120)
    for a, b in zip(full, part):
        for x, y in zip(a["lines"], b["lines"]):
            assert y["v"] == x["v"][-120:] and len(y["v"]) == 120


def test_the_same_indicator_twice_with_different_numbers():
    its = items("ema", {"length": 10}) + items("ema", {"length": 50})
    out = CI.compute(its, *DATA, 300)
    assert [r["id"] for r in out] == [0, 1] and out[0]["label"] == "EMA (10)" and out[1]["label"] == "EMA (50)"
    assert out[0]["lines"][0]["v"] != out[1]["lines"][0]["v"]


def test_the_label_has_the_name_and_the_numbers():
    assert CI.label("ema", {"length": 20}) == "EMA (20)"
    assert CI.label("obv", {}) == "OBV"
    assert CI.label("macd", {"fast": 12, "slow": 26, "signal": 9}) == "MACD (12, 26, 9)"
    assert CI.label("bollinger", {"length": 20, "mult": 2.5}) == "Bollinger Bands (20, 2.5)"


# ---------------------------------------------------------------- what the plan allows
def test_clean_list_checks_everything():
    u = person()
    good = [{"key": "ema", "params": {"length": 9}}, {"key": "rsi"}, {"key": "ema", "params": {"length": 50}}, {"key": "obv", "params": {}}]
    got = CI.clean_list(u, good)
    assert got == [{"key": "ema", "params": {"length": 9}}, {"key": "rsi", "params": CI.defaults("rsi")}, {"key": "ema", "params": {"length": 50}}, {"key": "obv", "params": {}}]
    assert CI.clean_list(u, None) == [] and CI.clean_list(u, []) == []
    bad = ["x", {}, {"key": 5}, {"key": "nope"}, {"key": "ema", "params": {"length": 1}}, {"key": "ema", "params": {"length": True}}, {"key": "ema", "extra": 1},
           {"key": "ema", "params": {"nope": 1}}, {"key": "macd", "params": {"fast": 40}}, [1], None, {"key": "ema", "params": 3}]
    for b in bad:
        with pytest.raises(ValueError):
            CI.clean_list(u, [b])
    for notlist in ({}, "ema", 5, {"key": "ema"}):
        with pytest.raises(ValueError):
            CI.clean_list(u, notlist)


def test_the_most_at_once():
    u = person()
    assert CI.max_at_once(u) == CI.HARD_MAX == 12
    CI.clean_list(u, [{"key": "ema"}] * 12)
    with pytest.raises(ValueError, match="12 indicators"):
        CI.clean_list(u, [{"key": "ema"}] * 13)


def test_plan_switches(monkeypatch):
    u = person()
    mx = plans.PLANS["max"]
    monkeypatch.setitem(mx, "chart_ind_max", 2)
    assert CI.max_at_once(u) == 2 and CI.allowed(u)
    CI.clean_list(u, [{"key": "ema"}, {"key": "rsi"}])
    with pytest.raises(ValueError, match="2 indicators"):
        CI.clean_list(u, [{"key": "ema"}] * 3)
    monkeypatch.setitem(mx, "chart_ind_max", 50)
    assert CI.max_at_once(u) == CI.HARD_MAX                                  # the server's own limit is never passed
    monkeypatch.setitem(mx, "chart_ind_max", True)
    assert CI.max_at_once(u) == 0 and not CI.allowed(u)                      # a yes / no is not a number
    monkeypatch.setitem(mx, "chart_ind_max", "5")
    assert CI.max_at_once(u) == 0
    monkeypatch.setitem(mx, "chart_ind_max", -3)
    assert CI.max_at_once(u) == 0
    monkeypatch.setitem(mx, "chart_ind_max", 0)
    assert not CI.allowed(u)
    with pytest.raises(ValueError, match="not in your plan"):
        CI.clean_list(u, [{"key": "ema"}])
    assert CI.clean_list(u, []) == []
    monkeypatch.setitem(mx, "chart_ind_max", None)
    monkeypatch.setitem(mx, "chart_indicators", ["ema", "rsi", "nope"])
    assert CI.keys_of(u) == ["ema", "rsi"] and [k["key"] for k in CI.catalog(u)] == ["ema", "rsi"]
    CI.clean_list(u, [{"key": "rsi"}])
    with pytest.raises(ValueError, match="not in your plan"):
        CI.clean_list(u, [{"key": "macd"}])
    monkeypatch.setitem(mx, "chart_indicators", [])
    assert not CI.allowed(u) and CI.catalog(u) == []
    monkeypatch.setitem(mx, "chart_indicators", None)
    monkeypatch.setitem(mx, "chart", False)
    assert not CI.allowed(u)


def test_every_plan_has_every_indicator_for_now():
    for plan in ("free", "basic", "max"):
        assert plans.PLANS[plan]["chart_indicators"] is None and plans.PLANS[plan]["chart_ind_max"] is None, plan
        assert CI.keys_of(person(f"{plan}@x.com", plan)) == CI.KEYS and CI.allowed(person(f"{plan}2@x.com", plan))


def test_parse():
    u = person()
    assert CI.parse(u, None) == [] and CI.parse(u, "") == [] and CI.parse(u, "[]") == [] and CI.parse(u, "null") == []
    assert CI.parse(u, json.dumps([{"key": "ema", "params": {"length": 9}}])) == [{"key": "ema", "params": {"length": 9}}]
    for bad in ("not json", "{", '{"key":"ema"}', "5", json.dumps([{"key": "ema"}] * 13), "[" + '{"key":"ema"},' * 1000 + '{"key":"ema"}]', 5, ["x"]):
        with pytest.raises(ValueError):
            CI.parse(u, bad)


def test_canon_is_the_same_for_the_same_list():
    a = [{"key": "ema", "params": {"length": 9}}]
    b = [{"params": {"length": 9}, "key": "ema"}]
    assert CI.canon(a) == CI.canon(b) == '[{"key":"ema","params":{"length":9}}]'


def test_keep_allowed(monkeypatch):
    u = person()
    saved = [{"key": "ema", "params": {"length": 9}}, {"key": "rsi", "params": {}}, {"key": "gone", "params": {}}, "junk", {"nokey": 1}]
    monkeypatch.setitem(plans.PLANS["max"], "chart_indicators", ["ema"])
    assert CI.keep_allowed(u, saved) == [saved[0]]
    monkeypatch.setitem(plans.PLANS["max"], "chart_indicators", None)
    monkeypatch.setitem(plans.PLANS["max"], "chart_ind_max", 1)
    assert CI.keep_allowed(u, [x for x in saved if isinstance(x, dict) and x.get("key") in ("ema", "rsi")]) == [saved[0]]


# ---------------------------------------------------------------- the answer of the chart
def test_the_chart_answer_has_the_indicators_lined_up_with_the_bars():
    put_candles(regime_series(900, 2))
    u = person()
    ind = CI.clean_list(u, [{"key": "ema", "params": {"length": 9}}, {"key": "rsi"}, {"key": "bollinger"}])
    for kind in ("candles", "bars", "line", "area", "heikin"):
        for n in (50, 300):
            got = chart.build(u, "BTCUSDT", "1h", kind, n, ind)
            assert len(got["bars"]) == n and [r["kind"] for r in got["indicators"]] == ["overlay", "panel", "overlay"] and got["ind_off"] is False
            assert all(len(ln["v"]) == n for r in got["indicators"] for ln in r["lines"])
            json.dumps(got, allow_nan=False)
    ema = got["indicators"][0]["lines"][0]["v"]
    cd = chart.data.load("BTCUSDT", "1h", last_n=300 + chart.WARM)
    same([NAN if x is None else x for x in ema], ref_ema(list(cd.c), 9)[-300:])                   # worked out on the real candles
    assert got["ind_max"] == 12 and [k["key"] for k in got["catalog"]] == CI.KEYS
    k0 = got["catalog"][0]
    assert k0["params"][0]["min"] == 2 and k0["params"][0]["default"] == 20 and k0["kind"] == "overlay"


def test_heikin_ashi_draws_the_indicators_of_the_real_candles():
    put_candles(regime_series(900, 2))
    u = person()
    ind = CI.clean_list(u, [{"key": "sma", "params": {"length": 20}}])
    a = chart.build(u, "BTCUSDT", "1h", "candles", 100, ind)["indicators"][0]["lines"][0]["v"]
    b = chart.build(u, "BTCUSDT", "1h", "heikin", 100, ind)["indicators"][0]["lines"][0]["v"]
    assert a == b


def test_renko_has_no_indicators_and_says_so():
    put_candles(regime_series(900, 2))
    u = person()
    ind = CI.clean_list(u, [{"key": "ema"}])
    got = chart.build(u, "BTCUSDT", "1h", "renko", 100, ind)
    assert got["bars"] and got["indicators"] == [] and got["ind_off"] is True
    assert chart.build(u, "BTCUSDT", "1h", "renko", 100)["ind_off"] is False


def test_no_indicators_asked_is_the_same_chart_as_before():
    put_candles(regime_series(400, 2))
    u = person()
    got = chart.build(u, "BTCUSDT", "1h", "candles", 100)
    assert got["indicators"] == [] and got["ind_off"] is False
    assert got["bars"] == chart.build(u, "BTCUSDT", "1h", "candles", 100, CI.clean_list(u, [{"key": "ema"}]))["bars"]    # indicators change nothing else


def test_an_empty_chart_has_no_indicators():
    u = person()
    got = chart.build(u, "BTCUSDT", "1h", "candles", 100, [{"key": "ema"}])
    assert got["bars"] == [] and got["indicators"] == []


def test_build_refuses_an_indicator_the_plan_does_not_allow(monkeypatch):
    put_candles(regime_series(400, 2))
    u = person()
    monkeypatch.setitem(plans.PLANS["max"], "chart_indicators", ["ema"])
    chart.build(u, "BTCUSDT", "1h", "candles", 50, [{"key": "ema"}])
    with pytest.raises(ValueError, match="plan"):
        chart.build(u, "BTCUSDT", "1h", "candles", 50, [{"key": "rsi"}])
    got = chart.build(u, "BTCUSDT", "1h", "candles", 50)
    assert [k["key"] for k in got["catalog"]] == ["ema"]
    monkeypatch.setitem(plans.PLANS["max"], "chart_indicators", [])
    got = chart.build(u, "BTCUSDT", "1h", "candles", 50)
    assert got["catalog"] == [] and got["ind_max"] == 0


def test_indicators_do_not_change_the_signals_marked():
    put_candles(regime_series(400, 2))
    u = person()
    a = chart.build(u, "BTCUSDT", "1h", "candles", 100)["markers"]
    b = chart.build(u, "BTCUSDT", "1h", "candles", 100, CI.clean_list(u, [{"key": k} for k in CI.KEYS[:12]]))["markers"]
    assert a == b


# ---------------------------------------------------------------- saved layouts remember the indicators
def test_layouts_keep_the_indicators_and_their_numbers():
    u = person()
    ind = [{"key": "ema", "params": {"length": 9}}, {"key": "macd", "params": {"fast": 8}}]
    got = chart.save_layout(u, "A", "BTCUSDT", "1h", "candles", ind)
    assert got[0]["ind"] == [{"key": "ema", "params": {"length": 9}}, {"key": "macd", "params": {"fast": 8, "slow": 26, "signal": 9}}]
    assert chart.layouts(u["id"], u)[0]["ind"] == got[0]["ind"]
    again = chart.save_layout(u, "a", "BTCUSDT", "1h", "line", [{"key": "rsi"}])                 # the same name: replaced, with its new indicators
    assert len(again) == 1 and again[0]["ind"] == [{"key": "rsi", "params": CI.defaults("rsi")}]
    none = chart.save_layout(u, "B", "BTCUSDT", "1h", "line")
    assert [x["ind"] for x in none] == [again[0]["ind"], []]


def test_a_layout_with_a_bad_indicator_is_refused_and_nothing_is_saved(monkeypatch):
    u = person()
    for bad in ([{"key": "nope"}], [{"key": "ema", "params": {"length": 1}}], "ema", [{"key": "ema"}] * 13, [5]):
        with pytest.raises(ValueError):
            chart.save_layout(u, "X", "BTCUSDT", "1h", "candles", bad)
    assert chart.layouts(u["id"]) == []
    monkeypatch.setitem(plans.PLANS["max"], "chart_indicators", ["ema"])
    with pytest.raises(ValueError, match="plan"):
        chart.save_layout(u, "X", "BTCUSDT", "1h", "candles", [{"key": "rsi"}])


def test_a_layout_on_renko_keeps_its_indicators():
    u = person()
    assert chart.save_layout(u, "R", "BTCUSDT", "1h", "renko", [{"key": "ema"}])[0]["ind"][0]["key"] == "ema"


def test_a_smaller_plan_hides_the_indicators_it_no_longer_has(monkeypatch):
    u = person()
    chart.save_layout(u, "A", "BTCUSDT", "1h", "candles", [{"key": "ema"}, {"key": "rsi"}, {"key": "macd"}])
    monkeypatch.setitem(plans.PLANS["max"], "chart_indicators", ["rsi", "macd"])
    assert [x["key"] for x in chart.layouts(u["id"], u)[0]["ind"]] == ["rsi", "macd"]
    monkeypatch.setitem(plans.PLANS["max"], "chart_ind_max", 1)
    assert [x["key"] for x in chart.layouts(u["id"], u)[0]["ind"]] == ["rsi"]
    assert len(chart.layouts(u["id"])[0]["ind"]) == 3                       # what is stored is not touched
    monkeypatch.setitem(plans.PLANS["max"], "chart_indicators", None)
    monkeypatch.setitem(plans.PLANS["max"], "chart_ind_max", None)
    assert len(chart.layouts(u["id"], u)[0]["ind"]) == 3                    # and comes back with the plan


def test_a_broken_stored_list_gives_an_empty_one():
    u = person()
    chart.save_layout(u, "A", "BTCUSDT", "1h", "candles")
    for junk in ("not json", '{"a":1}', "5", "null"):
        dbq.run(lambda c: c.execute("UPDATE user_chart_layouts SET ind=?", (junk,)))
        assert chart.layouts(u["id"], u)[0]["ind"] == []


def test_layouts_of_one_person_are_not_seen_by_another():
    a, b = person("a@x.com"), person("b@x.com")
    chart.save_layout(a, "A", "BTCUSDT", "1h", "candles", [{"key": "ema"}])
    assert chart.layouts(b["id"], b) == []


def test_old_databases_get_the_new_column(tmp_path, monkeypatch):
    path = str(tmp_path / "old.db")
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE users(id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE NOT NULL, pw TEXT NOT NULL, created INTEGER NOT NULL, pairs TEXT NOT NULL, tfs TEXT NOT NULL,"
                " push_on INTEGER NOT NULL DEFAULT 1, tg_on INTEGER NOT NULL DEFAULT 1, tg_chat TEXT, accepted INTEGER NOT NULL DEFAULT 0, plan TEXT NOT NULL DEFAULT 'free', lang TEXT NOT NULL DEFAULT '')")
    con.execute("INSERT INTO users(email,pw,created,pairs,tfs) VALUES('o@x.com','x',1,'[]','[]')")
    con.execute("CREATE TABLE user_chart_layouts(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,"
                " name TEXT NOT NULL, symbol TEXT NOT NULL, tf TEXT NOT NULL, type TEXT NOT NULL)")
    con.execute("INSERT INTO user_chart_layouts(user_id,name,symbol,tf,type) VALUES(1,'old','BTCUSDT','1h','line')")
    con.commit()
    con.close()
    monkeypatch.setattr(config, "DB_PATH", path)
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    appdb.init()
    rows = dbq.run(lambda c: c.execute("SELECT name,ind FROM user_chart_layouts").fetchall())
    assert rows == [("old", "[]")]
    appdb.dispose_all()
    appdb.init()                                                              # a second start changes nothing
    assert dbq.run(lambda c: c.execute("SELECT ind FROM user_chart_layouts").fetchall()) == [("[]",)]


# ---------------------------------------------------------------- the web calls
def test_web_chart_with_indicators():
    put_candles(regime_series(500, 1))
    cl, u = web_person()
    ind = json.dumps([{"key": "ema", "params": {"length": 9}}, {"key": "rsi"}])
    r = cl.get("/api/chart?symbol=BTCUSDT&tf=1h&n=80&ind=" + ind)
    got = r.get_json()
    assert r.status_code == 200 and len(got["indicators"]) == 2 and got["indicators"][0]["label"] == "EMA (9)" and len(got["indicators"][1]["lines"][0]["v"]) == 80
    assert got["catalog"] and got["ind_max"] == 12
    assert cl.get("/api/chart?symbol=BTCUSDT&tf=1h").get_json()["indicators"] == []
    for bad in ("nope", '[{"key":"zzz"}]', '[{"key":"ema","params":{"length":1}}]', '{"key":"ema"}', json.dumps([{"key": "ema"}] * 13), "x" * 7000):
        r = cl.get("/api/chart?symbol=BTCUSDT&tf=1h&ind=" + bad)
        assert r.status_code == 400 and r.get_json()["error"], bad


def test_web_check_the_indicators():
    cl, u = web_person()
    r = cl.post("/api/chart/indicators", json={"ind": [{"key": "ema", "params": {"length": 9}}, {"key": "obv"}]})
    assert r.status_code == 200 and r.get_json()["ind"] == [{"key": "ema", "params": {"length": 9}}, {"key": "obv", "params": {}}]
    assert cl.post("/api/chart/indicators", json={"ind": []}).get_json()["ind"] == [] and cl.post("/api/chart/indicators", json={}).get_json()["ind"] == []
    for bad in ({"ind": [{"key": "ema", "params": {"length": 1}}]}, {"ind": [{"key": "ema", "params": {"length": None}}]}, {"ind": [{"key": "x"}]}, {"ind": "ema"},
                {"ind": [{"key": "ema"}] * 13}, {"ind": [{"key": "macd", "params": {"fast": 99}}]}):
        r = cl.post("/api/chart/indicators", json=bad)
        assert r.status_code == 400 and r.get_json()["error"], bad
    assert web.create_app(None, None, None).test_client().post("/api/chart/indicators", json={}).status_code == 401


def test_web_checking_is_slowed_down_with_the_chart_calls():
    cl, u = web_person()
    codes = [cl.post("/api/chart/indicators", json={"ind": []}).status_code for _ in range(125)]
    assert codes[:120] == [200] * 120 and 429 in codes[120:]


def test_web_layouts_carry_the_indicators():
    cl, u = web_person()
    r = cl.post("/api/chart/layout", json={"name": "A", "symbol": "BTCUSDT", "tf": "1h", "type": "line", "ind": [{"key": "ema", "params": {"length": 9}}]})
    assert r.status_code == 200 and r.get_json()["layouts"][0]["ind"] == [{"key": "ema", "params": {"length": 9}}]
    assert cl.get("/api/chart?symbol=BTCUSDT&tf=1h").get_json()["layouts"][0]["ind"][0]["key"] == "ema"
    assert cl.post("/api/chart/layout", json={"name": "B", "symbol": "BTCUSDT", "tf": "1h", "type": "line", "ind": [{"key": "zzz"}]}).status_code == 400
    assert cl.post("/api/chart/layout", json={"name": "B", "symbol": "BTCUSDT", "tf": "1h", "type": "line"}).get_json()["layouts"][1]["ind"] == []
    lid = chart.layouts(u["id"])[0]["id"]
    assert len(cl.post("/api/chart/layout/delete", json={"id": lid}).get_json()["layouts"]) == 1


def test_web_the_plan_says_whether_indicators_are_there(monkeypatch):
    for plan in ("free", "basic", "max"):
        cl, u = web_person(f"{plan}@x.com", plan)
        assert cl.get("/api/me").get_json()["plan"]["chart_ind"] is True, plan
    cl, u = web_person("z@x.com", "max")
    monkeypatch.setitem(plans.PLANS["max"], "chart_indicators", [])
    assert cl.get("/api/me").get_json()["plan"]["chart_ind"] is False
    r = cl.get("/api/chart?symbol=BTCUSDT&tf=1h&ind=" + json.dumps([{"key": "ema"}]))
    assert r.status_code == 400


# ---------------------------------------------------------------- the screen
def js():
    return open(os.path.join(ROOT, "app", "static", "app.js"), encoding="utf-8").read()


def test_the_app_screen_has_the_indicators_button():
    src = js()
    for needle in ("function indBox(", "ind-toggle", "ind-add", "ind-remove", "ind-reset", "ind-apply", "/api/chart/indicators", "data-iidx", "data-imsg", "indCatalog(",
                   "&ind=", "ind: S.chart.ind", "S.chart.ind = lay.ind", "R.ind_off", "R.ind_max", "chart.ind.renko", "chart.ind.note", "chart.ind.reset"):
        assert needle in src, needle
    en = json.load(open(os.path.join(ROOT, "app", "static", "i18n", "en.json"), encoding="utf-8"))
    for k in ("chart.ind", "chart.ind.note", "chart.ind.max", "chart.ind.active", "chart.ind.none", "chart.ind.on_chart", "chart.ind.under", "chart.ind.apply",
              "chart.ind.reset", "chart.ind.remove", "chart.ind.nonum", "chart.ind.renko"):
        assert en[k]
    assert "never change" in en["chart.ind.note"] and "{n}" in en["chart.ind.max"]


def test_the_drawing_code_has_the_overlay_and_panel_parts():
    src = open(os.path.join(ROOT, "app", "static", "chart.js"), encoding="utf-8").read()
    for needle in ("function drawPanel(", "function drawLine(", "function drawFill(", "function legend(", "st.over.forEach", "st.panels.forEach", "PANEL_H", "mode === 'cloud'", "'dots'", "'seg'", "histrise"):
        assert needle in src, needle


NODE_IND = r"""
const root = {};
const src = require('fs').readFileSync(process.argv[1], 'utf8');
new Function('globalThis', src.replace("typeof window !== 'undefined' ? window : globalThis", 'globalThis'))(root);
const T = root.TAChart._t, out = [];
const eq = (a, b, m) => { if (JSON.stringify(a) !== JSON.stringify(b)) { out.push(m + ' got ' + JSON.stringify(a) + ' want ' + JSON.stringify(b)); } };
eq([T.fmtNum(12345.6), T.fmtNum(123.456), T.fmtNum(12.345), T.fmtNum(0.5), T.fmtNum(0.00123456), T.fmtNum(-250.55), T.fmtNum(0)], ['12346', '123.5', '12.35', '0.5000', '0.001235', '-250.6', '0.000000'], 'fmtNum');
const c = { up: 'U', down: 'D' };
eq([T.toneColor(0, 'a', c), T.toneColor(0, 'b', c), T.toneColor(0, 'c', c), T.toneColor(1, 'a', c), T.toneColor(7, 'b', c), T.toneColor(3, 'up', c), T.toneColor(3, 'down', c)],
   [T.PAL[0], T.PAL[1], T.PAL[2], T.PAL[1], T.PAL[0], 'U', 'D'], 'tone');
eq(T.panelRange({ fixed: [0, 100], lines: [], levels: [] }, 0, 5), { lo: -4, hi: 104 }, 'fixed');
const ind = { fixed: null, levels: [30, 70], lines: [{ style: 'line', v: [40, 50, null, 60, 90] }] };
let r = T.panelRange(ind, 0, 3); eq([Math.round(r.lo * 100) / 100, Math.round(r.hi * 100) / 100], [26.8, 73.2], 'levels widen it');
r = T.panelRange(ind, 0, 4); eq([Math.round(r.lo * 100) / 100, Math.round(r.hi * 100) / 100], [25.2, 94.8], 'only what is shown');
r = T.panelRange({ fixed: null, levels: [], lines: [{ style: 'hist', v: [3, 5, 4] }] }, 0, 2); eq(r.lo < 0 && r.hi > 5, true, 'a histogram shows zero');
r = T.panelRange({ fixed: null, levels: [], lines: [{ style: 'line', v: [null, null] }] }, 0, 1); eq(r.hi > r.lo, true, 'nothing to show');
r = T.panelRange({ fixed: null, levels: [], lines: [{ style: 'line', v: [5, 5, 5] }] }, 0, 2); eq(r.lo < 5 && r.hi > 5, true, 'a flat line');
r = T.panelRange({ fixed: null, levels: [], lines: [{ style: 'line', v: [] }] }, 0, 3); eq(r.hi > r.lo, true, 'a short line');
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_indicator_drawing_helpers():
    r = subprocess.run([NODE, "-e", NODE_IND, os.path.join(ROOT, "app", "static", "chart.js")], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout.strip().splitlines()[-1]) == [], r.stdout


def test_panel_scales_and_guides_are_the_ones_promised():
    fixed = {k: result(k)["fixed"] for k in PANELS[:11]}
    assert fixed == {"rsi": [0, 100], "macd": None, "stochastic": [0, 100], "stoch_rsi": [0, 100], "adx": None, "atr": None, "cci": None,
                     "mfi": [0, 100], "obv": None, "williams": [-100, 0], "ao": None}
    assert result("rsi")["levels"] == [30.0, 70.0] and result("cci")["levels"] == [-100.0, 100.0] and result("williams")["levels"] == [-80.0, -20.0]
    assert result("macd")["levels"] == [0.0] and result("ao")["levels"] == [0.0] and result("adx")["levels"] == [25.0] and result("obv")["levels"] == []
    # the added ones
    assert {k: result(k)["fixed"] for k in PANELS[11:] if result(k)["fixed"]} == {"aroon": [0, 100], "aroon_osc": [-100, 100], "chop": [0, 100], "uo": [0, 100]}
    assert result("chop")["levels"] == [38.2, 61.8] and result("uo")["levels"] == [30.0, 70.0] and result("pctb")["levels"] == [0.0, 0.5, 1.0]
    assert result("fisher")["levels"] == [-1.5, 0.0, 1.5] and result("vortex")["levels"] == [1.0] and result("aroon")["levels"] == [50.0]


def test_a_long_list_text_is_refused_by_its_length_alone():
    u = person()
    with pytest.raises(ValueError):
        CI.parse(u, "[]" + " " * (CI.MAX_JSON + 1))
    assert CI.parse(u, "[]" + " " * (CI.MAX_JSON - 2)) == []
