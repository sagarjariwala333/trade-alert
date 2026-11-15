"""More indicator signals, and the VWAP / Volume Profile signals.

Indicators (family "Indicators"):
  Supertrend (10, 3) flip; Ichimoku (9/26/52) cloud break and Tenkan/Kijun cross; Squeeze release (Bollinger 20/2 inside
  Keltner 20 x 1.5 ATR for 6+ candles); Parabolic SAR (0.02/0.02/0.2) flip; Donchian 20 breakout; Stochastic RSI (14/14/3/3)
  cross in the extreme zones; Williams %R (14) leaving -80 / -20; Awesome Oscillator (5/34) zero cross; RSI trendline break.
VWAP & Volume Profile (family "VWAP & Volume Profile"):
  VWAP anchored at the last confirmed swing high / low (chart zigzag): bounce, rejection, break.
  Volume Profile of the last 100 candles (40 price bins, value area 70%): POC cross, value area breakout, VAL bounce, VAH rejection.
Every event at candle i uses candles 0..i only.
"""
import math

import numpy as np

from .. import indicators as I
from . import detector

SQUEEZE_MIN = 6        # candles the squeeze must last before its release counts
VP_WINDOW = 100        # candles in the volume profile
VP_BINS = 40
VP_STEP = 10           # the profile is refreshed every this many candles (still only past candles)
VA_SHARE = 0.70        # share of volume inside the value area


def _nan(x):
    return x != x


def _rolling(arr, n, fn):
    out = np.full(len(arr), np.nan)
    if len(arr) < n:
        return out
    w = np.lib.stride_tricks.sliding_window_view(arr, n)
    out[n - 1:] = fn(w, axis=1)
    return out


def _supertrend(h, l, c, atr, mult=3.0):
    n = len(c)
    d = [0] * n
    fu, fl = [math.nan] * n, [math.nan] * n
    for i in range(n):
        if _nan(atr[i]):
            continue
        mid = (h[i] + l[i]) / 2
        bu, bl = mid + mult * atr[i], mid - mult * atr[i]
        if i == 0 or _nan(fu[i - 1]):
            fu[i], fl[i], d[i] = bu, bl, 1
            continue
        fu[i] = bu if (bu < fu[i - 1] or c[i - 1] > fu[i - 1]) else fu[i - 1]
        fl[i] = bl if (bl > fl[i - 1] or c[i - 1] < fl[i - 1]) else fl[i - 1]
        if d[i - 1] == 1:
            d[i] = -1 if c[i] < fl[i] else 1
        else:
            d[i] = 1 if c[i] > fu[i] else -1
    return d


def _psar(h, l, af0=0.02, step=0.02, mx=0.2):
    n = len(h)
    d = [0] * n
    if n < 3:
        return d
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
    return d


def _pivots(arr, k=3):
    """RSI pivots (idx, value, known-at) known only k candles later."""
    hi, lo = [], []
    n = len(arr)
    for j in range(k, n - k):
        v = arr[j]
        if _nan(v):
            continue
        w = arr[j - k:j + k + 1]
        if any(_nan(x) for x in w):
            continue
        if v > max(arr[j - k:j]) and v > max(arr[j + 1:j + k + 1]):
            hi.append((j, v, j + k))
        if v < min(arr[j - k:j]) and v < min(arr[j + 1:j + k + 1]):
            lo.append((j, v, j + k))
    return hi, lo


