"""Big patterns (300 candle lookback): rounding bottom/top, cup and handle,
Elliott 5-wave impulse and ABC correction, harmonic patterns.

Rounding / cup patterns (and the inverted cup and handle) complete on the first close through the left rim.
Elliott and harmonic patterns complete on the candle where their last swing
is CONFIRMED (the turn is only known then), so they always arrive a few
candles after the real turning point.
"""
import numpy as np

from . import detector, lookback, tgt

# ---- rounding bottom / top / cup and handle
ROUND_WINDOWS = (300, 200, 120, 60)
ROUND_MIN_SPAN = 40
ROUND_DEPTH_ATR = 5.0
ROUND_R2 = 0.8
ROUND_BOTTOM_POS = (0.3, 0.7)     # lowest point must sit in the middle part of the span
HANDLE_MIN_BARS, HANDLE_MAX_BARS = 5, 25
HANDLE_DEPTH = (0.1, 0.5)         # handle pullback as a share of the cup depth

# ---- harmonic
HARM_TOL = 0.05                   # relative tolerance on a target ratio


def _r2_quadratic(y):
    x = np.arange(len(y), dtype=float)
    coef = np.polyfit(x, y, 2)
    fit = np.polyval(coef, x)
    ss_res = float(((y - fit) ** 2).sum())
    ss_tot = float(((y - y.mean()) ** 2).sum())
    return coef[0], (1 - ss_res / ss_tot) if ss_tot > 0 else 0.0


@detector("Big Pattern", "big")
def rounding_cup(ctx, i):
    if not ctx.ok(i) or i < 70:
        return []
    c = ctx.np_c
    a = ctx.atr[i]
    out = []
    seen = set()
    for W in ROUND_WINDOWS:
        if i - W < 0:
            continue
        win = c[i - W:i]
        # bottom side: breakout above the highest close of the window
        for side in ("bottom", "top"):
            if side == "bottom":
                rim_pos = int(np.argmax(win))
                rim = float(win[rim_pos])
                if not (c[i] > rim >= c[i - 1]):
                    continue
                seg = win[rim_pos:]
                ext_pos = int(np.argmin(seg))
                ext = float(seg[ext_pos])
                depth = rim - ext
            else:
                rim_pos = int(np.argmin(win))
                rim = float(win[rim_pos])
                if not (c[i] < rim <= c[i - 1]):
                    continue
                seg = win[rim_pos:]
                ext_pos = int(np.argmax(seg))
                ext = float(seg[ext_pos])
                depth = ext - rim
            span = len(seg)
            if span < ROUND_MIN_SPAN or depth < ROUND_DEPTH_ATR * a:
                continue
            if not (ROUND_BOTTOM_POS[0] * span <= ext_pos <= ROUND_BOTTOM_POS[1] * span):
                continue
            curv, r2 = _r2_quadratic(seg)
            if r2 < ROUND_R2 or (curv <= 0 if side == "bottom" else curv >= 0):
                continue
            if side == "bottom":
                # handle: right-rim high in the last 40 candles, then a shallow pullback
                tail = c[max(i - 40, i - W + rim_pos + ext_pos):i]
                handle = False
                if len(tail) > HANDLE_MIN_BARS:
                    rr = int(np.argmax(tail))
                    bars_after = len(tail) - rr
                    pull = float(tail[rr] - tail[rr:].min())
                    handle = (HANDLE_MIN_BARS <= bars_after <= HANDLE_MAX_BARS
                              and HANDLE_DEPTH[0] * depth <= pull <= HANDLE_DEPTH[1] * depth
                              and tail[rr] >= rim - 1.0 * a)
                name = "Cup and Handle" if handle else "Rounding Bottom"
                if name not in seen:
                    seen.add(name)
                    out.append((name, "bullish", f"rim {rim:.2f}, {W}-candle window, reversal",
                                tgt(rim, depth, True)))
            else:
                # handle (mirror of the cup): right-rim low in the last 40 candles, then a shallow bounce
                tail = c[max(i - 40, i - W + rim_pos + ext_pos):i]
                handle = False
                if len(tail) > HANDLE_MIN_BARS:
                    rr = int(np.argmin(tail))
                    bars_after = len(tail) - rr
                    bounce = float(tail[rr:].max() - tail[rr])
                    handle = (HANDLE_MIN_BARS <= bars_after <= HANDLE_MAX_BARS
                              and HANDLE_DEPTH[0] * depth <= bounce <= HANDLE_DEPTH[1] * depth
                              and tail[rr] <= rim + 1.0 * a)
                name = "Inverted Cup and Handle" if handle else "Rounding Top"
                if name not in seen:
                    seen.add(name)
                    out.append((name, "bearish", f"rim {rim:.2f}, {W}-candle window, reversal",
                                tgt(rim, depth, False)))
        if out:
            break
    return out


# ---------------------------------------------------------------- Elliott
def _recent(ss, i, m, first):
    sw = ss.window(i, first)
    return sw[-m:] if len(sw) >= m else []


