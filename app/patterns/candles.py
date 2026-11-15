"""Candlestick patterns (single, two and three candle) plus 3-method continuations.

Crypto candles open at the previous close, so gap-based patterns (kicker,
abandoned baby, tasuki gap ...) cannot form and are not included.
"""
from . import detector

MIN_RANGE_ATR = 0.5     # ignore candles smaller than this (in ATR)


@detector("Candlestick", "candle")
def single(ctx, i):
    if not ctx.ok(i):
        return []
    rng, a = ctx.rng(i), ctx.atr[i]
    if rng <= 0 or rng < MIN_RANGE_ATR * a:
        return []
    body, up, lo = ctx.body(i), ctx.upper(i), ctx.lower(i)
    out = []
    if body <= 0.1 * rng:
        if lo >= 0.6 * rng and up <= 0.1 * rng:
            out.append(("Dragonfly Doji", "bullish", ""))
        elif up >= 0.6 * rng and lo <= 0.1 * rng:
            out.append(("Gravestone Doji", "bearish", ""))
        elif up >= 0.35 * rng and lo >= 0.35 * rng:
            out.append(("Long-Legged Doji", "neutral", ""))
        else:
            out.append(("Doji", "neutral", ""))
        return out
    tr = ctx.trend_before(i)
    if lo >= 2 * body and up <= 0.1 * rng:
        if tr == -1:
            out.append(("Hammer", "bullish", ""))
        elif tr == 1:
            out.append(("Hanging Man", "bearish", ""))
    elif up >= 2 * body and lo <= 0.1 * rng:
        if tr == -1:
            out.append(("Inverted Hammer", "bullish", ""))
        elif tr == 1:
            out.append(("Shooting Star", "bearish", ""))
    elif body >= 0.95 * rng and rng >= a:
        out.append(("Bullish Marubozu" if ctx.bull(i) else "Bearish Marubozu",
                    "bullish" if ctx.bull(i) else "bearish", ""))
    elif body <= 0.3 * rng and up > body and lo > body:
        out.append(("Spinning Top", "neutral", ""))
    return out


@detector("Candlestick", "candle")
def double(ctx, i):
    p = i - 1
    if not ctx.ok(i) or p < 1:
        return []
    a = ctx.atr[i]
    bp, bc = ctx.body(p), ctx.body(i)
    if ctx.rng(i) <= 0 or ctx.rng(p) <= 0:
        return []
    tr = ctx.trend_before(p)
    o, c, h, l = ctx.o, ctx.c, ctx.h, ctx.l
    out = []
    # Engulfing
    if tr == -1 and ctx.bear(p) and ctx.bull(i) and o[i] <= c[p] and c[i] >= o[p] and bc > bp:
        out.append(("Bullish Engulfing", "bullish", ""))
    if tr == 1 and ctx.bull(p) and ctx.bear(i) and o[i] >= c[p] and c[i] <= o[p] and bc > bp:
        out.append(("Bearish Engulfing", "bearish", ""))
    # Harami / Harami Cross (previous body large, current body inside it)
    inside = (max(o[i], c[i]) <= max(o[p], c[p]) and min(o[i], c[i]) >= min(o[p], c[p]) and bc < bp)
    if inside and bp >= a:
        cross = bc <= 0.1 * ctx.rng(i)
        if tr == -1 and ctx.bear(p) and (ctx.bull(i) or cross):
            out.append(("Bullish Harami Cross" if cross else "Bullish Harami", "bullish", ""))
        if tr == 1 and ctx.bull(p) and (ctx.bear(i) or cross):
            out.append(("Bearish Harami Cross" if cross else "Bearish Harami", "bearish", ""))
    # Piercing Line / Dark Cloud Cover
    mid = (o[p] + c[p]) / 2.0
    if tr == -1 and ctx.bear(p) and bp >= a and ctx.bull(i) and o[i] <= c[p] and mid < c[i] < o[p]:
        out.append(("Piercing Line", "bullish", ""))
    if tr == 1 and ctx.bull(p) and bp >= a and ctx.bear(i) and o[i] >= c[p] and o[p] < c[i] < mid:
        out.append(("Dark Cloud Cover", "bearish", ""))
    # Tweezers
    tol = 0.1 * a
    if tr == -1 and ctx.bear(p) and ctx.bull(i) and abs(l[i] - l[p]) <= tol:
        out.append(("Tweezer Bottom", "bullish", ""))
    if tr == 1 and ctx.bull(p) and ctx.bear(i) and abs(h[i] - h[p]) <= tol:
        out.append(("Tweezer Top", "bearish", ""))
    return out


