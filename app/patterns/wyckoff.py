"""Wyckoff signals, on a sideways trading range. Every event at candle i uses candles 0..i only.

Trading range = the 30 candles before candle i, at least 2 ATR and at most 8 ATR from top to bottom.
Spring / Upthrust : candle pokes out of the range (at most 1.5 ATR) and closes back inside, in the better half of its candle.
Sign of Strength / Weakness : candle closes outside the range, body at least 1 ATR, volume at least 1.5 x its 20 candle average.
Accumulation / Distribution Complete : a Sign of Strength (Weakness) within 30 candles after a Spring (Upthrust).
"""
import numpy as np

from . import detector

RANGE_CANDLES = 30
RANGE_MIN_ATR = 2.0
RANGE_MAX_ATR = 8.0
POKE_MAX_ATR = 1.5
MIN_AGE = 4             # the range low / high being tested is at least this many candles old
SIGN_BODY_ATR = 1.0
SIGN_VOLUME = 1.5
COMPLETE_WITHIN = 30


def _compute(ctx):
    n = ctx.n
    o, h, l, c, v, atr, vsma = ctx.o, ctx.h, ctx.l, ctx.c, ctx.v, ctx.atr, ctx.vsma
    ev = {}
    last_spring = last_ut = -10 ** 9
    for i in range(RANGE_CANDLES, n):
        if not ctx.ok(i):
            continue
        wh, wl = h[i - RANGE_CANDLES:i], l[i - RANGE_CANDLES:i]
        hi, lo = max(wh), min(wl)
        a = atr[i]
        R = hi - lo
        if not (RANGE_MIN_ATR * a <= R <= RANGE_MAX_ATR * a):
            continue
        out = ev.setdefault(i, [])
        rg = ctx.rng(i)
        age_lo = RANGE_CANDLES - wl.index(lo)
        age_hi = RANGE_CANDLES - wh.index(hi)
        if l[i] < lo and c[i] > lo and lo - l[i] <= POKE_MAX_ATR * a and age_lo >= MIN_AGE and rg > 0 and c[i] >= l[i] + rg / 2:
            out.append(("Wyckoff Spring", "bullish", f"range low {lo:.2f}"))
            last_spring = i
        elif h[i] > hi and c[i] < hi and h[i] - hi <= POKE_MAX_ATR * a and age_hi >= MIN_AGE and rg > 0 and c[i] <= l[i] + rg / 2:
            out.append(("Wyckoff Upthrust", "bearish", f"range high {hi:.2f}"))
            last_ut = i
        strong = ctx.body(i) >= SIGN_BODY_ATR * a and vsma[i] == vsma[i] and v[i] >= SIGN_VOLUME * vsma[i]
        if strong and c[i] > hi and c[i] > o[i]:
            out.append(("Wyckoff Sign of Strength", "bullish", f"above {hi:.2f}"))
            if 0 < i - last_spring <= COMPLETE_WITHIN:
                out.append(("Wyckoff Accumulation Complete", "bullish", f"spring {i - last_spring} candles ago"))
        elif strong and c[i] < lo and c[i] < o[i]:
            out.append(("Wyckoff Sign of Weakness", "bearish", f"below {lo:.2f}"))
            if 0 < i - last_ut <= COMPLETE_WITHIN:
                out.append(("Wyckoff Distribution Complete", "bearish", f"upthrust {i - last_ut} candles ago"))
    return ev


@detector("Wyckoff", "chart")
def wyckoff(ctx, i):
    ev = ctx.cache.get("wyckoff")
    if ev is None:
        ev = _compute(ctx)
        ctx.cache["wyckoff"] = ev
    return list(ev.get(i, []))
