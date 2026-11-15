"""Indicator signals and Heikin Ashi signals, each with its most common setting.

RSI 14 (30/70), MACD 12/26/9, EMA 50/200, Bollinger 20/2, ADX 14 (25),
Stochastic 14/3 (20/80), volume spike = 2x the 20-candle average.
Divergence (regular and hidden): RSI 14, MACD histogram, Stochastic %K 14, OBV, MFI 14, CCI 20.
"""
import numpy as np

from . import detector

RSI_LOW, RSI_HIGH = 30, 70
ADX_LEVEL = 25
STO_LOW, STO_HIGH = 20, 80
VOL_SPIKE = 2.0
VOL_BREAKOUT_BARS = 20
SQUEEZE_PCT = 20          # bandwidth in the lowest 20% of the last 100 candles
DIV_MIN, DIV_MAX = 5, 60  # candles between the two swings of a divergence


def _num(*xs):
    return all(x == x for x in xs)


@detector("Indicators", "chart")
def indicator_signals(ctx, i):
    if not ctx.ok(i) or i < 120:
        return []
    out = []
    c, o, h, l = ctx.c, ctx.o, ctx.h, ctx.l
    # RSI leaves oversold / overbought
    r0, r1 = ctx.rsi[i - 1], ctx.rsi[i]
    if _num(r0, r1):
        if r0 < RSI_LOW <= r1:
            out.append(("RSI leaves oversold (30)", "bullish", f"RSI {r1:.1f}"))
        if r0 > RSI_HIGH >= r1:
            out.append(("RSI leaves overbought (70)", "bearish", f"RSI {r1:.1f}"))
    # MACD line crosses signal line / zero line
    m0, m1, s0, s1 = ctx.macd[i - 1], ctx.macd[i], ctx.macd_sig[i - 1], ctx.macd_sig[i]
    if _num(m0, m1, s0, s1):
        if m0 <= s0 and m1 > s1:
            out.append(("MACD Bullish Cross (" + ("below" if m1 < 0 else "above") + " zero)", "bullish", ""))
        if m0 >= s0 and m1 < s1:
            out.append(("MACD Bearish Cross (" + ("below" if m1 < 0 else "above") + " zero)", "bearish", ""))
        if m0 <= 0 < m1:
            out.append(("MACD crosses above zero", "bullish", ""))
        if m0 >= 0 > m1:
            out.append(("MACD crosses below zero", "bearish", ""))
    # EMA 50 / 200 cross
    e50a, e50b, e200a, e200b = ctx.ema50[i - 1], ctx.ema50[i], ctx.ema200[i - 1], ctx.ema200[i]
    if _num(e50a, e50b, e200a, e200b):
        if e50a <= e200a and e50b > e200b:
            out.append(("Golden Cross (EMA 50/200)", "bullish", ""))
        if e50a >= e200a and e50b < e200b:
            out.append(("Death Cross (EMA 50/200)", "bearish", ""))
    # ADX crosses 25
    a0, a1 = ctx.adx[i - 1], ctx.adx[i]
    if _num(a0, a1, ctx.pdi[i], ctx.mdi[i]) and a0 < ADX_LEVEL <= a1:
        out.append(("ADX crosses above 25 (trend starts)", "bullish" if ctx.pdi[i] > ctx.mdi[i] else "bearish",
                    f"+DI {ctx.pdi[i]:.1f} / -DI {ctx.mdi[i]:.1f}"))
    # Stochastic cross in the extreme zones
    k0, k1, d0, d1 = ctx.stk[i - 1], ctx.stk[i], ctx.std[i - 1], ctx.std[i]
    if _num(k0, k1, d0, d1):
        if k0 <= d0 and k1 > d1 and k1 < STO_LOW + 10 and d1 < STO_LOW + 10 and min(k0, d0) < STO_LOW:
            out.append(("Stochastic Bullish Cross (oversold)", "bullish", ""))
        if k0 >= d0 and k1 < d1 and k1 > STO_HIGH - 10 and d1 > STO_HIGH - 10 and max(k0, d0) > STO_HIGH:
            out.append(("Stochastic Bearish Cross (overbought)", "bearish", ""))
    # Bollinger: squeeze breakout and band rejection
    bu0, bu1, bl0, bl1, bm0 = ctx.bb_up[i - 1], ctx.bb_up[i], ctx.bb_lo[i - 1], ctx.bb_lo[i], ctx.bb_mid[i - 1]
    if _num(bu0, bu1, bl0, bl1, bm0) and bm0 > 0:
        bw = [(ctx.bb_up[k] - ctx.bb_lo[k]) / ctx.bb_mid[k] for k in range(i - 100, i)]
        squeeze = bw[-1] <= np.percentile(bw, SQUEEZE_PCT)
        if squeeze and c[i] > bu1 and c[i - 1] <= bu0:
            out.append(("Bollinger Squeeze Breakout (up)", "bullish", ""))
        if squeeze and c[i] < bl1 and c[i - 1] >= bl0:
            out.append(("Bollinger Squeeze Breakout (down)", "bearish", ""))
        if l[i] < bl1 and c[i] > bl1 and c[i] > o[i]:
            out.append(("Lower Bollinger Band Rejection", "bullish", ""))
        if h[i] > bu1 and c[i] < bu1 and c[i] < o[i]:
            out.append(("Upper Bollinger Band Rejection", "bearish", ""))
    # Volume spike with a 20-candle breakout
    vs = ctx.vsma[i - 1]
    if _num(vs) and vs > 0 and ctx.v[i] >= VOL_SPIKE * vs:
        if c[i] > max(h[i - VOL_BREAKOUT_BARS:i]):
            out.append(("Volume Breakout (up)", "bullish", f"volume {ctx.v[i] / vs:.1f}x average"))
        elif c[i] < min(l[i - VOL_BREAKOUT_BARS:i]):
            out.append(("Volume Breakout (down)", "bearish", f"volume {ctx.v[i] / vs:.1f}x average"))
    return out


