"""Backtest: the trade engine against a plain reference, hand-worked cases, the numbers about the trades, the sources, the checks,
no looking ahead, the jobs and the saved set-ups."""
import json
import threading
import math
import random
import time

import numpy as np
import pytest

import dbq
from app import backtest as B, chart, combos, config, data, plans, rules, scan, strategies, users
from app.engine import Ctx, WARMUP
from test_live import db, mk, FR, client      # noqa: F401  (db is the autouse fixture)
from test_chart_tab import person, put_candles, web_person, T0
from test_strategies import regime_series


# ---------------------------------------------------------------- a plain reference of one run (long logic only: a short is the mirror image of the prices)
def ref_side(choice, s):
    if choice == "all_long":
        return 1
    if choice == "all_short":
        return -1
    if not s:
        return 0
    if choice == "follow":
        return s
    if choice == "reverse":
        return -s
    if choice == "long_only":
        return s if s > 0 else 0
    return s if s < 0 else 0


def ref_trades(t, o, h, l, c, atr, entries, opt, first, last):
    sides = [ref_side(opt["side"], e[1]) for e in entries]
    out, free = [], -1
    skipped = busy = 0
    for k, (i, s, label) in enumerate(entries):
        if not (first <= i < last):
            continue
        sd = sides[k]
        if not sd:
            skipped += 1
            continue
        if opt["mode"] == "one" and i < free:
            busy += 1
            continue
        slip = opt["slip_pct"] / 100
        # mirror: for a short every price is negated, then the logic is that of a long
        H = [x * sd for x in (h if sd > 0 else l)]
        L = [x * sd for x in (l if sd > 0 else h)]
        C = [x * sd for x in c]
        entry_real = c[i] * (1 + sd * slip)
        E = entry_real * sd
        d_sl = {"none": None, "atr": (opt["sl"] * atr[i]), "pct": (entry_real * opt["sl"] / 100)}[opt["sl_mode"]]
        d_tp = None
        if opt["tp_mode"] == "atr":
            d_tp = opt["tp"] * atr[i]
        elif opt["tp_mode"] == "pct":
            d_tp = entry_real * opt["tp"] / 100
        elif opt["tp_mode"] == "r":
            d_tp = opt["tp"] * d_sl
        d_tr = {"none": None, "atr": (opt["trail"] * atr[i]), "pct": (entry_real * opt["trail"] / 100)}[opt["trail_mode"]]
        stop = None if d_sl is None else E - d_sl
        tp = None if d_tp is None else E + d_tp
        trail = None if d_tr is None else E - d_tr
        best = E
        nxt = None
        if opt["opposite"]:
            for k2 in range(len(entries)):
                if entries[k2][0] > i and sides[k2] == -sd:
                    nxt = entries[k2][0]
                    break
        end = min(i + opt["hold"], last)
        j, price, why = None, None, None
        for jj in range(i + 1, end + 1):
            cands = [x for x in (stop, trail) if x is not None]
            eff = max(cands) if cands else None
            who = "stop"
            if trail is not None and (stop is None or trail > stop):
                who = "trail"
            if eff is not None and L[jj] <= eff:
                j, price, why = jj, eff, who
                break
            if tp is not None and H[jj] >= tp:
                j, price, why = jj, tp, "target"
                break
            if d_tr is not None:
                best = max(best, H[jj])
                trail = max(trail, best - d_tr) if trail is not None else best - d_tr
            if nxt is not None and jj == nxt:
                j, price, why = jj, C[jj], "opposite"
                break
        if j is None:
            j, price, why = end, C[end], ("time" if end == i + opt["hold"] else "end")
        px = price * sd                                   # back to a real price
        if why != "target":
            px = px * (1 - sd * slip)
        pct = sd * (px / entry_real - 1) * 100 - 2 * opt["fee_pct"]
        risk = {"none": None, "atr": (opt["sl"] * atr[i] / entry_real * 100), "pct": opt["sl"]}[opt["sl_mode"]]
        out.append({"i": i, "j": j, "side": sd, "reason": why, "pct": pct, "entry": entry_real, "exit": px, "r": (pct / risk) if risk else None})
        free = j
    return out, skipped, busy


def walk(n, seed):
    rs = np.random.RandomState(seed)
    c = 100 * np.exp(np.cumsum(rs.randn(n) * 0.01))
    o = np.concatenate([[c[0]], c[:-1]])
    h = np.maximum(o, c) * (1 + np.abs(rs.randn(n)) * 0.004)
    l = np.minimum(o, c) * (1 - np.abs(rs.randn(n)) * 0.004)
    atr = (h - l) * 1.2 + 0.01
    t = [1_700_000_000 + 3600 * k for k in range(n)]
    return t, o.tolist(), h.tolist(), l.tolist(), c.tolist(), atr.tolist()


def rand_opts(rnd):
    o = dict(B.DEFAULTS)
    o["side"] = rnd.choice(B.SIDES)
    o["hold"] = rnd.choice([1, 2, 5, 10, 30])
    o["sl_mode"] = rnd.choice(B.SL_MODES)
    o["sl"] = rnd.choice([0.3, 1.0, 2.0])
    o["tp_mode"] = rnd.choice(["none", "atr", "pct", "r"] if o["sl_mode"] != "none" else ["none", "atr", "pct"])
    o["tp"] = rnd.choice([0.5, 1.0, 3.0])
    o["trail_mode"] = rnd.choice(B.TR_MODES)
    o["trail"] = rnd.choice([0.5, 1.5])
    o["opposite"] = rnd.random() < 0.5
    o["mode"] = rnd.choice(B.MODES)
    o["fee_pct"] = rnd.choice([0.0, 0.05, 0.2])
    o["slip_pct"] = rnd.choice([0.0, 0.02, 0.1])
    return o


def rand_entries(rnd, n):
    ks = sorted(rnd.sample(range(5, n - 1), 40))
    return [(k, rnd.choice([1, -1, 0]), "s%d" % (k % 3)) for k in ks]


