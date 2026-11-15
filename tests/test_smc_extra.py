"""Batch B: extra Market Structure / SMC / ICT signals."""
from helpers import *
from app.patterns import smc_extra as S, structure
from test_no_lookahead import synth

FLAT = (100, 101, 99, 100)


def got(ctx, i):
    return [r[0] for fn in (S.ms_extra, S.smc_extra, S.ict_extra) for r in fn(ctx, i)]


def all_fires(ctx):
    out = {}
    for i in range(ctx.n):
        for fn in (S.ms_extra, S.smc_extra, S.ict_extra):
            for r in fn(ctx, i):
                out.setdefault(r[0], []).append(i)
    return out


def test_no_lookahead_many_seeds():
    total = 0
    for seed in (11, 12, 13):
        rows = synth(1800, seed)
        full = ctx_from(rows)
        ref = {i: sorted((r[0], r[1], r[2]) for fn in (S.ms_extra, S.smc_extra, S.ict_extra) for r in fn(full, i))
               for i in range(len(rows))}
        for m in (500, 777, 1100, 1500, 1799):
            part = ctx_from(rows[:m])
            for i in range(max(0, m - 40), m):
                g = sorted((r[0], r[1], r[2]) for fn in (S.ms_extra, S.smc_extra, S.ict_extra) for r in fn(part, i))
                total += len(g)
                assert g == ref[i], (seed, m, i, g, ref[i])
    assert total > 50


def test_displacement():
    up = ctx_from([FLAT] * 60 + [(100, 106, 100, 105.9)])
    assert "Displacement Up" in got(up, 60)
    dn = ctx_from([FLAT] * 60 + [(100, 100, 94, 94.1)])
    assert "Displacement Down" in got(dn, 60)
    small = ctx_from([FLAT] * 60 + [(100, 103.5, 100, 103.4)])
    assert "Displacement Up" not in got(small, 60)
    topwick = ctx_from([FLAT] * 60 + [(100, 109, 100, 105.9)])      # closes far from the high
    assert "Displacement Up" not in got(topwick, 60)


def test_turtle_soup():
    sell = ctx_from([FLAT] * 60 + [(100, 102, 100, 100.5)])
    assert "Turtle Soup (sell)" in got(sell, 60)
    buy = ctx_from([FLAT] * 60 + [(100, 100, 98, 99.6)])
    assert "Turtle Soup (buy)" in got(buy, 60)
    real_break = ctx_from([FLAT] * 60 + [(100, 102, 100, 101.5)])
    assert "Turtle Soup (sell)" not in got(real_break, 60)
    young = [FLAT] * 58 + [(100, 101.2, 99, 100.0)] + [(100, 100.6, 99, 100)] + [(100, 102, 100, 100.5)]
    assert "Turtle Soup (sell)" not in got(ctx_from(young), 60)       # the high being swept is only 2 candles old


def _peak(top, base=100.0):
    hs = [top - 3, top - 2, top - 1, top, top - 1, top - 2, top - 3]
    return [(base, h, base - 1, base) for h in hs]


def test_equal_highs_and_lows():
    rows = [FLAT] * 60 + _peak(110) + [FLAT] * 6 + _peak(110.1) + [FLAT] * 3
    f = all_fires(ctx_from(rows))
    assert f.get("Equal Highs formed")
    far = [FLAT] * 60 + _peak(110) + [FLAT] * 6 + _peak(115) + [FLAT] * 3
    assert not all_fires(ctx_from(far)).get("Equal Highs formed")
    lo = lambda b: [(100, 101, b + k, 100) for k in (3, 2, 1, 0, 1, 2, 3)]       # noqa: E731
    rows = [FLAT] * 60 + lo(90) + [FLAT] * 6 + lo(90.1) + [FLAT] * 3
    assert all_fires(ctx_from(rows)).get("Equal Lows formed")


def test_rejection_block_bearish():
    wick = (100, 104, 99.9, 100.3)
    after = [(100, 99, 97, 98), (98, 99, 95, 96), (96, 97, 94, 95), (95, 96, 94, 95)]
    back = [(97, 99, 96.5, 98)]
    hit = [(101, 102, 99.8, 100.2)]
    rows = [FLAT] * 60 + [wick] + after + back + hit
    f = all_fires(ctx_from(rows))
    assert f.get("Bearish Rejection Block retest") == [len(rows) - 1]
    blow = [FLAT] * 60 + [wick] + after + back + [(101, 106, 99.8, 105.5)]       # closes above the zone: dead
    assert not all_fires(ctx_from(blow)).get("Bearish Rejection Block retest")
    green = [FLAT] * 60 + [wick] + after + back + [(100, 102, 99.8, 101)]        # up candle: no rejection
    assert not all_fires(ctx_from(green)).get("Bearish Rejection Block retest")


