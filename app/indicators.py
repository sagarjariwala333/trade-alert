"""Indicators. Every value at index i uses candles 0..i only (no look-ahead)."""
import numpy as np


def sma(x, n):
    x = np.asarray(x, float)
    out = np.full(len(x), np.nan)
    if len(x) < n:
        return out
    cs = np.cumsum(np.insert(x, 0, 0.0))
    out[n - 1:] = (cs[n:] - cs[:-n]) / n
    return out


def ema(x, n):
    x = np.asarray(x, float)
    out = np.full(len(x), np.nan)
    if len(x) < n:
        return out
    a = 2.0 / (n + 1)
    out[n - 1] = x[:n].mean()
    for i in range(n, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def rma(x, n):
    """Wilder smoothing."""
    x = np.asarray(x, float)
    out = np.full(len(x), np.nan)
    if len(x) < n:
        return out
    out[n - 1] = x[:n].mean()
    for i in range(n, len(x)):
        out[i] = (out[i - 1] * (n - 1) + x[i]) / n
    return out


def true_range(h, l, c):
    pc = np.concatenate(([c[0]], c[:-1]))
    return np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))


def atr(h, l, c, n=14):
    return rma(true_range(h, l, c), n)


def rsi(c, n=14):
    c = np.asarray(c, float)
    out = np.full(len(c), np.nan)
    if len(c) <= n:
        return out
    d = np.diff(c)
    up = np.where(d > 0, d, 0.0)
    dn = np.where(d < 0, -d, 0.0)
    ru, rd = rma(up, n), rma(dn, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = ru / rd
        val = 100 - 100 / (1 + rs)
    val = np.where(rd == 0, 100.0, val)
    out[1:] = val
    return out


def macd(c, fast=12, slow=26, sig=9):
    ef, es = ema(c, fast), ema(c, slow)
    line = ef - es
    valid = ~np.isnan(line)
    signal = np.full(len(c), np.nan)
    if valid.sum() >= sig:
        first = np.argmax(valid)
        signal[first:] = ema(line[first:], sig)
    return line, signal, line - signal


def adx(h, l, c, n=14):
    """Wilder ADX, seeded from bar 1 (bar 0 has no previous bar)."""
    N = len(c)
    out = np.full(N, np.nan)
    pdi = np.full(N, np.nan)
    mdi = np.full(N, np.nan)
    if N < 2 * n + 1:
        return out, pdi, mdi
    up = h[1:] - h[:-1]
    dn = l[:-1] - l[1:]
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = true_range(h, l, c)[1:]
    atr_, sp, sm = rma(tr, n), rma(pdm, n), rma(mdm, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        pi = 100 * sp / atr_
        mi = 100 * sm / atr_
        dx = 100 * np.abs(pi - mi) / (pi + mi)
    dx = np.nan_to_num(dx, nan=0.0, posinf=0.0)
    ax = np.full(N - 1, np.nan)
    ax[2 * n - 2] = dx[n - 1:2 * n - 1].mean()
    for i in range(2 * n - 1, N - 1):
        ax[i] = (ax[i - 1] * (n - 1) + dx[i]) / n
    out[1:], pdi[1:], mdi[1:] = ax, pi, mi
    return out, pdi, mdi


def bollinger(c, n=20, k=2.0):
    c = np.asarray(c, float)
    mid = sma(c, n)
    sd = np.full(len(c), np.nan)
    for i in range(n - 1, len(c)):
        sd[i] = c[i - n + 1:i + 1].std()
    return mid, mid + k * sd, mid - k * sd


def stochastic(h, l, c, n=14, d=3):
    k = np.full(len(c), np.nan)
    for i in range(n - 1, len(c)):
        hh, ll = h[i - n + 1:i + 1].max(), l[i - n + 1:i + 1].min()
        k[i] = 100 * (c[i] - ll) / (hh - ll) if hh > ll else 50.0
    return k, sma(np.nan_to_num(k, nan=50.0), d)


def heikin_ashi(o, h, l, c):
    hc = (o + h + l + c) / 4.0
    ho = np.empty(len(c))
    ho[0] = (o[0] + c[0]) / 2.0
    for i in range(1, len(c)):
        ho[i] = (ho[i - 1] + hc[i - 1]) / 2.0
    hh = np.maximum(h, np.maximum(ho, hc))
    hl = np.minimum(l, np.minimum(ho, hc))
    return ho, hh, hl, hc


def obv(c, v):
    """On-Balance Volume: running sum of volume, + on a higher close, - on a lower close. Starts at 0."""
    c = np.asarray(c, float)
    v = np.asarray(v, float)
    out = np.zeros(len(c))
    if len(c) > 1:
        out[1:] = np.cumsum(np.sign(np.diff(c)) * v[1:])
    return out


def mfi(h, l, c, v, n=14):
    """Money Flow Index 14: typical price (H+L+C)/3 x volume; flow is positive when the typical price
    rose, negative when it fell; MFI = 100 - 100/(1 + positive/negative) over the last n candles."""
    h, l, c, v = (np.asarray(x, float) for x in (h, l, c, v))
    N = len(c)
    out = np.full(N, np.nan)
    if N <= n:
        return out
    tp = (h + l + c) / 3.0
    flow = tp * v
    d = np.diff(tp)
    pos = np.where(d > 0, flow[1:], 0.0)
    neg = np.where(d < 0, flow[1:], 0.0)
    cp = np.cumsum(np.insert(pos, 0, 0.0))
    cn = np.cumsum(np.insert(neg, 0, 0.0))
    ps = cp[n:] - cp[:-n]          # sum of the last n flows, first value ends at candle n
    ns = cn[n:] - cn[:-n]
    with np.errstate(divide="ignore", invalid="ignore"):
        val = 100.0 - 100.0 / (1.0 + ps / ns)
    val = np.where(ns <= 0, np.where(ps > 0, 100.0, 50.0), val)
    out[n:] = val
    return out


def cci(h, l, c, n=20):
    """Commodity Channel Index 20: (TP - SMA(TP)) / (0.015 x mean absolute deviation), TP = (H+L+C)/3."""
    h, l, c = (np.asarray(x, float) for x in (h, l, c))
    N = len(c)
    out = np.full(N, np.nan)
    if N < n:
        return out
    tp = (h + l + c) / 3.0
    win = np.lib.stride_tricks.sliding_window_view(tp, n)
    ma = win.mean(axis=1)
    md = np.abs(win - ma[:, None]).mean(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        val = (tp[n - 1:] - ma) / (0.015 * md)
    out[n - 1:] = np.where(md > 0, val, 0.0)
    return out
