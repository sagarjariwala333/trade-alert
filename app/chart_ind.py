"""Indicators on the Chart tab: 52 well-known indicators the person can switch on, with numbers of their own. Show-only.

  overlay  drawn on the price chart: EMA, SMA, WMA, Hull MA, Bollinger Bands, Keltner Channel, Donchian Channel, Supertrend,
           Parabolic SAR, Ichimoku, VWAP, Pivot Points
  panel    drawn in a panel under the chart: RSI, MACD, Stochastic, Stochastic RSI, ADX (+DI / -DI), ATR, CCI, MFI, OBV,
           Williams %R, Awesome Oscillator

An indicator is only DRAWN. It never changes a signal or an alert. The numbers use the same calculations the signals use
(indicators.py, strat_math.py); every value at candle i uses candles up to i only. All numbers are only the DEFAULTS
(the usual textbook ones); the person may change them, inside the smallest and largest value of each.
The same indicator may be put on more than once (for example two EMAs with different lengths).
"""
import json
import math

import numpy as np

from . import indicators as I, plans, strat_math as M
from .strategies import P

OVERLAY, PANEL = "overlay", "panel"
HARD_MAX = 12            # most indicators on one chart, whatever the plan says
MAX_JSON = 6000          # longest list text the server reads

SPECS = {}
ORDER = []


def L(id_, label, v, style="line", tone="a"):
    """One drawn line. style: line, seg (a line that breaks where the value jumps), dots, hist (bars from zero, coloured by sign),
    histrise (bars from zero, coloured by rising / falling). tone: a b c (the indicator's own colours), up, down."""
    return {"id": id_, "label": label, "v": np.asarray(v, float), "style": style, "tone": tone}


def spec(key, name, kind, params, fn, rule=None, fixed=None, levels=None, fill=None):
    """fn(a, p) -> list of lines. a has t o h l c v (numpy arrays). levels(p) -> numbers drawn as guide lines. fixed = (low, high) of a panel.
    fill = list of (line id, line id, mode): mode band (one colour) or cloud (green where the first is higher, red where lower)."""
    SPECS[key] = {"name": name, "kind": kind, "params": params, "fn": fn, "rule": rule, "fixed": fixed, "levels": levels, "fill": fill or []}
    ORDER.append(key)


class A:
    """The candles an indicator is worked out from."""
    def __init__(self, t, o, h, l, c, v):
        self.t, self.o, self.h, self.l, self.c, self.v = (np.asarray(x) for x in (t, o, h, l, c, v))
        self.t = self.t.astype(np.int64)
        self.o, self.h, self.l, self.c, self.v = (np.asarray(x, float) for x in (self.o, self.h, self.l, self.c, self.v))


def _len(d=20, lo=2, hi=500, name="length", label="Length"):
    return P(name, label, d, lo, hi)


def _lohi(lo="low", hi="high", what="low"):
    return lambda p: None if p[lo] < p[hi] else f"{what} level must be below the high level"


def _fs(p):
    return None if p["fast"] < p["slow"] else "fast must be smaller than slow"


# ---------------------------------------------------------------- the calculations that the signal code does not give as lines
def supertrend_lines(h, l, c, atr, mult=3.0):
    """The same walk as patterns.trend_tools._supertrend, but the two bands are kept. Returns (direction, upper band, lower band)."""
    n = len(c)
    d = [0] * n
    fu, fl = [math.nan] * n, [math.nan] * n
    for i in range(n):
        if math.isnan(atr[i]):
            continue
        mid = (h[i] + l[i]) / 2
        bu, bl = mid + mult * atr[i], mid - mult * atr[i]
        if i == 0 or math.isnan(fu[i - 1]):
            fu[i], fl[i], d[i] = bu, bl, 1
            continue
        fu[i] = bu if (bu < fu[i - 1] or c[i - 1] > fu[i - 1]) else fu[i - 1]
        fl[i] = bl if (bl > fl[i - 1] or c[i - 1] < fl[i - 1]) else fl[i - 1]
        if d[i - 1] == 1:
            d[i] = -1 if c[i] < fl[i] else 1
        else:
            d[i] = 1 if c[i] > fu[i] else -1
    return np.array(d, int), np.array(fu, float), np.array(fl, float)


def psar_values(h, l, af0=0.02, step=0.02, mx=0.2):
    """The same walk as patterns.trend_tools._psar, but the dot of every candle is kept. Returns (direction, dots)."""
    n = len(h)
    d = np.zeros(n, int)
    dots = np.full(n, np.nan)
    if n < 3:
        return d, dots
    up = h[1] >= h[0] or l[1] >= l[0]
    sar, ep, af = (l[0] if up else h[0]), (h[0] if up else l[0]), af0
    d[0] = 1 if up else -1
    for i in range(1, n):
        sar = sar + af * (ep - sar)
        if up:
            sar = min(sar, l[i - 1], l[i - 2] if i >= 2 else l[i - 1])
            if l[i] < sar:
                up, sar, ep, af = False, ep, l[i], af0
            elif h[i] > ep:
                ep, af = h[i], min(af + step, mx)
        else:
            sar = max(sar, h[i - 1], h[i - 2] if i >= 2 else h[i - 1])
            if h[i] > sar:
                up, sar, ep, af = True, ep, h[i], af0
            elif l[i] < ep:
                ep, af = l[i], min(af + step, mx)
        d[i] = 1 if up else -1
        dots[i] = sar
    return d, dots