def test_the_engine_equals_the_plain_reference_on_many_random_runs():
    rnd = random.Random(5)
    seen = set()
    for seed in range(120):
        n = 200
        t, o, h, l, c, atr = walk(n, seed)
        opt = rand_opts(rnd)
        ents = rand_entries(rnd, n)
        first, last = 20, 190
        got, g_skip, g_busy = B.simulate(t, o, h, l, c, atr, ents, opt, first, last)
        want, w_skip, w_busy = ref_trades(t, opt, h, l, c, atr, ents, opt, first, last)
        assert (g_skip, g_busy) == (w_skip, w_busy), (seed, opt)
        assert len(got) == len(want), (seed, opt)
        for a, b in zip(got, want):
            assert (a["i"], a["j"], a["side"], a["reason"]) == (b["i"], b["j"], b["side"], b["reason"]), (seed, opt, a, b)
            assert abs(a["pct"] - b["pct"]) < 1e-9 and abs(a["entry"] - b["entry"]) < 1e-9 and abs(a["exit"] - b["exit"]) < 1e-9, (seed, opt)
            assert (a["r"] is None) == (b["r"] is None) and (a["r"] is None or abs(a["r"] - b["r"]) < 1e-9)
            seen.add(a["reason"])
    assert seen == {"stop", "trail", "target", "time", "opposite", "end"}          # every way out was met by the random runs


# ---------------------------------------------------------------- hand-worked cases
def flat(n, price=100.0):
    return [1_700_000_000 + 3600 * k for k in range(n)], [price] * n, [price] * n, [price] * n, [price] * n, [1.0] * n


def run1(series, entry, opt, i=2, side=1, first=0, last=None):
    t, o, h, l, c, atr = series
    o2 = dict(B.DEFAULTS, **dict({"fee_pct": 0.0}, **opt))
    tr, nd, bz = B.simulate(t, o, h, l, c, atr, [(i, side, "x")], o2, first, len(t) - 1 if last is None else last)
    return tr


def test_hold_exits_at_the_close_hold_candles_later_with_fee_and_slip():
    t, o, h, l, c, atr = flat(20)
    c[2] = 100.0
    c[7] = 110.0
    h[7] = 111.0
    tr = run1((t, o, h, l, c, atr), 0, {"hold": 5, "fee_pct": 0.1, "slip_pct": 0.5})[0]
    assert (tr["i"], tr["j"], tr["reason"]) == (2, 7, "time")
    assert math.isclose(tr["entry"], 100.5) and math.isclose(tr["exit"], 110 * 0.995)
    assert math.isclose(tr["pct"], (110 * 0.995 / 100.5 - 1) * 100 - 0.2)


def test_a_short_gains_when_the_price_falls():
    t, o, h, l, c, atr = flat(20)
    c[6] = 90.0
    tr = run1((t, o, h, l, c, atr), 0, {"hold": 4}, side=-1)[0]
    assert tr["side"] == -1 and math.isclose(tr["pct"], 10.0)


def test_stop_target_trail_and_both_in_one_candle():
    t, o, h, l, c, atr = flat(20)
    l[4] = 97.0                                           # stop at 98 (2 percent) is hit on candle 4
    tr = run1((t, o, h, l, c, atr), 0, {"hold": 10, "sl_mode": "pct", "sl": 2.0})[0]
    assert (tr["j"], tr["reason"], tr["exit"]) == (4, "stop", 98.0) and math.isclose(tr["pct"], -2.0) and math.isclose(tr["r"], -1.0)
    t, o, h, l, c, atr = flat(20)
    h[5] = 106.0                                          # target at 105
    tr = run1((t, o, h, l, c, atr), 0, {"hold": 10, "tp_mode": "pct", "tp": 5.0})[0]
    assert (tr["j"], tr["reason"], tr["exit"]) == (5, "target", 105.0)
    tr = run1((t, o, h, l, c, atr), 0, {"hold": 10, "sl_mode": "pct", "sl": 2.0, "tp_mode": "r", "tp": 2.5})[0]
    assert tr["reason"] == "target" and math.isclose(tr["exit"], 105.0) and math.isclose(tr["r"], 2.5)
    l[5] = 97.0                                           # the same candle reaches the target and the stop: the stop
    tr = run1((t, o, h, l, c, atr), 0, {"hold": 10, "sl_mode": "pct", "sl": 2.0, "tp_mode": "pct", "tp": 5.0})[0]
    assert (tr["j"], tr["reason"]) == (5, "stop")
    # a short: the stop is above
    t, o, h, l, c, atr = flat(20)
    h[3] = 103.0
    tr = run1((t, o, h, l, c, atr), 0, {"hold": 10, "sl_mode": "pct", "sl": 2.0}, side=-1)[0]
    assert (tr["j"], tr["reason"], tr["exit"]) == (3, "stop", 102.0) and math.isclose(tr["pct"], -2.0)
    # atr distance
    t, o, h, l, c, atr = flat(20)
    atr[2] = 1.0
    l[4] = 97.9
    tr = run1((t, o, h, l, c, atr), 0, {"hold": 10, "sl_mode": "atr", "sl": 2.0})[0]
    assert (tr["j"], tr["reason"], tr["exit"]) == (4, "stop", 98.0)


def test_trailing_stop_follows_the_best_price_and_the_stop_hits_from_the_next_candle():
    t, o, h, l, c, atr = flat(20)
    h[3] = 110.0                                          # best 110, the trail is 2 percent of the entry price (2.0) under it = 108
    l[3] = 100.0
    h[4], l[4] = 108.0, 107.0                             # candle 4 low 107 is under 108: out at 108
    c[4] = 108.0
    tr = run1((t, o, h, l, c, atr), 0, {"hold": 10, "trail_mode": "pct", "trail": 2.0})[0]
    assert (tr["j"], tr["reason"]) == (4, "trail") and math.isclose(tr["exit"], 108.0)
    t, o, h, l, c, atr = flat(20)
    h[3], l[3] = 110.0, 90.0                              # the candle that makes the high does not stop itself out
    tr = run1((t, o, h, l, c, atr), 0, {"hold": 3, "trail_mode": "pct", "trail": 2.0})[0]
    assert tr["reason"] == "trail" and tr["j"] == 3 and math.isclose(tr["exit"], 98.0)         # the first stop (98) is hit at once by the low 90