@detector("Candlestick", "candle")
def triple(ctx, i):
    c1, c2 = i - 2, i - 1
    if not ctx.ok(i) or c1 < 1:
        return []
    a, tol = ctx.atr[i], 0.1 * ctx.atr[i]
    o, c, h, l = ctx.o, ctx.c, ctx.h, ctx.l
    b1, b2, b3 = ctx.body(c1), ctx.body(c2), ctx.body(i)
    if ctx.rng(c2) <= 0:
        return []
    tr = ctx.trend_before(c1)
    out = []
    # Morning / Evening Star (no gap needed: crypto)
    if tr == -1 and ctx.bear(c1) and b1 >= a and b2 <= 0.5 * b1 and max(o[c2], c[c2]) <= c[c1] + 0.25 * b1 \
            and ctx.bull(i) and c[i] > (o[c1] + c[c1]) / 2.0:
        doji = b2 <= 0.1 * ctx.rng(c2)
        out.append(("Morning Doji Star" if doji else "Morning Star", "bullish", ""))
    if tr == 1 and ctx.bull(c1) and b1 >= a and b2 <= 0.5 * b1 and min(o[c2], c[c2]) >= c[c1] - 0.25 * b1 \
            and ctx.bear(i) and c[i] < (o[c1] + c[c1]) / 2.0:
        doji = b2 <= 0.1 * ctx.rng(c2)
        out.append(("Evening Doji Star" if doji else "Evening Star", "bearish", ""))
    # Three White Soldiers / Three Black Crows
    if tr != 1 and all(ctx.bull(k) for k in (c1, c2, i)) and c[c1] < c[c2] < c[i] \
            and o[c1] <= o[c2] <= c[c1] + tol and o[c2] <= o[i] <= c[c2] + tol \
            and all(ctx.body(k) >= 0.5 * a and ctx.upper(k) <= 0.3 * ctx.body(k) for k in (c1, c2, i)):
        out.append(("Three White Soldiers", "bullish", ""))
    if tr != -1 and all(ctx.bear(k) for k in (c1, c2, i)) and c[c1] > c[c2] > c[i] \
            and o[c1] >= o[c2] >= c[c1] - tol and o[c2] >= o[i] >= c[c2] - tol \
            and all(ctx.body(k) >= 0.5 * a and ctx.lower(k) <= 0.3 * ctx.body(k) for k in (c1, c2, i)):
        out.append(("Three Black Crows", "bearish", ""))
    # Three Inside Up / Down
    in12 = max(o[c2], c[c2]) <= max(o[c1], c[c1]) and min(o[c2], c[c2]) >= min(o[c1], c[c1]) and b2 < b1
    if tr == -1 and ctx.bear(c1) and b1 >= a and in12 and ctx.bull(c2) and ctx.bull(i) and c[i] > o[c1]:
        out.append(("Three Inside Up", "bullish", ""))
    if tr == 1 and ctx.bull(c1) and b1 >= a and in12 and ctx.bear(c2) and ctx.bear(i) and c[i] < o[c1]:
        out.append(("Three Inside Down", "bearish", ""))
    # Three Outside Up / Down
    if tr == -1 and ctx.bear(c1) and ctx.bull(c2) and o[c2] <= c[c1] and c[c2] >= o[c1] and b2 > b1 \
            and ctx.bull(i) and c[i] > c[c2]:
        out.append(("Three Outside Up", "bullish", ""))
    if tr == 1 and ctx.bull(c1) and ctx.bear(c2) and o[c2] >= c[c1] and c[c2] <= o[c1] and b2 > b1 \
            and ctx.bear(i) and c[i] < c[c2]:
        out.append(("Three Outside Down", "bearish", ""))
    return out


@detector("Candlestick", "candle")
def three_methods(ctx, i):
    c0 = i - 4
    if not ctx.ok(i) or c0 < 1:
        return []
    a = ctx.atr[i]
    o, c, h, l = ctx.o, ctx.c, ctx.h, ctx.l
    b0 = ctx.body(c0)
    mid = range(c0 + 1, i)
    tr = ctx.trend_before(c0)
    small = all(ctx.body(k) <= 0.5 * b0 and h[k] <= h[c0] and l[k] >= l[c0] for k in mid)
    out = []
    if tr == 1 and ctx.bull(c0) and b0 >= a and small \
            and sum(1 for k in mid if ctx.bear(k)) >= 2 and ctx.bull(i) and c[i] > c[c0]:
        out.append(("Rising Three Methods", "bullish", ""))
    if tr == -1 and ctx.bear(c0) and b0 >= a and small \
            and sum(1 for k in mid if ctx.bull(k)) >= 2 and ctx.bear(i) and c[i] < c[c0]:
        out.append(("Falling Three Methods", "bearish", ""))
    return out