def stoch_rsi_lines(c, rn, sn, ks, ds):
    """%K and %D of the Stochastic RSI, as the Common Strategy uses them, with NaN where they are not yet worked out."""
    n = len(c)
    rsi = I.rsi(c, rn)
    hh, ll = np.full(n, np.nan), np.full(n, np.nan)
    if n > rn + sn:
        hh[1:], ll[1:] = M.rolling(rsi[1:], sn, np.max), M.rolling(rsi[1:], sn, np.min)
    with np.errstate(divide="ignore", invalid="ignore"):
        raw = np.where(hh > ll, 100 * (rsi - ll) / (hh - ll), 50.0)
    raw = np.where(np.isnan(hh), np.nan, raw)
    k = I.sma(np.nan_to_num(raw, nan=50.0), ks)
    d = I.sma(np.nan_to_num(k, nan=50.0), ds)
    ok = np.where(~np.isnan(raw))[0]
    if len(ok) == 0:
        return np.full(n, np.nan), np.full(n, np.nan)
    first = int(ok[0])
    k[:first + ks - 1] = np.nan
    d[:first + ks - 1 + ds - 1] = np.nan
    return k, d


def williams(h, l, c, n):
    hh, ll = M.rolling(h, n, np.max), M.rolling(l, n, np.min)
    with np.errstate(divide="ignore", invalid="ignore"):
        wr = np.where(hh > ll, -100 * (hh - c) / (hh - ll), -50.0)
    return np.where(np.isnan(hh), np.nan, wr)


def donchian(h, l, n):
    """Highest high and lowest low of the n candles BEFORE this one (what the Donchian breakout alert looks at)."""
    hh, ll = M.rolling(h, n, np.max), M.rolling(l, n, np.min)
    up, dn = np.full(len(h), np.nan), np.full(len(h), np.nan)
    if len(h) > n:
        up[n:], dn[n:] = hh[n - 1:-1], ll[n - 1:-1]
    return up, dn, (up + dn) / 2.0


def ichimoku(a, t, k, s):
    h, l = a.h, a.l
    tenkan = (M.rolling(h, t, np.max) + M.rolling(l, t, np.min)) / 2
    kijun = (M.rolling(h, k, np.max) + M.rolling(l, k, np.min)) / 2
    span_a = (tenkan + kijun) / 2
    span_b = (M.rolling(h, s, np.max) + M.rolling(l, s, np.min)) / 2
    return tenkan, kijun, M.shift(span_a, k), M.shift(span_b, k)      # the cloud of candle i is the one worked out k candles earlier


def pivots(a, days):
    hi, lo, cl = M.day_hlc_n(a.t, a.h, a.l, a.c, days)
    pp = (hi + lo + cl) / 3.0
    return pp, 2 * pp - lo, pp + (hi - lo), 2 * pp - hi, pp - (hi - lo)



# ---------------------------------------------------------------- the calculations of the added standard indicators
def _roll(x, n, fn):
    """Rolling sum / mean / std that is NaN only where its own window has a NaN (unlike a running total, one NaN does not spoil the rest)."""
    return M.rolling(x, n, fn)


def dema(c, n):
    e1 = M.ema_nan(c, n)
    return 2 * e1 - M.ema_nan(e1, n)


def tema(c, n):
    e1 = M.ema_nan(c, n)
    e2 = M.ema_nan(e1, n)
    return 3 * e1 - 3 * e2 + M.ema_nan(e2, n)


def vwma(c, v, n):
    with np.errstate(divide="ignore", invalid="ignore"):
        den = _roll(v, n, np.sum)
        return np.where(den > 0, _roll(c * v, n, np.sum) / den, np.nan)


def linreg(c, n):
    """The value of the straight line fitted (least squares) to the last n closes, at the last of them."""
    c = np.asarray(c, float)
    out = np.full(len(c), np.nan)
    if len(c) < n:
        return out
    w = np.lib.stride_tricks.sliding_window_view(c, n)
    x = np.arange(n, dtype=float)
    xm = x.mean()
    ym = w.mean(axis=1)
    slope = ((w - ym[:, None]) * (x - xm)).sum(axis=1) / ((x - xm) ** 2).sum()
    out[n - 1:] = ym + slope * (n - 1 - xm)
    return out