def test_opposite_entry_ends_a_trade_and_the_end_of_the_data_does():
    t, o, h, l, c, atr = flat(20)
    c[6] = 104.0
    s = (t, o, h, l, c, atr)
    tr, _, _ = B.simulate(t, o, h, l, c, atr, [(2, 1, "a"), (6, -1, "b")], dict(B.DEFAULTS, hold=10, opposite=True, fee_pct=0.0), 0, 19)
    assert (tr[0]["j"], tr[0]["reason"], tr[0]["exit"]) == (6, "opposite", 104.0)
    assert (tr[1]["i"], tr[1]["side"]) == (6, -1)                                    # the opposite entry is itself taken (one at a time: it is free at 6)
    tr, _, _ = B.simulate(t, o, h, l, c, atr, [(2, 1, "a"), (6, -1, "b")], dict(B.DEFAULTS, hold=10, opposite=False, fee_pct=0.0), 0, 19)
    assert (tr[0]["j"], tr[0]["reason"]) == (12, "time") and len(tr) == 1            # busy until 12: the second is skipped
    tr, _, _ = B.simulate(t, o, h, l, c, atr, [(17, 1, "a")], dict(B.DEFAULTS, hold=10, fee_pct=0.0), 0, 19)
    assert (tr[0]["j"], tr[0]["reason"]) == (19, "end")


def test_one_at_a_time_against_every_entry_and_the_ranges():
    t, o, h, l, c, atr = flat(30)
    ents = [(2, 1, "a"), (4, 1, "a"), (12, 1, "a"), (13, 1, "a"), (28, 1, "a")]
    one, nd, busy = B.simulate(t, o, h, l, c, atr, ents, dict(B.DEFAULTS, hold=5, fee_pct=0.0), 0, 29)
    assert [x["i"] for x in one] == [2, 12, 28] and busy == 2 and nd == 0
    allm, nd, busy = B.simulate(t, o, h, l, c, atr, ents, dict(B.DEFAULTS, hold=5, fee_pct=0.0, mode="all"), 0, 29)
    assert [x["i"] for x in allm] == [2, 4, 12, 13, 28] and busy == 0
    inr, _, _ = B.simulate(t, o, h, l, c, atr, ents, dict(B.DEFAULTS, hold=5, fee_pct=0.0, mode="all"), 4, 13)       # inside first..last (the last candle has no next candle)
    assert [x["i"] for x in inr] == [4, 12]


def test_the_side_choices():
    t, o, h, l, c, atr = flat(30)
    ents = [(2, 1, "bull"), (6, -1, "bear"), (10, 0, "none")]
    def sides(choice):
        tr, nd, _ = B.simulate(t, o, h, l, c, atr, ents, dict(B.DEFAULTS, hold=2, fee_pct=0.0, side=choice), 0, 29)
        return [x["side"] for x in tr], nd
    assert sides("follow") == ([1, -1], 1) and sides("long_only") == ([1], 2) and sides("short_only") == ([-1], 2)
    assert sides("reverse") == ([-1, 1], 1) and sides("all_long") == ([1, 1, 1], 0) and sides("all_short") == ([-1, -1, -1], 0)
    assert [B.trade_side(c_, s) for c_ in B.SIDES for s in (1, -1, 0)] == [1, -1, 0, 1, 0, 0, 0, -1, 0, -1, 1, 0, 1, 1, 1, -1, -1, -1]


# ---------------------------------------------------------------- the numbers about the trades
def mk_tr(pcts, bars=3, start=0):
    return [{"i": start + k * 10, "j": start + k * 10 + bars, "side": 1 if k % 2 == 0 else -1, "label": "a" if k % 2 == 0 else "b", "t_in": 1_700_000_000 + 86400 * k,
             "t_out": 1_700_000_000 + 86400 * k + 3600, "entry": 100.0, "exit": 100.0, "reason": "time", "pct": p, "r": None, "bars": bars} for k, p in enumerate(pcts)]


def test_summary_against_plain_arithmetic():
    pcts = [5.0, -2.0, 3.0, -4.0, -1.0, 6.0, 2.0]
    o = dict(B.DEFAULTS, compound=True, size_pct=50.0)
    s = B.summary(mk_tr(pcts), o, 0, 99, 1_700_000_000, 12.5)
    eq, peak, dd = 10000.0, 10000.0, 0.0
    for p in pcts:
        eq *= 1 + 0.5 * p / 100
        peak = max(peak, eq)
        dd = max(dd, (peak - eq) / peak * 100)
    assert s["trades"] == 7 and s["wins"] == 4 and s["losses"] == 3 and math.isclose(s["win_rate"], 4 / 7 * 100)
    assert math.isclose(s["avg_pct"], sum(pcts) / 7) and math.isclose(s["avg_win_pct"], 4.0) and math.isclose(s["avg_loss_pct"], -7 / 3)
    assert math.isclose(s["profit_factor"], 16 / 7) and s["best_pct"] == 6.0 and s["worst_pct"] == -4.0 and math.isclose(s["sum_pct"], 9.0)
    assert math.isclose(s["return_pct"], (eq / 10000 - 1) * 100) and math.isclose(s["max_dd_pct"], dd) and s["buy_hold_pct"] == 12.5
    assert (s["win_streak"], s["loss_streak"]) == (2, 2) and s["avg_bars"] == 3
    fixed = B.summary(mk_tr(pcts), dict(o, compound=False), 0, 99, 1_700_000_000, 0.0)
    assert math.isclose(fixed["return_pct"], sum(0.5 * p for p in pcts))                       # fixed size: the percents add up
    allm = B.summary(mk_tr(pcts), dict(o, mode="all"), 0, 99, 1_700_000_000, 0.0)
    assert math.isclose(allm["return_pct"], fixed["return_pct"])                               # every entry: always fixed size
    empty = B.summary([], o, 0, 99, 1_700_000_000, 1.0)
    assert empty["trades"] == 0 and empty["win_rate"] is None and empty["profit_factor"] is None and empty["return_pct"] == 0.0 and empty["max_dd_pct"] == 0.0