STRIKE_BODY_ATR = 0.5   # the three candles of a Three Line Strike need a body this big (ATR)
BELT_BODY_SHARE = 0.6   # Belt Hold: body share of the candle range
BELT_OPEN_WICK = 0.05   # Belt Hold: wick on the opening side at most this share of the range
BELT_MIN_ATR = 1.2      # Belt Hold: candle range in ATR
STICK_TOL_ATR = 0.1     # Stick Sandwich: the two outer closes within this many ATR
HIKKAKE_WAIT = 3        # candles after the inside bar to close back through it


@detector("Candlestick", "candle")
def extra(ctx, i):
    """Three Line Strike, Belt Hold, Advance Block, Stick Sandwich, Hikkake."""
    if not ctx.ok(i) or i < 5:
        return []
    o, h, l, c = ctx.o, ctx.h, ctx.l, ctx.c
    a = ctx.atr[i]
    out = []
    rng = ctx.rng(i)

    # ---- Belt Hold: strong candle that opens on its extreme (not a marubozu)
    if rng >= BELT_MIN_ATR * a and BELT_BODY_SHARE * rng <= ctx.body(i) < 0.95 * rng:
        tr = ctx.trend_before(i)
        if ctx.bull(i) and ctx.lower(i) <= BELT_OPEN_WICK * rng and tr == -1:
            out.append(("Bullish Belt Hold", "bullish", ""))
        elif ctx.bear(i) and ctx.upper(i) <= BELT_OPEN_WICK * rng and tr == 1:
            out.append(("Bearish Belt Hold", "bearish", ""))

    # ---- Three Line Strike: three candles one way, a fourth the other way erasing them all
    t = [i - 3, i - 2, i - 1]
    if all(ctx.body(k) >= STRIKE_BODY_ATR * a for k in t):
        if all(ctx.bull(k) for k in t) and c[t[0]] < c[t[1]] < c[t[2]] and ctx.bear(i) and c[i] < o[t[0]]:
            out.append(("Bullish Three Line Strike", "bullish", ""))
        elif all(ctx.bear(k) for k in t) and c[t[0]] > c[t[1]] > c[t[2]] and ctx.bull(i) and c[i] > o[t[0]]:
            out.append(("Bearish Three Line Strike", "bearish", ""))

    # ---- Advance Block: three rising candles, bodies shrinking, upper wicks growing, after an uptrend
    a1, a2, a3 = i - 2, i - 1, i
    if ctx.trend_before(a1) == 1 and all(ctx.bull(k) for k in (a1, a2, a3)) and c[a1] < c[a2] < c[a3]:
        if (ctx.body(a1) > ctx.body(a2) > ctx.body(a3) and ctx.upper(a1) < ctx.upper(a2) < ctx.upper(a3)
                and o[a2] > o[a1] and o[a2] <= c[a1] and o[a3] > o[a2] and o[a3] <= c[a2]):
            out.append(("Advance Block", "bearish", ""))

    # ---- Stick Sandwich: candle, opposite candle, candle that closes where the first closed
    s1, s2, s3 = i - 2, i - 1, i
    if abs(c[s1] - c[s3]) <= STICK_TOL_ATR * a and ctx.body(s1) > 0 and ctx.body(s3) > 0:
        if ctx.bear(s1) and ctx.bull(s2) and ctx.bear(s3) and ctx.trend_before(s1) == -1 and c[s2] > o[s1]:
            out.append(("Bullish Stick Sandwich", "bullish", ""))
        elif ctx.bull(s1) and ctx.bear(s2) and ctx.bull(s3) and ctx.trend_before(s1) == 1 and c[s2] < o[s1]:
            out.append(("Bearish Stick Sandwich", "bearish", ""))

    # ---- Hikkake: inside bar, false break out of it, then a close back through the other side
    for wait in range(1, HIKKAKE_WAIT + 1):
        b = i - wait - 1                  # the inside bar; b + 1 is the false break; i closes back
        if b < 1:
            break
        if not (h[b] < h[b - 1] and l[b] > l[b - 1]):
            continue
        f = b + 1
        mids = range(f + 1, i)
        if h[f] <= h[b] and l[f] < l[b]:                       # false break down
            if c[i] > h[b] and all(c[k] <= h[b] for k in mids):
                out.append(("Bullish Hikkake", "bullish", f"inside bar {h[b]:.2f}"))
                break
        elif l[f] >= l[b] and h[f] > h[b]:                     # false break up
            if c[i] < l[b] and all(c[k] >= l[b] for k in mids):
                out.append(("Bearish Hikkake", "bearish", f"inside bar {l[b]:.2f}"))
                break
    return out