def test_rejection_block_bullish():
    wick = (100, 100.1, 96, 99.7)
    after = [(100, 103, 101, 102), (102, 105, 101, 104), (104, 106, 103, 105), (105, 106, 104, 105)]
    back = [(103, 103.5, 101, 102)]
    hit = [(99, 100.5, 98, 99.8)]
    rows = [FLAT] * 60 + [wick] + after + back + hit
    assert all_fires(ctx_from(rows)).get("Bullish Rejection Block retest") == [len(rows) - 1]


def test_inverse_fvg():
    gap = [FLAT] * 60 + [(100, 101, 99, 100), (100, 105, 100, 104.9), (105, 107, 102, 106)]
    assert "Inverse FVG (bearish)" in got(ctx_from(gap + [(106, 106, 100, 100.5)]), len(gap))
    assert not any("Inverse FVG" in x for x in got(ctx_from(gap + [(106, 106, 101.2, 101.5)]), len(gap)))


def test_bpr():
    rows = [FLAT] * 60 + [(100, 101, 99, 100), (100, 105, 100, 104.9), (105, 107, 102, 106),
                          (106, 106, 104, 104.5), (104.5, 104.6, 99, 99.5)]
    f = all_fires(ctx_from(rows + [(99.5, 100.8, 99, 100.5)]))
    assert f.get("Bearish BPR formed") == [65]
    f = all_fires(ctx_from(rows + [(99.5, 102.5, 99, 100.5)]))               # gaps do not overlap
    assert not f.get("Bearish BPR formed")
    late = rows[:63] + [(106, 106, 104, 105)] * 12 + rows[63:] + [(99.5, 100.8, 99, 100.5)]
    assert not all_fires(ctx_from(late)).get("Bearish BPR formed")             # too far apart


def _body_ok(ctx, i, mult):
    return ctx.body(i) >= mult * ctx.atr[i]


def test_mss_equals_choch_with_big_body():
    n_mss = 0
    for seed in (1, 2, 3, 4):
        ctx = ctx_from(synth(6000, seed))
        st = structure.events(ctx)
        f = all_fires(ctx)
        for name, choch in (("MSS Bullish", "CHoCH Bullish"), ("MSS Bearish", "CHoCH Bearish")):
            want = [i for i in range(ctx.n) if ctx.ok(i) and any(x[1] == choch for x in st.get(i, [])) and _body_ok(ctx, i, 1.5)]
            assert f.get(name, []) == want
            n_mss += len(want)
    assert n_mss > 10


def test_mitigation_block_follows_a_choch():
    ctx = ctx_from(synth(6000, 2))
    st = structure.events(ctx)
    f = all_fires(ctx)
    n = 0
    for name, choch in (("Bearish Mitigation Block retest", "CHoCH Bearish"), ("Bullish Mitigation Block retest", "CHoCH Bullish")):
        for i in f.get(name, []):
            assert any(x[1] == choch for j in range(max(0, i - 101), i) for x in st.get(j, [])), (name, i)
            n += 1
    assert n > 10


def test_premium_discount_equilibrium_ote_match_swings():
    n = 0
    ctx = ctx_from(synth(6000, 6))
    sw = ctx.sw_chart
    for i in range(ctx.n):
        for name, bias, d in S.ict_extra(ctx, i):
            if name in ("Equilibrium Cross (up)", "Equilibrium Cross (down)", "Premium Rejection", "Discount Bounce"):
                hi = sw.last(i, 1, 'H')[0][2]
                lo = sw.last(i, 1, 'L')[0][2]
                R = hi - lo
                assert R >= 3 * ctx.atr[i] and lo <= ctx.c[i] <= hi
                if name.startswith("Equilibrium"):
                    assert d == f"eq {lo + R / 2:.2f}"
                elif name == "Premium Rejection":
                    assert d == f"above {lo + .75 * R:.2f}"
                else:
                    assert d == f"below {lo + .25 * R:.2f}"
                n += 1
            if name.startswith("OTE"):
                (k1, _, p1), (k2, _, p2) = sw.last(i, 2)[0], sw.last(i, 2)[1]
                R = abs(p2 - p1)
                if name == "OTE Bounce (long)":
                    assert k2 == 'H' and d == f"zone {p2 - .79 * R:.2f}-{p2 - .62 * R:.2f}"
                else:
                    assert k2 == 'L' and d == f"zone {p2 + .62 * R:.2f}-{p2 + .79 * R:.2f}"
                n += 1
    assert n > 100


