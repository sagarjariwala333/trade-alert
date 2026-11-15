"""More chart shapes and harmonic patterns.

Chart Pattern : Broadening Top / Bottom breakout, Diamond Top / Bottom breakout
Harmonic      : Cypher, 5-0, Three Drives
Chart patterns complete on the first close through a boundary. Harmonic patterns complete on the
candle where their last swing is CONFIRMED (same rule as the other harmonics). Candles 0..i only.
"""
from . import detector, lookback, tgt
from .chartpatterns import MAX_AGE, MIN_SPAN, _dedupe, _swings
from .bigpatterns import HARM_TOL, _in, _near, _recent, _retrace_targets

BROAD_MARGIN_ATR = 0.5      # each new high (low) must beat the one before by this much (ATR)
DIAMOND_MARGIN_ATR = 0.5    # the middle swings must stick out of their neighbours by this much (ATR)
DIAMOND_MIN_SPAN = 20

CYPHER_B = (0.382, 0.618)     # AB as a share of XA
CYPHER_C = (1.272, 1.414)     # XC as a share of XA
CYPHER_D = 0.786              # CD as a share of XC
FIVE0_B = (1.13, 1.618)       # AB as a share of XA (B goes beyond X)
FIVE0_C = (1.618, 2.24)       # BC as a share of AB
FIVE0_D = 0.5                 # CD as a share of BC
DRIVE_RETRACE = (0.5, 0.786)  # each pullback as a share of the drive before it
DRIVE_EXTEND = (1.13, 1.618)  # each drive as a share of the pullback before it


# ---------------------------------------------------------------- broadening
@detector("Chart Pattern", "chart")
def broadening(ctx, i):
    """Broadening top: after an up trend, high-low-high-low-high with every high higher and the lows lower;
    complete on the first close below the last low. Broadening bottom is the mirror image."""
    if not ctx.ok(i) or i < 10:
        return []
    sw = _swings(ctx, i)
    if len(sw) < 5:
        return []
    s = sw[-5:]
    if i - s[-1][1] > MAX_AGE or s[-1][1] - s[0][1] < MIN_SPAN:
        return []
    a, c = ctx.atr[i], ctx.c
    mg = BROAD_MARGIN_ATR * a
    tr = ctx.trend_before(s[0][1])
    k, p = [x[0] for x in s], [x[2] for x in s]
    last = s[-1][1]
    if k == list("HLHLH") and tr == 1:
        if p[2] > p[0] + mg and p[4] > p[2] + mg and p[3] < p[1] - mg:
            lvl = p[3]
            if c[i] < lvl <= c[i - 1] and all(c[j] >= lvl for j in range(last + 1, i)):
                return [("Broadening Top Breakout (down)", "bearish", f"level {lvl:.2f}, reversal")]
    elif k == list("LHLHL") and tr == -1:
        if p[2] < p[0] - mg and p[4] < p[2] - mg and p[3] > p[1] + mg:
            lvl = p[3]
            if c[i] > lvl >= c[i - 1] and all(c[j] <= lvl for j in range(last + 1, i)):
                return [("Broadening Bottom Breakout (up)", "bullish", f"level {lvl:.2f}, reversal")]
    return []


# ---------------------------------------------------------------- diamond
@detector("Chart Pattern", "chart")
def diamond(ctx, i):
    """Six swings: the middle high is the highest and the middle low the lowest (widening, then narrowing).
    After an up trend it is a diamond top (breaks down through the rising lower line, low 2 -> low 3);
    after a down trend a diamond bottom (breaks up through the falling upper line, high 2 -> high 3).
    The six swings may end on the last swing or on the one before it (a small bounce before the break)."""
    if not ctx.ok(i) or i < 10:
        return []
    sw = _swings(ctx, i)
    out = []
    for e in (0, 1):
        end = len(sw) - e
        if end < 6:
            break
        s = sw[end - 6:end]
        if i - s[-1][1] > MAX_AGE or s[-1][1] - s[0][1] < DIAMOND_MIN_SPAN:
            continue
        highs = [(x[1], x[2]) for x in s if x[0] == 'H']
        lows = [(x[1], x[2]) for x in s if x[0] == 'L']
        if len(highs) != 3 or len(lows) != 3:
            continue
        a, c = ctx.atr[i], ctx.c
        mg = DIAMOND_MARGIN_ATR * a
        (_, h1), (ih2, h2), (ih3, h3) = highs
        (_, l1), (il2, l2), (il3, l3) = lows
        if not (h2 > h1 + mg and h2 > h3 + mg and l2 < l1 - mg and l2 < l3 - mg):
            continue
        tr = ctx.trend_before(s[0][1])
        height = h2 - l2
        up_slope, lo_slope = (h3 - h2) / (ih3 - ih2), (l3 - l2) / (il3 - il2)
        up_line = lambda k: h3 + up_slope * (k - ih3)       # noqa: E731
        lo_line = lambda k: l3 + lo_slope * (k - il3)       # noqa: E731
        if lo_line(i) >= up_line(i):
            continue                                        # past the point where the lines meet
        last = s[-1][1]
        if tr == 1 and c[i] < lo_line(i) and c[i - 1] >= lo_line(i - 1) and \
                all(c[k] >= lo_line(k) for k in range(last + 1, i)):
            out.append(("Diamond Top Breakout (down)", "bearish", f"line {lo_line(i):.2f}, reversal",
                        tgt(lo_line(i), height, False)))
        elif tr == -1 and c[i] > up_line(i) and c[i - 1] <= up_line(i - 1) and \
                all(c[k] <= up_line(k) for k in range(last + 1, i)):
            out.append(("Diamond Bottom Breakout (up)", "bullish", f"line {up_line(i):.2f}, reversal",
                        tgt(up_line(i), height, True)))
    return _dedupe(out)