@detector("Elliott Waves", "big")
def elliott(ctx, i):
    if not ctx.ok(i):
        return []
    ss = ctx.sw_big
    n = ss.n_upto(i)
    if n < 4 or ss.conf[n - 1] != i:          # only on the candle a swing is confirmed
        return []
    first = i - lookback("big") + 1
    out = []
    s = _recent(ss, i, 6, first)
    if s:
        p = [x[2] for x in s]
        if s[0][0] == 'L':                      # up impulse: L H L H L H
            w1, w3, w5 = p[1] - p[0], p[3] - p[2], p[5] - p[4]
            if p[2] > p[0] and p[3] > p[1] and p[4] > p[1] and p[5] > p[3] and w3 >= min(w1, w5) \
                    and w1 > 0 and w5 > 0:
                out.append(("Elliott 5-Wave Impulse Complete (up)", "bearish", "correction expected"))
        else:                                   # down impulse: H L H L H L
            w1, w3, w5 = p[0] - p[1], p[2] - p[3], p[4] - p[5]
            if p[2] < p[0] and p[3] < p[1] and p[4] < p[1] and p[5] < p[3] and w3 >= min(w1, w5) \
                    and w1 > 0 and w5 > 0:
                out.append(("Elliott 5-Wave Impulse Complete (down)", "bullish", "correction expected"))
    s = _recent(ss, i, 4, first)
    if s:
        p = [x[2] for x in s]
        if s[0][0] == 'H':                      # down ABC: H L H L
            A, B, C = p[0] - p[1], p[2] - p[1], p[2] - p[3]
            if A > 0 and 0.382 <= B / A <= 0.886 and p[3] < p[1] and 0.618 <= C / A <= 1.618:
                out.append(("Elliott ABC Correction Complete (down)", "bullish", "trend resume expected"))
        else:                                   # up ABC: L H L H
            A, B, C = p[1] - p[0], p[1] - p[2], p[3] - p[2]
            if A > 0 and 0.382 <= B / A <= 0.886 and p[3] > p[1] and 0.618 <= C / A <= 1.618:
                out.append(("Elliott ABC Correction Complete (up)", "bearish", "trend resume expected"))
    return out


# ---------------------------------------------------------------- Harmonic
def _near(x, target):
    return abs(x - target) <= HARM_TOL * target


def _in(x, lo, hi):
    return lo <= x <= hi


def _retrace_targets(A, D):
    """Common harmonic targets: 38.2% and 61.8% retracement of the A to D leg, back from D."""
    return [("38.2%", D + 0.382 * (A - D)), ("61.8%", D + 0.618 * (A - D))]


def _xabcd(X, A, B, C, D):
    xa = abs(A - X)
    ab, bc, cd = abs(B - A), abs(C - B), abs(D - C)
    if xa == 0 or ab == 0 or bc == 0:
        return []
    rB, rC, rD, rCD = ab / xa, bc / ab, abs(A - D) / xa, cd / bc   # rD = how much of XA price retraced to D
    names = []
    if _near(rB, 0.618) and _in(rC, 0.382, 0.886) and _near(rD, 0.786) and _in(rCD, 1.13, 1.618):
        names.append("Gartley")
    if _in(rB, 0.382, 0.5) and _in(rC, 0.382, 0.886) and _near(rD, 0.886) and _in(rCD, 1.618, 2.618):
        names.append("Bat")
    if _near(rB, 0.786) and _in(rC, 0.382, 0.886) and _near(rD, 1.27) and _in(rCD, 1.618, 2.24):
        names.append("Butterfly")
    if _in(rB, 0.382, 0.618) and _in(rC, 0.382, 0.886) and _near(rD, 1.618) and _in(rCD, 2.24, 3.618):
        names.append("Crab")
    return names


@detector("Harmonic", "big")
def harmonic(ctx, i):
    if not ctx.ok(i):
        return []
    ss = ctx.sw_chart
    n = ss.n_upto(i)
    if n < 4 or ss.conf[n - 1] != i:
        return []
    first = i - lookback("big") + 1
    out = []
    s = _recent(ss, i, 5, first)
    if s:
        X, A, B, C, D = (x[2] for x in s)
        bullish = s[0][0] == 'L'          # X low ... D low
        ok_shape = (A > X and A > C and B < A and B > X and C > B and D < C) if bullish else \
                   (A < X and A < C and B > A and B < X and C < B and D > C)
        if ok_shape:
            for nm in _xabcd(X, A, B, C, D):
                out.append((f"{'Bullish' if bullish else 'Bearish'} {nm}", "bullish" if bullish else "bearish",
                            f"D {D:.2f}, reversal", _retrace_targets(A, D)))
    s = _recent(ss, i, 4, first)
    if s:
        A, B, C, D = (x[2] for x in s)
        up_leg = s[0][0] == 'L'           # A low, B high, C low, D high  -> bearish
        ab, bc, cd = abs(B - A), abs(C - B), abs(D - C)
        if ab > 0 and _in(bc / ab, 0.382, 0.886) and _in(cd / ab, 0.95, 1.05):
            shape = (B > A and C < B and C > A and D > C) if up_leg else (B < A and C > B and C < A and D < C)
            if shape:
                out.append(("Bearish ABCD" if up_leg else "Bullish ABCD", "bearish" if up_leg else "bullish",
                            f"D {D:.2f}, reversal", _retrace_targets(A, D)))
    return out
