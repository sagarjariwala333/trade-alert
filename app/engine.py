"""Context: every array and swing set the detectors read.

A detector is called as fn(ctx, i) and returns a list of (name, bias, detail) or (name, bias, detail, target).
target = [(label, price), ...] or None (textbook target, info only).
It may use candles 0..i only. The pattern is 'complete' on candle i.
"""
import numpy as np

from . import config, indicators as I, swings as S

TREND_WINDOW = 10      # candles looked at to judge the trend before a candlestick pattern
TREND_ATR = 2.0        # move needed over that window to call it a trend
WARMUP = 40            # first candle where detectors run (ATR / EMA need history)


class Ctx:
    def __init__(self, candles, tf):
        self.tf = tf
        self.t = candles.t
        self.np_o, self.np_h, self.np_l, self.np_c, self.np_v = (
            np.asarray(a, float) for a in (candles.o, candles.h, candles.l, candles.c, candles.v))
        self.n = len(self.t)
        o, h, l, c = self.np_o, self.np_h, self.np_l, self.np_c
        self.o, self.h, self.l, self.c, self.v = (a.tolist() for a in (o, h, l, c, self.np_v))

        self.np_atr = I.atr(h, l, c, config.ATR_PERIOD)
        self.atr = self.np_atr.tolist()
        self.ema50 = I.ema(c, 50).tolist()
        self.ema200 = I.ema(c, 200).tolist()
        self.rsi = I.rsi(c, 14).tolist()
        m, s, hist = I.macd(c)
        self.macd, self.macd_sig, self.macd_hist = m.tolist(), s.tolist(), hist.tolist()
        a, pdi, mdi = I.adx(h, l, c, 14)
        self.adx, self.pdi, self.mdi = a.tolist(), pdi.tolist(), mdi.tolist()
        bm, bu, bl = I.bollinger(c, 20, 2.0)
        self.bb_mid, self.bb_up, self.bb_lo = bm.tolist(), bu.tolist(), bl.tolist()
        k, d = I.stochastic(h, l, c, 14, 3)
        self.stk, self.std = k.tolist(), d.tolist()
        self.vsma = I.sma(self.np_v, 20).tolist()
        self.obv = I.obv(c, self.np_v).tolist()
        self.mfi = I.mfi(h, l, c, self.np_v, 14).tolist()
        self.cci = I.cci(h, l, c, 20).tolist()
        hao, hah, hal, hac = I.heikin_ashi(o, h, l, c)
        self.ha_o, self.ha_h, self.ha_l, self.ha_c = (x.tolist() for x in (hao, hah, hal, hac))

        # swing sets (all causal)
        self.sw_minor = S.fractal_swings(h, l, 3)          # small swings (structure, levels)
        self.sw_chart = S.zigzag(h, l, self.np_atr, 2.5)   # chart patterns
        self.sw_big = S.zigzag(h, l, self.np_atr, 4.0)     # big patterns, Elliott, harmonic
        self.cache = {}

    # ---- helpers used by detectors ----
    def ok(self, i):
        return i >= WARMUP and self.atr[i] == self.atr[i]

    def body(self, i):
        return abs(self.c[i] - self.o[i])

    def rng(self, i):
        return self.h[i] - self.l[i]

    def upper(self, i):
        return self.h[i] - max(self.o[i], self.c[i])

    def lower(self, i):
        return min(self.o[i], self.c[i]) - self.l[i]

    def bull(self, i):
        return self.c[i] > self.o[i]

    def bear(self, i):
        return self.c[i] < self.o[i]

    def trend_before(self, p):
        """Trend in the TREND_WINDOW candles before candle p: +1 up, -1 down, 0 none."""
        j = p - 1
        if j - TREND_WINDOW < 0 or self.atr[j] != self.atr[j] or self.atr[j] <= 0:
            return 0
        mv = (self.c[j] - self.c[j - TREND_WINDOW]) / self.atr[j]
        if mv >= TREND_ATR:
            return 1
        if mv <= -TREND_ATR:
            return -1
        return 0


def line_at(p1, p2, x):
    """Value at x of the straight line through p1=(x1,y1), p2=(x2,y2)."""
    (x1, y1), (x2, y2) = p1, p2
    if x2 == x1:
        return y1
    return y1 + (y2 - y1) * (x - x1) / (x2 - x1)


def fit_line(points):
    """Least-squares line through [(x,y)...]. Returns (slope, intercept)."""
    xs = np.array([p[0] for p in points], float)
    ys = np.array([p[1] for p in points], float)
    if len(xs) < 2 or xs.max() == xs.min():
        return 0.0, float(ys.mean()) if len(ys) else 0.0
    sl, ic = np.polyfit(xs, ys, 1)
    return float(sl), float(ic)