def _compute_indicators(ctx):
    n = ctx.n
    o, h, l, c = ctx.np_o, ctx.np_h, ctx.np_l, ctx.np_c
    ev = {}

    def add(i, name, bias, detail=""):
        ev.setdefault(i, []).append((name, bias, detail))

    # ---- Supertrend
    st = _supertrend(h, l, c, I.atr(h, l, c, 10))
    for i in range(1, n):
        if st[i] and st[i - 1] and st[i] != st[i - 1]:
            add(i, "Supertrend Flip Up" if st[i] > 0 else "Supertrend Flip Down", "bullish" if st[i] > 0 else "bearish")

    # ---- Parabolic SAR
    ps = _psar(h, l)
    for i in range(2, n):
        if ps[i] != ps[i - 1]:
            add(i, "Parabolic SAR Flip Up" if ps[i] > 0 else "Parabolic SAR Flip Down", "bullish" if ps[i] > 0 else "bearish")

    # ---- Ichimoku (cloud at candle i is the one computed 26 candles earlier, so it is known)
    tenkan = (_rolling(h, 9, np.max) + _rolling(l, 9, np.min)) / 2
    kijun = (_rolling(h, 26, np.max) + _rolling(l, 26, np.min)) / 2
    span_a = (tenkan + kijun) / 2
    span_b = (_rolling(h, 52, np.max) + _rolling(l, 52, np.min)) / 2
    top = np.full(n, np.nan)
    bot = np.full(n, np.nan)
    if n > 26:
        top[26:] = np.maximum(span_a[:-26], span_b[:-26])
        bot[26:] = np.minimum(span_a[:-26], span_b[:-26])
    for i in range(1, n):
        if not _nan(top[i]) and not _nan(top[i - 1]):
            if c[i] > top[i] and c[i - 1] <= top[i - 1]:
                add(i, "Ichimoku Cloud Break (up)", "bullish")
            elif c[i] < bot[i] and c[i - 1] >= bot[i - 1]:
                add(i, "Ichimoku Cloud Break (down)", "bearish")
        if not (_nan(tenkan[i]) or _nan(kijun[i]) or _nan(tenkan[i - 1]) or _nan(kijun[i - 1])):
            if tenkan[i] > kijun[i] and tenkan[i - 1] <= kijun[i - 1]:
                add(i, "Ichimoku TK Cross (bullish)", "bullish")
            elif tenkan[i] < kijun[i] and tenkan[i - 1] >= kijun[i - 1]:
                add(i, "Ichimoku TK Cross (bearish)", "bearish")

    # ---- Squeeze release (Bollinger inside Keltner)
    mid, bu, bl = I.bollinger(c, 20, 2.0)
    ema20 = I.ema(c, 20)
    atr20 = I.atr(h, l, c, 20)
    kc_u, kc_l = ema20 + 1.5 * atr20, ema20 - 1.5 * atr20
    hh20, ll20 = _rolling(h, 20, np.max), _rolling(l, 20, np.min)
    mom = c - ((hh20 + ll20) / 2 + mid) / 2
    run = 0
    for i in range(n):
        if _nan(bu[i]) or _nan(kc_u[i]):
            run = 0
            continue
        sq = bu[i] < kc_u[i] and bl[i] > kc_l[i]
        if sq:
            run += 1
        else:
            if run >= SQUEEZE_MIN and not _nan(mom[i]) and mom[i] != 0:
                add(i, "Squeeze Release (up)" if mom[i] > 0 else "Squeeze Release (down)", "bullish" if mom[i] > 0 else "bearish",
                    f"squeeze lasted {run} candles")
            run = 0

    # ---- Donchian 20 breakout (the 20 candles before candle i)
    prev_hi = np.full(n, np.nan)
    prev_lo = np.full(n, np.nan)
    if n > 20:
        prev_hi[20:] = hh20[19:-1]
        prev_lo[20:] = ll20[19:-1]
    for i in range(20, n):
        if c[i] > prev_hi[i]:
            add(i, "Donchian Breakout (up)", "bullish", f"above {prev_hi[i]:.2f}")
        elif c[i] < prev_lo[i]:
            add(i, "Donchian Breakout (down)", "bearish", f"below {prev_lo[i]:.2f}")

    # ---- Stochastic RSI
    rsi = np.asarray(ctx.rsi, float)
    r_hh, r_ll = np.full(n, np.nan), np.full(n, np.nan)
    if n >= 15 + 14:
        valid = rsi[1:]
        w_hi, w_lo = _rolling(valid, 14, np.max), _rolling(valid, 14, np.min)
        r_hh[1:], r_ll[1:] = w_hi, w_lo
    with np.errstate(divide="ignore", invalid="ignore"):
        raw = np.where(r_hh > r_ll, 100 * (rsi - r_ll) / (r_hh - r_ll), 50.0)
    raw = np.where(np.isnan(r_hh), np.nan, raw)
    k = I.sma(np.nan_to_num(raw, nan=50.0), 3)
    d = I.sma(np.nan_to_num(k, nan=50.0), 3)
    for i in range(32, n):
        if _nan(raw[i]) or _nan(raw[i - 1]):
            continue
        if k[i] > d[i] and k[i - 1] <= d[i - 1] and k[i] < 20:
            add(i, "Stochastic RSI Bullish Cross (oversold)", "bullish")
        elif k[i] < d[i] and k[i - 1] >= d[i - 1] and k[i] > 80:
            add(i, "Stochastic RSI Bearish Cross (overbought)", "bearish")

    # ---- Williams %R (14)
    hh14, ll14 = _rolling(h, 14, np.max), _rolling(l, 14, np.min)
    with np.errstate(divide="ignore", invalid="ignore"):
        wr = np.where(hh14 > ll14, -100 * (hh14 - c) / (hh14 - ll14), -50.0)
    wr = np.where(np.isnan(hh14), np.nan, wr)
    for i in range(15, n):
        if _nan(wr[i]) or _nan(wr[i - 1]):
            continue
        if wr[i - 1] < -80 <= wr[i]:
            add(i, "Williams %R leaves oversold (-80)", "bullish")
        elif wr[i - 1] > -20 >= wr[i]:
            add(i, "Williams %R leaves overbought (-20)", "bearish")

    # ---- Awesome Oscillator (5/34 of the candle midpoint)
    med = (h + l) / 2
    ao = I.sma(med, 5) - I.sma(med, 34)
    for i in range(35, n):
        if _nan(ao[i]) or _nan(ao[i - 1]):
            continue
        if ao[i] > 0 >= ao[i - 1]:
            add(i, "Awesome Oscillator crosses above zero", "bullish")
        elif ao[i] < 0 <= ao[i - 1]:
            add(i, "Awesome Oscillator crosses below zero", "bearish")

    # ---- RSI trendline break (line through the last two RSI pivots, known after 3 candles)
    phi, plo = _pivots(rsi.tolist(), 3)
    for pivots, down_line in ((phi, True), (plo, False)):
        ptr, known = 0, []
        for i in range(n):
            while ptr < len(pivots) and pivots[ptr][2] <= i:
                known.append(pivots[ptr])
                ptr += 1
            if len(known) < 2 or _nan(rsi[i]) or _nan(rsi[i - 1]) or i < 1:
                continue
            (i1, v1, _), (i2, v2, _) = known[-2], known[-1]
            if i2 - i1 < 5 or i - i2 > 60:
                continue
            if down_line and not v2 < v1:
                continue
            if (not down_line) and not v2 > v1:
                continue
            slope = (v2 - v1) / (i2 - i1)
            line = lambda x: v2 + slope * (x - i2)           # noqa: E731
            if down_line:
                crossed = rsi[i] > line(i) and rsi[i - 1] <= line(i - 1)
                clean = all(rsi[x] <= line(x) for x in range(i2 + 1, i) if not _nan(rsi[x]))
                if crossed and clean:
                    add(i, "RSI Trendline Break (up)", "bullish")
            else:
                crossed = rsi[i] < line(i) and rsi[i - 1] >= line(i - 1)
                clean = all(rsi[x] >= line(x) for x in range(i2 + 1, i) if not _nan(rsi[x]))
                if crossed and clean:
                    add(i, "RSI Trendline Break (down)", "bearish")
    return ev


