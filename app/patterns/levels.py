"""Support & Resistance, Break & Retest, Supply & Demand, Fibonacci, Trendlines.

All events at candle i use candles 0..i only. Levels and swings are taken only
from swings confirmed BEFORE candle i.
"""
from . import detector, lookback
from ..engine import line_at

SR_TOL_ATR = 0.5        # swing points this close (ATR) join one level
SR_MIN_TOUCHES = 2      # swing points needed to call it a level
RETEST_WINDOW = 15      # candles after a break in which a retest counts
SD_IMPULSE_ATR = 1.5    # impulse candle body (ATR)
SD_BASE_ATR = 0.5       # base candle body at most (ATR)
SD_BASE_MAX = 3         # base candles at most
SD_LIFE = 100
FIB_LEVELS = (0.382, 0.5, 0.618, 0.786)


# --------------------------------------------------------------------------
# Support & Resistance + Break & Retest + Supply & Demand (one stateful pass)
# --------------------------------------------------------------------------
def _levels_at(ctx, i, first):
    """Levels from minor swings known before candle i, newest 'lookback' candles only."""
    sw = ctx.sw_minor
    k = sw.n_upto(i - 1) - 1
    prices = []
    while k >= 0 and sw.idx[k] >= first:
        prices.append(sw.price[k])
        k -= 1
    if len(prices) < SR_MIN_TOUCHES:
        return []
    prices.sort()
    a = ctx.atr[i]
    levels, grp = [], [prices[0]]
    for p in prices[1:]:
        if p - grp[0] <= SR_TOL_ATR * a:
            grp.append(p)
        else:
            if len(grp) >= SR_MIN_TOUCHES:
                levels.append((sum(grp) / len(grp), len(grp)))
            grp = [p]
    if len(grp) >= SR_MIN_TOUCHES:
        levels.append((sum(grp) / len(grp), len(grp)))
    return levels


def _compute(ctx):
    n = ctx.n
    o, h, l, c, atr = ctx.o, ctx.h, ctx.l, ctx.c, ctx.atr
    events = {}
    breaks = []       # active breaks for break & retest
    zones = []        # supply / demand zones
    L = lookback("chart")

    def add(i, fam, name, bias, detail=""):
        events.setdefault(i, []).append((fam, name, bias, detail))

    for i in range(n):
        if not ctx.ok(i) or i < 2:
            continue
        a = atr[i]
        pc = c[i - 1]

        # ---- Support & Resistance
        lv = _levels_at(ctx, i, i - L + 1)
        lv.sort(key=lambda x: abs(x[0] - c[i]))
        done = set()
        for (p, touches) in lv:
            d = f"level {p:.2f}, {touches} touches"
            if "sup" not in done and c[i] > p and pc > p and l[i] <= p + 0.25 * a and l[i] >= p - 0.5 * a and c[i] > o[i]:
                add(i, "Support & Resistance", "Support Bounce", "bullish", d)
                done.add("sup")
            if "res" not in done and c[i] < p and pc < p and h[i] >= p - 0.25 * a and h[i] <= p + 0.5 * a and c[i] < o[i]:
                add(i, "Support & Resistance", "Resistance Rejection", "bearish", d)
                done.add("res")
            if "rb" not in done and pc <= p < c[i]:
                add(i, "Support & Resistance", "Resistance Break", "bullish", d)
                breaks.append({"side": "up", "p": p, "bar": i, "done": False})
                done.add("rb")
            if "sb" not in done and pc >= p > c[i]:
                add(i, "Support & Resistance", "Support Break", "bearish", d)
                breaks.append({"side": "down", "p": p, "bar": i, "done": False})
                done.add("sb")

        # ---- Break & Retest
        keep = []
        for b in breaks:
            if b["done"] or i - b["bar"] > RETEST_WINDOW:
                continue
            if i > b["bar"]:
                if b["side"] == "up":
                    if c[i] < b["p"]:
                        continue                                  # failed: closed back below
                    if l[i] <= b["p"] + 0.5 * a and c[i] > o[i]:
                        add(i, "Break & Retest", "Break & Retest (up)", "bullish", f"level {b['p']:.2f}")
                        continue
                else:
                    if c[i] > b["p"]:
                        continue
                    if h[i] >= b["p"] - 0.5 * a and c[i] < o[i]:
                        add(i, "Break & Retest", "Break & Retest (down)", "bearish", f"level {b['p']:.2f}")
                        continue
            keep.append(b)
        breaks = keep[-10:]

        # ---- Supply & Demand: retest of a fresh zone
        keepz = []
        for z in zones:
            if i - z["born"] > SD_LIFE:
                continue
            if z["bias"] == "bullish":
                if c[i] < z["lo"]:
                    continue
                if l[i] <= z["hi"] and c[i] >= z["lo"]:
                    add(i, "Supply & Demand", "Demand Zone retest", "bullish", f"zone {z['lo']:.2f}-{z['hi']:.2f}")
                    continue                                       # fresh zones count once
            else:
                if c[i] > z["hi"]:
                    continue
                if h[i] >= z["lo"] and c[i] <= z["hi"]:
                    add(i, "Supply & Demand", "Supply Zone retest", "bearish", f"zone {z['lo']:.2f}-{z['hi']:.2f}")
                    continue
            keepz.append(z)
        zones = keepz[-12:]

        # ---- Supply & Demand: new zone (base then strong impulse)
        if ctx.body(i) >= SD_IMPULSE_ATR * a:
            base = []
            k = i - 1
            while k >= 0 and len(base) < SD_BASE_MAX and ctx.body(k) <= SD_BASE_ATR * a:
                base.append(k)
                k -= 1
            if base:
                lo, hi = min(l[k] for k in base), max(h[k] for k in base)
                if ctx.bull(i) and c[i] > hi:
                    zones.append({"bias": "bullish", "lo": lo, "hi": hi, "born": i})
                elif ctx.bear(i) and c[i] < lo:
                    zones.append({"bias": "bearish", "lo": lo, "hi": hi, "born": i})
    return events