# ---------------------------------------------------------------- harmonic: Cypher, 5-0, Three Drives
def _swing_window(ctx, i, m):
    if not ctx.ok(i):
        return None
    ss = ctx.sw_chart
    n = ss.n_upto(i)
    if n < m or ss.conf[n - 1] != i:
        return None
    s = _recent(ss, i, m, i - lookback("big") + 1)
    return s or None


@detector("Harmonic", "big")
def xabcd_extra(ctx, i):
    s = _swing_window(ctx, i, 5)
    if not s:
        return []
    X, A, B, C, D = (x[2] for x in s)
    bullish = s[0][0] == 'L'
    sg = 1 if bullish else -1                      # mirror a bearish pattern into a bullish one
    X, A, B, C, D = (sg * v for v in (X, A, B, C, D))
    xa = A - X                                      # swings alternate, so this is always above zero
    out = []
    # Cypher: B pulls back .382-.618 of XA, C goes 1.272-1.414 of XA past X, D sits at .786 of XC
    if B > X and B < A and D < C and D > X:
        rB, rC, rD = (A - B) / xa, (C - X) / xa, (C - D) / (C - X)
        if _in(rB, *CYPHER_B) and _in(rC, *CYPHER_C) and _near(rD, CYPHER_D):
            out.append((f"{'Bullish' if bullish else 'Bearish'} Cypher", "bullish" if bullish else "bearish",
                        f"D {sg * D:.2f}, reversal", _retrace_targets(sg * A, sg * D)))
    # 5-0: B goes 1.13-1.618 of XA beyond X, BC is 1.618-2.24 of AB, D is half of BC
    ab = A - B
    if B < X and ab > 0 and D > B and D < C:
        rB, rC, rD = ab / xa, (C - B) / ab, (C - D) / (C - B)
        if _in(rB, *FIVE0_B) and _in(rC, *FIVE0_C) and _near(rD, FIVE0_D):
            out.append((f"{'Bullish' if bullish else 'Bearish'} 5-0", "bullish" if bullish else "bearish",
                        f"D {sg * D:.2f}, trades the BC leg", _retrace_targets(sg * C, sg * D)))
    return out


@detector("Harmonic", "big")
def three_drives(ctx, i):
    s = _swing_window(ctx, i, 6)
    if not s:
        return []
    bullish = s[0][0] == 'H'                       # bullish: high, low, high, low, high, low
    sg = -1 if bullish else 1
    P0, D1, C1, D2, C2, D3 = (sg * x[2] for x in s)            # mirrored so that the pattern is a top
    # top: low P0, high D1, low C1, higher high D2, low C2, higher high D3
    # swings alternate, so every drive and pullback below has a size above zero
    ret1 = (D1 - C1) / (D1 - P0)
    ext2 = (D2 - C1) / (D1 - C1)
    ret2 = (D2 - C2) / (D2 - C1)
    ext3 = (D3 - C2) / (D2 - C2)
    if _in(ret1, *DRIVE_RETRACE) and _in(ext2, *DRIVE_EXTEND) and _in(ret2, *DRIVE_RETRACE) and _in(ext3, *DRIVE_EXTEND):
        last = s[5][2]
        return [(f"{'Bullish' if bullish else 'Bearish'} Three Drives", "bullish" if bullish else "bearish",
                 f"third drive {last:.2f}, reversal", _retrace_targets(s[4][2], last))]
    return []
