"""The extra indicators of the Common Strategy tab: checked against slow plain-loop versions, by hand-made cases, and for no look-ahead."""
import numpy as np
import pytest

from app import indicators as I, strat_math as M


def series(seed=3, n=700):
    r = np.random.default_rng(seed)
    ret = np.concatenate([r.normal(0.0006, 0.01, n // 3), r.normal(-0.0006, 0.012, n // 3), r.normal(0, 0.006, n - 2 * (n // 3))])
    c = 100 * np.exp(np.cumsum(ret))
    o = np.concatenate(([c[0]], c[:-1]))
    h = np.maximum(o, c) * (1 + abs(r.normal(0, 0.004, n)))
    l = np.minimum(o, c) * (1 - abs(r.normal(0, 0.004, n)))
    v = abs(r.normal(1000, 300, n)) + 50
    t = (np.arange(n) * 3600_000 + 1_600_000_000_000).astype(np.int64)
    return t, o, h, l, c, v


def same(a, b, tol=1e-9):
    a, b = np.asarray(a, float), np.asarray(b, float)
    assert a.shape == b.shape
    assert (np.isnan(a) == np.isnan(b)).all()
    m = ~np.isnan(a)
    assert np.allclose(a[m], b[m], atol=tol, rtol=1e-9)


# ---------------------------------------------------------------- against plain loops
def wma_ref(x, n):
    out = [float("nan")] * len(x)
    for i in range(n - 1, len(x)):
        w = x[i - n + 1:i + 1]
        out[i] = sum((k + 1) * w[k] for k in range(n)) / (n * (n + 1) / 2)
    return out


def test_wma_and_hull():
    t, o, h, l, c, v = series()
    same(M.wma(c, 9), wma_ref(list(c), 9))
    n = 21
    a, b = wma_ref(list(c), 10), wma_ref(list(c), n)
    raw = [2 * x - y for x, y in zip(a, b)]
    same(M.hull(c, n), wma_ref(raw, 5))
    assert M.wma([1, 2, 3], 5).tolist() != [] and np.isnan(M.wma([1, 2, 3], 5)).all()
    assert abs(M.wma([1, 2, 3], 3)[2] - (1 * 1 + 2 * 2 + 3 * 3) / 6) < 1e-12           # the newest candle weighs most


def kama_ref(c, n=10, fast=2, slow=30):
    fa, sa = 2 / (fast + 1), 2 / (slow + 1)
    ref = [float("nan")] * len(c)
    ref[n] = c[n]
    for i in range(n + 1, len(c)):
        er_up = abs(c[i] - c[i - n])
        er_dn = sum(abs(c[k] - c[k - 1]) for k in range(i - n + 1, i + 1))
        er = er_up / er_dn if er_dn else 0
        sc = (er * (fa - sa) + sa) ** 2
        ref[i] = ref[i - 1] + sc * (c[i] - ref[i - 1])
    return ref


def test_kama_against_a_loop():
    t, o, h, l, c, v = series()
    same(M.kama(c), kama_ref(list(c)))
    flat = M.kama(np.full(50, 7.0))
    assert np.allclose(flat[10:], 7.0)
    step = np.array([100.0] * 20 + [110.0] * 40)                  # a jump, then a flat stretch: no movement in the window = slow
    same(M.kama(step), kama_ref(list(step)))
    assert 100 < M.kama(step)[25] < 110


def test_aroon_against_a_loop_and_by_hand():
    t, o, h, l, c, v = series()
    n = 25
    up, dn = M.aroon(h, l, n)
    for i in range(n, len(h)):
        wh, wl = h[i - n:i + 1], l[i - n:i + 1]
        bh = next(k for k in range(n + 1) if wh[n - k] == wh.max())
        bl = next(k for k in range(n + 1) if wl[n - k] == wl.min())
        assert abs(up[i] - 100 * (n - bh) / n) < 1e-9 and abs(dn[i] - 100 * (n - bl) / n) < 1e-9
    assert np.isnan(up[:n]).all() and np.isnan(dn[:n]).all()
    hh = np.arange(1, 40, dtype=float)            # always a new high: Aroon Up 100, Aroon Down 0
    u2, d2 = M.aroon(hh, hh - 0.5, 25)
    assert u2[-1] == 100 and d2[-1] == 0


def test_session_vwap_and_day_pivot_against_loops():
    t, o, h, l, c, v = series(n=96)
    vw = M.session_vwap(t, h, l, c, v)
    day = t // 86_400_000
    for i in range(len(t)):
        idx = [k for k in range(len(t)) if day[k] == day[i] and k <= i]
        tp = [(h[k] + l[k] + c[k]) / 3 for k in idx]
        assert abs(vw[i] - sum(a * v[k] for a, k in zip(tp, idx)) / sum(v[k] for k in idx)) < 1e-9
    pv = M.day_pivot(t, h, l, c)
    for i in range(len(t)):
        prev = [k for k in range(len(t)) if day[k] == day[i] - 1]
        if not prev:
            assert np.isnan(pv[i])
        else:
            assert abs(pv[i] - (max(h[k] for k in prev) + min(l[k] for k in prev) + c[prev[-1]]) / 3) < 1e-9


def test_pivot_never_uses_the_day_it_is_in():
    t = np.array([0, 3600_000, 86_400_000, 86_400_000 + 3600_000], np.int64)
    h = np.array([10, 20, 5, 500.0]); l = np.array([1, 2, 3, -500.0]); c = np.array([5, 6, 4, 4.0])
    pv = M.day_pivot(t, h, l, c)
    assert np.isnan(pv[0]) and np.isnan(pv[1])
    assert pv[2] == pv[3] == (20 + 1 + 6) / 3          # the second day's big candle does not change its own pivot


def test_shift_and_alligator():
    assert np.isnan(M.shift([1, 2, 3, 4], 2)[:2]).all() and M.shift([1, 2, 3, 4], 2)[2:].tolist() == [1, 2]
    assert np.isnan(M.shift([1, 2], 5)).all()
    t, o, h, l, c, v = series()
    jaw, teeth, lips = M.alligator(h, l)
    med = (h + l) / 2
    same(jaw, M.shift(I.rma(med, 13), 8))
    same(teeth, M.shift(I.rma(med, 8), 5))
    same(lips, M.shift(I.rma(med, 5), 3))
    assert jaw[100] == I.rma(med, 13)[92]                 # the line drawn "8 candles ahead" is the value from 8 candles ago


def test_chandelier_against_a_loop():
    t, o, h, l, c, v = series()
    n, m = 22, 3.0
    a = I.atr(h, l, c, n)
    d, cur = [0] * len(c), 0
    for i in range(n, len(c)):
        ls = max(h[i - 1 - n + 1:i]) - m * a[i - 1]
        ss = min(l[i - 1 - n + 1:i]) + m * a[i - 1]
        if c[i] > ss:
            cur = 1
        elif c[i] < ls:
            cur = -1
        d[i] = cur
    assert M.chandelier(h, l, c, n, m).tolist() == d
    assert set(d) >= {1, -1}


def test_trail_stop_by_hand():
    c = np.array([10, 11, 12, 13, 14, 15, 16, 17, 18, 19.0] + [10.0] * 3 + [30.0])
    atr = np.full(len(c), 1.0)
    d = M.trail_stop(c, atr, 3.0)
    assert d[0] == 1 and (d[:10] == 1).all()
    assert d[10] == -1 and d[-1] == 1                  # the drop to 10 breaks the stop; 30 breaks it back
    assert (M.trail_stop(c, np.full(len(c), np.nan), 3.0) == 0).all()


def test_renko_by_hand():
    c = np.array([100, 101, 102, 103, 102, 101, 102, 103, 104.0])
    r = M.renko(c, np.full(len(c), 1.0))
    # bricks up at 101, 102, 103; 102 is not a down brick yet; 101 is (2 bricks back from the top); then 102 and 103 stay down; 104 turns up
    assert r.tolist() == [0, 0, 0, 0, 0, -1, 0, 1, 0]
    assert (M.renko(c, np.full(len(c), np.nan)) == 0).all()


def test_renko_reversal_needs_two_bricks():
    c = np.array([100, 101, 102, 101.5, 101.0])
    r = M.renko(c, np.full(len(c), 1.0))
    assert r.tolist() == [0, 0, 0, 0, 0]               # 102 -> 101 is only 1 brick back: no reversal brick
    c = np.array([100, 101, 102, 100.1])
    assert M.renko(c, np.full(len(c), 1.0)).tolist() == [0, 0, 0, 0]       # the last brick opened at 101: a down brick needs 100
    c = np.array([100, 101, 102, 99.9])
    assert M.renko(c, np.full(len(c), 1.0)).tolist() == [0, 0, 0, -1]
    c = np.array([100, 101, 102, 99.9, 99.1, 99.0, 101.1])                  # two more down bricks, then back up: the reversal is told once
    assert M.renko(c, np.full(len(c), 1.0)).tolist() == [0, 0, 0, -1, 0, 0, 1]


def fisher_ref(h, l, n=9):
    hl2 = [(x + y) / 2 for x, y in zip(h, l)]
    out = [float("nan")] * len(h)
    val = fish = 0.0
    for i in range(n - 1, len(h)):
        hi, lo = max(hl2[i - n + 1:i + 1]), min(hl2[i - n + 1:i + 1])
        raw = ((hl2[i] - lo) / (hi - lo) - 0.5) if hi > lo else 0.0
        val = 0.66 * raw + 0.67 * val
        val = max(-0.999, min(0.999, val))
        fish = 0.5 * np.log((1 + val) / (1 - val)) + 0.5 * fish
        out[i] = fish
    return out


def test_fisher_against_a_loop_and_by_hand():
    t, o, h, l, c, v = series()
    f, trig = M.fisher(h, l, 9)
    ref = fisher_ref(list(h), list(l))
    same(f, ref)
    assert np.isnan(f[:8]).all() and not np.isnan(f[8:]).any()
    assert np.nanmax(np.abs(f)) < 8              # the inner value is held inside +-0.999, so it cannot run away
    same(trig, M.shift(f, 1))
    up = np.arange(1, 60, dtype=float)
    fu, _ = M.fisher(up + 0.5, up - 0.5, 9)
    assert fu[-1] > 1.5
    fd, _ = M.fisher(-up + 100.5, -up + 99.5, 9)
    assert fd[-1] < -1.5
    assert np.isnan(M.fisher(h[:5], l[:5], 9)[0]).all()


def test_stc_in_range():
    t, o, h, l, c, v = series()
    s = M.stc(c)
    ok = s[~np.isnan(s)]
    assert len(ok) > 400 and ok.min() >= -1e-9 and ok.max() <= 100 + 1e-9
    assert np.isnan(M.stc(c[:30])).all()


def test_connors_against_a_loop():
    t, o, h, l, c, v = series(n=260)
    out = M.connors(c)
    streak = [0] * len(c)
    for i in range(1, len(c)):
        if c[i] > c[i - 1]:
            streak[i] = streak[i - 1] + 1 if streak[i - 1] > 0 else 1
        elif c[i] < c[i - 1]:
            streak[i] = streak[i - 1] - 1 if streak[i - 1] < 0 else -1
    r3, rs = I.rsi(c, 3), I.rsi(np.array(streak, float), 2)
    roc = [float("nan")] + [(c[i] - c[i - 1]) / c[i - 1] * 100 for i in range(1, len(c))]
    for i in (150, 200, 259):
        rank = 100 * sum(1 for k in range(i - 100, i) if roc[k] < roc[i]) / 100
        assert abs(out[i] - (r3[i] + rs[i] + rank) / 3) < 1e-9
    ok = out[~np.isnan(out)]
    assert ok.min() >= 0 and ok.max() <= 100
    assert np.isnan(out[:101]).all()


def qqe_ref(c, rsi_n=14, smooth=5, factor=4.236):
    """Plain-loop QQE written from the usual description."""
    rsi = I.rsi(np.asarray(c, float), rsi_n)
    rm = list(M.ema_nan(rsi, smooth))
    n = len(c)
    ar = [float("nan")] + [abs(rm[i] - rm[i - 1]) for i in range(1, n)]
    w = 2 * rsi_n - 1
    dar = [x * factor for x in M.ema_nan(M.ema_nan(np.array(ar), w), w)]
    start = next((i for i, x in enumerate(dar) if x == x), None)
    out = [0] * n
    if start is None:
        return out
    lb, sb, trend = rm[start] - dar[start], rm[start] + dar[start], 0
    for i in range(start + 1, n):
        nl, ns = rm[i] - dar[i], rm[i] + dar[i]
        plb, psb = lb, sb
        lb = max(plb, nl) if (rm[i - 1] > plb and rm[i] > plb) else nl
        sb = min(psb, ns) if (rm[i - 1] < psb and rm[i] < psb) else ns
        if rm[i - 1] <= psb and rm[i] > psb:
            trend = 1
        elif rm[i - 1] >= plb and rm[i] < plb:
            trend = -1
        out[i] = trend
    return out


def test_qqe_against_a_loop():
    t, o, h, l, c, v = series()
    assert M.qqe(c).tolist() == qqe_ref(c)
    r = np.random.default_rng(11)
    wave = 150 + 40 * np.sin(np.arange(500) * 2 * np.pi / 90) + r.normal(0, 2, 500)
    assert M.qqe(wave).tolist() == qqe_ref(wave) and {1, -1} <= set(M.qqe(wave).tolist())


def test_wavetrend_and_qqe_follow_a_wave():
    r = np.random.default_rng(5)
    n = 600
    c = 150 + 40 * np.sin(np.arange(n) * 2 * np.pi / 120) + r.normal(0, 1.5, n)
    h, l = c + 0.5, c - 0.5
    w1, w2 = M.wavetrend(h, l, c)
    assert np.nanmin(w1) < -53 and np.nanmax(w1) > 53              # it is stretched at the bottoms and tops
    q = M.qqe(c)
    assert (q[:60] == 0).all() and (q == 1).any() and (q == -1).any()
    agree = sum(1 for i in range(120, n) if q[i] != 0 and (c[i] - c[i - 15] > 0) == (q[i] == 1))
    assert agree / (n - 120) > 0.6                                  # it is up while price has been going up
    assert (M.qqe(c[:20]) == 0).all()


def test_a_flat_chart_gives_no_infinite_numbers():
    flat = np.full(200, 100.0)
    w1, w2 = M.wavetrend(flat, flat, flat)
    assert not np.isinf(w1).any() and not np.isinf(w2).any()
    for arr in (M.fisher(flat, flat)[0], M.stc(flat), M.connors(flat), M.squeeze_momentum(flat, flat, flat), M.hull(flat), M.kama(flat)):
        assert not np.isinf(arr).any()


def test_squeeze_momentum_and_keltner_by_hand():
    t, o, h, l, c, v = series()
    sm = M.squeeze_momentum(h, l, c, 20)
    i = 300
    mid = (h[i - 19:i + 1].max() + l[i - 19:i + 1].min()) / 2
    assert abs(sm[i] - (c[i] - (mid + c[i - 19:i + 1].mean()) / 2)) < 1e-9 and np.isnan(sm[18]) and not np.isnan(sm[19])
    m, up, lo = M.keltner(h, l, c)
    a = I.atr(h, l, c, 10)
    assert abs(up[i] - (I.ema(c, 20)[i] + 2 * a[i])) < 1e-9 and abs(lo[i] - (I.ema(c, 20)[i] - 2 * a[i])) < 1e-9


def test_ema_nan_starts_at_the_first_number():
    x = np.concatenate([[np.nan] * 5, np.arange(1, 30, dtype=float)])
    same(M.ema_nan(x, 4)[5:], I.ema(x[5:], 4))
    assert np.isnan(M.ema_nan(x, 4)[:5 + 3]).all()
    assert np.isnan(M.ema_nan(np.full(5, np.nan), 3)).all()


# ---------------------------------------------------------------- no look-ahead: a truncated series gives the same numbers
FUNCS = {
    "hull": lambda t, o, h, l, c, v: M.hull(c),
    "kama": lambda t, o, h, l, c, v: M.kama(c),
    "aroon_up": lambda t, o, h, l, c, v: M.aroon(h, l)[0],
    "aroon_dn": lambda t, o, h, l, c, v: M.aroon(h, l)[1],
    "jaw": lambda t, o, h, l, c, v: M.alligator(h, l)[0],
    "lips": lambda t, o, h, l, c, v: M.alligator(h, l)[2],
    "chandelier": lambda t, o, h, l, c, v: M.chandelier(h, l, c),
    "trail": lambda t, o, h, l, c, v: M.trail_stop(c, I.atr(h, l, c, 14), 3.0),
    "fisher": lambda t, o, h, l, c, v: M.fisher(h, l)[0],
    "stc": lambda t, o, h, l, c, v: M.stc(c),
    "connors": lambda t, o, h, l, c, v: M.connors(c),
    "wt1": lambda t, o, h, l, c, v: M.wavetrend(h, l, c)[0],
    "wt2": lambda t, o, h, l, c, v: M.wavetrend(h, l, c)[1],
    "qqe": lambda t, o, h, l, c, v: M.qqe(c),
    "renko": lambda t, o, h, l, c, v: M.renko(c, I.atr(h, l, c, 14)),
    "vwap": lambda t, o, h, l, c, v: M.session_vwap(t, h, l, c, v),
    "pivot": lambda t, o, h, l, c, v: M.day_pivot(t, h, l, c),
    "sqm": lambda t, o, h, l, c, v: M.squeeze_momentum(h, l, c),
    "keltner": lambda t, o, h, l, c, v: M.keltner(h, l, c)[1],
}


@pytest.mark.parametrize("name", sorted(FUNCS))
def test_no_look_ahead(name):
    data = series()
    full = np.asarray(FUNCS[name](*data), float)
    for m in (200, 333, 500, 650):
        part = np.asarray(FUNCS[name](*[x[:m] for x in data]), float)
        a, b = full[:m], part
        assert (np.isnan(a) == np.isnan(b)).all(), (name, m)
        k = ~np.isnan(a)
        assert np.allclose(a[k], b[k], atol=1e-7), (name, m)


# ---------------------------------------------------------------- the helpers added for the editable settings
def test_rolling_against_a_loop():
    x = np.random.default_rng(1).normal(size=60)
    for n in (1, 2, 7, 60):
        for fn, ref in ((np.max, max), (np.min, min)):
            got = M.rolling(x, n, fn)
            assert np.isnan(got[:n - 1]).all()
            for i in range(n - 1, 60):
                assert got[i] == ref(x[i - n + 1:i + 1])
    assert np.isnan(M.rolling(x, 61, np.max)).all() and np.isnan(M.rolling(x, 0, np.max)).all()
    assert len(M.rolling([], 3, np.max)) == 0


def test_pivot_of_more_than_one_day_against_a_loop():
    t, o, h, l, c, v = series(n=24 * 9)
    day = t // 86_400_000
    assert np.array_equal(M.day_pivot_n(t, h, l, c, 1), M.day_pivot(t, h, l, c), equal_nan=True)
    for days in (2, 3):
        pv = M.day_pivot_n(t, h, l, c, days)
        for i in range(len(t)):
            want = [d for d in range(day[i] - days, day[i])]
            idx = [k for k in range(len(t)) if day[k] in want]
            have = {day[k] for k in idx}
            if len(have) < days:
                assert np.isnan(pv[i]), (days, i)
                continue
            last = [k for k in idx if day[k] == day[i] - 1][-1]
            assert abs(pv[i] - (max(h[k] for k in idx) + min(l[k] for k in idx) + c[last]) / 3) < 1e-9, (days, i)


def test_vwap_that_restarts_every_n_hours_against_a_loop():
    t, o, h, l, c, v = series(n=200)
    assert np.array_equal(M.session_vwap_h(t, h, l, c, v, 24), M.session_vwap(t, h, l, c, v), equal_nan=True)
    for hours in (4, 12, 48):
        vw = M.session_vwap_h(t, h, l, c, v, hours)
        blk = t // (hours * 3_600_000)
        for i in range(len(t)):
            idx = [k for k in range(i + 1) if blk[k] == blk[i]]
            tp = [(h[k] + l[k] + c[k]) / 3 for k in idx]
            assert abs(vw[i] - sum(a * v[k] for a, k in zip(tp, idx)) / sum(v[k] for k in idx)) < 1e-9


def test_volume_profile_by_hand_and_against_a_loop():
    h = np.array([2.0, 2.0, 2.0, 2.0]); l = np.array([1.0, 1.0, 1.0, 1.0]); v = np.array([10.0, 10.0, 10.0, 10.0])
    poc, vah, val = M.volume_profile(h, l, v, 3, 4, 2, 0.7)       # all candles span 1..2: even volume, 2 price steps
    assert val <= poc <= vah and abs(vah - 2.0) < 1e-9 and abs(val - 1.0) < 1e-9
    assert M.volume_profile(np.ones(4), np.ones(4), v, 3, 4, 4, 0.7) is None            # no price range
    assert M.volume_profile(h, l, np.zeros(4), 3, 4, 4, 0.7) is None                    # no volume
    t, o, hh, ll, c, vv = series(n=300)
    for s, window, bins, share in ((150, 100, 40, 0.7), (250, 60, 20, 0.5), (299, 200, 30, 0.9)):
        poc, vah, val = M.volume_profile(hh, ll, vv, s, window, bins, share)
        a = s - window + 1
        lo, hi = ll[a:s + 1].min(), hh[a:s + 1].max()
        assert lo <= val <= poc <= vah <= hi + 1e-9
        got_share = sum(vv[k] for k in range(a, s + 1) if val - 1e-9 <= (hh[k] + ll[k]) / 2 <= vah + 1e-9) / vv[a:s + 1].sum()
        assert got_share >= share - 0.25                                 # roughly the asked share sits inside (candle middles, not exact bins)
    wide = M.volume_profile(hh, ll, vv, 250, 100, 40, 0.9)
    narrow = M.volume_profile(hh, ll, vv, 250, 100, 40, 0.5)
    assert wide[1] - wide[2] >= narrow[1] - narrow[2]                      # a bigger share is a wider area


def test_volume_profile_uses_only_candles_up_to_s():
    t, o, h, l, c, v = series(n=300)
    a = M.volume_profile(h, l, v, 200, 100, 40, 0.7)
    h2, l2, v2 = h.copy(), l.copy(), v.copy()
    h2[201:] *= 5; l2[201:] *= 0.2; v2[201:] *= 9
    assert a == M.volume_profile(h2, l2, v2, 200, 100, 40, 0.7)