def test_profit_factor_streaks_exposure_and_equity_floor():
    o = dict(B.DEFAULTS)
    assert B.summary(mk_tr([1.0, 2.0]), o, 0, 99, 0, 0.0)["profit_factor"] is None            # no losing trade
    assert B._streaks([True, True, False, True, False, False, False, True]) == (2, 3) and B._streaks([]) == (0, 0)
    s = B.summary(mk_tr([1.0, 1.0], bars=9), o, 0, 99, 0, 0.0)                                  # two trades of 10 candles each = 20 of 100
    assert math.isclose(s["exposure_pct"], 20.0)
    s = B.summary(mk_tr([1.0, 1.0], bars=9, start=0), dict(o, mode="all"), 0, 14, 0, 0.0)       # trades at 0..9 and 10..19: clipped to the 15 candles
    assert s["exposure_pct"] <= 100.0
    pts = B.equity_curve(mk_tr([-60.0, -80.0, 50.0]), dict(o, size_pct=100.0), 0)
    assert pts[-1][1] >= 0.0 and pts[2][1] == pytest.approx(10000 * 0.4 * 0.2)
    pts = B.equity_curve(mk_tr([-150.0, 10.0]), dict(o, size_pct=100.0), 0)
    assert pts[1][1] == 0.0 and pts[2][1] == 0.0                                                # broke: stays at 0


def test_groups_histogram_and_downsample():
    tr = mk_tr([5.0, -2.0, 3.0, -4.0])
    g = {r["key"]: r for r in B.group(tr, lambda x: "long" if x["side"] > 0 else "short")}
    assert g["long"]["trades"] == 2 and math.isclose(g["long"]["win_rate"], 100.0) and g["long"]["profit_factor"] is None and math.isclose(g["long"]["sum_pct"], 8.0)
    assert g["short"]["trades"] == 2 and g["short"]["win_rate"] == 0.0 and g["short"]["profit_factor"] == 0.0
    h = B.histogram(tr)
    assert sum(h["counts"]) == 4 and h["lo"] == -5.0 and h["hi"] == 5.0 and len(h["counts"]) == B.HIST_BINS
    assert h["counts"][B.HIST_BINS - 1] == 1 and h["counts"][0] == 0 and B.histogram([])["counts"] == [0] * B.HIST_BINS
    pts = [(k, float(k)) for k in range(1000)]
    d = B.downsample(pts)
    assert len(d) <= B.CURVE_POINTS + 1 and d[0] == [0, 0.0] and d[-1] == [999, 999.0]
    assert B.downsample(pts[:5]) == [list(p) for p in pts[:5]]
    dd = B.drawdown_curve([(0, 100.0), (1, 120.0), (2, 90.0), (3, 130.0)])
    assert dd == [[0, 0.0], [1, 0.0], [2, 25.0], [3, 0.0]]


# ---------------------------------------------------------------- the choices are checked
GOOD = {"kind": "signal", "family": "Any", "bias": "any", "word": ""}


def test_option_defaults_and_each_bad_value():
    assert B.clean_options(None) == B.DEFAULTS and B.clean_options({}) == B.DEFAULTS
    o = B.clean_options({"hold": 20, "side": "reverse", "sl_mode": "atr", "sl": 1.5, "tp_mode": "r", "tp": 2, "opposite": True, "split_pct": 30, "sweep": True,
                         "from_t": 1_600_000_000, "to_t": 1_700_000_000, "fee_pct": 0, "slip_pct": 0.1})
    assert o["hold"] == 20 and o["tp"] == 2.0 and o["opposite"] is True and o["split_pct"] == 30 and o["from_t"] == 1_600_000_000
    bad = [[], "x", {"nope": 1}, {"hold": 0}, {"hold": 501}, {"hold": 1.5}, {"hold": True}, {"hold": "5"}, {"hold": float("nan")}, {"side": "up"}, {"side": 1},
           {"mode": "x"}, {"sl_mode": "x"}, {"tp_mode": "r"}, {"tp_mode": "r", "sl_mode": "none", "tp": 2}, {"sl_mode": "atr", "sl": 21}, {"sl_mode": "pct", "sl": 51},
           {"sl_mode": "atr", "sl": 0.05}, {"tp_mode": "atr", "tp": 21}, {"sl_mode": "pct", "sl": 1, "tp_mode": "r", "tp": 21}, {"trail_mode": "atr", "trail": 21}, {"trail": 0},
           {"size_pct": 0}, {"size_pct": 101}, {"fee_pct": -1}, {"fee_pct": 2.1}, {"slip_pct": 3}, {"opposite": 1}, {"compound": "yes"}, {"sweep": None},
           {"split_pct": 5}, {"split_pct": True}, {"split_pct": 30.0}, {"from_t": "x"}, {"from_t": True}, {"from_t": 5}, {"to_t": float("inf")},
           {"from_t": 1_700_000_000, "to_t": 1_600_000_000}, {"from_t": 1_700_000_000, "to_t": 1_700_000_000}]
    for b in bad:
        with pytest.raises(ValueError):
            B.clean_options(b)
    assert B.clean_options({"from_t": "", "to_t": None})["from_t"] is None
    edges = [{"hold": 1}, {"hold": 500}, {"size_pct": 1}, {"size_pct": 100}, {"fee_pct": 2}, {"slip_pct": 2}, {"sl_mode": "atr", "sl": 20}, {"sl_mode": "pct", "sl": 50}]
    for e in edges:
        B.clean_options(e)


