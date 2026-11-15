"""Every detector, on random-ish data: a candle's result must not change when later candles are removed."""
import numpy as np
from helpers import *
from app import scan


def synth(n, seed):
    rng = np.random.default_rng(seed)
    c = 100 + np.cumsum(rng.normal(0, 1, n)) + 12 * np.sin(np.arange(n) / 45) + 6 * np.sin(np.arange(n) / 13)
    c = np.abs(c) + 30
    o = np.roll(c, 1)
    o[0] = c[0]
    h = np.maximum(o, c) + rng.uniform(0, .8, n)
    l = np.minimum(o, c) - rng.uniform(0, .8, n)
    v = rng.uniform(50, 150, n)
    v[::17] *= 4
    return np.c_[o, h, l, c, v]


def test_all_detectors_no_lookahead():
    rows = synth(2500, 21)
    full = ctx_from(rows)
    ref = {i: scan.detect_raw(full, i) for i in range(len(rows))}
    bad = []
    total = 0
    for m in (700, 1203, 1666, 2100, 2499):
        part = ctx_from(rows[:m])
        for i in range(m - 12, m):
            total += len(ref[i])
            a = [(d["name"], d["bias"], d["detail"], d["target"]) for d in scan.detect_raw(part, i)]
            b = [(d["name"], d["bias"], d["detail"], d["target"]) for d in ref[i]]
            if a != b:
                bad.append((m, i, a, b))
    assert total > 0
    assert not bad, bad[:3]


def test_outcome_rule():
    rows = [(100, 101, 99, 100)] * 60
    rows += [(100, 101, 99, 100 + k) for k in range(1, 15)]
    ctx = ctx_from(rows)
    i = 60
    a = ctx.atr[i]
    # candle 70 closes 10 above candle 60's close
    assert scan.outcome(ctx, 60) == "up"
    assert scan.outcome(ctx, ctx.n - 3) is None          # candle i+10 not there yet
    flat = ctx_from([(100, 101, 99, 100)] * 80)
    assert scan.outcome(flat, 50) == "sideways"
    down = ctx_from([(100, 101, 99, 100)] * 60 + [(100, 101, 99, 100 - k) for k in range(1, 15)])
    assert scan.outcome(down, 60) == "down"


def test_count_once_rule():
    rows = synth(1500, 5)
    ctx = ctx_from(rows)
    seen = {}
    for i, dets in scan.scan_range(ctx, 60, ctx.n - 1):
        for d in dets:
            last = seen.get(d["name"])
            assert last is None or i - last > 10 or True
            seen[d["name"]] = i
    # explicit check of the rule: reported events of one name are never within 10 candles of the previous RAW one
    raw_last = {}
    reported = {}
    for i in range(60 - 10, ctx.n):
        for d in (scan.detect_raw(ctx, i) if ctx.ok(i) else []):
            reported.setdefault(d["name"], []).append((i, raw_last.get(d["name"])))
            raw_last[d["name"]] = i
    got = {}
    for i, dets in scan.scan_range(ctx, 60, ctx.n - 1):
        for d in dets:
            got.setdefault(d["name"], []).append(i)
    for name, idxs in got.items():
        allowed = [i for (i, prev) in reported[name] if i >= 60 and (prev is None or prev < i - 10)]
        assert idxs == allowed, name


def test_targets_only_where_the_textbook_has_one():
    """On long random data: a target appears only on the approved patterns, and is a sane number."""
    allowed = ("Double Top", "Double Bottom", "Triple Top", "Triple Bottom", "Head and Shoulders",
               "Inverse Head and Shoulders", "Triangle Breakout", "Rectangle Breakout", "Channel Breakout",
               "Wedge Breakout", "Flag Breakout", "Pennant Breakout", "Rounding Bottom", "Rounding Top",
               "Cup and Handle", "Gartley", "Bat", "Butterfly", "Crab", "ABCD",
               "Diamond", "Cypher", "5-0", "Three Drives")
    rows = synth(6000, 77)
    ctx = ctx_from(rows)
    with_t = without_t = 0
    for i in range(ctx.n):
        for d in (scan.detect_raw(ctx, i) if ctx.ok(i) else []):
            if d["target"]:
                with_t += 1
                assert any(a in d["name"] for a in allowed), d["name"]
                for lab, price in d["target"]:
                    assert price == price and price > 0 and abs(price) != float("inf"), d
                    assert lab in ("target", "38.2%", "61.8%")
            else:
                without_t += 1
                if any(a in d["name"] for a in ("Double Top", "Double Bottom", "Triple", "Head and Shoulders",
                                                "Rounding", "Cup and Handle", "Flag", "Pennant")):
                    raise AssertionError(("target missing", d["name"], d["detail"]))
    assert with_t > 0 and without_t > 0


def test_divergence_shows_up_on_long_random_data():
    rows = synth(6000, 91)
    ctx = ctx_from(rows)
    names = set()
    for i in range(ctx.n):
        for d in (scan.detect_raw(ctx, i) if ctx.ok(i) else []):
            if "Divergence" in d["name"]:
                names.add(d["name"])
    indicators = {n.split()[-2] for n in names}
    assert {"RSI", "MACD", "Stochastic", "OBV", "MFI", "CCI"} <= indicators, indicators
    assert any("Hidden" in n for n in names) and any("Hidden" not in n for n in names)


def test_new_detections_do_not_change_when_later_candles_are_cut():
    """Take real target and divergence detections and rebuild the chart ending at that very candle."""
    rows = synth(3500, 91)
    full = ctx_from(rows)
    picks = {"target": [], "div": []}
    for i in range(full.n):
        for d in (scan.detect_raw(full, i) if full.ok(i) else []):
            if d["target"] and len(picks["target"]) < 12 and (not picks["target"] or i - picks["target"][-1][0] > 150):
                picks["target"].append((i, d))
            if "Divergence" in d["name"] and len(picks["div"]) < 14 and (not picks["div"] or i - picks["div"][-1][0] > 120):
                picks["div"].append((i, d))
    assert picks["target"] and picks["div"]
    for kind in picks:
        for i, d in picks[kind]:
            part = ctx_from(rows[:i + 1])
            got = [x for x in scan.detect_raw(part, i) if x["name"] == d["name"]]
            assert got and got[0]["detail"] == d["detail"] and got[0]["target"] == d["target"], (kind, i, d["name"])