def zigzag_values(h, l, dev):
    """The Zig Zag: straight pieces between the swing highs and lows that moved at least `dev` percent. The last piece goes to the newest
    extreme and may change until the swing is confirmed. Between two swings the line is the straight piece; before the first swing it is empty."""
    n = len(h)
    out = np.full(n, np.nan)
    d = dev / 100.0
    trend, hi, lo, piv = 0, 0, 0, []
    for i in range(n):
        if h[i] > h[hi]:
            hi = i
        if l[i] < l[lo]:
            lo = i
        if trend == 0:
            up, dn = lo != i and h[i] >= l[lo] * (1 + d), hi != i and l[i] <= h[hi] * (1 - d)
            if up and (not dn or lo <= hi):
                piv.append((lo, l[lo])); trend, hi = 1, i
            elif dn:
                piv.append((hi, h[hi])); trend, lo = -1, i
        elif trend == 1:
            if hi != i and l[i] <= h[hi] * (1 - d):                 # a swing is confirmed by a LATER candle than its extreme
                piv.append((hi, h[hi])); trend, lo = -1, i
        else:
            if lo != i and h[i] >= l[lo] * (1 + d):
                piv.append((lo, l[lo])); trend, hi = 1, i
    if trend == 1:
        piv.append((hi, h[hi]))
    elif trend == -1:
        piv.append((lo, l[lo]))
    for (i0, v0), (i1, v1) in zip(piv, piv[1:]):
        for k in range(i0, i1 + 1):
            out[k] = v1 if i1 == i0 else v0 + (v1 - v0) * (k - i0) / (i1 - i0)
    return out


def fractals(h, l, k):
    """Williams fractals: a high above the k highs on each side of it (a low below the k lows on each side). Known k candles after."""
    n = len(h)
    up, dn = np.full(n, np.nan), np.full(n, np.nan)
    for i in range(k, n - k):
        if h[i] > max(h[i - k:i]) and h[i] > max(h[i + 1:i + k + 1]):
            up[i] = h[i]
        if l[i] < min(l[i - k:i]) and l[i] < min(l[i + 1:i + k + 1]):
            dn[i] = l[i]
    return up, dn


def anchored_vwap(h, l, c, v, look, high):
    """VWAP from the lowest low (or, with `high`, the highest high) of the last `look` candles, to the newest candle."""
    n = len(c)
    out = np.full(n, np.nan)
    if n == 0:
        return out
    s = max(0, n - look)
    a = s + int(np.argmax(h[s:])) if high else s + int(np.argmin(l[s:]))
    tp = (h + l + c) / 3.0
    cv, cpv = np.cumsum(v[a:]), np.cumsum((tp * v)[a:])
    with np.errstate(divide="ignore", invalid="ignore"):
        out[a:] = np.where(cv > 0, cpv / cv, np.nan)
    return out


def vortex(h, l, c, n):
    N = len(c)
    vp, vm, tr = np.full(N, np.nan), np.full(N, np.nan), np.full(N, np.nan)
    if N > 1:
        vp[1:], vm[1:], tr[1:] = np.abs(h[1:] - l[:-1]), np.abs(l[1:] - h[:-1]), I.true_range(h, l, c)[1:]
    with np.errstate(divide="ignore", invalid="ignore"):
        st = _roll(tr, n, np.sum)
        return np.where(st > 0, _roll(vp, n, np.sum) / st, np.nan), np.where(st > 0, _roll(vm, n, np.sum) / st, np.nan)


def trix(c, n):
    with np.errstate(divide="ignore", invalid="ignore"):
        e = M.ema_nan(M.ema_nan(M.ema_nan(np.where(c > 0, np.log(np.where(c > 0, c, 1.0)), np.nan), n), n), n)
    return 10000.0 * (e - M.shift(e, 1))


def choppiness(h, l, c, n):
    with np.errstate(divide="ignore", invalid="ignore"):
        rng = _roll(h, n, np.max) - _roll(l, n, np.min)
        tr = _roll(I.true_range(h, l, c), n, np.sum)
        return np.where(rng > 0, 100.0 * np.log10(tr / rng) / math.log10(n), np.nan)