def test_source_checks():
    u = person()
    assert B.clean_source(u, GOOD) == GOOD
    assert B.clean_source(u, {"kind": "signal", "family": "Candlestick", "bias": "bullish", "word": " Engulfing "})["word"] == "Engulfing"
    assert B.clean_source(u, {"kind": "signal"}) == GOOD
    assert B.clean_source(u, {"kind": "signal", "family": combos.FAMILY})["family"] == combos.FAMILY
    for bad in (None, [], "x", {}, {"kind": "x"}, {"kind": "signal", "family": "Nope"}, {"kind": "signal", "bias": "up"}, {"kind": "signal", "word": "a" * 61},
                {"kind": "signal", "word": "<b>"}, {"kind": "signal", "word": 5}, {"kind": "signal", "family": ["Any"]}):
        with pytest.raises(ValueError):
            B.clean_source(u, bad)
    s = B.clean_source(u, {"kind": "strategy", "key": "ema_9_21", "params": {"fast": 5}})
    assert s["params"]["fast"] == 5 and s["params"]["slow"] == 21
    for bad in ({"kind": "strategy"}, {"kind": "strategy", "key": "nope"}, {"kind": "strategy", "key": "ema_9_21", "params": {"fast": 0}},
                {"kind": "strategy", "key": 5}, {"kind": "rule"}, {"kind": "rule", "id": 99}, {"kind": "rule", "id": True}, {"kind": "rule", "id": "1"}):
        with pytest.raises(ValueError):
            B.clean_source(u, bad)
    r = rules.create(u, {"name": "mine", "window": 2, "parts": [{"family": "Candlestick", "bias": "bullish", "word": ""}, {"family": "Indicators", "bias": "any", "word": ""}]})
    assert B.clean_source(u, {"kind": "rule", "id": r["id"]}) == {"kind": "rule", "id": r["id"]}
    other = person("o@x.com")
    with pytest.raises(ValueError):                                    # somebody else's rule
        B.clean_source(other, {"kind": "rule", "id": r["id"]})
    plans.PLANS["max"]["strategies"] = False
    try:
        with pytest.raises(ValueError):
            B.clean_source(u, {"kind": "strategy", "key": "ema_9_21"})
    finally:
        plans.PLANS["max"]["strategies"] = True


def test_rule_side():
    p = lambda b: {"family": "Any", "bias": b, "word": ""}
    assert B.rule_side([p("bullish"), p("any")]) == 1 and B.rule_side([p("bearish"), p("bearish")]) == -1
    assert B.rule_side([p("bullish"), p("bearish")]) == 0 and B.rule_side([p("any"), p("any")]) == 0


def test_the_plan_decides():
    u = person()
    plans.PLANS["max"]["backtest"] = False
    try:
        assert B.allowed(u) is False and B.saved_max(u) == 0
        with pytest.raises(ValueError):
            B.run_now(u, "BTCUSDT", "1h", GOOD, {})
        with pytest.raises(ValueError):
            B.submit(u, "BTCUSDT", "1h", GOOD, {})
        with pytest.raises(ValueError):
            B.save(u, "x", "BTCUSDT", "1h", GOOD, {})
    finally:
        plans.PLANS["max"]["backtest"] = True
    assert B.allowed(u) and B.saved_max(u) == 10


# ---------------------------------------------------------------- a whole run on candles in the database
@pytest.fixture()
def hist():
    B._prep_cache.clear()
    put_candles(regime_series(900, 3))
    return person()


SIG = {"kind": "signal", "family": "Any", "bias": "any", "word": ""}


def test_a_signal_run_is_complete_and_consistent(hist):
    out, full = B.run_now(hist, "BTCUSDT", "1h", SIG, {"hold": 5, "split_pct": 50, "sweep": True})
    s = out["summary"]
    assert s["trades"] > 5 and s["trades"] == out["trades_total"] == len(full)
    assert s["wins"] + s["losses"] <= s["trades"]
    assert len(out["trades"]) == min(B.SHOW_TRADES, s["trades"])
    assert out["trades"][0]["t_in"] >= out["trades"][-1]["t_in"]                 # newest first
    for k in ("side", "year", "month", "weekday", "hour", "reason", "signal"):
        assert sum(r["trades"] for r in out["by"][k]) == s["trades"] or k == "signal"
    assert out["split"]["in"]["trades"] + out["split"]["out"]["trades"] == s["trades"]
    assert [r["hold"] for r in out["sweep"]] == list(B.SWEEP_HOLDS)
    assert [r for r in out["sweep"] if r["hold"] == 5][0]["trades"] == s["trades"]
    assert out["equity"][0][1] == B.START and len(out["equity"]) <= B.CURVE_POINTS + 1
    json.dumps(out)                                                              # nothing that cannot be sent
    for x in full:
        assert x["t_out"] >= x["t_in"] and x["bars"] <= 5


def test_the_same_run_gives_the_same_answer_cached_or_not(hist):
    a, _ = B.run_now(hist, "BTCUSDT", "1h", SIG, {"hold": 7})
    B._prep_cache.clear()
    b, _ = B.run_now(hist, "BTCUSDT", "1h", SIG, {"hold": 7})
    assert a == b


def test_no_look_ahead_a_shorter_history_gives_the_same_early_trades():
    rows = regime_series(900, 3)
    cut = 700
    opt = {"hold": 5, "mode": "all"}
    u = person()
    B._prep_cache.clear()
    put_candles(rows)
    _, full = B.run_now(u, "BTCUSDT", "1h", SIG, opt)
    B._prep_cache.clear()
    con = dbq.connect()
    con.execute("DELETE FROM candles WHERE symbol=? AND tf=? AND t>=?", ("BTCUSDT", "1h", T0 + cut * 3600_000))
    con.commit()
    con.close()
    _, short = B.run_now(u, "BTCUSDT", "1h", SIG, opt)
    cut_t = (T0 + (cut - 6) * 3600_000) // 1000
    key = lambda L: sorted((x["t_in"], x["side"], x["label"], x["entry"], x["exit"], x["reason"]) for x in L if x["t_out"] < cut_t)
    assert key(full) == key(short) and len(key(full)) > 3


def test_strategy_and_rule_runs(hist):
    key = next(iter(strategies.SPECS))
    out, _ = B.run_now(hist, "BTCUSDT", "1h", {"kind": "strategy", "key": key}, {"hold": 10})
    assert out["summary"]["entries"] >= 0 and out["source"]["key"] == key
    r = rules.create(hist, {"name": "m", "window": 3, "parts": [{"family": "Any", "bias": "bullish", "word": ""}, {"family": "Indicators", "bias": "any", "word": ""}]})
    out, full = B.run_now(hist, "BTCUSDT", "1h", {"kind": "rule", "id": r["id"]}, {"hold": 5})
    assert all(x["side"] == "long" for x in full)


