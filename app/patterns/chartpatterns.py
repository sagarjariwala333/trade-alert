"""Classic chart patterns, built on the chart zigzag (2.5 ATR swings).

A pattern is COMPLETE on the candle that closes through its neckline /
boundary for the first time. Only swings confirmed before that candle are used.
"""
from . import detector, lookback, tgt
from ..engine import line_at, fit_line

PEAK_TOL_ATR = 1.0       # two peaks / troughs this close (ATR) count as equal
SHOULDER_TOL_ATR = 1.5   # shoulders within this (ATR)
HEAD_MARGIN_ATR = 0.5    # head higher than both shoulders by at least this (ATR)
MIN_GAP = 5              # candles between equal peaks
MAX_AGE = 30             # breakout must come within this many candles of the last swing
FLAT_ATR = 1.0           # a line that drifts less than this (ATR) over the pattern is flat
CONVERGE = 0.75          # width at the end / width at the start below this = converging
PARALLEL_MAX = 1.25      # up to this = parallel
MIN_SPAN = 15            # candles a triangle / wedge / channel must span
POLE_ATR = 4.0           # flag pole at least this many ATR
POLE_MAX_BARS = 15      # the pole move must happen within this many candles
FLAG_MIN, FLAG_MAX = 5, 25
FLAG_RETRACE = 0.5


def _swings(ctx, i):
    first = i - lookback("chart") + 1
    return ctx.sw_chart.window(i - 1, first)


# ---------------------------------------------------------------- double / triple
@detector("Chart Pattern", "chart")
def double_triple(ctx, i):
    if not ctx.ok(i) or i < 5:
        return []
    sw = _swings(ctx, i)
    if len(sw) < 3:
        return []
    a, tol = ctx.atr[i], PEAK_TOL_ATR * ctx.atr[i]
    c, h, l = ctx.c, ctx.h, ctx.l
    out = []
    # triple first (5 swings), then double (3 swings)
    for j in range(len(sw) - 5, max(len(sw) - 8, -1), -1):
        if j < 0:
            continue
        s = sw[j:j + 5]
        if len(s) < 5 or i - s[4][1] > MAX_AGE or s[4][1] - s[0][1] < 3 * MIN_GAP:
            continue
        if s[0][0] == 'H':
            peaks, troughs = [s[0][2], s[2][2], s[4][2]], [s[1][2], s[3][2]]
            if max(peaks) - min(peaks) <= tol:
                neck = min(troughs)
                if c[i] < neck <= c[i - 1] and min(c[s[4][1] + 1:i] or [neck]) >= neck \
                        and max(h[s[4][1] + 1:i] or [0]) <= max(peaks) + tol:
                    out.append(("Triple Top", "bearish", f"neckline {neck:.2f}, reversal",
                                tgt(neck, max(peaks) - neck, False)))
        else:
            troughs, peaks = [s[0][2], s[2][2], s[4][2]], [s[1][2], s[3][2]]
            if max(troughs) - min(troughs) <= tol:
                neck = max(peaks)
                if c[i] > neck >= c[i - 1] and max(c[s[4][1] + 1:i] or [neck]) <= neck \
                        and min(l[s[4][1] + 1:i] or [1e18]) >= min(troughs) - tol:
                    out.append(("Triple Bottom", "bullish", f"neckline {neck:.2f}, reversal",
                                tgt(neck, neck - min(troughs), True)))
    for j in range(len(sw) - 3, max(len(sw) - 6, -1), -1):
        if j < 0:
            continue
        s = sw[j:j + 3]
        if len(s) < 3 or i - s[2][1] > MAX_AGE or s[2][1] - s[0][1] < MIN_GAP:
            continue
        if s[0][0] == 'H':
            if abs(s[0][2] - s[2][2]) <= tol:
                neck = s[1][2]
                if c[i] < neck <= c[i - 1] and min(c[s[2][1] + 1:i] or [neck]) >= neck \
                        and max(h[s[2][1] + 1:i] or [0]) <= max(s[0][2], s[2][2]) + tol:
                    out.append(("Double Top", "bearish", f"neckline {neck:.2f}, reversal",
                                tgt(neck, max(s[0][2], s[2][2]) - neck, False)))
        else:
            if abs(s[0][2] - s[2][2]) <= tol:
                neck = s[1][2]
                if c[i] > neck >= c[i - 1] and max(c[s[2][1] + 1:i] or [neck]) <= neck \
                        and min(l[s[2][1] + 1:i] or [1e18]) >= min(s[0][2], s[2][2]) - tol:
                    out.append(("Double Bottom", "bullish", f"neckline {neck:.2f}, reversal",
                                tgt(neck, neck - min(s[0][2], s[2][2]), True)))
    # a triple is also a double on its last 3 swings: keep the more specific name
    names = {r[0] for r in out}
    if "Triple Top" in names:
        out = [r for r in out if r[0] != "Double Top"]
    if "Triple Bottom" in names:
        out = [r for r in out if r[0] != "Double Bottom"]
    return _dedupe(out)


