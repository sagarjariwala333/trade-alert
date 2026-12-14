"""Backtest: what would have happened if every time THIS showed up, a trade had been taken. Show-only: a study of the past.

What is tested (a "source"), each gives entries on candle closes (candle, long or short):
  signal    the signals that fit one family / direction / word (the same three choices as a part of My Rules)
  strategy  one strategy of the Common Strategy tab with its own numbers
  rule      one of the person's own rules
How a trade is run (every number is the person's choice, nothing is forced):
  side      follow (bullish = long, bearish = short), long only (bullish entries), short only (bearish entries), reverse (bullish = short,
            bearish = long), all long or all short (every entry, even one with no direction). Otherwise an entry with no direction is skipped.
  entry     at the close of the candle that gave the entry
  exit      the first of: stop, target, trailing stop, an opposite entry (if asked), or `hold` candles later (or the last candle)
  stop / target / trailing stop: off, or a number of ATR(14) at entry, or a percent. A target can also be a multiple (R) of the stop.
  If one candle reaches both the stop and the target, the stop is taken (the careful choice).
  Costs: a fee on each side, and slippage against the person on each market exit (a target is a limit order: no slippage).
  Size: a percent of the money per trade. One trade at a time (grows with the wins) or every entry (fixed size, trades overlap).
Only candles after the entry are used for the exit, and only candles up to the entry for the entry, so nothing looks ahead.
"""
import bisect
import math
import threading
import time
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import sqlalchemy as sa

from . import chart, combos, config, data, market_tools, plans, rules, scan, strategies, users
from .engine import Ctx, WARMUP
from .models import UserBacktest

START = 10000.0
MIN_CANDLES = WARMUP + 60
MAX_ENTRIES = 60000
MAX_WORK = 30_000_000                    # entries x hold candles, so a run cannot take forever
SWEEP_HOLDS = (1, 2, 3, 5, 10, 20, 30, 50, 100)
SHOW_TRADES = 300
CURVE_POINTS = 400
HIST_BINS = 21
EXPORT_MAX = 20000
SIDES = ("follow", "long_only", "short_only", "reverse", "all_long", "all_short")
MODES = ("one", "all")
SL_MODES = ("none", "atr", "pct")
TP_MODES = ("none", "atr", "pct", "r")
TR_MODES = ("none", "atr", "pct")
SPLITS = (0, 10, 20, 30, 40, 50, 60, 70, 80, 90)
T_MIN, T_MAX = 946684800, 4102444800

DEFAULTS = {"side": "follow", "hold": 10, "sl_mode": "none", "sl": 2.0, "tp_mode": "none", "tp": 3.0, "trail_mode": "none", "trail": 2.0,
            "opposite": False, "mode": "one", "size_pct": 100.0, "compound": True, "fee_pct": 0.05, "slip_pct": 0.0,
            "from_t": None, "to_t": None, "split_pct": 0, "sweep": False}
# (low, high) of every number
BOUNDS = {"hold": (1, 500), "sl": (0.1, 50.0), "tp": (0.1, 50.0), "trail": (0.1, 50.0), "size_pct": (1.0, 100.0), "fee_pct": (0.0, 2.0), "slip_pct": (0.0, 2.0)}
TP_R_MAX = 20.0
ATR_MAX = 20.0


def allowed(u):
    return bool(plans.of(u).get("backtest"))


def saved_max(u):
    return int(plans.of(u).get("backtest_saved") or 0) if allowed(u) else 0


# ---------------------------------------------------------------- the choices, checked
def _num(v, lo, hi, what, whole=False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"{what}: give a number")
    if whole:
        if v != int(v):
            raise ValueError(f"{what}: a whole number")
        v = int(v)
    else:
        v = round(float(v), 4)
    if not lo <= v <= hi:
        raise ValueError(f"{what}: {lo} to {hi}")
    return v


def _pick(v, options, what):
    if not isinstance(v, str) or v not in options:
        raise ValueError(f"{what}: pick one of {', '.join(options)}")
    return v


def _flag(v, what):
    if not isinstance(v, bool):
        raise ValueError(f"{what}: yes or no")
    return v