def test_dates_and_errors(hist):
    t = [T0 // 1000 + 3600 * k for k in range(900)]
    out, full = B.run_now(hist, "BTCUSDT", "1h", SIG, {"hold": 3, "from_t": t[400], "to_t": t[700]})
    assert out["summary"]["first_t"] >= t[400] and out["summary"]["last_t"] <= t[700]
    assert all(t[400] <= x["t_in"] <= t[700] for x in full)
    with pytest.raises(ValueError):
        B.run_now(hist, "BTCUSDT", "1h", SIG, {"from_t": t[600], "to_t": t[602]})
    with pytest.raises(ValueError):
        B.run_now(hist, "ETHUSDT", "1h", SIG, {})
    with pytest.raises(ValueError):
        B.run_now(hist, "BTCUSDT", "4h", SIG, {})
    put_candles(regime_series(100, 1), "BTCUSDT", "1h", T0 + 10_000_000_000)
    plans.PLANS["max"]["backtest_history"] = 50
    try:
        with pytest.raises(ValueError):
            B.candles_of(hist, "BTCUSDT", "1h")
    finally:
        plans.PLANS["max"]["backtest_history"] = 0


def test_too_much_work_is_refused(hist, monkeypatch):
    monkeypatch.setattr(B, "MAX_WORK", 10)
    with pytest.raises(ValueError):
        B.run_now(hist, "BTCUSDT", "1h", SIG, {"hold": 50})
    monkeypatch.setattr(B, "MAX_WORK", 30_000_000)
    monkeypatch.setattr(B, "MAX_ENTRIES", 1)
    with pytest.raises(ValueError):
        B.run_now(hist, "BTCUSDT", "1h", SIG, {})


# ---------------------------------------------------------------- jobs, CSV, saved set-ups
@pytest.fixture(autouse=True)
def _no_jobs_left_over():
    """Every test starts and ends with no background run left over (person number 1 is reused by every test)."""
    def drain():
        end = time.time() + 60
        while time.time() < end:
            with B._jobs_lock:
                busy = [j for j in B._jobs.values() if j["status"] in ("queued", "running")]
            if not busy:
                break
            time.sleep(0.05)
        with B._jobs_lock:
            B._jobs.clear()
    drain()
    yield
    drain()


def wait(u, jid, secs=60):
    end = time.time() + secs
    while time.time() < end:
        j = B.job_of(u, jid)
        if j["status"] in ("done", "error"):
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_jobs(hist):
    jid = B.submit(hist, "BTCUSDT", "1h", SIG, {"hold": 4})
    j = wait(hist, jid)
    pub = B.job_public(j)
    assert pub["status"] == "done" and pub["progress"] == 1.0 and pub["result"]["summary"]["trades"] > 0 and "error" not in pub
    other = person("o@x.com")
    assert B.job_of(other, jid) is None and B.job_of(hist, "nope") is None and B.job_of(hist, 5) is None
    with pytest.raises(ValueError):                                  # a bad choice is an error at once, not a job
        B.submit(hist, "BTCUSDT", "1h", SIG, {"hold": 0})
    with pytest.raises(ValueError):
        B.submit(hist, "BTCUSDT", "1h", {"kind": "x"}, {})
    with pytest.raises(ValueError):
        B.submit(hist, "ETHUSDT", "1h", SIG, {})


def test_a_failing_job_says_so_and_old_jobs_go(hist, monkeypatch):
    monkeypatch.setattr(B, "run_now", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    j = wait(hist, B.submit(hist, "BTCUSDT", "1h", SIG, {}))
    assert B.job_public(j) == {"status": "error", "progress": 0.0, "error": "the test could not be run"}
    monkeypatch.setattr(B, "run_now", lambda *a, **k: (_ for _ in ()).throw(ValueError("bad dates")))
    j = wait(hist, B.submit(hist, "BTCUSDT", "1h", SIG, {}))
    assert j["error"] == "bad dates"
    j["created"] -= B.JOB_KEEP_SECONDS + 5
    jid = j["id"]
    B.submit(hist, "BTCUSDT", "1h", SIG, {})
    assert B.job_of(hist, jid) is None


def test_only_a_few_runs_at_once(hist, monkeypatch):
    gate = threading.Event() if False else __import__("threading").Event()
    monkeypatch.setattr(B, "run_now", lambda *a, **k: (gate.wait(5), ({}, []))[1])
    ids = [B.submit(hist, "BTCUSDT", "1h", SIG, {}) for _ in range(B.JOBS_PER_USER)]
    with pytest.raises(ValueError):
        B.submit(hist, "BTCUSDT", "1h", SIG, {})
    gate.set()
    for i in ids:
        wait(hist, i)
    B.submit(hist, "BTCUSDT", "1h", SIG, {})


def test_csv_is_safe_for_a_spreadsheet(hist):
    j = {"trades": [{"t_in": 1_700_000_000, "t_out": 1_700_003_600, "side": "long", "label": "=HYPERLINK(1)", "entry": 1.5, "exit": 2.5, "reason": "time",
                     "pct": 3.0, "r": None, "bars": 1},
                    {"t_in": 1_700_000_000, "t_out": 1_700_003_600, "side": "short", "label": "+x", "entry": 1, "exit": 1, "reason": "stop", "pct": -1.0, "r": -1.0, "bars": 1}]}
    import csv, io
    rows = list(csv.reader(io.StringIO(B.csv_of(j))))
    assert rows[0][0] == "time_in_utc" and rows[1][0] == "2023-11-14 22:13" and rows[1][3] == "'=HYPERLINK(1)" and rows[2][3] == "'+x" and rows[1][8] == ""
    assert B._safe("Hammer") == "Hammer" and B._safe("@a") == "'@a" and B._safe("-1") == "'-1" and B._safe("") == ""


def test_saved_setups(hist):
    assert B.saved(hist) == []
    s = B.save(hist, "  my  test ", "BTCUSDT", "1h", SIG, {"hold": 8})
    assert s[0]["name"] == "my test" and s[0]["setup"]["options"]["hold"] == 8 and s[0]["setup"]["symbol"] == "BTCUSDT"
    for bad in ("", "  ", 5, None, "a\nb"):
        with pytest.raises(ValueError):
            B.save(hist, bad, "BTCUSDT", "1h", SIG, {})
    with pytest.raises(ValueError):
        B.save(hist, "x", "FAKEUSDT", "1h", SIG, {})
    with pytest.raises(ValueError):
        B.save(hist, "x", "BTCUSDT", "1h", SIG, {"hold": 0})
    assert B.save(hist, "n" * 80, "BTCUSDT", "1h", SIG, {})[-1]["name"] == "n" * B.NAME_MAX
    for k in range(B.saved_max(hist) - 2):
        B.save(hist, "s%d" % k, "BTCUSDT", "1h", SIG, {})
    with pytest.raises(ValueError):
        B.save(hist, "over", "BTCUSDT", "1h", SIG, {})
    other = person("o@x.com")
    sid = B.saved(hist)[0]["id"]
    with pytest.raises(ValueError):
        B.delete_saved(other, sid)
    for bad in (True, "1", None, 9999):
        with pytest.raises(ValueError):
            B.delete_saved(hist, bad)
    assert len(B.delete_saved(hist, sid)) == B.saved_max(hist) - 1 and sid not in [x["id"] for x in B.saved(hist)]


# ---------------------------------------------------------------- the web routes
def test_web_catalog_run_poll_csv_save_delete():
    B._prep_cache.clear()
    put_candles(regime_series(700, 4))
    cl, u = web_person()
    cat = cl.get("/api/backtest/catalog").get_json()
    assert cat["defaults"] == B.DEFAULTS and cat["max_saved"] == 10 and "Candlestick" in cat["families"] and cat["pairs"] and cat["strategies"]
    assert cat["own_pairs"] == ["BTCUSDT"] and cat["sides"] == list(B.SIDES) and cat["bounds"]["hold"] == [1, 500]
    r = cl.post("/api/backtest/run", json={"symbol": "BTCUSDT", "tf": "1h", "source": SIG, "options": {"hold": 4}})
    assert r.status_code == 200
    jid = r.get_json()["job"]
    end = time.time() + 60
    while time.time() < end:
        got = cl.get("/api/backtest/job?id=" + jid).get_json()
        if got["status"] in ("done", "error"):
            break
        time.sleep(0.05)
    assert got["status"] == "done" and got["result"]["summary"]["trades"] > 0
    c = cl.get("/api/backtest/csv?id=" + jid)
    assert c.status_code == 200 and c.mimetype == "text/csv" and "attachment" in c.headers["Content-Disposition"] and c.get_data(as_text=True).startswith("time_in_utc")
    assert cl.get("/api/backtest/job?id=zzz").status_code == 404 and cl.get("/api/backtest/csv?id=zzz").status_code == 404
    # somebody else cannot read it
    cl2, _ = web_person("z@x.com")
    assert cl2.get("/api/backtest/job?id=" + jid).status_code == 404 and cl2.get("/api/backtest/csv?id=" + jid).status_code == 404
    bad = cl.post("/api/backtest/run", json={"symbol": "BTCUSDT", "tf": "1h", "source": SIG, "options": {"hold": 0}})
    assert bad.status_code == 400 and "error" in bad.get_json()
    sv = cl.post("/api/backtest/save", json={"name": "one", "symbol": "BTCUSDT", "tf": "1h", "source": SIG, "options": {"hold": 4}}).get_json()["saved"]
    assert len(sv) == 1
    assert cl.post("/api/backtest/save", json={"name": "", "symbol": "BTCUSDT", "tf": "1h", "source": SIG}).status_code == 400
    assert cl2.post("/api/backtest/delete", json={"id": sv[0]["id"]}).status_code == 400
    assert cl.post("/api/backtest/delete", json={"id": sv[0]["id"]}).get_json()["saved"] == []
    assert cl.get("/api/backtest/catalog").get_json()["saved"] == []


def test_web_needs_login_plan_and_a_rate_limit():
    cl = client("anon@x.com", "max")
    anon = cl.application.test_client()
    for m, path in (("get", "/api/backtest/catalog"), ("post", "/api/backtest/run"), ("get", "/api/backtest/job?id=a"), ("get", "/api/backtest/csv?id=a"),
                    ("post", "/api/backtest/save"), ("post", "/api/backtest/delete")):
        assert getattr(anon, m)(path, **({"json": {}} if m == "post" else {})).status_code in (401, 403), path
    plans.PLANS["max"]["backtest"] = False
    try:
        cl2, _ = web_person("n@x.com")
        for m, path in (("get", "/api/backtest/catalog"), ("post", "/api/backtest/run"), ("post", "/api/backtest/save")):
            assert getattr(cl2, m)(path, **({"json": {}} if m == "post" else {})).status_code == 403, path
    finally:
        plans.PLANS["max"]["backtest"] = True
    cl3, _ = web_person("r@x.com")
    codes = [cl3.post("/api/backtest/run", json={"symbol": "BTCUSDT", "tf": "1h", "source": SIG, "options": {"hold": 0}}).status_code for _ in range(25)]
    assert codes[:20] == [400] * 20 and codes[20:] == [429] * 5


# ---------------------------------------------------------------- the entries of every kind of source against plain loops
def test_single_strategy_entries_equal_a_plain_loop(hist):
    cd = B.candles_of(hist, "BTCUSDT", "1h")
    ctx, dets = B.prepared("BTCUSDT", "1h", cd)
    for key in ("ema_9_21", "rsi_levels", "supertrend"):
        p = strategies.defaults(key)
        arr = strategies.SPECS[key]["fn"](ctx, p)
        want = [(j, 1 if int(arr[j]) > 0 else -1, strategies.SPECS[key]["name"]) for j in range(1, ctx.n) if ctx.ok(j) and int(arr[j])]
        got = B.entries_of({"kind": "strategy", "key": key, "params": p}, ctx, dets)
        assert got == want and len(want) > 0, key
        assert all(int(arr[j]) == 0 for j in range(1, ctx.n) if not any(e[0] == j for e in got) and ctx.ok(j))


def test_mix_strategy_entries_only_on_the_first_candle_it_holds(hist):
    cd = B.candles_of(hist, "BTCUSDT", "1h")
    ctx, dets = B.prepared("BTCUSDT", "1h", cd)
    seen = False
    for key in [k for k in strategies.KEYS if strategies.SPECS[k]["group"] != strategies.GROUP_SINGLE][:6]:
        p = strategies.defaults(key)
        want = []
        for j in range(2, ctx.n):
            if not ctx.ok(j):
                continue
            for b in (1, -1):
                if strategies.mix_true(ctx, key, j, b, p) and not strategies.mix_true(ctx, key, j - 1, b, p):
                    want.append((j, b, strategies.SPECS[key]["name"]))
        got = B.entries_of({"kind": "strategy", "key": key, "params": p}, ctx, dets)
        assert got == sorted(want, key=lambda e: e[0]), key
        seen = seen or bool(want)
    assert seen


def test_signal_entries_are_exactly_the_matching_detections(hist):
    cd = B.candles_of(hist, "BTCUSDT", "1h")
    ctx, dets = B.prepared("BTCUSDT", "1h", cd)
    assert len(dets) > 20
    allg = B.entries_of({"kind": "signal", "family": "Any", "bias": "any", "word": ""}, ctx, dets)
    assert [(e[0], e[2]) for e in allg] == [(d[0], d[1]) for d in dets]
    bull = B.entries_of({"kind": "signal", "family": "Any", "bias": "bullish", "word": ""}, ctx, dets)
    assert [(e[0], e[2]) for e in bull] == [(d[0], d[1]) for d in dets if d[3] == "bullish"] and all(e[1] == 1 for e in bull)
    fam = dets[0][2]
    one = B.entries_of({"kind": "signal", "family": fam, "bias": "any", "word": ""}, ctx, dets)
    assert [e[0] for e in one] == [d[0] for d in dets if d[2] == fam]
    w = dets[0][1][:4].lower()
    wd = B.entries_of({"kind": "signal", "family": "Any", "bias": "any", "word": w}, ctx, dets)
    assert [e[0] for e in wd] == [d[0] for d in dets if w in d[1].lower()] and wd


def test_rule_entries_fire_once_when_the_parts_come_together(hist):
    cd = B.candles_of(hist, "BTCUSDT", "1h")
    ctx, dets = B.prepared("BTCUSDT", "1h", cd)
    r = rules.create(hist, {"name": "m", "window": 3, "parts": [{"family": "Any", "bias": "bullish", "word": ""}, {"family": "Indicators", "bias": "any", "word": ""}]})
    got = B.entries_of({"kind": "rule", "id": r["id"], "_uid": hist["id"]}, ctx, dets)
    rule = rules.mine(hist["id"])[0]
    legs = rules.to_legs(rule["parts"])
    want = [j for j in range(WARMUP, ctx.n) if combos.fires(legs, lambda k, j=j: scan.signals_at(ctx, j, k), 3)]
    assert [e[0] for e in got] == want and all(e[1] == 1 and e[2] == "m" for e in got)


# ---------------------------------------------------------------- touching exactly, and trades that end at zero
def test_a_candle_that_only_touches_the_stop_or_target_is_enough():
    t, o, h, l, c, atr = flat(20)
    l[4] = 98.0
    tr = run1((t, o, h, l, c, atr), 0, {"hold": 10, "sl_mode": "pct", "sl": 2.0})[0]
    assert (tr["j"], tr["reason"]) == (4, "stop")
    t, o, h, l, c, atr = flat(20)
    h[4] = 105.0
    tr = run1((t, o, h, l, c, atr), 0, {"hold": 10, "tp_mode": "pct", "tp": 5.0})[0]
    assert (tr["j"], tr["reason"]) == (4, "target")
    t, o, h, l, c, atr = flat(20)
    l[4] = 99.0                                                    # does not reach 98
    tr = run1((t, o, h, l, c, atr), 0, {"hold": 10, "sl_mode": "pct", "sl": 2.0})[0]
    assert tr["reason"] == "time"
    t, o, h, l, c, atr = flat(20)
    h[3] = 110.0                                                   # a short: the trail goes down from the best (lowest) price
    l[3] = 90.0
    c[3] = 95.0
    tr = run1((t, o, h, l, c, atr), 0, {"hold": 10, "trail_mode": "pct", "trail": 2.0}, side=-1)[0]
    assert tr["reason"] == "trail" and tr["side"] == -1


def test_a_trade_that_ends_at_exactly_zero_is_a_loss_not_a_win():
    s = B.summary(mk_tr([0.0, 2.0, -1.0]), dict(B.DEFAULTS), 0, 99, 0, 0.0)
    assert (s["wins"], s["losses"]) == (1, 2) and math.isclose(s["win_rate"], 100 / 3)
    g = B.group(mk_tr([0.0, 0.0]), lambda x: "k")[0]
    assert g["win_rate"] == 0.0
    assert B.drawdown_curve([(0, 0.0), (1, 5.0)]) == [[0, 0.0], [1, 0.0]]


def test_touching_exactly_for_a_short_and_streaks_with_zero():
    t, o, h, l, c, atr = flat(20)
    h[4] = 102.0                                                   # a short's stop 2 percent above, touched exactly
    tr = run1((t, o, h, l, c, atr), 0, {"hold": 10, "sl_mode": "pct", "sl": 2.0}, side=-1)[0]
    assert (tr["j"], tr["reason"]) == (4, "stop")
    t, o, h, l, c, atr = flat(20)
    l[4] = 95.0                                                    # a short's target 5 percent below, touched exactly
    tr = run1((t, o, h, l, c, atr), 0, {"hold": 10, "tp_mode": "pct", "tp": 5.0}, side=-1)[0]
    assert (tr["j"], tr["reason"]) == (4, "target")
    s = B.summary(mk_tr([0.0, 0.0, 2.0]), dict(B.DEFAULTS), 0, 99, 0, 0.0)
    assert (s["win_streak"], s["loss_streak"]) == (1, 2)


def test_downsample_keeps_the_ends_and_is_evenly_spread():
    pts = [(k, float(k)) for k in range(1000)]
    d = B.downsample(pts)
    xs = [p[0] for p in d]
    assert xs[0] == 0 and xs[-1] == 999 and xs == sorted(set(xs))
    gaps = [b - a for a, b in zip(xs, xs[1:])]
    assert max(gaps) <= 3 and len(d) in (B.CURVE_POINTS, B.CURVE_POINTS + 1)
    exact = [(k, float(k)) for k in range(B.CURVE_POINTS)]
    assert B.downsample(exact) == [list(p) for p in exact]