def _short(x):
    """Readable number for MACD histogram and OBV (sizes differ a lot between pairs)."""
    a = abs(x)
    for lim, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= lim:
            return f"{x / lim:.2f}{suf}"
    return f"{x:.4g}"


def _whole(x):
    return f"{x:.0f}"


# name shown, Ctx array, number format.  Each one is checked for regular and hidden divergence.
DIV_INDICATORS = (
    ("RSI", "rsi", _whole),
    ("MACD", "macd_hist", _short),          # MACD 12/26/9 histogram
    ("Stochastic", "stk", _whole),          # %K 14
    ("OBV", "obv", _short),
    ("MFI", "mfi", _whole),                 # 14
    ("CCI", "cci", _whole),                 # 20
)


@detector("Indicators", "chart")
def divergence(ctx, i):
    """Fires on the candle where the second swing of the divergence is confirmed.

    Two swings of the same kind, DIV_MIN to DIV_MAX candles apart (chart zigzag):
      regular bullish: price lower low,  indicator higher low   (reversal)
      regular bearish: price higher high, indicator lower high  (reversal)
      hidden  bullish: price higher low, indicator lower low    (continuation)
      hidden  bearish: price lower high, indicator higher high  (continuation)
    """
    if not ctx.ok(i):
        return []
    ss = ctx.sw_chart
    n = ss.n_upto(i)
    if n < 3 or ss.conf[n - 1] != i:
        return []
    kind, idx2, p2 = ss.kind[n - 1], ss.idx[n - 1], ss.price[n - 1]
    prev = ss.last(i - 1, 3, kind)            # earlier swings of the same kind
    if not prev:
        return []
    _, idx1, p1 = prev[-1]
    if not (DIV_MIN <= idx2 - idx1 <= DIV_MAX):
        return []
    out = []
    for label, attr, fmt in DIV_INDICATORS:
        arr = getattr(ctx, attr)
        r1, r2 = arr[idx1], arr[idx2]
        if not _num(r1, r2):
            continue
        hidden = None
        if kind == 'L':
            if p2 < p1 and r2 > r1:
                hidden = False
            elif p2 > p1 and r2 < r1:
                hidden = True
            side = "Bullish"
        else:
            if p2 > p1 and r2 < r1:
                hidden = False
            elif p2 < p1 and r2 > r1:
                hidden = True
            side = "Bearish"
        if hidden is None:
            continue
        name = f"{side} {'Hidden ' if hidden else ''}{label} Divergence"
        detail = (f"price {p1:.2f}->{p2:.2f}, {label} {fmt(r1)}->{fmt(r2)}, "
                  f"{'continuation' if hidden else 'reversal'}")
        out.append((name, side.lower(), detail))
    return out


@detector("Heikin Ashi", "candle")
def heikin_ashi(ctx, i):
    if not ctx.ok(i) or i < 60:      # HA is recursive: let it settle first
        return []
    ho, hh, hl, hc = ctx.ha_o, ctx.ha_h, ctx.ha_l, ctx.ha_c
    green = [hc[k] > ho[k] for k in range(i - 3, i + 1)]
    red = [hc[k] < ho[k] for k in range(i - 3, i + 1)]
    out = []
    # colour flip after three candles of the other colour
    if green[3] and all(red[:3]):
        out.append(("HA Bullish Flip (3 red then green)", "bullish", ""))
    if red[3] and all(green[:3]):
        out.append(("HA Bearish Flip (3 green then red)", "bearish", ""))
    # three strong candles in a row: no wick on the trend side
    def nowick_up(k):
        return hc[k] > ho[k] and (ho[k] - hl[k]) <= 0.05 * (hh[k] - hl[k] + 1e-12)

    def nowick_dn(k):
        return hc[k] < ho[k] and (hh[k] - ho[k]) <= 0.05 * (hh[k] - hl[k] + 1e-12)
    if all(nowick_up(k) for k in (i - 2, i - 1, i)) and not all(nowick_up(k) for k in (i - 3, i - 2, i - 1)):
        out.append(("HA Strong Uptrend (3 candles, no lower wick)", "bullish", ""))
    if all(nowick_dn(k) for k in (i - 2, i - 1, i)) and not all(nowick_dn(k) for k in (i - 3, i - 2, i - 1)):
        out.append(("HA Strong Downtrend (3 candles, no upper wick)", "bearish", ""))
    # indecision candle after a run of one colour
    rng = hh[i] - hl[i]
    if rng > 0 and abs(hc[i] - ho[i]) <= 0.25 * rng and (hh[i] - max(ho[i], hc[i])) > 0 and (min(ho[i], hc[i]) - hl[i]) > 0:
        if all(g for g in (hc[k] > ho[k] for k in (i - 3, i - 2, i - 1))):
            out.append(("HA Indecision after uptrend", "neutral", ""))
        if all(g for g in (hc[k] < ho[k] for k in (i - 3, i - 2, i - 1))):
            out.append(("HA Indecision after downtrend", "neutral", ""))
    return out