def _dedupe(rows):
    seen, out = set(), []
    for r in rows:
        if r[0] not in seen:
            seen.add(r[0])
            out.append(r)
    return out


# ---------------------------------------------------------------- head and shoulders
@detector("Chart Pattern", "chart")
def head_shoulders(ctx, i):
    if not ctx.ok(i) or i < 5:
        return []
    sw = _swings(ctx, i)
    if len(sw) < 5:
        return []
    a = ctx.atr[i]
    c = ctx.c
    out = []
    for j in range(len(sw) - 5, max(len(sw) - 8, -1), -1):
        if j < 0:
            continue
        s = sw[j:j + 5]
        if len(s) < 5 or i - s[4][1] > MAX_AGE:
            continue
        p = [x[2] for x in s]
        if s[0][0] == 'H':      # LS, trough, head, trough, RS
            ok = p[2] >= max(p[0], p[4]) + HEAD_MARGIN_ATR * a and abs(p[0] - p[4]) <= SHOULDER_TOL_ATR * a
            if ok:
                n1, n2 = (s[1][1], p[1]), (s[3][1], p[3])
                nl = line_at(n1, n2, i)
                if c[i] < nl and c[i - 1] >= line_at(n1, n2, i - 1) \
                        and all(c[k] >= line_at(n1, n2, k) for k in range(s[4][1] + 1, i)):
                    head_nl = line_at(n1, n2, s[2][1])         # neckline under the head
                    out.append(("Head and Shoulders", "bearish", f"neckline {nl:.2f}, reversal",
                                tgt(nl, p[2] - head_nl, False)))
        else:                    # inverse: LS low, peak, head low, peak, RS low
            ok = p[2] <= min(p[0], p[4]) - HEAD_MARGIN_ATR * a and abs(p[0] - p[4]) <= SHOULDER_TOL_ATR * a
            if ok:
                n1, n2 = (s[1][1], p[1]), (s[3][1], p[3])
                nl = line_at(n1, n2, i)
                if c[i] > nl and c[i - 1] <= line_at(n1, n2, i - 1) \
                        and all(c[k] <= line_at(n1, n2, k) for k in range(s[4][1] + 1, i)):
                    head_nl = line_at(n1, n2, s[2][1])
                    out.append(("Inverse Head and Shoulders", "bullish", f"neckline {nl:.2f}, reversal",
                                tgt(nl, head_nl - p[2], True)))
    return _dedupe(out)


# ---------------------------------------------------------------- triangles, wedges, channels, rectangle
def _classify(slope_h, slope_l, span, a, width_ratio):
    flat_h = abs(slope_h) * span <= FLAT_ATR * a
    flat_l = abs(slope_l) * span <= FLAT_ATR * a
    if flat_h and flat_l:
        return "Rectangle", "continuation"
    if width_ratio < CONVERGE:
        if flat_h and slope_l > 0:
            return "Ascending Triangle", "continuation"
        if flat_l and slope_h < 0:
            return "Descending Triangle", "continuation"
        if slope_h < 0 < slope_l:
            return "Symmetrical Triangle", "continuation"
        if slope_h > 0 and slope_l > 0:
            return "Rising Wedge", "reversal"
        if slope_h < 0 and slope_l < 0:
            return "Falling Wedge", "reversal"
        return None, None
    if width_ratio <= PARALLEL_MAX:
        if slope_h > 0 and slope_l > 0 and not flat_h and not flat_l:
            return "Rising Channel", "continuation"
        if slope_h < 0 and slope_l < 0 and not flat_h and not flat_l:
            return "Falling Channel", "continuation"
    return None, None


def _converge_target(kind, up, w0, w1, up_line, lo_line, highs, lows):
    """Triangles / rectangle: widest height. Channel: width. Wedge: back to where the wedge started
    (only in its textbook direction: rising wedge down, falling wedge up)."""
    base = up_line if up else lo_line
    if kind in ("Rising Wedge", "Falling Wedge"):
        if kind == "Rising Wedge" and not up:
            tp = lows[0][1]
            return [("target", tp)] if tp < base else None
        if kind == "Falling Wedge" and up:
            tp = highs[0][1]
            return [("target", tp)] if tp > base else None
        return None
    if kind in ("Rising Channel", "Falling Channel"):
        return tgt(base, up_line - lo_line, up)
    return tgt(base, max(w0, w1), up)


