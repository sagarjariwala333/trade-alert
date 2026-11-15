"""The 29 standard indicators added to the Chart tab, each against its own plain-loop version (written here, not taken from the app)
and against a number worked out by hand. Zig Zag, Fractals and Anchored VWAP look back from the newest candle, so they have their own checks."""
import math

import numpy as np
import pytest

from app import chart_ind as CI
from test_chart_ind import DATA, lines, result, same, make, STEP_MS

NAN = float("nan")
T, O, H, L, C, V = (np.asarray(x) for x in DATA)
N = len(C)
c, h, l, v = ([float(x) for x in a] for a in (C, H, L, V))
OLD = ("ema", "sma", "wma", "hull", "bollinger", "keltner", "donchian", "supertrend", "psar", "ichimoku", "vwap", "pivots",
       "rsi", "macd", "stochastic", "stoch_rsi", "adx", "atr", "cci", "mfi", "obv", "williams", "ao")


def ema_ref(x, n):
    """EMA that starts at the first real number: the average of the first n real numbers, then the usual smoothing."""
    out = [NAN] * len(x)
    ok = [i for i, y in enumerate(x) if not math.isnan(y)]
    if len(ok) < n:
        return out
    s = ok[0]
    out[s + n - 1] = sum(x[s:s + n]) / n
    a = 2.0 / (n + 1)
    for i in range(s + n, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def sma_ref(x, n):
    return [NAN if i < n - 1 or any(math.isnan(y) for y in x[i - n + 1:i + 1]) else sum(x[i - n + 1:i + 1]) / n for i in range(len(x))]


def wma_ref(x, n):
    return [NAN if i < n - 1 or any(math.isnan(y) for y in x[i - n + 1:i + 1]) else sum((k + 1) * x[i - n + 1 + k] for k in range(n)) / (n * (n + 1) / 2) for i in range(len(x))]


def roc_ref(n):
    return [NAN if i < n else 100 * (c[i] - c[i - n]) / c[i - n] for i in range(N)]


def test_dema_and_tema():
    for n in (3, 20, 55):
        e1 = ema_ref(c, n); e2 = ema_ref(e1, n); e3 = ema_ref(e2, n)
        same(lines("dema", {"length": n})["dema"], [2 * a - b for a, b in zip(e1, e2)])
        same(lines("tema", {"length": n})["tema"], [3 * a - 3 * b + d for a, b, d in zip(e1, e2, e3)])


def test_dema_by_hand():
    # closes 1..10, length 2: EMA2 starts at 1.5 (candle 1) and follows 2/3 new + 1/3 old; DEMA = 2*EMA - EMA of EMA
    d = make(10, 1)
    cc = np.arange(1.0, 11.0)
    got = lines("dema", {"length": 2}, (d[0], cc, cc, cc, cc, np.ones(10)))["dema"]
    e1 = [NAN, 1.5]
    for x in range(2, 10):
        e1.append(2 / 3 * (x + 1) + 1 / 3 * e1[-1])
    assert e1[2] == pytest.approx(2.5) and e1[3] == pytest.approx(3.5)            # a rising line of 1 per candle: the EMA trails by exactly 1/2
    assert math.isnan(got[0]) and math.isnan(got[1]) and not math.isnan(got[2])
    e2 = ema_ref(e1, 2)
    assert got[9] == pytest.approx(2 * e1[9] - e2[9])


def test_vwma():
    for n in (2, 20):
        ref = [NAN if i < n - 1 or sum(v[i - n + 1:i + 1]) == 0 else sum(c[k] * v[k] for k in range(i - n + 1, i + 1)) / sum(v[i - n + 1:i + 1]) for i in range(N)]
        same(lines("vwma", {"length": n})["vwma"], ref)


def test_linear_regression_against_a_plain_least_squares():
    for n in (2, 5, 50):
        ref = [NAN] * N
        for i in range(n - 1, N):
            ys = c[i - n + 1:i + 1]
            xs = list(range(n))
            mx, my = sum(xs) / n, sum(ys) / n
            slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
            ref[i] = my + slope * (n - 1 - mx)
        same(lines("linreg", {"length": n})["linreg"], ref)
    d = make(40, 2)
    cc = 100 + 3.0 * np.arange(40)                                               # a straight line of closes is followed exactly
    same(lines("linreg", {"length": 10}, (d[0], cc, cc, cc, cc, np.ones(40)))["linreg"][9:], cc[9:])


def test_envelope():
    for n, pc in ((5, 1.0), (20, 10.0), (50, 0.1)):
        r = lines("envelope", {"length": n, "percent": pc})
        m = sma_ref(c, n)
        same(r["mid"], m); same(r["up"], [x * (1 + pc / 100) for x in m]); same(r["lo"], [x * (1 - pc / 100) for x in m])


# ---------------------------------------------------------------- Zig Zag
def test_zigzag_by_hand():
    # a 30% minimum swing: low 10 (candle 0), high 20 (candle 3), low 11 (candle 6), then up to the newest high 30 (candle 9, still open)
    h_ = [10, 12, 15, 20, 18, 14, 12, 15, 22, 30]
    l_ = [10, 11, 14, 18, 15, 12, 11, 12, 15, 22]
    got = CI.zigzag_values(np.array(h_, float), np.array(l_, float), 30.0)
    for i, x in {0: 10, 3: 20, 6: 11, 9: 30}.items():
        assert got[i] == pytest.approx(x), (i, got)
    assert got[1] == pytest.approx(10 + (20 - 10) / 3) and got[4] == pytest.approx(20 + (11 - 20) / 3)       # straight pieces between swings


def test_zigzag_has_the_properties_of_a_zig_zag():
    def turns_of(z):
        idx = [i for i in range(N) if not math.isnan(z[i])]
        return idx, [i for i in idx if i in (idx[0], idx[-1]) or (z[i] - z[i - 1]) * (z[i + 1] - z[i]) < 0]
    counts = []
    for dev in (1.0, 3.0, 5.0, 12.0, 50.0):
        z = lines("zigzag", {"dev": dev})["zz"]
        idx, turns = turns_of(z)
        assert idx and idx == list(range(idx[0], idx[-1] + 1)), "one unbroken line"
        for i in turns:                                                          # the turning points are real highs or lows
            assert z[i] == pytest.approx(h[i]) or z[i] == pytest.approx(l[i]), (dev, i)
        for a, b, d in zip(turns, turns[1:], turns[2:]):                         # and they alternate
            assert (z[b] - z[a]) * (z[d] - z[b]) < 0
        for a, b in zip(turns, turns[1:-1]):                                     # every piece before the open one moved at least `dev` percent
            assert abs(z[b] - z[a]) / min(z[a], z[b]) * 100 >= dev - 1e-6, (dev, a, b)
        counts.append(len(turns))
    assert counts == sorted(counts, reverse=True) and counts[0] > counts[-1]     # a smaller minimum swing gives more turns


def test_zigzag_flat_and_short_data():
    assert np.isnan(CI.zigzag_values(np.full(50, 5.0), np.full(50, 5.0), 5.0)).all()
    assert len(CI.zigzag_values(np.array([]), np.array([]), 5.0)) == 0
    assert np.isnan(CI.zigzag_values(np.array([5.0]), np.array([4.0]), 5.0)).all()


# ---------------------------------------------------------------- Fractals
def test_fractals_against_a_plain_loop():
    for k in (1, 2, 5):
        r = lines("fractals", {"length": k})
        up, dn = [NAN] * N, [NAN] * N
        for i in range(k, N - k):
            around = list(range(i - k, i)) + list(range(i + 1, i + k + 1))
            if all(h[i] > h[j] for j in around):
                up[i] = h[i]
            if all(l[i] < l[j] for j in around):
                dn[i] = l[i]
        same(r["up"], up); same(r["down"], dn)


def test_fractals_by_hand_and_ties_do_not_count():
    hh = np.array([1, 2, 5, 2, 1, 3, 3, 1], float)
    up, dn = CI.fractals(hh, hh - 0.5, 2)
    assert up[2] == 5 and int((~np.isnan(up)).sum()) == 1                         # the 3,3 pair is not a fractal (equal neighbours)


def test_fractals_at_the_newest_candles_are_not_known_yet():
    r = lines("fractals", {"length": 3})
    assert all(math.isnan(r["up"][i]) and math.isnan(r["down"][i]) for i in range(N - 3, N))


# ---------------------------------------------------------------- Anchored VWAP
def test_anchored_vwap_against_a_plain_loop():
    for look, hi in ((50, 0), (200, 0), (200, 1), (1000, 0), (10, 1)):
        got = lines("avwap", {"look": look, "anchor": hi})["avwap"]
        s = max(0, N - look)
        a = max(range(s, N), key=lambda i: (h[i], -i)) if hi else min(range(s, N), key=lambda i: (l[i], i))
        ref = [NAN] * N
        cpv = cv = 0.0
        for i in range(a, N):
            cpv += (h[i] + l[i] + c[i]) / 3 * v[i]; cv += v[i]
            ref[i] = cpv / cv if cv > 0 else NAN
        same(got, ref)
        assert not a or math.isnan(got[a - 1])


def test_anchored_vwap_without_volume_is_empty():
    assert np.isnan(lines("avwap", None, (T, O, H, L, C, np.zeros(N)))["avwap"]).all()


# ---------------------------------------------------------------- trend and momentum
def aroon_ref(n):
    up, dn = [NAN] * N, [NAN] * N
    for i in range(n, N):
        w_h, w_l = h[i - n:i + 1], l[i - n:i + 1]
        since_h = n - max(k for k in range(n + 1) if w_h[k] == max(w_h))
        since_l = n - max(k for k in range(n + 1) if w_l[k] == min(w_l))
        up[i], dn[i] = 100 * (n - since_h) / n, 100 * (n - since_l) / n
    return up, dn


def test_aroon_and_its_oscillator():
    for n in (3, 14, 25):
        up, dn = aroon_ref(n)
        r = lines("aroon", {"length": n})
        same(r["up"], up); same(r["down"], dn)
        same(lines("aroon_osc", {"length": n})["osc"], [a - b for a, b in zip(up, dn)])
    r = lines("aroon", {"length": 14})
    ok = ~np.isnan(r["up"])
    assert (r["up"][ok] >= 0).all() and (r["up"][ok] <= 100).all()


def test_vortex():
    for n in (2, 14):
        vp, vm, tr = [NAN] * N, [NAN] * N, [NAN] * N
        for i in range(1, N):
            vp[i], vm[i] = abs(h[i] - l[i - 1]), abs(l[i] - h[i - 1])
            tr[i] = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
        r = lines("vortex", {"length": n})
        same(r["up"], [NAN if i < n else sum(vp[i - n + 1:i + 1]) / sum(tr[i - n + 1:i + 1]) for i in range(N)])
        same(r["down"], [NAN if i < n else sum(vm[i - n + 1:i + 1]) / sum(tr[i - n + 1:i + 1]) for i in range(N)])


def test_trix():
    for n in (3, 18):
        e = ema_ref(ema_ref(ema_ref([math.log(x) for x in c], n), n), n)
        same(lines("trix", {"length": n})["trix"], [NAN if i == 0 or math.isnan(e[i]) or math.isnan(e[i - 1]) else 10000 * (e[i] - e[i - 1]) for i in range(N)])


def test_choppiness():
    for n in (2, 14, 30):
        ref = [NAN] * N
        for i in range(n, N):
            trs = [max(h[k] - l[k], abs(h[k] - c[k - 1]), abs(l[k] - c[k - 1])) for k in range(i - n + 1, i + 1)]
            ref[i] = 100 * math.log10(sum(trs) / (max(h[i - n + 1:i + 1]) - min(l[i - n + 1:i + 1]))) / math.log10(n)
        same(lines("chop", {"length": n})["chop"][n:], ref[n:])
    got = lines("chop")["chop"]
    ok = ~np.isnan(got)
    assert (got[ok] > 0).all() and (got[ok] <= 100 + 1e-9).all()


def test_roc_and_momentum():
    for n in (1, 9, 40):
        same(lines("roc", {"length": n})["roc"], roc_ref(n))
        same(lines("momentum", {"length": n})["mom"], [NAN if i < n else c[i] - c[i - n] for i in range(N)])
    assert lines("roc", {"length": 1})["roc"][5] == pytest.approx(100 * (c[5] / c[4] - 1))


def test_ultimate_oscillator():
    bp, tr = [NAN] * N, [NAN] * N
    for i in range(1, N):
        lo, hi = min(l[i], c[i - 1]), max(h[i], c[i - 1])
        bp[i], tr[i] = c[i] - lo, hi - lo
    avg = lambda i, n: sum(bp[i - n + 1:i + 1]) / sum(tr[i - n + 1:i + 1])
    for (f, m, s), p in (((7, 14, 28), None), ((3, 9, 20), {"fast": 3, "mid": 9, "slow": 20})):
        same(lines("uo", p)["uo"], [NAN if i < s else 100 * (4 * avg(i, f) + 2 * avg(i, m) + avg(i, s)) / 7 for i in range(N)])
    got = lines("uo")["uo"]
    ok = ~np.isnan(got)
    assert (got[ok] >= 0).all() and (got[ok] <= 100).all()


def test_coppock():
    for lg, sh, w in ((14, 11, 10), (6, 3, 4)):
        s = [a + b for a, b in zip(roc_ref(lg), roc_ref(sh))]
        same(lines("coppock", {"long": lg, "short": sh, "wma": w})["cc"], wma_ref(s, w))


def test_kst():
    d = {"roc1": 10, "roc2": 15, "roc3": 20, "roc4": 30, "sma1": 10, "sma2": 10, "sma3": 10, "sma4": 15, "signal": 9}
    for p, params in ((d, None), (dict(d, roc1=3, sma1=2, signal=2), dict(d, roc1=3, sma1=2, signal=2))):
        sm = [sma_ref(roc_ref(p["roc%d" % k]), p["sma%d" % k]) for k in (1, 2, 3, 4)]
        kst = [a + 2 * b + 3 * e + 4 * f for a, b, e, f in zip(*sm)]
        r = lines("kst", params)
        same(r["kst"], kst); same(r["signal"], sma_ref(kst, p["signal"]))


def test_fisher_against_a_plain_loop():
    for n in (3, 9, 20):
        hl2 = [(a + b) / 2 for a, b in zip(h, l)]
        f, prev, val = [NAN] * N, 0.0, 0.0
        for i in range(n - 1, N):
            hh, ll = max(hl2[i - n + 1:i + 1]), min(hl2[i - n + 1:i + 1])
            raw = (hl2[i] - ll) / (hh - ll) - 0.5 if hh > ll else 0.0
            val = max(-0.999, min(0.999, 0.66 * raw + 0.67 * val))
            prev = 0.5 * math.log((1 + val) / (1 - val)) + 0.5 * prev
            f[i] = prev
        r = lines("fisher", {"length": n})
        same(r["fisher"], f); same(r["trigger"], [NAN] + f[:-1])


def test_ppo():
    for fa, sl, sg in ((12, 26, 9), (3, 8, 3)):
        e1, e2 = ema_ref(c, fa), ema_ref(c, sl)
        ppo = [100 * (a - b) / b for a, b in zip(e1, e2)]
        s = ema_ref(ppo, sg)
        r = lines("ppo", {"fast": fa, "slow": sl, "signal": sg})
        same(r["ppo"], ppo); same(r["signal"], s); same(r["hist"], [a - b for a, b in zip(ppo, s)])


# ---------------------------------------------------------------- volume
def mfv_ref():
    return [((2 * c[i] - l[i] - h[i]) / (h[i] - l[i])) * v[i] if h[i] > l[i] else 0.0 for i in range(N)]


def test_cmf_ad_and_chaikin_oscillator():
    m = mfv_ref()
    for n in (3, 20):
        same(lines("cmf", {"length": n})["cmf"], [NAN if i < n - 1 or sum(v[i - n + 1:i + 1]) == 0 else sum(m[i - n + 1:i + 1]) / sum(v[i - n + 1:i + 1]) for i in range(N)])
    ad, run = [], 0.0
    for x in m:
        run += x; ad.append(run)
    same(lines("ad")["ad"], ad)
    for fa, sl in ((3, 10), (2, 5)):
        same(lines("chaikin_osc", {"fast": fa, "slow": sl})["co"], [a - b for a, b in zip(ema_ref(ad, fa), ema_ref(ad, sl))])
    got = lines("cmf")["cmf"]
    ok = ~np.isnan(got)
    assert (np.abs(got[ok]) <= 1 + 1e-9).all()


def test_money_flow_by_hand():
    # close at the high -> +volume, at the low -> -volume, in the middle -> 0, no range -> 0
    f = CI.money_flow(np.array([10.0, 10, 10, 5]), np.array([0.0, 0, 0, 5]), np.array([10.0, 0, 5, 5]), np.array([7.0, 7, 7, 7]))
    assert list(f) == [7.0, -7.0, 0.0, 0.0]


def test_force_index_and_volume_oscillator():
    for n in (1, 13):
        same(lines("force", {"length": n})["force"], ema_ref([NAN] + [(c[i] - c[i - 1]) * v[i] for i in range(1, N)], n))
    for fa, sl in ((5, 10), (2, 7)):
        e1, e2 = ema_ref(v, fa), ema_ref(v, sl)
        same(lines("vol_osc", {"fast": fa, "slow": sl})["vo"], [100 * (a - b) / b for a, b in zip(e1, e2)])


# ---------------------------------------------------------------- volatility
def test_bollinger_percent_b_bandwidth_and_standard_deviation():
    for n, k in ((20, 2.0), (5, 0.5)):
        mid, up, lo = [NAN] * N, [NAN] * N, [NAN] * N
        for i in range(n - 1, N):
            w = c[i - n + 1:i + 1]
            m = sum(w) / n
            sd = math.sqrt(sum((x - m) ** 2 for x in w) / n)
            mid[i], up[i], lo[i] = m, m + k * sd, m - k * sd
        same(lines("pctb", {"length": n, "mult": k})["pctb"], [NAN if math.isnan(a) else (c[i] - lo[i]) / (a - lo[i]) for i, a in enumerate(up)])
        same(lines("bbw", {"length": n, "mult": k})["bbw"], [NAN if math.isnan(a) else (a - lo[i]) / mid[i] for i, a in enumerate(up)])
    for n in (2, 20):
        same(lines("stdev", {"length": n})["sd"], [NAN if i < n - 1 else math.sqrt(sum((x - sum(c[i - n + 1:i + 1]) / n) ** 2 for x in c[i - n + 1:i + 1]) / n) for i in range(N)])


def test_percent_b_by_hand():
    # closes alternate 10, 12; with a width of 1 deviation the bands are the mean +- 1 (all deviations are 1): a close of 12 is on the upper band, 10 on the lower
    d = make(30, 3)
    cc = np.array([10.0, 12.0] * 15)
    got = lines("pctb", {"length": 20, "mult": 1.0}, (d[0], cc, cc, cc, cc, np.ones(30)))["pctb"]
    assert got[-1] == pytest.approx(1.0) and got[-2] == pytest.approx(0.0)


def test_historical_volatility():
    for n in (2, 10, 30):
        lr = [NAN] + [math.log(c[i] / c[i - 1]) for i in range(1, N)]
        ref = [NAN if i < n else math.sqrt(sum((x - sum(lr[i - n + 1:i + 1]) / n) ** 2 for x in lr[i - n + 1:i + 1]) / n) * math.sqrt(365 * 86400 / (STEP_MS / 1000)) * 100 for i in range(N)]
        same(lines("hvol", {"length": n})["hv"], ref)
    t4 = (T[0] + np.arange(N) * STEP_MS * 4).astype(np.int64)                    # the same closes on 4h candles: a yearly scale 2 times smaller
    a, b = lines("hvol")["hv"], lines("hvol", None, (t4, O, H, L, C, V))["hv"]
    ok = ~np.isnan(a)
    np.testing.assert_allclose(b[ok] / a[ok], 0.5, rtol=1e-6)


# ---------------------------------------------------------------- odd data
def test_new_indicators_on_flat_and_no_volume_data_stay_empty_not_wrong():
    n = 300
    t = (1_800_000_000_000 + np.arange(n) * STEP_MS).astype(np.int64)
    flat = np.full(n, 100.0)
    d = (t, flat, flat, flat, flat, np.zeros(n))
    for key in CI.KEYS:
        if key in OLD:
            continue
        for ln in result(key, None, d)["lines"]:
            assert all(x is None or math.isfinite(x) for x in ln["v"]), key
    for key in ("zigzag", "vwma", "cmf", "avwap", "chop", "pctb", "vortex"):
        assert all(x is None for x in result(key, None, d)["lines"][0]["v"]), key
    assert all(x == 0.0 for x in result("ad", None, d)["lines"][0]["v"])
    assert all(x == 0.0 for x in result("stdev", None, d)["lines"][0]["v"][-200:])


def test_there_are_29_added_with_a_name_and_a_place():
    added = [k for k in CI.KEYS if k not in OLD]
    assert len(added) == 29
    assert sum(1 for k in added if CI.SPECS[k]["kind"] == CI.OVERLAY) == 8 and sum(1 for k in added if CI.SPECS[k]["kind"] == CI.PANEL) == 21


def test_zigzag_when_the_first_move_could_be_read_either_way_the_earlier_extreme_decides():
    # candle 1 is the lowest and the highest so far; candle 2 is 5% above the low and 5% below the high. The low came first (or at once): the swing starts at the low
    got = CI.zigzag_values(np.array([10.0, 10.5, 10.4]), np.array([10.0, 9.5, 9.6]), 5.0)
    assert np.isnan(got[0]) and got[1] == pytest.approx(9.5) and got[2] == pytest.approx(10.4)