def _profile(h, l, v, s):
    """Volume profile of candles s-VP_WINDOW+1 .. s. Returns (poc, vah, val) or None."""
    a = max(0, s - VP_WINDOW + 1)
    lo, hi = float(np.min(l[a:s + 1])), float(np.max(h[a:s + 1]))
    if hi <= lo:
        return None
    step = (hi - lo) / VP_BINS
    vol = np.zeros(VP_BINS)
    for k in range(a, s + 1):
        b0 = min(VP_BINS - 1, int((l[k] - lo) / step))
        b1 = min(VP_BINS - 1, int((h[k] - lo) / step))
        vol[b0:b1 + 1] += v[k] / (b1 - b0 + 1)
    tot = vol.sum()
    if tot <= 0:
        return None
    p = int(np.argmax(vol))
    lo_b = hi_b = p
    acc = vol[p]
    while acc < VA_SHARE * tot and (lo_b > 0 or hi_b < VP_BINS - 1):
        up = vol[hi_b + 1] if hi_b < VP_BINS - 1 else -1.0
        dn = vol[lo_b - 1] if lo_b > 0 else -1.0
        if up >= dn:
            hi_b += 1
            acc += vol[hi_b]
        else:
            lo_b -= 1
            acc += vol[lo_b]
    return lo + (p + 0.5) * step, lo + (hi_b + 1) * step, lo + lo_b * step