@detector("Chart Pattern", "chart")
def converging_patterns(ctx, i):
    """Triangles, wedges, channels and rectangles from the last 4 or 6 swings."""
    if not ctx.ok(i) or i < 10:
        return []
    sw = _swings(ctx, i)
    a = ctx.atr[i]
    c = ctx.c
    out = []
    for m in (6, 4):
        if len(sw) < m:
            continue
        s = sw[-m:]
        if i - s[-1][1] > MAX_AGE:
            continue
        highs = [(x[1], x[2]) for x in s if x[0] == 'H']
        lows = [(x[1], x[2]) for x in s if x[0] == 'L']
        if len(highs) < 2 or len(lows) < 2:
            continue
        x0, x1 = min(highs[0][0], lows[0][0]), max(highs[-1][0], lows[-1][0])
        span = x1 - x0
        if span < MIN_SPAN:
            continue
        sh, ih = fit_line(highs)
        sl, il = fit_line(lows)
        w0 = (sh * x0 + ih) - (sl * x0 + il)
        w1 = (sh * x1 + ih) - (sl * x1 + il)
        if w0 <= 0 or w1 <= 0:
            continue
        kind, role = _classify(sh, sl, span, a, w1 / w0)
        if not kind:
            continue
        up_line, lo_line = sh * i + ih, sl * i + il
        if up_line <= lo_line:
            continue                                             # past the apex
        # no earlier close outside the lines since the pattern's last swing
        if any(c[k] > sh * k + ih or c[k] < sl * k + il for k in range(x1 + 1, i)):
            continue
        if c[i] > up_line and c[i - 1] <= sh * (i - 1) + ih:
            out.append((f"{kind} Breakout (up)", "bullish", f"line {up_line:.2f}, {role}",
                        _converge_target(kind, True, w0, w1, up_line, lo_line, highs, lows)))
        elif c[i] < lo_line and c[i - 1] >= sl * (i - 1) + il:
            out.append((f"{kind} Breakout (down)", "bearish", f"line {lo_line:.2f}, {role}",
                        _converge_target(kind, False, w0, w1, up_line, lo_line, highs, lows)))
    return _dedupe(out)


# ---------------------------------------------------------------- flags and pennants
@detector("Chart Pattern", "chart")
def flags(ctx, i):
    """Pole = a move of at least 4 ATR into a swing within 15 candles, then 5-25 candles of
    consolidation that retraces at most half the pole; complete on the close beyond the
    consolidation line (the line through the lower highs / higher lows after the pole)."""
    if not ctx.ok(i) or i < 10:
        return []
    sw = _swings(ctx, i)
    if len(sw) < 2:
        return []
    c, h, l = ctx.c, ctx.h, ctx.l
    out = []
    for j in range(len(sw) - 1, max(len(sw) - 5, -1), -1):
        if j < 0:
            continue
        kind, pidx, pprice = sw[j]
        rest = sw[j + 1:]
        cons = i - pidx
        if cons < FLAG_MIN or cons > FLAG_MAX or pidx < POLE_MAX_BARS:
            continue
        a_p = ctx.atr[pidx]
        if a_p != a_p:
            continue
        if kind == 'H':
            start = min(l[pidx - POLE_MAX_BARS:pidx])
            pole = pprice - start
            if pole < POLE_ATR * a_p:
                continue
            if min(l[pidx + 1:i] or [1e18]) < pprice - FLAG_RETRACE * pole:
                continue
            hs = [(pidx, pprice)] + [(x[1], x[2]) for x in rest if x[0] == 'H' and x[2] <= pprice]
            if len(hs) < 2 or hs[-1][0] - hs[0][0] < 3:
                continue
            sl_, il_ = fit_line(hs)
            if sl_ >= 0:
                continue                                  # flag top must slope down
            line, prev_line = sl_ * i + il_, sl_ * (i - 1) + il_
            if c[i] > line and c[i - 1] <= prev_line \
                    and all(c[k] <= sl_ * k + il_ for k in range(pidx + 1, i)):
                lows = [(x[1], x[2]) for x in rest if x[0] == 'L']
                pennant = len(lows) >= 2 and lows[-1][1] > lows[0][1]
                out.append((f"Bull {'Pennant' if pennant else 'Flag'} Breakout", "bullish",
                            f"line {line:.2f}, continuation", tgt(line, pole, True)))
        else:
            start = max(h[pidx - POLE_MAX_BARS:pidx])
            pole = start - pprice
            if pole < POLE_ATR * a_p:
                continue
            if max(h[pidx + 1:i] or [0]) > pprice + FLAG_RETRACE * pole:
                continue
            ls = [(pidx, pprice)] + [(x[1], x[2]) for x in rest if x[0] == 'L' and x[2] >= pprice]
            if len(ls) < 2 or ls[-1][0] - ls[0][0] < 3:
                continue
            sl_, il_ = fit_line(ls)
            if sl_ <= 0:
                continue                                  # bear flag bottom must slope up
            line, prev_line = sl_ * i + il_, sl_ * (i - 1) + il_
            if c[i] < line and c[i - 1] >= prev_line \
                    and all(c[k] >= sl_ * k + il_ for k in range(pidx + 1, i)):
                highs = [(x[1], x[2]) for x in rest if x[0] == 'H']
                pennant = len(highs) >= 2 and highs[-1][1] < highs[0][1]
                out.append((f"Bear {'Pennant' if pennant else 'Flag'} Breakout", "bearish",
                            f"line {line:.2f}, continuation", tgt(line, pole, False)))
    return _dedupe(out)
