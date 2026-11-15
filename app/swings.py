"""Swing points, built so that nothing is known before it is confirmed.

A swing carries its own index (idx) and the candle where it became known
(conf). A detector reading candle i may only use swings with conf <= i.
"""
from bisect import bisect_right
import math


class SwingSet:
    def __init__(self):
        self.kind = []     # 'H' or 'L'
        self.idx = []      # candle of the swing itself
        self.price = []
        self.conf = []     # candle where the swing was confirmed (non-decreasing)

    def add(self, kind, idx, price, conf):
        self.kind.append(kind)
        self.idx.append(idx)
        self.price.append(price)
        self.conf.append(conf)

    def n_upto(self, i):
        return bisect_right(self.conf, i)

    def last(self, i, m, kind=None):
        """Last m swings known at candle i, oldest first, as (kind, idx, price)."""
        n = self.n_upto(i)
        out = []
        j = n - 1
        while j >= 0 and len(out) < m:
            if kind is None or self.kind[j] == kind:
                out.append((self.kind[j], self.idx[j], self.price[j]))
            j -= 1
        out.reverse()
        return out

    def window(self, i, first_idx, kind=None):
        """Swings known at candle i whose own candle is >= first_idx, oldest first."""
        n = self.n_upto(i)
        out = []
        for j in range(n - 1, -1, -1):
            if self.idx[j] < first_idx:
                break
            if kind is None or self.kind[j] == kind:
                out.append((self.kind[j], self.idx[j], self.price[j]))
        out.reverse()
        return out


def fractal_swings(h, l, k):
    """Swing high = higher than k candles on each side (ties: earlier one wins).
    Known k candles after it happened."""
    ss = SwingSet()
    n = len(h)
    events = []
    for j in range(k, n - k):
        if h[j] > max(h[j - k:j]) and h[j] > max(h[j + 1:j + k + 1]):
            events.append((j + k, 0, 'H', j, float(h[j])))
        if l[j] < min(l[j - k:j]) and l[j] < min(l[j + 1:j + k + 1]):
            events.append((j + k, 1, 'L', j, float(l[j])))
    events.sort()
    for conf, _, kind, idx, price in events:
        ss.add(kind, idx, price, conf)
    return ss


def zigzag(h, l, atr, mult):
    """Causal zigzag. A swing is confirmed when price turns back by mult * ATR
    (ATR taken on the confirming candle). Swings alternate H, L, H, L."""
    ss = SwingSet()
    n = len(h)
    direction = 0           # +1 tracking a high, -1 tracking a low
    ext_i, ext_p = 0, 0.0
    hi_i, hi_p = 0, -math.inf
    lo_i, lo_p = 0, math.inf
    for i in range(n):
        a = atr[i]
        if a != a:          # NaN
            if h[i] > hi_p:
                hi_i, hi_p = i, float(h[i])
            if l[i] < lo_p:
                lo_i, lo_p = i, float(l[i])
            continue
        thr = mult * a
        if direction == 0:
            if h[i] > hi_p:
                hi_i, hi_p = i, float(h[i])
            if l[i] < lo_p:
                lo_i, lo_p = i, float(l[i])
            if hi_p - lo_p >= thr:
                if lo_i < hi_i:
                    ss.add('L', lo_i, lo_p, i)
                    direction, ext_i, ext_p = 1, hi_i, hi_p
                else:
                    ss.add('H', hi_i, hi_p, i)
                    direction, ext_i, ext_p = -1, lo_i, lo_p
            continue
        if direction == 1:
            if h[i] > ext_p:
                ext_i, ext_p = i, float(h[i])
            elif ext_p - l[i] >= thr:
                ss.add('H', ext_i, ext_p, i)
                direction, ext_i, ext_p = -1, i, float(l[i])
        else:
            if l[i] < ext_p:
                ext_i, ext_p = i, float(l[i])
            elif h[i] - ext_p >= thr:
                ss.add('L', ext_i, ext_p, i)
                direction, ext_i, ext_p = 1, i, float(h[i])
    return ss
