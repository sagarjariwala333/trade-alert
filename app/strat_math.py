"""Extra indicators for the Common Strategy tab. Every value at index i uses candles 0..i only (no look-ahead).
Everything returns an array as long as the input, NaN where there is not enough data yet."""
import numpy as np

from . import indicators as I


def ema_nan(x, n):
    """EMA that starts at the first real number (the input may begin with NaN)."""
    x = np.asarray(x, float)
    out = np.full(len(x), np.nan)
    ok = np.where(~np.isnan(x))[0]
    if len(ok) == 0:
        return out
    s = int(ok[0])
    out[s:] = I.ema(x[s:], n)
    return out


def wma(x, n):
    x = np.asarray(x, float)
    out = np.full(len(x), np.nan)
    if n < 1 or len(x) < n:
        return out
    w = np.arange(1, n + 1, dtype=float)
    out[n - 1:] = np.lib.stride_tricks.sliding_window_view(x, n) @ w / w.sum()
    return out


def hull(c, n=21):
    half, root = max(n // 2, 1), max(int(round(n ** 0.5)), 1)
    return wma(2 * wma(c, half) - wma(c, n), root)


def kama(c, n=10, fast=2, slow=30):
    c = np.asarray(c, float)
    out = np.full(len(c), np.nan)
    if len(c) <= n:
        return out
    fa, sa = 2.0 / (fast + 1), 2.0 / (slow + 1)
    out[n] = c[n]
    for i in range(n + 1, len(c)):
        change = abs(c[i] - c[i - n])
        vol = np.abs(np.diff(c[i - n:i + 1])).sum()
        er = change / vol if vol > 0 else 0.0
        sc = (er * (fa - sa) + sa) ** 2
        out[i] = out[i - 1] + sc * (c[i] - out[i - 1])
    return out


def aroon(h, l, n=25):
    """(up, down), 0..100. Up = how recent the highest high of the last n+1 candles is."""
    h, l = np.asarray(h, float), np.asarray(l, float)
    up = np.full(len(h), np.nan)
    dn = np.full(len(h), np.nan)
    if len(h) <= n:
        return up, dn
    wh = np.lib.stride_tricks.sliding_window_view(h, n + 1)
    wl = np.lib.stride_tricks.sliding_window_view(l, n + 1)
    since_high = np.argmax(wh[:, ::-1], axis=1)       # candles since the newest highest high
    since_low = np.argmin(wl[:, ::-1], axis=1)
    up[n:] = 100.0 * (n - since_high) / n
    dn[n:] = 100.0 * (n - since_low) / n
    return up, dn


def shift(x, k):
    """Value k candles ago (a line drawn k candles forward is, at candle i, the value from i-k)."""
    x = np.asarray(x, float)
    out = np.full(len(x), np.nan)
    if k < len(x):
        out[k:] = x[:len(x) - k]
    return out


def alligator(h, l):
    """Williams Alligator: (jaw, teeth, lips) = smoothed averages of the middle price, 13/8/5, drawn 8/5/3 candles forward."""
    med = (np.asarray(h, float) + np.asarray(l, float)) / 2.0
    return shift(I.rma(med, 13), 8), shift(I.rma(med, 8), 5), shift(I.rma(med, 5), 3)


def trail_stop(c, atr, mult=3.0):
    """ATR trailing stop. Returns direction per candle: +1 above the stop, -1 below it, 0 before the start."""
    c = np.asarray(c, float)
    n = len(c)
    d = np.zeros(n, int)
    ok = np.where(~np.isnan(atr))[0]
    if len(ok) == 0:
        return d
    s = int(ok[0])
    stop = np.full(n, np.nan)
    stop[s] = c[s] - mult * atr[s]
    d[s] = 1
    for i in range(s + 1, n):
        p = stop[i - 1]
        if c[i] > p and c[i - 1] > p:
            stop[i] = max(p, c[i] - mult * atr[i])
            d[i] = 1
        elif c[i] < p and c[i - 1] < p:
            stop[i] = min(p, c[i] + mult * atr[i])
            d[i] = -1
        elif c[i] > p:
            stop[i] = c[i] - mult * atr[i]
            d[i] = 1
        else:
            stop[i] = c[i] + mult * atr[i]
            d[i] = -1
    return d


def chandelier(h, l, c, n=22, mult=3.0):
    """Chandelier Exit direction: +1 after a close above the short stop, -1 after a close below the long stop."""
    h, l, c = (np.asarray(x, float) for x in (h, l, c))
    a = I.atr(h, l, c, n)
    N = len(c)
    d = np.zeros(N, int)
    if N < n + 1:
        return d
    wh = np.lib.stride_tricks.sliding_window_view(h, n).max(axis=1)
    wl = np.lib.stride_tricks.sliding_window_view(l, n).min(axis=1)
    long_stop = np.full(N, np.nan)
    short_stop = np.full(N, np.nan)
    long_stop[n - 1:] = wh - mult * a[n - 1:]
    short_stop[n - 1:] = wl + mult * a[n - 1:]
    cur = 0
    for i in range(n, N):
        if c[i] > short_stop[i - 1]:
            cur = 1
        elif c[i] < long_stop[i - 1]:
            cur = -1
        d[i] = cur
    return d


def fisher(h, l, n=9):
    """(fisher, trigger). The trigger is the fisher of the candle before."""
    h, l = np.asarray(h, float), np.asarray(l, float)
    N = len(h)
    f = np.full(N, np.nan)
    if N < n:
        return f, f.copy()
    hl2 = (h + l) / 2.0
    val, prev_f = 0.0, 0.0
    for i in range(n - 1, N):
        hh, ll = hl2[i - n + 1:i + 1].max(), hl2[i - n + 1:i + 1].min()
        raw = (hl2[i] - ll) / (hh - ll) - 0.5 if hh > ll else 0.0
        val = max(-0.999, min(0.999, 0.66 * raw + 0.67 * val))
        prev_f = 0.5 * np.log((1 + val) / (1 - val)) + 0.5 * prev_f
        f[i] = prev_f
    return f, shift(f, 1)


def stc(c, fast=23, slow=50, cycle=10):
    """Schaff Trend Cycle, 0..100."""
    c = np.asarray(c, float)
    N = len(c)
    out = np.full(N, np.nan)
    m = I.ema(c, fast) - I.ema(c, slow)
    ok = np.where(~np.isnan(m))[0]
    if len(ok) == 0 or N - int(ok[0]) < 2 * cycle:
        return out
    s = int(ok[0])
    f1 = np.full(N, np.nan)
    pf = np.full(N, np.nan)
    f1p, pfp = 0.0, 0.0
    for i in range(s + cycle - 1, N):
        w = m[i - cycle + 1:i + 1]
        lo, hi = w.min(), w.max()
        st1 = 100 * (m[i] - lo) / (hi - lo) if hi > lo else (f1[i - 1] if i > 0 and not np.isnan(f1[i - 1]) else 0.0)
        f1p = f1p + 0.5 * (st1 - f1p)
        f1[i] = f1p
    for i in range(s + 2 * cycle - 2, N):
        w = f1[i - cycle + 1:i + 1]
        lo, hi = w.min(), w.max()
        st2 = 100 * (f1[i] - lo) / (hi - lo) if hi > lo else (pf[i - 1] if not np.isnan(pf[i - 1]) else 0.0)
        pfp = pfp + 0.5 * (st2 - pfp)
        pf[i] = pfp
    out[:] = pf
    return out


def connors(c, rsi_n=3, streak_n=2, rank_n=100):
    """Connors RSI = average of RSI(3), RSI of the up/down streak (2) and the percent rank of the 1-candle change (100)."""
    c = np.asarray(c, float)
    N = len(c)
    out = np.full(N, np.nan)
    if N <= rank_n + 2:
        return out
    streak = np.zeros(N)
    for i in range(1, N):
        if c[i] > c[i - 1]:
            streak[i] = streak[i - 1] + 1 if streak[i - 1] > 0 else 1
        elif c[i] < c[i - 1]:
            streak[i] = streak[i - 1] - 1 if streak[i - 1] < 0 else -1
    roc = np.full(N, np.nan)
    roc[1:] = np.diff(c) / c[:-1] * 100
    rank = np.full(N, np.nan)
    for i in range(rank_n + 1, N):
        w = roc[i - rank_n:i]
        rank[i] = 100.0 * (w < roc[i]).sum() / rank_n
    out = (I.rsi(c, rsi_n) + I.rsi(streak, streak_n) + rank) / 3.0
    return out


def wavetrend(h, l, c, n1=10, n2=21):
    """(wt1, wt2)."""
    ap = (np.asarray(h, float) + np.asarray(l, float) + np.asarray(c, float)) / 3.0
    esa = ema_nan(ap, n1)
    d = ema_nan(np.abs(ap - esa), n1)
    with np.errstate(divide="ignore", invalid="ignore"):
        ci = (ap - esa) / (0.015 * d)
    ci = np.where(np.isfinite(ci), ci, np.nan)
    wt1 = ema_nan(ci, n2)
    ok = np.where(~np.isnan(wt1))[0]
    wt2 = np.full(len(ap), np.nan)
    if len(ok):
        s = int(ok[0])
        wt2[s:] = I.sma(wt1[s:], 4)
    return wt1, wt2


def qqe(c, rsi_n=14, smooth=5, factor=4.236):
    """QQE trend per candle: +1 / -1 / 0. A flip is the signal."""
    c = np.asarray(c, float)
    N = len(c)
    trend = np.zeros(N, int)
    rsi_ma = ema_nan(I.rsi(c, rsi_n), smooth)
    atr_rsi = np.full(N, np.nan)
    atr_rsi[1:] = np.abs(np.diff(rsi_ma))
    dar = ema_nan(ema_nan(atr_rsi, 2 * rsi_n - 1), 2 * rsi_n - 1) * factor
    ok = np.where(~np.isnan(dar))[0]
    if len(ok) == 0:
        return trend
    s = int(ok[0])
    lb, sb = rsi_ma[s] - dar[s], rsi_ma[s] + dar[s]
    cur = 0
    for i in range(s + 1, N):
        nl, ns = rsi_ma[i] - dar[i], rsi_ma[i] + dar[i]
        plb, psb = lb, sb
        lb = max(plb, nl) if (rsi_ma[i - 1] > plb and rsi_ma[i] > plb) else nl
        sb = min(psb, ns) if (rsi_ma[i - 1] < psb and rsi_ma[i] < psb) else ns
        if rsi_ma[i - 1] <= psb and rsi_ma[i] > psb:
            cur = 1
        elif rsi_ma[i - 1] >= plb and rsi_ma[i] < plb:
            cur = -1
        trend[i] = cur
    return trend


def renko(c, atr):
    """Dynamic-brick Renko (brick = ATR of the candle). +1 where an UP brick forms after down bricks (a reversal), -1 the other way."""
    c = np.asarray(c, float)
    N = len(c)
    out = np.zeros(N, int)
    ok = np.where(~np.isnan(atr))[0]
    if len(ok) == 0:
        return out
    s = int(ok[0])
    top = bot = c[s]
    last = 0
    for i in range(s + 1, N):
        size = atr[i]
        if not size > 0:
            continue
        before, moved = last, 0
        while c[i] >= top + size and moved < 50:        # up bricks
            bot, top = top, top + size
            moved += 1
            last = 1
        if not moved:
            while c[i] <= bot - size and moved < 50:    # down bricks
                top, bot = bot, bot - size
                moved += 1
                last = -1
        if moved and before and before != last:
            out[i] = last
    return out


def session_vwap(t, h, l, c, v):
    """VWAP that starts again at every UTC day."""
    t = np.asarray(t, np.int64)
    day = t // 86_400_000
    tp = (np.asarray(h, float) + np.asarray(l, float) + np.asarray(c, float)) / 3.0
    v = np.asarray(v, float)
    out = np.full(len(tp), np.nan)
    pv = vv = 0.0
    for i in range(len(tp)):
        if i == 0 or day[i] != day[i - 1]:
            pv = vv = 0.0
        pv += tp[i] * v[i]
        vv += v[i]
        if vv > 0:
            out[i] = pv / vv
    return out


def day_pivot(t, h, l, c):
    """Classic pivot (H+L+C)/3 of the PREVIOUS UTC day, for every candle of this day. NaN on the first day."""
    t = np.asarray(t, np.int64)
    day = t // 86_400_000
    h, l, c = (np.asarray(x, float) for x in (h, l, c))
    out = np.full(len(c), np.nan)
    prev = None
    dh = dl = dc = None
    for i in range(len(c)):
        if i == 0 or day[i] != day[i - 1]:
            if i > 0:
                prev = (dh + dl + dc) / 3.0
            dh, dl = h[i], l[i]
        else:
            dh, dl = max(dh, h[i]), min(dl, l[i])
        dc = c[i]
        if prev is not None:
            out[i] = prev
    return out


def squeeze_momentum(h, l, c, n=20):
    """Squeeze momentum (no regression): close minus the average of the channel middle and the n-candle average."""
    h, l, c = (np.asarray(x, float) for x in (h, l, c))
    out = np.full(len(c), np.nan)
    if len(c) < n:
        return out
    hh = np.full(len(c), np.nan)
    ll = np.full(len(c), np.nan)
    hh[n - 1:] = np.lib.stride_tricks.sliding_window_view(h, n).max(axis=1)
    ll[n - 1:] = np.lib.stride_tricks.sliding_window_view(l, n).min(axis=1)
    return c - ((hh + ll) / 2.0 + I.sma(c, n)) / 2.0


def keltner(h, l, c, n=20, atr_n=10, mult=2.0):
    mid = I.ema(c, n)
    a = I.atr(np.asarray(h, float), np.asarray(l, float), np.asarray(c, float), atr_n)
    return mid, mid + mult * a, mid - mult * a


# ---------------------------------------------------------------- more, with settings (used by the Common Strategy tab)
def rolling(x, n, fn):
    x = np.asarray(x, float)
    out = np.full(len(x), np.nan)
    if n >= 1 and len(x) >= n:
        out[n - 1:] = fn(np.lib.stride_tricks.sliding_window_view(x, n), axis=1)
    return out


def day_pivot_n(t, h, l, c, days=1, hours=24):
    """Pivot (H+L+C)/3 from the previous `days` complete UTC days: highest high, lowest low, last close. NaN until there is a full earlier day."""
    t = np.asarray(t, np.int64)
    day = t // (hours * 3_600_000)
    h, l, c = (np.asarray(x, float) for x in (h, l, c))
    out = np.full(len(c), np.nan)
    done = []                                    # (high, low, close) of each finished day
    dh = dl = dc = None
    for i in range(len(c)):
        if i == 0 or day[i] != day[i - 1]:
            if i > 0:
                done.append((dh, dl, dc))
            dh, dl = h[i], l[i]
        else:
            dh, dl = max(dh, h[i]), min(dl, l[i])
        dc = c[i]
        if len(done) >= days:
            last = done[-days:]
            out[i] = (max(x[0] for x in last) + min(x[1] for x in last) + last[-1][2]) / 3.0
    return out


def day_hlc_n(t, h, l, c, days=1, hours=24):
    """(high, low, close) of the previous `days` complete UTC days, for every candle: highest high, lowest low, last close.
    NaN until there is a full earlier day. (H + L + C) / 3 of these is what day_pivot_n gives."""
    t = np.asarray(t, np.int64)
    day = t // (hours * 3_600_000)
    h, l, c = (np.asarray(x, float) for x in (h, l, c))
    oh, ol, oc = (np.full(len(c), np.nan) for _ in range(3))
    done = []
    dh = dl = dc = None
    for i in range(len(c)):
        if i == 0 or day[i] != day[i - 1]:
            if i > 0:
                done.append((dh, dl, dc))
            dh, dl = h[i], l[i]
        else:
            dh, dl = max(dh, h[i]), min(dl, l[i])
        dc = c[i]
        if len(done) >= days:
            last = done[-days:]
            oh[i], ol[i], oc[i] = max(x[0] for x in last), min(x[1] for x in last), last[-1][2]
    return oh, ol, oc


def session_vwap_h(t, h, l, c, v, hours=24):
    """VWAP that starts again every `hours` hours (UTC)."""
    t = np.asarray(t, np.int64)
    day = t // (hours * 3_600_000)
    tp = (np.asarray(h, float) + np.asarray(l, float) + np.asarray(c, float)) / 3.0
    v = np.asarray(v, float)
    out = np.full(len(tp), np.nan)
    pv = vv = 0.0
    for i in range(len(tp)):
        if i == 0 or day[i] != day[i - 1]:
            pv = vv = 0.0
        pv += tp[i] * v[i]
        vv += v[i]
        if vv > 0:
            out[i] = pv / vv
    return out


def volume_profile(h, l, v, s, window, bins, share):
    """Volume profile of candles s-window+1 .. s. Returns (poc, vah, val) or None. share = value area share, 0..1."""
    a = max(0, s - window + 1)
    lo, hi = float(np.min(l[a:s + 1])), float(np.max(h[a:s + 1]))
    if hi <= lo:
        return None
    step = (hi - lo) / bins
    vol = np.zeros(bins)
    for k in range(a, s + 1):
        b0 = min(bins - 1, int((l[k] - lo) / step))
        b1 = min(bins - 1, int((h[k] - lo) / step))
        vol[b0:b1 + 1] += v[k] / (b1 - b0 + 1)
    tot = vol.sum()
    if tot <= 0:
        return None
    p = int(np.argmax(vol))
    lo_b = hi_b = p
    acc = vol[p]
    while acc < share * tot and (lo_b > 0 or hi_b < bins - 1):
        up = vol[hi_b + 1] if hi_b < bins - 1 else -1.0
        dn = vol[lo_b - 1] if lo_b > 0 else -1.0
        if up >= dn:
            hi_b += 1
            acc += vol[hi_b]
        else:
            lo_b -= 1
            acc += vol[lo_b]
    return lo + (p + 0.5) * step, lo + (hi_b + 1) * step, lo + lo_b * step