def test_turtle_soup_matches_brute_force():
    ctx = ctx_from(synth(3000, 8))
    f = all_fires(ctx)
    sell, buy = [], []
    for i in range(21, ctx.n):
        if not ctx.ok(i):
            continue
        wh, wl = ctx.h[i - 20:i], ctx.l[i - 20:i]
        mx, mn = max(wh), min(wl)
        if ctx.h[i] > mx and ctx.c[i] < mx and 20 - wh.index(mx) >= 4:
            sell.append(i)
        elif ctx.l[i] < mn and ctx.c[i] > mn and 20 - wl.index(mn) >= 4:
            buy.append(i)
    assert f.get("Turtle Soup (sell)", []) == sell and f.get("Turtle Soup (buy)", []) == buy and sell and buy


def test_inducement_needs_trend_and_higher_low():
    ctx = ctx_from(synth(6000, 3))
    sm = ctx.sw_minor
    n = 0
    for i in range(ctx.n):
        for name, _, _ in S.ict_extra(ctx, i):
            if name == "Inducement (bullish)":
                assert ctx.ema50[i] > ctx.ema200[i]
                lows = [sm.price[j] for j in range(len(sm.conf)) if sm.kind[j] == 'L' and sm.conf[j] <= i]
                assert lows[-1] > lows[-2]
                n += 1
            if name == "Inducement (bearish)":
                assert ctx.ema50[i] < ctx.ema200[i]
                n += 1
    assert n > 10


def test_speed():
    import time
    ctx = ctx_from(synth(6000, 9))
    t = time.time()
    for i in range(ctx.n):
        got(ctx, i)
    assert time.time() - t < 6


def test_rejection_block_needs_a_long_wick():
    after = [(100, 99, 97, 98), (98, 99, 95, 96), (96, 97, 94, 95), (95, 96, 94, 95)]
    tail = [(97, 99, 96.5, 98), (101, 103, 99.8, 100.2)]
    short_wick = (100, 104, 99.9, 102.2)             # wick is under half of the candle
    rows = [FLAT] * 60 + [short_wick] + after + tail
    assert not all_fires(ctx_from(rows)).get("Bearish Rejection Block retest")


def test_inverse_fvg_life():
    gap = [FLAT] * 60 + [(100, 101, 99, 100), (100, 105, 100, 104.9), (105, 107, 102, 106)]
    stay = (106, 107, 105, 106)
    young = ctx_from(gap + [stay] * 45 + [(106, 106, 100, 100.5)])
    assert "Inverse FVG (bearish)" in got(young, young.n - 1)
    old = ctx_from(gap + [stay] * 55 + [(106, 106, 100, 100.5)])
    assert "Inverse FVG (bearish)" not in got(old, old.n - 1)


def mirror(rows, k=200.0):
    return [(k - o, k - l, k - h, k - c) + tuple(r[4:]) for (o, h, l, c, *r) in [(x[0], x[1], x[2], x[3], *x[4:]) for x in rows]]


def test_mirrored_bullish_bpr_and_bullish_inverse_fvg():
    rows = [FLAT] * 60 + [(100, 101, 99, 100), (100, 105, 100, 104.9), (105, 107, 102, 106),
                          (106, 106, 104, 104.5), (104.5, 104.6, 99, 99.5), (99.5, 100.8, 99, 100.5)]
    f = all_fires(ctx_from(mirror(rows)))
    assert f.get("Bullish BPR formed") == [65]
    gap = [FLAT] * 60 + [(100, 101, 99, 100), (100, 105, 100, 104.9), (105, 107, 102, 106)]
    m = mirror(gap + [(106, 106, 100, 100.5)])
    assert "Inverse FVG (bullish)" in got(ctx_from(m), len(m) - 1)
    m2 = mirror(gap + [(106, 106, 101.2, 101.5)])
    assert not any("Inverse FVG" in x for x in got(ctx_from(m2), len(m2) - 1))