def _time(v, what):
    if v is None or v == "":
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not T_MIN <= v <= T_MAX:
        raise ValueError(f"{what}: not a good date")
    return int(v)


def clean_options(raw):
    """All the options of a run, from a (partial) dict: checked, filled with the defaults. Raises ValueError."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("options are not right")
    o = dict(DEFAULTS)
    for k, v in raw.items():
        if k not in DEFAULTS:
            raise ValueError("an option is not known")
        if k == "side":
            o[k] = _pick(v, SIDES, "side")
        elif k == "mode":
            o[k] = _pick(v, MODES, "mode")
        elif k == "sl_mode":
            o[k] = _pick(v, SL_MODES, "stop")
        elif k == "tp_mode":
            o[k] = _pick(v, TP_MODES, "target")
        elif k == "trail_mode":
            o[k] = _pick(v, TR_MODES, "trailing stop")
        elif k in ("opposite", "compound", "sweep"):
            o[k] = _flag(v, k)
        elif k in ("from_t", "to_t"):
            o[k] = _time(v, k)
        elif k == "split_pct":
            if isinstance(v, bool) or not isinstance(v, int) or v not in SPLITS:
                raise ValueError("split: 0, 10, 20 ... 90")
            o[k] = v
        elif k == "hold":
            o[k] = _num(v, *BOUNDS[k], k, whole=True)
        else:
            o[k] = _num(v, *BOUNDS[k], k)
    if o["sl_mode"] != "none":
        o["sl"] = _num(o["sl"], 0.1, ATR_MAX if o["sl_mode"] == "atr" else 50.0, "stop")
    if o["trail_mode"] != "none":
        o["trail"] = _num(o["trail"], 0.1, ATR_MAX if o["trail_mode"] == "atr" else 50.0, "trailing stop")
    if o["tp_mode"] != "none":
        if o["tp_mode"] == "r" and o["sl_mode"] == "none":
            raise ValueError("a target in R needs a stop")
        o["tp"] = _num(o["tp"], 0.1, TP_R_MAX if o["tp_mode"] == "r" else (ATR_MAX if o["tp_mode"] == "atr" else 50.0), "target")
    if o["from_t"] is not None and o["to_t"] is not None and o["from_t"] >= o["to_t"]:
        raise ValueError("the start date must be before the end date")
    return o


def clean_source(u, raw):
    """{"kind": "signal", family, bias, word} | {"kind": "strategy", key, params} | {"kind": "rule", id}. Raises ValueError."""
    if not isinstance(raw, dict):
        raise ValueError("pick what to test")
    kind = raw.get("kind")
    if kind == "signal":
        fam, bias, word = raw.get("family", "Any"), raw.get("bias", "any"), raw.get("word", "")
        if fam != "Any" and fam not in rules.families():
            raise ValueError("pick a family")
        if not isinstance(bias, str) or bias not in rules.BIAS:
            raise ValueError("pick a direction")
        if not isinstance(word, str) or len(word.strip()) > rules.MAX_WORD or not rules.WORD_OK.match(word.strip()):
            raise ValueError("that word cannot be used")
        return {"kind": "signal", "family": fam, "bias": bias, "word": word.strip()}
    if kind == "strategy":
        if not strategies.allowed(u):
            raise ValueError("your plan does not have the strategies")
        key = raw.get("key")
        if not isinstance(key, str) or key not in strategies.SPECS:
            raise ValueError("no such strategy")
        if key not in strategies.available(u):
            raise ValueError("that strategy is not in your plan")
        return {"kind": "strategy", "key": key, "params": strategies.clean_params(key, raw.get("params") if plans.can_edit_params(u) else None)}
    if kind == "rule":
        rid = raw.get("id")
        if isinstance(rid, bool) or not isinstance(rid, int) or not any(r["id"] == rid for r in rules.mine(u["id"])):
            raise ValueError("no such rule")
        return {"kind": "rule", "id": rid}
    raise ValueError("pick what to test")


# ---------------------------------------------------------------- the candles and the entries
_prep_cache = OrderedDict()
_prep_lock = threading.Lock()
_key_locks = {}
PREP_KEEP = 2


def candles_of(u, symbol, tf):
    """The candles to test on: the whole history of the person's own pairs, or (Market tab) the Market tab's candles. Raises ValueError."""
    if not chart.pair_ok(u, symbol, tf):
        raise ValueError("that pair and timeframe are not on your list")
    if symbol in u["pairs"] and tf in u["tfs"]:
        cd = data.load(symbol, tf)
    else:
        cd = market_tools.load_best(symbol, tf, config.MARKET_CANDLES_KEEP)
    cap = int(plans.of(u).get("backtest_history") or 0)
    if cap > 0 and len(cd) > cap:
        cd = cd.tail(cap)
    if len(cd) < MIN_CANDLES:
        raise ValueError("there are not enough candles yet")
    return cd


def prepared(symbol, tf, cd, progress=None):
    """(ctx, detections) with every signal of the history found once (count-once rule, as live). Kept for a while for the next run."""
    key = (symbol, tf, len(cd), int(cd.t[0]), int(cd.t[-1]))
    with _prep_lock:
        if key in _prep_cache:
            _prep_cache.move_to_end(key)
            return _prep_cache[key]
        lock = _key_locks.setdefault(key, threading.Lock())
    with lock:
        with _prep_lock:
            if key in _prep_cache:
                return _prep_cache[key]
        ctx = Ctx(cd, tf)
        dets = []
        n = ctx.n
        for i, found in scan.scan_range(ctx, WARMUP, n - 1):
            if progress and i % 500 == 0:
                progress(i / n)
            for d in found:
                dets.append((i, d["name"], d["family"], d["bias"]))
        with _prep_lock:
            _prep_cache[key] = (ctx, dets)
            while len(_prep_cache) > PREP_KEEP:
                _prep_cache.popitem(last=False)
            _key_locks.pop(key, None)
        return ctx, dets


def _side_of(bias):
    return 1 if bias == "bullish" else -1 if bias == "bearish" else 0


def rule_side(parts):
    """The direction of a rule: the one its parts ask for, when they agree. 0 when they ask for none or for both."""
    sides = {p["bias"] for p in parts if p["bias"] != "any"}
    return _side_of(sides.pop()) if len(sides) == 1 else 0


def entries_of(source, ctx, dets, progress=None):
    """Sorted [(candle, +1 / -1 / 0, label)]. 0 = no direction."""
    kind, out = source["kind"], []
    if kind == "signal":
        leg = combos.leg(None if source["family"] == "Any" else source["family"], None if source["bias"] == "any" else source["bias"],
                         (source["word"],) if source["word"] else ())
        for i, name, fam, bias in dets:
            if combos.leg_ok(leg, (fam, name, bias)):
                out.append((i, _side_of(bias), name))
    elif kind == "strategy":
        key, p = source["key"], source["params"]
        spec, name = strategies.SPECS[key], strategies.SPECS[key]["name"]
        if spec["group"] == strategies.GROUP_SINGLE:
            arr = spec["fn"](ctx, p)
            for j in range(1, ctx.n):
                if ctx.ok(j) and int(arr[j]):
                    out.append((j, 1 if int(arr[j]) > 0 else -1, name))
        else:
            for j in range(2, ctx.n):
                if progress and j % 500 == 0:
                    progress(j / ctx.n)
                if not ctx.ok(j):
                    continue
                for b in (1, -1):
                    if strategies.mix_true(ctx, key, j, b, p) and not strategies.mix_true(ctx, key, j - 1, b, p):
                        out.append((j, b, name))
    else:
        rule = next(r for r in rules.mine(source["_uid"]) if r["id"] == source["id"])
        legs, side = rules.to_legs(rule["parts"]), rule_side(rule["parts"])
        for j in range(WARMUP, ctx.n):
            if combos.fires(legs, lambda k, j=j: [(f, nm, b) for f, nm, b in scan.signals_at(ctx, j, k)], rule["window"]):
                out.append((j, side, rule["name"]))
    out.sort(key=lambda e: e[0])
    return out


# ---------------------------------------------------------------- the trades
def _exit(i, side, entry, o, t, hi, lo, cl, atr, nxt, last):
    """Run one trade that was entered at the close of candle i. Returns (candle, price, reason). Only candles after i are read."""
    d_sl = None
    if o["sl_mode"] == "atr":
        d_sl = o["sl"] * atr[i]
    elif o["sl_mode"] == "pct":
        d_sl = entry * o["sl"] / 100
    d_tp = None
    if o["tp_mode"] == "atr":
        d_tp = o["tp"] * atr[i]
    elif o["tp_mode"] == "pct":
        d_tp = entry * o["tp"] / 100
    elif o["tp_mode"] == "r" and d_sl is not None:
        d_tp = o["tp"] * d_sl
    d_tr = None
    if o["trail_mode"] == "atr":
        d_tr = o["trail"] * atr[i]
    elif o["trail_mode"] == "pct":
        d_tr = entry * o["trail"] / 100
    stop = entry - side * d_sl if d_sl else None
    tp = entry + side * d_tp if d_tp else None
    trail = entry - side * d_tr if d_tr else None
    best = entry
    end = min(i + o["hold"], last)
    for j in range(i + 1, end + 1):
        eff, why = stop, "stop"
        if trail is not None and (eff is None or (trail - eff) * side > 0):
            eff, why = trail, "trail"
        hit_stop = eff is not None and ((lo[j] <= eff) if side > 0 else (hi[j] >= eff))
        hit_tp = tp is not None and ((hi[j] >= tp) if side > 0 else (lo[j] <= tp))
        if hit_stop:                                   # both in one candle: the stop (careful)
            return j, eff, why
        if hit_tp:
            return j, tp, "target"
        if d_tr is not None:
            best = max(best, hi[j]) if side > 0 else min(best, lo[j])
            new = best - side * d_tr
            trail = new if trail is None or (new - trail) * side > 0 else trail
        if nxt is not None and j == nxt:
            return j, cl[j], "opposite"
    return end, cl[end], ("time" if end == i + o["hold"] else "end")


def trade_side(choice, s):
    """The side a trade takes for an entry whose direction is s (+1, -1 or 0), or 0 for no trade."""
    if choice == "all_long":
        return 1
    if choice == "all_short":
        return -1
    if s == 0:
        return 0
    if choice == "follow":
        return s
    if choice == "reverse":
        return -s
    if choice == "long_only":
        return 1 if s > 0 else 0
    return -1 if s < 0 else 0                    # short_only


def simulate(t, op, hi, lo, cl, atr, entries, o, first, last):
    """The trades of one run over candles first..last. entries = [(candle, side, label)] sorted.
    Returns (trades, skipped_no_direction_or_side, skipped_busy)."""
    sides = [trade_side(o["side"], e[1]) for e in entries]
    longs = [e[0] for e, sd in zip(entries, sides) if sd > 0]
    shorts = [e[0] for e, sd in zip(entries, sides) if sd < 0]
    trades, no_dir, busy, free_at = [], 0, 0, -1
    slip = o["slip_pct"] / 100
    for (i, s, label), side in zip(entries, sides):
        if i < first or i >= last:
            continue
        if side == 0:
            no_dir += 1
            continue
        if o["mode"] == "one" and i < free_at:
            busy += 1
            continue
        entry = cl[i] * (1 + side * slip)
        nxt = None
        if o["opposite"]:
            opp = shorts if side > 0 else longs
            k = bisect.bisect_right(opp, i)
            nxt = opp[k] if k < len(opp) else None
        j, px, why = _exit(i, side, entry, o, t, hi, lo, cl, atr, nxt, last)
        if why != "target":
            px = px * (1 - side * slip)
        gross = side * (px / entry - 1) * 100
        net = gross - 2 * o["fee_pct"]
        risk = None
        if o["sl_mode"] == "atr":
            risk = o["sl"] * atr[i] / entry * 100
        elif o["sl_mode"] == "pct":
            risk = o["sl"]
        trades.append({"i": i, "j": j, "side": side, "label": label, "t_in": t[i], "t_out": t[j], "entry": entry, "exit": px,
                       "reason": why, "pct": net, "r": (net / risk) if risk else None, "bars": j - i})
        free_at = j
    return trades, no_dir, busy


# ---------------------------------------------------------------- the numbers about the trades
def _pf(wins, losses):
    return (wins / -losses) if losses < 0 else None


def _streaks(flags):
    bw = bl = cw = cl_ = 0
    for f in flags:
        if f:
            cw += 1
            cl_ = 0
        else:
            cl_ += 1
            cw = 0
        bw, bl = max(bw, cw), max(bl, cl_)
    return bw, bl


def equity_curve(trades, o, t0):
    """[(time, money)] after each trade closes, starting with START. One at a time: each trade is a percent of the money then (if `compound`).
    Every entry: each trade is a percent of the starting money."""
    eq, pts = START, [(t0, START)]
    order = sorted(trades, key=lambda x: (x["j"], x["i"]))
    for tr in order:
        step = o["size_pct"] / 100 * tr["pct"] / 100
        eq = max(0.0, eq * (1 + step)) if (o["mode"] == "one" and o["compound"]) else max(0.0, eq + START * step)
        pts.append((tr["t_out"], eq))
    return pts


def max_drawdown(pts):
    peak, dd = pts[0][1], 0.0
    for _t, v in pts:
        peak = max(peak, v)
        if peak > 0:
            dd = max(dd, (peak - v) / peak * 100)
    return dd


def summary(trades, o, first, last, t0, buy_hold):
    n_candles = last - first + 1
    n = len(trades)
    pcts = [x["pct"] for x in trades]
    wins = [p for p in pcts if p > 0]
    losses = [p for p in pcts if p <= 0]
    pts = equity_curve(trades, o, t0)
    bw, bl = _streaks([p > 0 for p in pcts])
    rs = [x["r"] for x in trades if x["r"] is not None]
    cover = [0] * (n_candles + 1)
    for x in trades:
        cover[max(0, x["i"] - first)] += 1
        cover[min(n_candles, x["j"] - first + 1)] -= 1
    inside, run = 0, 0
    for k in range(n_candles):
        run += cover[k]
        inside += 1 if run > 0 else 0
    return {"trades": n, "wins": len(wins), "losses": len(losses), "win_rate": (len(wins) / n * 100) if n else None,
            "avg_pct": (sum(pcts) / n) if n else None, "avg_win_pct": (sum(wins) / len(wins)) if wins else None,
            "avg_loss_pct": (sum(losses) / len(losses)) if losses else None, "best_pct": max(pcts) if n else None,
            "worst_pct": min(pcts) if n else None, "sum_pct": sum(pcts), "profit_factor": _pf(sum(wins), sum(losses)),
            "expectancy_r": (sum(rs) / len(rs)) if rs else None, "return_pct": (pts[-1][1] / START - 1) * 100,
            "buy_hold_pct": buy_hold, "max_dd_pct": max_drawdown(pts), "win_streak": bw, "loss_streak": bl,
            "avg_bars": (sum(x["bars"] for x in trades) / n) if n else None, "exposure_pct": (inside / n_candles * 100) if n_candles else 0.0}


def group(trades, keyfn):
    rows = {}
    for x in trades:
        rows.setdefault(keyfn(x), []).append(x["pct"])
    out = []
    for k, v in rows.items():
        w = [p for p in v if p > 0]
        ls = [p for p in v if p <= 0]
        out.append({"key": k, "trades": len(v), "win_rate": len(w) / len(v) * 100, "avg_pct": sum(v) / len(v), "sum_pct": sum(v), "profit_factor": _pf(sum(w), sum(ls))})
    return out


def histogram(trades):
    if not trades:
        return {"lo": 0.0, "hi": 0.0, "counts": [0] * HIST_BINS}
    m = max(abs(x["pct"]) for x in trades) or 1.0
    counts = [0] * HIST_BINS
    for x in trades:
        k = int((x["pct"] + m) / (2 * m) * HIST_BINS)
        counts[min(HIST_BINS - 1, max(0, k))] += 1
    return {"lo": -m, "hi": m, "counts": counts}


def _utc(ts):
    return time.gmtime(ts)


def _r(v, nd=4):
    if isinstance(v, float):
        return round(v, nd)
    return v


def _clean(obj):
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return _r(obj)


def downsample(pts, n=CURVE_POINTS):
    if len(pts) <= n:
        return [list(p) for p in pts]
    step = (len(pts) - 1) / (n - 1)
    keep = sorted({round(k * step) for k in range(n)} | {len(pts) - 1})
    return [list(pts[k]) for k in keep]


def drawdown_curve(pts):
    peak, out = pts[0][1], []
    for t, v in pts:
        peak = max(peak, v)
        out.append([t, ((peak - v) / peak * 100) if peak > 0 else 0.0])
    return out


# ---------------------------------------------------------------- one run
def run_now(u, symbol, tf, source, options, progress=None):
    """The whole answer of a run, ready to send. Raises ValueError for a choice the person may not make."""
    if not allowed(u):
        raise ValueError("backtest is not in your plan")
    o = clean_options(options)
    src = clean_source(u, source)
    cd = candles_of(u, symbol, tf)
    p1 = (lambda x: progress(x * 0.8)) if progress else None
    ctx, dets = prepared(symbol, tf, cd, p1)
    full_src = dict(src, _uid=u["id"]) if src["kind"] == "rule" else src
    ents = entries_of(full_src, ctx, dets, (lambda x: progress(0.8 + x * 0.1)) if progress else None)
    if len(ents) > MAX_ENTRIES:
        raise ValueError("too many entries: pick fewer signals")
    if len(ents) * o["hold"] > MAX_WORK:
        raise ValueError("too much to test at once: pick fewer signals or a shorter hold")
    t = [int(x) // 1000 for x in ctx.t]
    first = 0
    last = ctx.n - 1
    if o["from_t"] is not None:
        first = bisect.bisect_left(t, o["from_t"])
    if o["to_t"] is not None:
        last = bisect.bisect_right(t, o["to_t"]) - 1
    first = max(first, WARMUP)
    if last - first < 5:
        raise ValueError("the dates leave too few candles")
    atr = ctx.atr
    trades, no_dir, busy = simulate(t, ctx.o, ctx.h, ctx.l, ctx.c, atr, ents, o, first, last)
    n_candles = last - first + 1
    bh = (ctx.c[last] / ctx.c[first] - 1) * 100
    summ = summary(trades, o, first, last, t[first], bh)
    summ.update({"skipped_no_trade": no_dir, "skipped_busy": busy, "entries": len([e for e in ents if first <= e[0] < last]),
                 "candles": n_candles, "first_t": t[first], "last_t": t[last]})
    res = {"symbol": symbol, "tf": tf, "source": src, "options": o, "summary": summ}
    pts = equity_curve(trades, o, t[first])
    res["equity"] = downsample(pts)
    res["drawdown"] = downsample(drawdown_curve(pts))
    res["hist"] = histogram(trades)
    res["by"] = {"side": group(trades, lambda x: "long" if x["side"] > 0 else "short"), "year": group(trades, lambda x: _utc(x["t_in"]).tm_year),
                 "month": group(trades, lambda x: _utc(x["t_in"]).tm_mon), "weekday": group(trades, lambda x: _utc(x["t_in"]).tm_wday),
                 "hour": group(trades, lambda x: _utc(x["t_in"]).tm_hour), "reason": group(trades, lambda x: x["reason"])}
    for k in res["by"]:
        res["by"][k].sort(key=lambda r: r["key"])
    if src["kind"] == "signal":
        res["by"]["signal"] = sorted(group(trades, lambda x: x["label"]), key=lambda r: (-r["trades"], r["key"]))[:40]
    if o["split_pct"]:
        cut = first + int(n_candles * o["split_pct"] / 100)
        a = [x for x in trades if x["i"] < cut]
        b = [x for x in trades if x["i"] >= cut]
        res["split"] = {"cut_t": t[cut], "in": summary(a, o, first, cut - 1, t[first], (ctx.c[cut - 1] / ctx.c[first] - 1) * 100),
                        "out": summary(b, o, cut, last, t[cut], (ctx.c[last] / ctx.c[cut] - 1) * 100)}
    if o["sweep"]:
        rows = []
        for h in SWEEP_HOLDS:
            oo = dict(o, hold=h)
            tr, _nd, _bz = simulate(t, ctx.o, ctx.h, ctx.l, ctx.c, atr, ents, oo, first, last)
            sm = summary(tr, oo, first, last, t[first], bh)
            rows.append({"hold": h, **{k: sm[k] for k in ("trades", "win_rate", "avg_pct", "return_pct", "profit_factor", "max_dd_pct")}})
        res["sweep"] = rows
    notes = []
    if len(trades) < 30:
        notes.append("few_trades")
    if not (symbol in u["pairs"] and tf in u["tfs"]):
        notes.append("short_history")
    res["notes"] = notes
    res["trades_total"] = len(trades)
    out = _clean(res)
    out["trades"] = [_trade_out(x) for x in trades[-SHOW_TRADES:]][::-1]
    full = [_trade_out(x) for x in trades[:EXPORT_MAX]]
    if progress:
        progress(1.0)
    return out, full


def _trade_out(x):
    return {"t_in": x["t_in"], "t_out": x["t_out"], "side": "long" if x["side"] > 0 else "short", "label": x["label"], "entry": _r(x["entry"], 8),
            "exit": _r(x["exit"], 8), "reason": x["reason"], "pct": _r(x["pct"]), "r": _r(x["r"]), "bars": x["bars"]}


# ---------------------------------------------------------------- jobs (a run can take a while the first time: the person polls)
JOB_KEEP_SECONDS = 1800
JOBS_PER_USER = 4
_jobs = {}
_jobs_lock = threading.Lock()
_pool = None


def _executor():
    global _pool
    if _pool is None:
        _pool = ThreadPoolExecutor(max_workers=2)
    return _pool


def _sweep_old(now):
    for k in [k for k, j in _jobs.items() if now - j["created"] > JOB_KEEP_SECONDS]:
        _jobs.pop(k, None)


def submit(u, symbol, tf, source, options):
    """Checks everything now (so a bad choice is an error at once), then runs in the background. Returns the job id."""
    if not allowed(u):
        raise ValueError("backtest is not in your plan")
    clean_options(options)
    clean_source(u, source)
    candles_of(u, symbol, tf)
    now = time.time()
    with _jobs_lock:
        _sweep_old(now)
        mine = [j for j in _jobs.values() if j["uid"] == u["id"] and j["status"] in ("queued", "running")]
        if len(mine) >= JOBS_PER_USER:
            raise ValueError("wait for your other runs to finish")
        jid = uuid.uuid4().hex
        job = {"id": jid, "uid": u["id"], "status": "queued", "progress": 0.0, "result": None, "trades": None, "error": None, "created": now}
        _jobs[jid] = job

    def progress(x):
        job["progress"] = max(job["progress"], min(0.99, float(x)))

    def go():
        job["status"] = "running"
        try:
            job["result"], job["trades"] = run_now(u, symbol, tf, source, options, progress)
            job["progress"] = 1.0
            job["status"] = "done"
        except ValueError as e:
            job["error"], job["status"] = str(e), "error"
        except Exception:                              # a bug must not hang the person's screen
            job["error"], job["status"] = "the test could not be run", "error"
    _executor().submit(go)
    return jid


def job_of(u, jid):
    with _jobs_lock:
        j = _jobs.get(jid) if isinstance(jid, str) else None
    if j is None or j["uid"] != u["id"]:
        return None
    return j


def job_public(j):
    out = {"status": j["status"], "progress": round(j["progress"], 3)}
    if j["status"] == "done":
        out["result"] = j["result"]
    if j["status"] == "error":
        out["error"] = j["error"]
    return out


def csv_of(j):
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["time_in_utc", "time_out_utc", "side", "signal", "entry", "exit", "reason", "return_pct", "r", "candles"])
    for x in j["trades"] or []:
        w.writerow([time.strftime("%Y-%m-%d %H:%M", time.gmtime(x["t_in"])), time.strftime("%Y-%m-%d %H:%M", time.gmtime(x["t_out"])), x["side"],
                    _safe(x["label"]), x["entry"], x["exit"], x["reason"], x["pct"], "" if x["r"] is None else x["r"], x["bars"]])
    return buf.getvalue()


def _safe(s):
    """A cell that a spreadsheet would read as a formula gets a quote in front."""
    s = str(s)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


# ---------------------------------------------------------------- saved set-ups
NAME_MAX = 40


def saved(u):
    import json
    q = sa.select(UserBacktest.id, UserBacktest.name, UserBacktest.setup).where(UserBacktest.user_id == u["id"]).order_by(UserBacktest.id)
    rows = users._run(lambda s: s.execute(q).all())
    out = []
    for r in rows:
        try:
            out.append({"id": r[0], "name": r[1], "setup": json.loads(r[2])})
        except ValueError:
            continue
    return out


def save(u, name, symbol, tf, source, options):
    import json
    if not allowed(u) or saved_max(u) <= 0:
        raise ValueError("saving is not in your plan")
    if not isinstance(name, str) or not name.strip() or any(ord(ch) < 32 for ch in name):
        raise ValueError("give it a name")
    name = " ".join(name.split())[:NAME_MAX]
    if not chart.pair_ok(u, symbol, tf):
        raise ValueError("that pair and timeframe are not on your list")
    setup = {"symbol": symbol, "tf": tf, "source": clean_source(u, source), "options": clean_options(options)}

    def go(s):
        n = s.scalar(sa.select(sa.func.count()).select_from(UserBacktest).where(UserBacktest.user_id == u["id"]))
        if n >= saved_max(u):
            raise ValueError(f"you can save {saved_max(u)} set-ups")
        s.add(UserBacktest(user_id=u["id"], name=name, setup=json.dumps(setup), created=int(time.time())))
    users._run(go)
    return saved(u)


def delete_saved(u, sid):
    if isinstance(sid, bool) or not isinstance(sid, int):
        raise ValueError("no such set-up")
    q = sa.delete(UserBacktest).where(UserBacktest.id == sid, UserBacktest.user_id == u["id"])
    if users._run(lambda s: s.execute(q).rowcount) != 1:
        raise ValueError("no such set-up")
    return saved(u)


# ---------------------------------------------------------------- what the screen needs to build its form
def catalog(u):
    """The choices of the form: sources, pairs and timeframes the person may test, every option with its limits and default, saved set-ups."""
    if not allowed(u):
        raise ValueError("backtest is not in your plan")
    if market_tools.allowed(u):
        pairs, tfs = list(config.PAIR_CATALOG), list(config.MARKET_TFS)
        for p in u["pairs"]:
            if p not in pairs:
                pairs.append(p)
        for x in u["tfs"]:
            if x not in tfs:
                tfs.append(x)
    else:
        pairs, tfs = list(u["pairs"]), list(u["tfs"])
    ok_strat = strategies.allowed(u)
    return {"families": rules.families(), "bias": list(rules.BIAS), "word_max": rules.MAX_WORD,
            "strategies": strategies.catalog(strategies.available(u)) if ok_strat else [],
            "rules": [{"id": r["id"], "name": r["name"]} for r in rules.mine(u["id"])],
            "pairs": pairs, "tfs": tfs, "own_pairs": list(u["pairs"]), "own_tfs": list(u["tfs"]),
            "sides": list(SIDES), "modes": list(MODES), "sl_modes": list(SL_MODES), "tp_modes": list(TP_MODES), "tr_modes": list(TR_MODES), "splits": list(SPLITS),
            "defaults": dict(DEFAULTS), "bounds": {k: list(v) for k, v in BOUNDS.items()}, "tp_r_max": TP_R_MAX, "atr_max": ATR_MAX,
            "sweep_holds": list(SWEEP_HOLDS), "start": START, "max_saved": saved_max(u), "saved": saved(u), "show_trades": SHOW_TRADES}