def roc(c, n):
    p = M.shift(c, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(p != 0, 100.0 * (c - p) / p, np.nan)


def ultimate(h, l, c, a, b, d):
    pc = M.shift(c, 1)
    hi, lo = np.maximum(h, pc), np.minimum(l, pc)
    bp, tr = c - lo, hi - lo
    with np.errstate(divide="ignore", invalid="ignore"):
        avg = lambda n: np.where(_roll(tr, n, np.sum) > 0, _roll(bp, n, np.sum) / _roll(tr, n, np.sum), np.nan)
        return 100.0 * (4 * avg(a) + 2 * avg(b) + avg(d)) / 7.0


def money_flow(h, l, c, v):
    """Money flow volume of each candle: where the close sits between the low and the high, times the volume."""
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(h > l, ((2 * c - l - h) / (h - l)) * v, 0.0)


def hist_vol(c, n, step_s):
    N = len(c)
    out = np.full(N, np.nan)
    if N < 2 or not step_s > 0:
        return out
    with np.errstate(divide="ignore", invalid="ignore"):
        lr = np.full(N, np.nan)
        lr[1:] = np.where((c[1:] > 0) & (c[:-1] > 0), np.log(c[1:] / np.where(c[:-1] > 0, c[:-1], 1.0)), np.nan)
    return _roll(lr, n, np.std) * math.sqrt(365.0 * 86400.0 / step_s) * 100.0


# ---------------------------------------------------------------- the list
spec("ema", "EMA", OVERLAY, [_len(20)], lambda a, p: [L("ema", "EMA", I.ema(a.c, p["length"]))])
spec("sma", "SMA", OVERLAY, [_len(20)], lambda a, p: [L("sma", "SMA", I.sma(a.c, p["length"]))])
spec("wma", "WMA", OVERLAY, [_len(20)], lambda a, p: [L("wma", "WMA", M.wma(a.c, p["length"]))])
spec("hull", "Hull MA", OVERLAY, [_len(21)], lambda a, p: [L("hull", "Hull MA", M.hull(a.c, p["length"]))])


def _boll(a, p):
    mid, up, lo = I.bollinger(a.c, p["length"], p["mult"])
    return [L("up", "Upper", up, tone="b"), L("mid", "Middle", mid, tone="a"), L("lo", "Lower", lo, tone="b")]


spec("bollinger", "Bollinger Bands", OVERLAY, [_len(20), P("mult", "Width (x deviation)", 2.0, 0.5, 5.0)], _boll, fill=[("up", "lo", "band")])


def _kelt(a, p):
    mid, up, lo = M.keltner(a.h, a.l, a.c, p["ema_len"], p["atr_len"], p["mult"])
    return [L("up", "Upper", up, tone="b"), L("mid", "Middle", mid, tone="a"), L("lo", "Lower", lo, tone="b")]


spec("keltner", "Keltner Channel", OVERLAY, [P("ema_len", "EMA length", 20, 2, 300), P("atr_len", "ATR length", 10, 2, 100), P("mult", "Width (x ATR)", 2.0, 0.5, 6.0)],
     _kelt, fill=[("up", "lo", "band")])


def _donch(a, p):
    up, dn, mid = donchian(a.h, a.l, p["length"])
    return [L("up", "Upper", up, tone="b"), L("mid", "Middle", mid, tone="a"), L("lo", "Lower", dn, tone="b")]


spec("donchian", "Donchian Channel", OVERLAY, [_len(20, 2, 300)], _donch, fill=[("up", "lo", "band")])


def _super(a, p):
    d, fu, fl = supertrend_lines(a.h, a.l, a.c, I.atr(a.h, a.l, a.c, p["atr_len"]), p["mult"])
    return [L("up", "Up", np.where(d == 1, fl, np.nan), tone="up"), L("down", "Down", np.where(d == -1, fu, np.nan), tone="down")]


spec("supertrend", "Supertrend", OVERLAY, [P("atr_len", "ATR length", 10, 2, 100), P("mult", "Factor (x ATR)", 3.0, 0.5, 10.0)], _super)


def _sar(a, p):
    d, dots = psar_values(a.h, a.l, p["start"], p["step"], p["max"])
    return [L("below", "Below price", np.where(d == 1, dots, np.nan), "dots", "up"), L("above", "Above price", np.where(d == -1, dots, np.nan), "dots", "down")]


spec("psar", "Parabolic SAR", OVERLAY, [P("start", "Start", 0.02, 0.001, 0.5), P("step", "Step", 0.02, 0.001, 0.5), P("max", "Maximum", 0.2, 0.01, 1.0)], _sar,
     rule=lambda p: None if p["start"] <= p["max"] and p["step"] <= p["max"] else "Maximum must not be below Start or Step")


def _ichi(a, p):
    tk, kj, sa, sb = ichimoku(a, p["tenkan"], p["kijun"], p["senkou"])
    return [L("tenkan", "Tenkan", tk, tone="a"), L("kijun", "Kijun", kj, tone="b"), L("span_a", "Span A", sa, tone="up"), L("span_b", "Span B", sb, tone="down")]


spec("ichimoku", "Ichimoku", OVERLAY, [P("tenkan", "Tenkan", 9, 2, 100), P("kijun", "Kijun", 26, 3, 200), P("senkou", "Senkou B", 52, 4, 400)], _ichi,
     rule=lambda p: None if p["tenkan"] < p["kijun"] < p["senkou"] else "Tenkan < Kijun < Senkou B", fill=[("span_a", "span_b", "cloud")])
spec("vwap", "VWAP", OVERLAY, [P("hours", "Restart every (hours)", 24, 1, 168)],
     lambda a, p: [L("vwap", "VWAP", M.session_vwap_h(a.t, a.h, a.l, a.c, a.v, p["hours"]))])


def _piv(a, p):
    pp, r1, r2, s1, s2 = pivots(a, p["days"])
    return [L("r2", "R2", r2, "seg", "down"), L("r1", "R1", r1, "seg", "down"), L("pp", "Pivot", pp, "seg", "a"), L("s1", "S1", s1, "seg", "up"), L("s2", "S2", s2, "seg", "up")]


spec("pivots", "Pivot Points", OVERLAY, [P("days", "Days used", 1, 1, 7)], _piv)


spec("dema", "DEMA", OVERLAY, [_len(20)], lambda a, p: [L("dema", "DEMA", dema(a.c, p["length"]))])
spec("tema", "TEMA", OVERLAY, [_len(20)], lambda a, p: [L("tema", "TEMA", tema(a.c, p["length"]))])
spec("vwma", "VWMA", OVERLAY, [_len(20)], lambda a, p: [L("vwma", "VWMA", vwma(a.c, a.v, p["length"]))])
spec("linreg", "Linear Regression", OVERLAY, [_len(100, 2, 500)], lambda a, p: [L("linreg", "Linear Regression", linreg(a.c, p["length"]))])


def _env(a, p):
    mid = I.sma(a.c, p["length"])
    k = p["percent"] / 100.0
    return [L("up", "Upper", mid * (1 + k), tone="b"), L("mid", "Middle", mid, tone="a"), L("lo", "Lower", mid * (1 - k), tone="b")]


spec("envelope", "Moving Average Envelope", OVERLAY, [_len(20), P("percent", "Percent", 10.0, 0.1, 50.0)], _env, fill=[("up", "lo", "band")])
spec("zigzag", "Zig Zag", OVERLAY, [P("dev", "Smallest swing (%)", 5.0, 0.1, 50.0)], lambda a, p: [L("zz", "Zig Zag", zigzag_values(a.h, a.l, p["dev"]))])


def _frac(a, p):
    up, dn = fractals(a.h, a.l, p["length"])
    return [L("up", "Up fractal (a high)", up, "dots", "down"), L("down", "Down fractal (a low)", dn, "dots", "up")]


spec("fractals", "Williams Fractals", OVERLAY, [P("length", "Candles each side", 2, 1, 10)], _frac)
spec("avwap", "Anchored VWAP", OVERLAY, [P("look", "Look back (candles)", 200, 10, 1000), P("anchor", "Anchor (0 = lowest low, 1 = highest high)", 0, 0, 1)],
     lambda a, p: [L("avwap", "Anchored VWAP", anchored_vwap(a.h, a.l, a.c, a.v, p["look"], p["anchor"] == 1))])

spec("rsi", "RSI", PANEL, [_len(14, 2, 200), P("low", "Low level", 30, 1, 98), P("high", "High level", 70, 2, 99)],
     lambda a, p: [L("rsi", "RSI", I.rsi(a.c, p["length"]))], rule=_lohi(), fixed=(0, 100), levels=lambda p: [p["low"], p["high"]])


def _macd(a, p):
    m, s, hist = I.macd(a.c, p["fast"], p["slow"], p["signal"])
    return [L("hist", "Histogram", hist, "hist", "a"), L("macd", "MACD", m, tone="a"), L("signal", "Signal", s, tone="b")]


spec("macd", "MACD", PANEL, [P("fast", "Fast", 12, 2, 200), P("slow", "Slow", 26, 3, 400), P("signal", "Signal", 9, 2, 100)], _macd,
     rule=lambda p: None if p["fast"] < p["slow"] else "Fast must be smaller than Slow", levels=lambda p: [0])


def _stoch(a, p):
    k, d = I.stochastic(a.h, a.l, a.c, p["k_len"], p["d_len"])
    return [L("k", "%K", k, tone="a"), L("d", "%D", d, tone="b")]


spec("stochastic", "Stochastic", PANEL, [P("k_len", "%K length", 14, 2, 200), P("d_len", "%D length", 3, 1, 50), P("low", "Low level", 20, 1, 98), P("high", "High level", 80, 2, 99)],
     _stoch, rule=_lohi(), fixed=(0, 100), levels=lambda p: [p["low"], p["high"]])


def _srsi(a, p):
    k, d = stoch_rsi_lines(a.c, p["rsi_len"], p["stoch_len"], p["k_len"], p["d_len"])
    return [L("k", "%K", k, tone="a"), L("d", "%D", d, tone="b")]


spec("stoch_rsi", "Stochastic RSI", PANEL,
     [P("rsi_len", "RSI length", 14, 2, 200), P("stoch_len", "Stochastic length", 14, 2, 200), P("k_len", "%K smoothing", 3, 1, 50),
      P("d_len", "%D smoothing", 3, 1, 50), P("low", "Low level", 20, 1, 98), P("high", "High level", 80, 2, 99)],
     _srsi, rule=_lohi(), fixed=(0, 100), levels=lambda p: [p["low"], p["high"]])


def _adx(a, p):
    ax, pdi, mdi = I.adx(a.h, a.l, a.c, p["length"])
    return [L("adx", "ADX", ax, tone="a"), L("pdi", "+DI", pdi, tone="up"), L("mdi", "-DI", mdi, tone="down")]


spec("adx", "ADX +DI -DI", PANEL, [_len(14, 2, 100), P("level", "Level", 25, 1, 99)], _adx, levels=lambda p: [p["level"]])
spec("atr", "ATR", PANEL, [_len(14, 2, 200)], lambda a, p: [L("atr", "ATR", I.atr(a.h, a.l, a.c, p["length"]))])
spec("cci", "CCI", PANEL, [_len(20, 2, 200), P("level", "Level", 100, 20, 400)], lambda a, p: [L("cci", "CCI", I.cci(a.h, a.l, a.c, p["length"]))],
     levels=lambda p: [-p["level"], p["level"]])
spec("mfi", "MFI", PANEL, [_len(14, 2, 200), P("low", "Low level", 20, 1, 98), P("high", "High level", 80, 2, 99)],
     lambda a, p: [L("mfi", "MFI", I.mfi(a.h, a.l, a.c, a.v, p["length"]))], rule=_lohi(), fixed=(0, 100), levels=lambda p: [p["low"], p["high"]])
spec("obv", "OBV", PANEL, [], lambda a, p: [L("obv", "OBV", I.obv(a.c, a.v))])
spec("williams", "Williams %R", PANEL, [_len(14, 2, 200), P("low", "Oversold level", -80, -99, -2), P("high", "Overbought level", -20, -98, -1)],
     lambda a, p: [L("wr", "%R", williams(a.h, a.l, a.c, p["length"]))], rule=_lohi(what="oversold"), fixed=(-100, 0), levels=lambda p: [p["low"], p["high"]])


def _ao(a, p):
    med = (a.h + a.l) / 2
    return [L("ao", "AO", I.sma(med, p["fast"]) - I.sma(med, p["slow"]), "histrise", "a")]


spec("ao", "Awesome Oscillator", PANEL, [P("fast", "Fast", 5, 2, 100), P("slow", "Slow", 34, 3, 300)], _ao, rule=_fs, levels=lambda p: [0])


def _aroon(a, p):
    up, dn = M.aroon(a.h, a.l, p["length"])
    return [L("up", "Up", up, tone="up"), L("down", "Down", dn, tone="down")]


spec("aroon", "Aroon", PANEL, [_len(14, 2, 200)], _aroon, fixed=(0, 100), levels=lambda p: [50])
spec("aroon_osc", "Aroon Oscillator", PANEL, [_len(14, 2, 200)],
     lambda a, p: [L("osc", "Aroon Osc", np.subtract(*M.aroon(a.h, a.l, p["length"])))], fixed=(-100, 100), levels=lambda p: [0])


def _vortex(a, p):
    up, dn = vortex(a.h, a.l, a.c, p["length"])
    return [L("up", "VI+", up, tone="up"), L("down", "VI-", dn, tone="down")]


spec("vortex", "Vortex", PANEL, [_len(14, 2, 200)], _vortex, levels=lambda p: [1])
spec("trix", "TRIX", PANEL, [_len(18, 2, 200)], lambda a, p: [L("trix", "TRIX", trix(a.c, p["length"]))], levels=lambda p: [0])
spec("chop", "Choppiness Index", PANEL, [_len(14, 2, 200)], lambda a, p: [L("chop", "CHOP", choppiness(a.h, a.l, a.c, p["length"]))],
     fixed=(0, 100), levels=lambda p: [38.2, 61.8])
spec("roc", "Rate of Change", PANEL, [_len(9, 1, 400)], lambda a, p: [L("roc", "ROC", roc(a.c, p["length"]))], levels=lambda p: [0])
spec("momentum", "Momentum", PANEL, [_len(10, 1, 400)], lambda a, p: [L("mom", "Momentum", a.c - M.shift(a.c, p["length"]))], levels=lambda p: [0])


def _uo(a, p):
    return [L("uo", "UO", ultimate(a.h, a.l, a.c, p["fast"], p["mid"], p["slow"]))]


spec("uo", "Ultimate Oscillator", PANEL, [P("fast", "Fast", 7, 2, 100), P("mid", "Middle", 14, 3, 200), P("slow", "Slow", 28, 4, 400)], _uo,
     rule=_fs, fixed=(0, 100), levels=lambda p: [30, 70])
spec("coppock", "Coppock Curve", PANEL, [P("long", "ROC long", 14, 2, 200), P("short", "ROC short", 11, 1, 200), P("wma", "WMA length", 10, 2, 100)],
     lambda a, p: [L("cc", "Coppock", M.wma(roc(a.c, p["long"]) + roc(a.c, p["short"]), p["wma"]))],
     rule=lambda p: None if p["short"] < p["long"] else "ROC short must be smaller than ROC long", levels=lambda p: [0])


def _kst(a, p):
    sm = [_roll(roc(a.c, p["roc%d" % k]), p["sma%d" % k], np.mean) for k in (1, 2, 3, 4)]
    kst = sm[0] + 2 * sm[1] + 3 * sm[2] + 4 * sm[3]
    return [L("kst", "KST", kst, tone="a"), L("signal", "Signal", _roll(kst, p["signal"], np.mean), tone="b")]


spec("kst", "Know Sure Thing", PANEL,
     [P("roc1", "ROC 1", 10, 1, 200), P("roc2", "ROC 2", 15, 1, 300), P("roc3", "ROC 3", 20, 1, 400), P("roc4", "ROC 4", 30, 1, 500),
      P("sma1", "Smoothing 1", 10, 1, 100), P("sma2", "Smoothing 2", 10, 1, 100), P("sma3", "Smoothing 3", 10, 1, 100), P("sma4", "Smoothing 4", 15, 1, 100),
      P("signal", "Signal", 9, 1, 100)], _kst, levels=lambda p: [0])


def _fisher(a, p):
    f, tg = M.fisher(a.h, a.l, p["length"])
    return [L("fisher", "Fisher", f, tone="a"), L("trigger", "Trigger", tg, tone="b")]


spec("fisher", "Fisher Transform", PANEL, [_len(9, 2, 200)], _fisher, levels=lambda p: [-1.5, 0, 1.5])


def _ppo(a, p):
    fa, sl = M.ema_nan(a.c, p["fast"]), M.ema_nan(a.c, p["slow"])
    with np.errstate(divide="ignore", invalid="ignore"):
        ppo = np.where(sl != 0, 100.0 * (fa - sl) / sl, np.nan)
    sg = M.ema_nan(ppo, p["signal"])
    return [L("hist", "Histogram", ppo - sg, "hist", "a"), L("ppo", "PPO", ppo, tone="a"), L("signal", "Signal", sg, tone="b")]


spec("ppo", "Percentage Price Oscillator", PANEL, [P("fast", "Fast", 12, 2, 200), P("slow", "Slow", 26, 3, 400), P("signal", "Signal", 9, 2, 100)], _ppo,
     rule=_fs, levels=lambda p: [0])


def _cmf(a, p):
    with np.errstate(divide="ignore", invalid="ignore"):
        den = _roll(a.v, p["length"], np.sum)
        return [L("cmf", "CMF", np.where(den > 0, _roll(money_flow(a.h, a.l, a.c, a.v), p["length"], np.sum) / den, np.nan))]


spec("cmf", "Chaikin Money Flow", PANEL, [_len(20, 2, 200)], _cmf, levels=lambda p: [0])
spec("ad", "Accumulation/Distribution", PANEL, [], lambda a, p: [L("ad", "A/D", np.cumsum(money_flow(a.h, a.l, a.c, a.v)))])
spec("chaikin_osc", "Chaikin Oscillator", PANEL, [P("fast", "Fast", 3, 1, 100), P("slow", "Slow", 10, 2, 300)],
     lambda a, p: [L("co", "Chaikin Osc", M.ema_nan(np.cumsum(money_flow(a.h, a.l, a.c, a.v)), p["fast"]) - M.ema_nan(np.cumsum(money_flow(a.h, a.l, a.c, a.v)), p["slow"]))],
     rule=_fs, levels=lambda p: [0])
spec("force", "Force Index", PANEL, [_len(13, 1, 200)], lambda a, p: [L("force", "Force", M.ema_nan((a.c - M.shift(a.c, 1)) * a.v, p["length"]))], levels=lambda p: [0])


def _vosc(a, p):
    slow = M.ema_nan(a.v, p["slow"])
    with np.errstate(divide="ignore", invalid="ignore"):
        return [L("vo", "Vol Osc", np.where(slow != 0, 100.0 * (M.ema_nan(a.v, p["fast"]) - slow) / slow, np.nan))]


spec("vol_osc", "Volume Oscillator", PANEL, [P("fast", "Fast", 5, 1, 100), P("slow", "Slow", 10, 2, 300)], _vosc, rule=_fs, levels=lambda p: [0])


def _pctb(a, p):
    mid, up, lo = I.bollinger(a.c, p["length"], p["mult"])
    with np.errstate(divide="ignore", invalid="ignore"):
        return [L("pctb", "%B", np.where(up > lo, (a.c - lo) / (up - lo), np.nan))]


spec("pctb", "Bollinger %B", PANEL, [_len(20), P("mult", "Width (x deviation)", 2.0, 0.5, 5.0)], _pctb, levels=lambda p: [0, 0.5, 1])


def _bbw(a, p):
    mid, up, lo = I.bollinger(a.c, p["length"], p["mult"])
    with np.errstate(divide="ignore", invalid="ignore"):
        return [L("bbw", "BBW", np.where(mid != 0, (up - lo) / mid, np.nan))]


spec("bbw", "Bollinger Bandwidth", PANEL, [_len(20), P("mult", "Width (x deviation)", 2.0, 0.5, 5.0)], _bbw)
spec("stdev", "Standard Deviation", PANEL, [_len(20, 2, 300)], lambda a, p: [L("sd", "Std Dev", _roll(a.c, p["length"], np.std))])


def _hv(a, p):
    step = float(np.median(np.diff(a.t))) / 1000.0 if len(a.t) > 1 else 0.0
    return [L("hv", "HV", hist_vol(a.c, p["length"], step))]


spec("hvol", "Historical Volatility", PANEL, [_len(10, 2, 300)], _hv)

KEYS = list(ORDER)
assert len(KEYS) == 52 and sum(1 for k in KEYS if SPECS[k]["kind"] == OVERLAY) == 20 and sum(1 for k in KEYS if SPECS[k]["kind"] == PANEL) == 32
REPAINT = ("zigzag", "fractals", "avwap")      # worked out looking back from the newest candle: they may change as new candles come (see the notes)


# ---------------------------------------------------------------- settings: check, defaults, text
def defaults(key):
    return {p.name: p.default for p in SPECS[key]["params"]}


def clean_params(key, raw):
    """The full numbers of one indicator from a (partial) dict: checked, filled with the defaults. Raises ValueError."""
    sp = SPECS.get(key)
    if sp is None:
        raise ValueError("no such indicator")
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("the numbers are not right")
    known = {p.name: p for p in sp["params"]}
    for k in raw:
        if k not in known:
            raise ValueError("that number does not exist")
    out = {name: (par.clean(raw[name]) if name in raw else par.default) for name, par in known.items()}
    if sp["rule"]:
        bad = sp["rule"](out)
        if bad:
            raise ValueError(bad[:1].upper() + bad[1:])
    return out


def label(key, p):
    """"EMA (20)": the name and the numbers."""
    nums = [str(p[x.name]) for x in SPECS[key]["params"]]
    return SPECS[key]["name"] + (" (" + ", ".join(nums) + ")" if nums else "")


def catalog(u):
    return [{"key": k, "name": SPECS[k]["name"], "kind": SPECS[k]["kind"], "params": [p.info() for p in SPECS[k]["params"]]} for k in keys_of(u)]


# ---------------------------------------------------------------- what the plan allows
def keys_of(u):
    allowed = plans.of(u).get("chart_indicators")
    return [k for k in KEYS if allowed is None or k in allowed]


def max_at_once(u):
    m = plans.of(u).get("chart_ind_max")
    if m is None:
        return HARD_MAX
    if isinstance(m, bool) or not isinstance(m, int):
        return 0
    return max(0, min(HARD_MAX, m))


def allowed(u):
    return bool(plans.of(u).get("chart")) and bool(keys_of(u)) and max_at_once(u) > 0


def clean_list(u, raw):
    """A list of [{key, params}] from the app: every indicator known and allowed, every number checked and filled in. Raises ValueError."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("the indicators are not right")
    if raw and not allowed(u):
        raise ValueError("indicators are not in your plan")
    if len(raw) > max_at_once(u):
        raise ValueError(f"you can have {max_at_once(u)} indicators at once")
    ok = set(keys_of(u))
    own = plans.can_edit_params(u)               # a plan without it always gets the standard numbers (a saved layout is not refused)
    out = []
    for it in raw:
        if not isinstance(it, dict) or set(it) - {"key", "params"}:
            raise ValueError("the indicators are not right")
        key = it.get("key")
        if not isinstance(key, str) or key not in SPECS:
            raise ValueError("no such indicator")
        if key not in ok:
            raise ValueError("that indicator is not in your plan")
        out.append({"key": key, "params": clean_params(key, it.get("params") if own else None)})
    return out


def parse(u, text):
    """The indicators as the app sends them in a web address (a JSON list). Empty = none."""
    if text is None or text == "":
        return []
    if not isinstance(text, str) or len(text) > MAX_JSON:
        raise ValueError("the indicators are not right")
    try:
        raw = json.loads(text)
    except ValueError:
        raise ValueError("the indicators are not right")
    return clean_list(u, raw)


def canon(items):
    return json.dumps(items, sort_keys=True, separators=(",", ":"))


def keep_allowed(u, items):
    """A saved list as it is today: what the plan no longer allows is left out (a person who moved to a smaller plan keeps their layouts)."""
    ok = set(keys_of(u))
    return [x for x in items if isinstance(x, dict) and x.get("key") in ok][:max_at_once(u)]


# ---------------------------------------------------------------- the drawn result
def _num(x):
    return None if not math.isfinite(x) else round(float(x), 8)


def compute(items, t, o, h, l, c, v, last):
    """The drawn lines of each indicator in `items` (already cleaned), for the last `last` candles. The candles before are only the run-up."""
    if len(c) == 0:
        return []
    a = A(t, o, h, l, c, v)
    out = []
    for n, it in enumerate(items):
        sp = SPECS[it["key"]]
        p = it["params"]
        lines = sp["fn"](a, p)
        out.append({"id": n, "key": it["key"], "name": sp["name"], "kind": sp["kind"], "label": label(it["key"], p),
                    "lines": [{"id": x["id"], "label": x["label"], "style": x["style"], "tone": x["tone"], "v": [_num(y) for y in x["v"][-last:]]} for x in lines],
                    "fill": [{"a": f[0], "b": f[1], "mode": f[2]} for f in sp["fill"]],
                    "levels": [float(x) for x in sp["levels"](p)] if sp["levels"] else [],
                    "fixed": list(sp["fixed"]) if sp["fixed"] else None})
    return out