def events(ctx):
    ev = ctx.cache.get("levels")
    if ev is None:
        ev = _compute(ctx)
        ctx.cache["levels"] = ev
    return ev


def _pick(ctx, i, family):
    return [(n, b, d) for (f, n, b, d) in events(ctx).get(i, []) if f == family]


@detector("Support & Resistance", "chart")
def support_resistance(ctx, i):
    return _pick(ctx, i, "Support & Resistance")


@detector("Break & Retest", "chart")
def break_retest(ctx, i):
    return _pick(ctx, i, "Break & Retest")


@detector("Supply & Demand", "chart")
def supply_demand(ctx, i):
    return _pick(ctx, i, "Supply & Demand")


# --------------------------------------------------------------------------
# Fibonacci retracement bounce on the last zigzag leg
# --------------------------------------------------------------------------
@detector("Fibonacci", "chart")
def fibonacci(ctx, i):
    if not ctx.ok(i) or i < 3:
        return []
    legs = ctx.sw_chart.last(i - 1, 2)
    if len(legs) < 2:
        return []
    (ka, ia, pa), (kb, ib, pb) = legs
    first = i - lookback("chart") + 1
    if ib < first:
        return []
    h, l, c, o = ctx.h, ctx.l, ctx.c, ctx.o
    out = []
    if ka == 'L' and kb == 'H':                        # up leg, retracing down
        if i - 1 > ib and min(l[ib + 1:i]) <= pa:
            return []                                    # leg already fully retraced
        hit = None
        for r in FIB_LEVELS:
            lvl = pb - r * (pb - pa)
            if l[i] <= lvl < c[i] and c[i] > o[i] and l[i] > pa:
                hit = r
        if hit:
            out.append((f"Fib {hit * 100:.1f}% Retracement Bounce (up leg)", "bullish",
                        f"leg {pa:.2f}-{pb:.2f}"))
    elif ka == 'H' and kb == 'L':                      # down leg, retracing up
        if i - 1 > ib and max(h[ib + 1:i]) >= pa:
            return []
        hit = None
        for r in FIB_LEVELS:
            lvl = pb + r * (pa - pb)
            if h[i] >= lvl > c[i] and c[i] < o[i] and h[i] < pa:
                hit = r
        if hit:
            out.append((f"Fib {hit * 100:.1f}% Retracement Rejection (down leg)", "bearish",
                        f"leg {pa:.2f}-{pb:.2f}"))
    return out


# --------------------------------------------------------------------------
# Trendlines through the last two zigzag lows (rising) / highs (falling)
# --------------------------------------------------------------------------
def _valid_line(ctx, p1, p2, i, kind):
    """Line through two swings; kind 'L' = support line, 'H' = resistance line.
    Valid only if no close has crossed it since the second swing."""
    (x1, y1), (x2, y2) = p1, p2
    c = ctx.c
    for k in range(x2 + 1, i):
        v = line_at(p1, p2, k)
        if kind == 'L' and c[k] < v:
            return False
        if kind == 'H' and c[k] > v:
            return False
    return True


@detector("Trendline & Channels", "chart")
def trendlines(ctx, i):
    if not ctx.ok(i) or i < 10:
        return []
    first = i - lookback("chart") + 1
    a = ctx.atr[i]
    h, l, c, o = ctx.h, ctx.l, ctx.c, ctx.o
    out = []
    lows = [s for s in ctx.sw_chart.window(i - 1, first, 'L')][-2:]
    if len(lows) == 2 and lows[1][1] - lows[0][1] >= 5 and lows[1][2] > lows[0][2]:
        p1, p2 = (lows[0][1], lows[0][2]), (lows[1][1], lows[1][2])
        if _valid_line(ctx, p1, p2, i, 'L'):
            v = line_at(p1, p2, i)
            if c[i] < v:
                out.append(("Rising Trendline Break", "bearish", f"line {v:.2f}"))
            elif l[i] <= v + 0.15 * a and c[i] > o[i]:
                out.append(("Rising Trendline Bounce", "bullish", f"line {v:.2f}"))
    highs = [s for s in ctx.sw_chart.window(i - 1, first, 'H')][-2:]
    if len(highs) == 2 and highs[1][1] - highs[0][1] >= 5 and highs[1][2] < highs[0][2]:
        p1, p2 = (highs[0][1], highs[0][2]), (highs[1][1], highs[1][2])
        if _valid_line(ctx, p1, p2, i, 'H'):
            v = line_at(p1, p2, i)
            if c[i] > v:
                out.append(("Falling Trendline Break", "bullish", f"line {v:.2f}"))
            elif h[i] >= v - 0.15 * a and c[i] < o[i]:
                out.append(("Falling Trendline Rejection", "bearish", f"line {v:.2f}"))
    return out