def _compute_vwap(ctx):
    n = ctx.n
    h, l, c, o, v = ctx.np_h, ctx.np_l, ctx.np_c, ctx.np_o, ctx.np_v
    ev = {}

    def add(i, name, bias, detail=""):
        ev.setdefault(i, []).append((name, bias, detail))

    tp = (h + l + c) / 3
    cpv = np.cumsum(tp * v)
    cv = np.cumsum(v)

    def avwap(a, i):
        pv = cpv[i] - (cpv[a - 1] if a > 0 else 0.0)
        vv = cv[i] - (cv[a - 1] if a > 0 else 0.0)
        return pv / vv if vv > 0 else math.nan

    sw = ctx.sw_chart
    ptr, ah, al = 0, None, None
    prof, prof_s = None, -1
    for i in range(n):
        while ptr < len(sw.conf) and sw.conf[ptr] <= i:
            if sw.kind[ptr] == 'H':
                ah = sw.idx[ptr]
            else:
                al = sw.idx[ptr]
            ptr += 1
        if not ctx.ok(i) or i < 1:
            continue
        # ---- anchored VWAP
        if al is not None and al <= i - 1:
            w, wp = avwap(al, i), avwap(al, i - 1)
            if not (_nan(w) or _nan(wp)):
                if l[i] <= w and c[i] > w and c[i] > o[i] and c[i - 1] > wp:
                    add(i, "Anchored VWAP Bounce (from swing low)", "bullish", f"vwap {w:.2f}")
                elif c[i] < w and c[i - 1] >= wp:
                    add(i, "Anchored VWAP Break (down)", "bearish", f"vwap {w:.2f}")
        if ah is not None and ah <= i - 1:
            w, wp = avwap(ah, i), avwap(ah, i - 1)
            if not (_nan(w) or _nan(wp)):
                if h[i] >= w and c[i] < w and c[i] < o[i] and c[i - 1] < wp:
                    add(i, "Anchored VWAP Rejection (from swing high)", "bearish", f"vwap {w:.2f}")
                elif c[i] > w and c[i - 1] <= wp:
                    add(i, "Anchored VWAP Break (up)", "bullish", f"vwap {w:.2f}")
        # ---- volume profile (refreshed every VP_STEP candles, from candles up to that one)
        s = (i // VP_STEP) * VP_STEP
        if s != prof_s:
            prof_s = s
            prof = _profile(h, l, v, s) if s >= VP_WINDOW - 1 else None
        if prof:
            poc, vah, val = prof
            if c[i - 1] < poc <= c[i]:
                add(i, "POC Cross (up)", "bullish", f"poc {poc:.2f}")
            elif c[i - 1] > poc >= c[i]:
                add(i, "POC Cross (down)", "bearish", f"poc {poc:.2f}")
            if c[i - 1] <= vah < c[i]:
                add(i, "Value Area Breakout (up)", "bullish", f"vah {vah:.2f}")
            elif c[i - 1] >= val > c[i]:
                add(i, "Value Area Breakout (down)", "bearish", f"val {val:.2f}")
            if l[i] <= val and c[i] > val and c[i] > o[i] and c[i - 1] > val:
                add(i, "Value Area Low Bounce", "bullish", f"val {val:.2f}")
            elif h[i] >= vah and c[i] < vah and c[i] < o[i] and c[i - 1] < vah:
                add(i, "Value Area High Rejection", "bearish", f"vah {vah:.2f}")
    return ev


def _get(ctx, key, fn):
    ev = ctx.cache.get(key)
    if ev is None:
        ev = fn(ctx)
        ctx.cache[key] = ev
    return ev


@detector("Indicators", "chart")
def more_indicators(ctx, i):
    if not ctx.ok(i):
        return []
    return list(_get(ctx, "tt_ind", _compute_indicators).get(i, []))


@detector("VWAP & Volume Profile", "chart")
def vwap_profile(ctx, i):
    if not ctx.ok(i):
        return []
    return list(_get(ctx, "tt_vwap", _compute_vwap).get(i, []))
