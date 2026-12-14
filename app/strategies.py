"""Common Strategy: well-known indicator strategies (one indicator, or a few together) as alerts. Max only.

Each person switches on the ones they want and may change the numbers of each one (the settings: lengths, levels, windows).
A strategy is checked at every candle close, for the pairs and timeframes the person watches, with the person's own numbers,
and says "bullish" or "bearish" when its rule is met on that candle. Information only.

  single  one indicator event.
  mix     one event plus another event or state close together: the event must have come within the last `window`
          candles, and the mix fires once, on the candle where it first holds.

All numbers named in the rule texts are the usual textbook ones and are only the DEFAULTS (placeholders). Every value at
candle i uses candles up to i only. Two mixes also use the app's own signals (RSI divergence, support / resistance, trendline
breaks) and so only their window and OBV length can be changed.
"""
import json
import math

import numpy as np
import sqlalchemy as sa

from . import config, db, indicators as I, scan, strat_math as M
from .models import StrategyHit, UserStrategy, UserStrategyParams
from .patterns.trend_tools import _psar, _supertrend
from .swings import zigzag

GROUP_SINGLE, GROUP_MIX = "single", "mix"
BIAS = {1: "bullish", -1: "bearish"}


# ---------------------------------------------------------------- settings
class P:
    """One setting: name, label shown, default, smallest, largest. int or float comes from the default."""
    def __init__(self, name, label, default, lo, hi):
        self.name, self.label, self.default, self.lo, self.hi = name, label, default, lo, hi
        self.kind = "float" if isinstance(default, float) else "int"

    def info(self):
        return {"name": self.name, "label": self.label, "default": self.default, "min": self.lo, "max": self.hi, "kind": self.kind}

    def clean(self, v):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"{self.label}: give a number")
        if self.kind == "int":
            if v != int(v):
                raise ValueError(f"{self.label}: a whole number")
            v = int(v)
        else:
            v = round(float(v), 4)
        if not self.lo <= v <= self.hi:
            raise ValueError(f"{self.label}: {self.lo} to {self.hi}")
        return v


def _len(name="length", label="Length", d=14, lo=2, hi=500):
    return P(name, label, d, lo, hi)


WINDOW = lambda d=3: P("window", "Window (candles)", d, 1, 10)      # noqa: E731
RSI_LEN = lambda: P("rsi_len", "RSI length", 14, 2, 200)             # noqa: E731
RSI_LEVEL = lambda: P("rsi_level", "RSI level", 50, 1, 99)           # noqa: E731
ADX_LEN = lambda: P("adx_len", "ADX length", 14, 2, 100)             # noqa: E731
ADX_LEVEL = lambda: P("adx_level", "ADX level", 25, 1, 99)           # noqa: E731
EMA_LEN = lambda d: P("ema_len", "EMA length", d, 2, 500)            # noqa: E731
FAST_SLOW = lambda f, s: [P("fast", "Fast", f, 2, 400), P("slow", "Slow", s, 3, 500)]   # noqa: E731
MACD_P = lambda: [P("macd_fast", "MACD fast", 12, 2, 200), P("macd_slow", "MACD slow", 26, 3, 400), P("macd_signal", "MACD signal", 9, 2, 100)]  # noqa: E731


def _fs(p, a="fast", b="slow"):
    return None if p[a] < p[b] else f"{a.replace('_', ' ')} must be smaller than {b.replace('_', ' ')}"


def _macd_rule(p):
    return None if p["macd_fast"] < p["macd_slow"] else "MACD fast must be smaller than MACD slow"


def _ribbon_rule(p):
    return None if all(p[f"l{k}"] < p[f"l{k + 1}"] for k in range(1, 6)) else "The six EMA lengths must go up"


def _lohi(lo, hi, what="low"):
    return lambda p: None if p[lo] < p[hi] else f"{what} level must be below the high level"


# ---------------------------------------------------------------- calculations (memoised per candle set; they take plain numbers)
def kern(fn):
    name = fn.__name__

    def w(ctx, *args):
        c = ctx.cache.setdefault("strat_k", {})
        key = (name,) + args
        if key not in c:
            c[key] = fn(ctx, *args)
        return c[key]
    w.__name__ = name
    return w


def cx(a, b):
    """+1 where a crosses above b on this candle, -1 where it crosses below."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    if b.ndim == 0:
        b = np.full(len(a), float(b))
    out = np.zeros(len(a), int)
    up = (a[:-1] <= b[:-1]) & (a[1:] > b[1:])
    dn = (a[:-1] >= b[:-1]) & (a[1:] < b[1:])
    out[1:] = up.astype(int) - dn.astype(int)
    return out


def flip(d):
    """+1 / -1 on the candle a direction array turns (not from 0)."""
    d = np.asarray(d, int)
    out = np.zeros(len(d), int)
    ch = (d[1:] != d[:-1]) & (d[1:] != 0) & (d[:-1] != 0)
    out[1:] = np.where(ch, d[1:], 0)
    return out


def newly(state_up, state_dn):
    up, dn = np.asarray(state_up, bool), np.asarray(state_dn, bool)
    out = np.zeros(len(up), int)
    out[1:] = (up[1:] & ~up[:-1]).astype(int) - (dn[1:] & ~dn[:-1]).astype(int)
    return out


def levels(x, bull_level, bear_level):
    """+1 when x climbs back above bull_level, -1 when it falls back below bear_level."""
    x = np.asarray(x, float)
    out = np.zeros(len(x), int)
    out[1:] = ((x[:-1] <= bull_level) & (x[1:] > bull_level)).astype(int) - ((x[:-1] >= bear_level) & (x[1:] < bear_level)).astype(int)
    return out


def both_ways(up, dn):
    """Two yes/no arrays (up events, down events) -> +1 / -1 / 0. Both on the same candle says nothing."""
    up, dn = np.asarray(up, bool), np.asarray(dn, bool)
    return np.where(up & ~dn, 1, np.where(dn & ~up, -1, 0))


# the state arrays
@kern
def ema_(ctx, n):
    return I.ema(ctx.np_c, n)


@kern
def rsi_(ctx, n):
    return I.rsi(ctx.np_c, n)


@kern
def adx_(ctx, n):
    return I.adx(ctx.np_h, ctx.np_l, ctx.np_c, n)[0]


@kern
def macd_(ctx, f, s, g):
    return I.macd(ctx.np_c, f, s, g)


@kern
def sqmom_(ctx, n):
    return M.squeeze_momentum(ctx.np_h, ctx.np_l, ctx.np_c, n)


# the events
@kern
def e_ema_price(ctx, n):
    return cx(ctx.np_c, ema_(ctx, n))


@kern
def e_ema_cross(ctx, f, s):
    return cx(ema_(ctx, f), ema_(ctx, s))


@kern
def e_macd_cross(ctx, f, s, g):
    m, sg, _ = macd_(ctx, f, s, g)
    return cx(m, sg)


@kern
def e_macd_zero(ctx, f, s):
    return cx(macd_(ctx, f, s, 9)[0], 0.0)           # the MACD line does not depend on the signal length


@kern
def e_rsi(ctx, n, lo, hi):
    return levels(rsi_(ctx, n), lo, hi)


@kern
def e_stoch(ctx, kn, dn, lo, hi):
    k, d = I.stochastic(ctx.np_h, ctx.np_l, ctx.np_c, kn, dn)
    c = cx(k, d)
    return np.where((c == 1) & (k < lo), 1, np.where((c == -1) & (k > hi), -1, 0))


@kern
def e_stoch_rsi(ctx, rn, sn, ks, ds, lo, hi):
    n = ctx.n
    rsi = rsi_(ctx, rn)
    hh, ll = np.full(n, np.nan), np.full(n, np.nan)
    if n > rn + sn:
        hh[1:], ll[1:] = M.rolling(rsi[1:], sn, np.max), M.rolling(rsi[1:], sn, np.min)
    with np.errstate(divide="ignore", invalid="ignore"):
        raw = np.where(hh > ll, 100 * (rsi - ll) / (hh - ll), 50.0)
    raw = np.where(np.isnan(hh), np.nan, raw)
    k = I.sma(np.nan_to_num(raw, nan=50.0), ks)
    d = I.sma(np.nan_to_num(k, nan=50.0), ds)
    out = np.zeros(n, int)
    for i in range(rn + sn + ks + ds, n):
        if np.isnan(raw[i]) or np.isnan(raw[i - 1]):
            continue
        if k[i] > d[i] and k[i - 1] <= d[i - 1] and k[i] < lo:
            out[i] = 1
        elif k[i] < d[i] and k[i - 1] >= d[i - 1] and k[i] > hi:
            out[i] = -1
    return out


@kern
def e_boll_bounce(ctx, n, mult):
    _, bu, bl = I.bollinger(ctx.np_c, n, mult)
    o, h, l, c = ctx.np_o, ctx.np_h, ctx.np_l, ctx.np_c
    mid, _, _ = I.bollinger(c, n, mult)
    ok = np.zeros(ctx.n, bool)
    ok[1:] = ~(np.isnan(bu[1:]) | np.isnan(bu[:-1]) | np.isnan(bl[1:]) | np.isnan(bl[:-1]) | np.isnan(mid[:-1])) & (mid[:-1] > 0)
    ok[:120] = False                      # the app's own signal starts at candle 120
    return both_ways(ok & (l < bl) & (c > bl) & (c > o), ok & (h > bu) & (c < bu) & (c < o))


@kern
def e_boll_squeeze(ctx, n, mult, pct):
    mid, bu, bl = I.bollinger(ctx.np_c, n, mult)
    c = ctx.np_c
    N = ctx.n
    out = np.zeros(N, int)
    with np.errstate(divide="ignore", invalid="ignore"):
        bw = (bu - bl) / mid
    for i in range(n + 100, N):
        w = bw[i - 100:i]
        if np.isnan(w).any() or not mid[i - 1] > 0 or np.isnan(bu[i]) or np.isnan(bu[i - 1]):
            continue
        if w[-1] <= np.percentile(w, pct):
            if c[i] > bu[i] and c[i - 1] <= bu[i - 1]:
                out[i] = 1
            elif c[i] < bl[i] and c[i - 1] >= bl[i - 1]:
                out[i] = -1
    return out


@kern
def e_keltner(ctx, en, an, mult):
    _, up, lo = M.keltner(ctx.np_h, ctx.np_l, ctx.np_c, en, an, mult)
    c = ctx.np_c
    out = np.zeros(ctx.n, int)
    out[1:] = ((c[:-1] <= up[:-1]) & (c[1:] > up[1:])).astype(int) - ((c[:-1] >= lo[:-1]) & (c[1:] < lo[1:])).astype(int)
    return out


@kern
def e_donchian(ctx, n):
    h, l, c = ctx.np_h, ctx.np_l, ctx.np_c
    hh, ll = M.rolling(h, n, np.max), M.rolling(l, n, np.min)
    out = np.zeros(ctx.n, int)
    if ctx.n > n:
        ph, pl = hh[n - 1:-1], ll[n - 1:-1]
        up, dn = c[n:] > ph, c[n:] < pl
        out[n:] = np.where(up, 1, np.where(dn, -1, 0))
    return out


@kern
def e_adx_di(ctx, n):
    adx, pdi, mdi = I.adx(ctx.np_h, ctx.np_l, ctx.np_c, n)
    return np.where(np.isnan(adx), 0, cx(pdi, mdi))


@kern
def e_ichimoku(ctx, t, k, s):
    h, l, c = ctx.np_h, ctx.np_l, ctx.np_c
    n = ctx.n
    tenkan = (M.rolling(h, t, np.max) + M.rolling(l, t, np.min)) / 2
    kijun = (M.rolling(h, k, np.max) + M.rolling(l, k, np.min)) / 2
    span_a = (tenkan + kijun) / 2
    span_b = (M.rolling(h, s, np.max) + M.rolling(l, s, np.min)) / 2
    top, bot = np.full(n, np.nan), np.full(n, np.nan)
    if n > k:
        top[k:] = np.maximum(span_a[:-k], span_b[:-k])
        bot[k:] = np.minimum(span_a[:-k], span_b[:-k])
    up, dn = np.zeros(n, bool), np.zeros(n, bool)
    for i in range(1, n):
        if not (np.isnan(top[i]) or np.isnan(top[i - 1])):
            if c[i] > top[i] and c[i - 1] <= top[i - 1]:
                up[i] = True
            elif c[i] < bot[i] and c[i - 1] >= bot[i - 1]:
                dn[i] = True
        if not (np.isnan(tenkan[i]) or np.isnan(kijun[i]) or np.isnan(tenkan[i - 1]) or np.isnan(kijun[i - 1])):
            if tenkan[i] > kijun[i] and tenkan[i - 1] <= kijun[i - 1]:
                up[i] = True
            elif tenkan[i] < kijun[i] and tenkan[i - 1] >= kijun[i - 1]:
                dn[i] = True
    return both_ways(up, dn)


@kern
def e_supertrend(ctx, an, mult):
    d = np.array(_supertrend(ctx.np_h, ctx.np_l, ctx.np_c, I.atr(ctx.np_h, ctx.np_l, ctx.np_c, an), mult), int)
    return flip(d)


@kern
def e_psar(ctx, start, step, mx):
    d = np.array(_psar(ctx.np_h, ctx.np_l, start, step, mx), int)
    out = flip(d)
    out[:2] = 0
    return out


@kern
def e_williams(ctx, n, lo, hi):
    h, l, c = ctx.np_h, ctx.np_l, ctx.np_c
    hh, ll = M.rolling(h, n, np.max), M.rolling(l, n, np.min)
    with np.errstate(divide="ignore", invalid="ignore"):
        wr = np.where(hh > ll, -100 * (hh - c) / (hh - ll), -50.0)
    wr = np.where(np.isnan(hh), np.nan, wr)
    return levels(wr, lo, hi)


@kern
def e_awesome(ctx, f, s):
    med = (ctx.np_h + ctx.np_l) / 2
    return cx(I.sma(med, f) - I.sma(med, s), 0.0)


@kern
def e_cci(ctx, n, lvl):
    return levels(I.cci(ctx.np_h, ctx.np_l, ctx.np_c, n), -lvl, lvl)


@kern
def e_mfi(ctx, n, lo, hi):
    return levels(I.mfi(ctx.np_h, ctx.np_l, ctx.np_c, ctx.np_v, n), lo, hi)


@kern
def e_aroon(ctx, n):
    up, dn = M.aroon(ctx.np_h, ctx.np_l, n)
    return cx(up, dn)


@kern
def e_hull(ctx, n):
    h = M.hull(ctx.np_c, n)
    out = np.zeros(len(h), int)
    up = (h[2:] > h[1:-1]) & (h[1:-1] <= h[:-2])
    dn = (h[2:] < h[1:-1]) & (h[1:-1] >= h[:-2])
    out[2:] = up.astype(int) - dn.astype(int)
    return out


@kern
def e_kama(ctx, n, f, s):
    return cx(ctx.np_c, M.kama(ctx.np_c, n, f, s))


@kern
def e_ribbon(ctx, *ls):
    e = [ema_(ctx, n) for n in ls]
    up = np.ones(ctx.n, bool)
    dn = np.ones(ctx.n, bool)
    for x, y in zip(e[:-1], e[1:]):
        up &= x > y
        dn &= x < y
    return newly(up, dn)


@kern
def e_alligator(ctx, jn, tn, ln):
    med = (ctx.np_h + ctx.np_l) / 2.0
    jaw, teeth, lips = M.shift(I.rma(med, jn), 8), M.shift(I.rma(med, tn), 5), M.shift(I.rma(med, ln), 3)
    return newly((lips > teeth) & (teeth > jaw), (lips < teeth) & (teeth < jaw))


@kern
def e_chandelier(ctx, n, mult):
    return flip(M.chandelier(ctx.np_h, ctx.np_l, ctx.np_c, n, mult))


@kern
def e_fisher(ctx, n, ext):
    f, trig = M.fisher(ctx.np_h, ctx.np_l, n)
    c = cx(f, trig)
    return np.where((c == 1) & (trig < -ext), 1, np.where((c == -1) & (trig > ext), -1, 0))


@kern
def e_schaff(ctx, f, s, cy, lo, hi):
    return levels(M.stc(ctx.np_c, f, s, cy), lo, hi)


@kern
def e_connors(ctx, rn, sn, kn, lo, hi):
    return levels(M.connors(ctx.np_c, rn, sn, kn), lo, hi)


@kern
def e_wavetrend(ctx, n1, n2, lvl):
    w1, w2 = M.wavetrend(ctx.np_h, ctx.np_l, ctx.np_c, n1, n2)
    c = cx(w1, w2)
    return np.where((c == 1) & (w1 < -lvl), 1, np.where((c == -1) & (w1 > lvl), -1, 0))


@kern
def e_qqe(ctx, rn, sm, fac):
    return flip(M.qqe(ctx.np_c, rn, sm, fac))


@kern
def e_obv(ctx, n):
    o = ctx.np_c * 0.0 + np.asarray(ctx.obv, float)
    return cx(o, I.sma(o, n))


@kern
def e_pivot(ctx, days):
    return cx(ctx.np_c, M.day_pivot_n(ctx.t, ctx.np_h, ctx.np_l, ctx.np_c, days))


@kern
def e_vwap(ctx, hours):
    if config.TF_MINUTES[ctx.tf] >= hours * 60:      # a candle as long as the VWAP's own day has nothing to cross
        return np.zeros(ctx.n, int)
    return cx(ctx.np_c, M.session_vwap_h(ctx.t, ctx.np_h, ctx.np_l, ctx.np_c, ctx.np_v, hours))


@kern
def e_avwap(ctx, swing):
    n = ctx.n
    h, l, c, o, v = ctx.np_h, ctx.np_l, ctx.np_c, ctx.np_o, ctx.np_v
    sw = zigzag(h, l, ctx.np_atr, swing)
    tp = (h + l + c) / 3
    cpv, cv = np.cumsum(tp * v), np.cumsum(v)

    def avwap(a, i):
        pv = cpv[i] - (cpv[a - 1] if a > 0 else 0.0)
        vv = cv[i] - (cv[a - 1] if a > 0 else 0.0)
        return pv / vv if vv > 0 else math.nan

    up, dn = np.zeros(n, bool), np.zeros(n, bool)
    ptr, ah, al = 0, None, None
    for i in range(n):
        while ptr < len(sw.conf) and sw.conf[ptr] <= i:
            if sw.kind[ptr] == 'H':
                ah = sw.idx[ptr]
            else:
                al = sw.idx[ptr]
            ptr += 1
        if i < 1:
            continue
        if al is not None and al <= i - 1:
            w, wp = avwap(al, i), avwap(al, i - 1)
            if not (math.isnan(w) or math.isnan(wp)):
                if l[i] <= w and c[i] > w and c[i] > o[i] and c[i - 1] > wp:
                    up[i] = True
                elif c[i] < w and c[i - 1] >= wp:
                    dn[i] = True
        if ah is not None and ah <= i - 1:
            w, wp = avwap(ah, i), avwap(ah, i - 1)
            if not (math.isnan(w) or math.isnan(wp)):
                if h[i] >= w and c[i] < w and c[i] < o[i] and c[i - 1] < wp:
                    dn[i] = True
                elif c[i] > w and c[i - 1] <= wp:
                    up[i] = True
    return both_ways(up, dn)


VP_STEP = 10            # the profile is refreshed every this many candles (still only past candles)


@kern
def e_value_area(ctx, window, bins, share):
    n = ctx.n
    h, l, c, v = ctx.np_h, ctx.np_l, ctx.np_c, ctx.np_v
    out = np.zeros(n, int)
    prof, prof_s = None, -1
    for i in range(1, n):
        s = (i // VP_STEP) * VP_STEP
        if s != prof_s:
            prof_s = s
            prof = M.volume_profile(h, l, v, s, window, bins, share / 100.0) if s >= window - 1 else None
        if prof:
            _, vah, val = prof
            if c[i - 1] <= vah < c[i]:
                out[i] = 1
            elif c[i - 1] >= val > c[i]:
                out[i] = -1
    return out


@kern
def e_atr_stop(ctx, n, mult):
    return flip(M.trail_stop(ctx.np_c, I.atr(ctx.np_h, ctx.np_l, ctx.np_c, n), mult))


@kern
def e_renko(ctx, n, mult):
    return M.renko(ctx.np_c, I.atr(ctx.np_h, ctx.np_l, ctx.np_c, n) * mult)


@kern
def e_ttm(ctx, bn, bm, kn, km, minsq):
    h, l, c = ctx.np_h, ctx.np_l, ctx.np_c
    mid, bu, bl = I.bollinger(c, bn, bm)
    e = I.ema(c, kn)
    a = I.atr(h, l, c, kn)
    ku, kl = e + km * a, e - km * a
    mom = c - ((M.rolling(h, bn, np.max) + M.rolling(l, bn, np.min)) / 2 + mid) / 2
    out = np.zeros(ctx.n, int)
    run = 0
    for i in range(ctx.n):
        if np.isnan(bu[i]) or np.isnan(ku[i]):
            run = 0
            continue
        if bu[i] < ku[i] and bl[i] > kl[i]:
            run += 1
        else:
            if run >= minsq and not np.isnan(mom[i]) and mom[i] != 0:
                out[i] = 1 if mom[i] > 0 else -1
            run = 0
    return out


@kern
def e_sqmom(ctx, n):
    return cx(sqmom_(ctx, n), 0.0)


@kern
def e_volbreak(ctx, vn, vmult, bars):
    v, h, l, c = ctx.np_v, ctx.np_h, ctx.np_l, ctx.np_c
    vs = I.sma(v, vn)
    out = np.zeros(ctx.n, int)
    for i in range(max(vn, bars) + 1, ctx.n):
        s = vs[i - 1]
        if s == s and s > 0 and v[i] >= vmult * s:
            if c[i] > h[i - bars:i].max():
                out[i] = 1
            elif c[i] < l[i - bars:i].min():
                out[i] = -1
    return out


# ---------------------------------------------------------------- the list of single strategies
# ---------------------------------------------------------------- price-action and time strategies (CRT, Silver Bullet, Power of 3)
@kern
def e_crt(ctx, min_range, within):
    """Candle Range Theory: a range candle (at least `min_range` x ATR tall); a later candle (within `within` candles) goes past
    its low (bullish) or high (bearish) and closes back inside the range."""
    n, h, l, c, a = ctx.n, ctx.np_h, ctx.np_l, ctx.np_c, ctx.np_atr
    up, dn = np.zeros(n, bool), np.zeros(n, bool)
    for i in range(1, n):
        for m in range(1, within + 1):
            r = i - m
            if r < 0:
                break
            if m > 1 and (h[i - 1] > h[r] or l[i - 1] < l[r]):      # the range was already left: not a fresh sweep
                break
            if not (a[r] > 0 and h[r] - l[r] >= min_range * a[r]):
                continue
            if not l[r] < c[i] < h[r]:                    # must close back inside the range
                continue
            u, d = bool(l[i] < l[r]), bool(h[i] > h[r])
            if u or d:
                up[i], dn[i] = u and not d, d and not u       # both sides taken on one candle says nothing
                break
    return both_ways(up, dn)


@kern
def _ny_clock(ctx):
    """Minute of the day and day number in New York time (daylight saving included) for each candle."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    mod, day = np.zeros(ctx.n, int), np.zeros(ctx.n, int)
    for i, t in enumerate(ctx.t):
        d = datetime.fromtimestamp(int(t) / 1000.0, ny)
        mod[i], day[i] = d.hour * 60 + d.minute, d.toordinal()
    return mod, day


@kern
def e_silver(ctx, start_h, length_h):
    """Silver Bullet: a fair value gap forms inside the New York time window; the first return into it, inside the same window,
    says bullish (gap up) or bearish (gap down). The gap is dropped if a candle closes through it."""
    n, h, l, c = ctx.n, ctx.np_h, ctx.np_l, ctx.np_c
    tfm = config.TF_MINUTES[ctx.tf]
    if tfm > 30 or length_h * 60 < tfm * 5:          # the window must hold several candles
        return np.zeros(n, int)
    mod, day = _ny_clock(ctx)
    a, b = start_h * 60, (start_h + length_h) * 60
    up, dn = np.zeros(n, bool), np.zeros(n, bool)
    gaps, cur = [], None
    for i in range(n):
        inside = a <= mod[i] < b
        if day[i] != cur or not inside:
            gaps = []
            cur = day[i]
        if not inside:
            continue
        keep = []
        for g in gaps:                                # the gaps formed on earlier candles of this window
            if g[0] == 1:
                if c[i] < g[1]:
                    continue
                if l[i] <= g[2]:
                    up[i] = True
                    continue
            else:
                if c[i] > g[2]:
                    continue
                if h[i] >= g[1]:
                    dn[i] = True
                    continue
            keep.append(g)
        gaps = keep
        if i >= 2 and mod[i - 2] >= a and day[i - 2] == day[i]:      # a new gap whose three candles are all inside the window
            if l[i] > h[i - 2]:
                gaps.append((1, h[i - 2], l[i]))
            elif h[i] < l[i - 2]:
                gaps.append((-1, h[i], l[i - 2]))
    return both_ways(up, dn)


@kern
def e_po3(ctx, acc_hours):
    """Power of 3 (accumulate, manipulate, distribute) on the UTC day: the first `acc_hours` make the range; then price sweeps
    ONE side and closes back inside; the alert comes when it then closes past the middle of the range, away from the sweep."""
    n, h, l, c = ctx.n, ctx.np_h, ctx.np_l, ctx.np_c
    tfm = config.TF_MINUTES[ctx.tf]
    out = np.zeros(n, int)
    if tfm >= 240 or acc_hours * 60 < tfm * 3:       # the range needs at least 3 candles
        return out
    t = np.asarray(ctx.t, np.int64)
    day, mod = t // 86_400_000, (t % 86_400_000) // 60_000
    cur, hi, lo, cnt, sw_lo, sw_hi, back_lo, back_hi, done = None, 0.0, 0.0, 0, False, False, False, False, False
    for i in range(n):
        if day[i] != cur:
            cur, hi, lo, cnt, sw_lo, sw_hi, back_lo, back_hi, done = day[i], -math.inf, math.inf, 0, False, False, False, False, False
        if mod[i] < acc_hours * 60:                   # accumulation: the range builds
            hi, lo, cnt = max(hi, h[i]), min(lo, l[i]), cnt + 1
            continue
        if done or cnt < 3 or not hi > lo:
            continue
        mid = (hi + lo) / 2.0
        if l[i] < lo:
            sw_lo = True
        if h[i] > hi:
            sw_hi = True
        if sw_lo and sw_hi:                           # both sides taken: no clean manipulation
            done = True
            continue
        if sw_lo:
            back_lo = c[i] > lo
        if sw_hi:
            back_hi = c[i] < hi
        if sw_lo and back_lo and c[i] > mid:
            out[i], done = 1, True
        elif sw_hi and back_hi and c[i] < mid:
            out[i], done = -1, True
    return out


SPECS = {}
ORDER = []


def _add(key, name, text, group, params, fn, rule):
    SPECS[key] = {"key": key, "name": name, "text": text, "group": group, "params": params, "fn": fn, "rule": rule}
    ORDER.append(key)


def single(key, name, text, params, calc, rule=None):
    _add(key, name, text, GROUP_SINGLE, params, calc, rule)


def mix(key, name, text, params, check, rule=None):
    _add(key, name, text, GROUP_MIX, params, check, rule)


single("ema_price", "EMA 20: Price Cross", "Price closes above (bullish) or below (bearish) the EMA 20.",
       [_len("length", "EMA length", 20)], lambda c, p: e_ema_price(c, p["length"]))
single("ema_9_21", "EMA Cross 9/21", "EMA 9 crosses above (bullish) or below (bearish) EMA 21.",
       FAST_SLOW(9, 21), lambda c, p: e_ema_cross(c, p["fast"], p["slow"]), _fs)
single("ema_20_50", "EMA Cross 20/50", "EMA 20 crosses above (bullish) or below (bearish) EMA 50.",
       FAST_SLOW(20, 50), lambda c, p: e_ema_cross(c, p["fast"], p["slow"]), _fs)
single("golden_cross", "Golden / Death Cross (50/200)", "EMA 50 crosses above (Golden Cross) or below (Death Cross) EMA 200.",
       FAST_SLOW(50, 200), lambda c, p: e_ema_cross(c, p["fast"], p["slow"]), _fs)
single("macd_signal", "MACD Signal Cross", "The MACD line (12/26/9) crosses above or below its signal line.",
       MACD_P(), lambda c, p: e_macd_cross(c, p["macd_fast"], p["macd_slow"], p["macd_signal"]), _macd_rule)
single("macd_zero", "MACD Zero Cross", "The MACD line crosses above or below zero.",
       MACD_P()[:2], lambda c, p: e_macd_zero(c, p["macd_fast"], p["macd_slow"]), _macd_rule)
single("rsi_levels", "RSI 30 / 70", "RSI 14 climbs back above 30 (bullish) or falls back below 70 (bearish).",
       [P("length", "RSI length", 14, 2, 200), P("low", "Low level", 30, 1, 98), P("high", "High level", 70, 2, 99)],
       lambda c, p: e_rsi(c, p["length"], p["low"], p["high"]), _lohi("low", "high"))
single("stochastic", "Stochastic Cross", "Stochastic %K crosses %D below 20 (bullish) or above 80 (bearish).",
       [P("k_len", "%K length", 14, 2, 200), P("d_len", "%D length", 3, 1, 50), P("low", "Low level", 20, 1, 98), P("high", "High level", 80, 2, 99)],
       lambda c, p: e_stoch(c, p["k_len"], p["d_len"], p["low"], p["high"]), _lohi("low", "high"))
single("stoch_rsi", "Stochastic RSI Cross", "Stochastic RSI (14/14/3/3) crosses up from below 20 (bullish) or down from above 80 (bearish).",
       [P("rsi_len", "RSI length", 14, 2, 200), P("stoch_len", "Stochastic length", 14, 2, 200), P("k_len", "%K smoothing", 3, 1, 50),
        P("d_len", "%D smoothing", 3, 1, 50), P("low", "Low level", 20, 1, 98), P("high", "High level", 80, 2, 99)],
       lambda c, p: e_stoch_rsi(c, p["rsi_len"], p["stoch_len"], p["k_len"], p["d_len"], p["low"], p["high"]), _lohi("low", "high"))
single("bollinger_bounce", "Bollinger Band Bounce", "Price pokes outside the lower band and closes back inside on a green candle (bullish), or the upper band on a red candle (bearish).",
       [_len("length", "Length", 20), P("mult", "Width (x deviation)", 2.0, 0.5, 5.0)],
       lambda c, p: e_boll_bounce(c, p["length"], p["mult"]))
single("bollinger_squeeze", "Bollinger Squeeze Breakout", "The bands were tight (narrowest 20% of the last 100 candles), then price closes outside them: up (bullish) or down (bearish).",
       [_len("length", "Length", 20), P("mult", "Width (x deviation)", 2.0, 0.5, 5.0), P("pct", "Tight = lowest % of 100 candles", 20, 1, 50)],
       lambda c, p: e_boll_squeeze(c, p["length"], p["mult"], p["pct"]))
single("keltner", "Keltner Channel Breakout", "Price closes outside the Keltner channel (EMA 20, 2 x ATR 10): above (bullish) or below (bearish).",
       [P("ema_len", "EMA length", 20, 2, 300), P("atr_len", "ATR length", 10, 2, 100), P("mult", "Width (x ATR)", 2.0, 0.5, 6.0)],
       lambda c, p: e_keltner(c, p["ema_len"], p["atr_len"], p["mult"]))
single("donchian", "Donchian 20 Breakout", "Price closes above the 20-candle high (bullish) or below the 20-candle low (bearish).",
       [_len("length", "Length", 20, 2, 300)], lambda c, p: e_donchian(c, p["length"]))
single("adx_di", "ADX +DI / -DI Cross", "+DI crosses above -DI (bullish) or below it (bearish), ADX 14.",
       [_len("length", "ADX length", 14, 2, 100)], lambda c, p: e_adx_di(c, p["length"]))
single("ichimoku", "Ichimoku Cloud and TK Cross", "Price closes through the cloud, or the Tenkan crosses the Kijun (9/26/52).",
       [P("tenkan", "Tenkan", 9, 2, 100), P("kijun", "Kijun", 26, 3, 200), P("senkou", "Senkou B", 52, 4, 400)],
       lambda c, p: e_ichimoku(c, p["tenkan"], p["kijun"], p["senkou"]),
       lambda p: None if p["tenkan"] < p["kijun"] < p["senkou"] else "Tenkan < Kijun < Senkou B")
single("supertrend", "Supertrend Flip", "The Supertrend (10/3) flips to up (bullish) or to down (bearish).",
       [P("atr_len", "ATR length", 10, 2, 100), P("mult", "Factor (x ATR)", 3.0, 0.5, 10.0)],
       lambda c, p: e_supertrend(c, p["atr_len"], p["mult"]))
single("parabolic_sar", "Parabolic SAR Flip", "The Parabolic SAR dots flip below price (bullish) or above price (bearish).",
       [P("start", "Start", 0.02, 0.001, 0.5), P("step", "Step", 0.02, 0.001, 0.5), P("max", "Maximum", 0.2, 0.01, 1.0)],
       lambda c, p: e_psar(c, p["start"], p["step"], p["max"]),
       lambda p: None if p["start"] <= p["max"] and p["step"] <= p["max"] else "Maximum must not be below Start or Step")
single("williams_r", "Williams %R", "Williams %R 14 leaves oversold (-80, bullish) or overbought (-20, bearish).",
       [_len("length", "Length", 14, 2, 200), P("low", "Oversold level", -80, -99, -2), P("high", "Overbought level", -20, -98, -1)],
       lambda c, p: e_williams(c, p["length"], p["low"], p["high"]), _lohi("low", "high", "oversold"))
single("awesome", "Awesome Oscillator Zero Cross", "The Awesome Oscillator (5/34) crosses above or below zero.",
       [P("fast", "Fast", 5, 2, 100), P("slow", "Slow", 34, 3, 300)], lambda c, p: e_awesome(c, p["fast"], p["slow"]), _fs)
single("cci", "CCI 100", "CCI 20 climbs back above -100 (bullish) or falls back below +100 (bearish).",
       [_len("length", "Length", 20, 2, 200), P("level", "Level", 100, 20, 400)], lambda c, p: e_cci(c, p["length"], p["level"]))
single("mfi", "MFI 20 / 80", "Money Flow Index 14 climbs back above 20 (bullish) or falls back below 80 (bearish).",
       [_len("length", "Length", 14, 2, 200), P("low", "Low level", 20, 1, 98), P("high", "High level", 80, 2, 99)],
       lambda c, p: e_mfi(c, p["length"], p["low"], p["high"]), _lohi("low", "high"))
single("aroon", "Aroon Cross", "Aroon Up (25) crosses above (bullish) or below (bearish) Aroon Down.",
       [_len("length", "Length", 25, 2, 300)], lambda c, p: e_aroon(c, p["length"]))
single("hull", "Hull MA Turn", "The Hull Moving Average (21) turns up (bullish) or down (bearish).",
       [_len("length", "Length", 21, 4, 400)], lambda c, p: e_hull(c, p["length"]))
single("kama", "KAMA Price Cross", "Price closes above (bullish) or below (bearish) KAMA (10/2/30).",
       [P("length", "Length", 10, 2, 200), P("fast", "Fast", 2, 1, 50), P("slow", "Slow", 30, 2, 200)],
       lambda c, p: e_kama(c, p["length"], p["fast"], p["slow"]), _fs)
single("ma_ribbon", "Moving Average Ribbon", "EMA 8, 13, 21, 34, 55, 89 line up and fan out: upward (bullish) or downward (bearish).",
       [P(f"l{k}", f"EMA {k}", d, 2, 500) for k, d in enumerate((8, 13, 21, 34, 55, 89), 1)],
       lambda c, p: e_ribbon(c, *[p[f"l{k}"] for k in range(1, 7)]),
       lambda p: _ribbon_rule(p))
single("alligator", "Williams Alligator", "The Alligator wakes up: lips above teeth above jaw (bullish), or the reverse (bearish). Lengths 13/8/5.",
       [P("jaw", "Jaw", 13, 3, 200), P("teeth", "Teeth", 8, 2, 200), P("lips", "Lips", 5, 2, 200)],
       lambda c, p: e_alligator(c, p["jaw"], p["teeth"], p["lips"]),
       lambda p: None if p["lips"] < p["teeth"] < p["jaw"] else "Lips < Teeth < Jaw")
single("chandelier", "Chandelier Exit Flip", "The Chandelier Exit (22, 3 x ATR) flips direction: up (bullish) or down (bearish).",
       [P("length", "Length", 22, 2, 300), P("mult", "Factor (x ATR)", 3.0, 0.5, 10.0)], lambda c, p: e_chandelier(c, p["length"], p["mult"]))
single("fisher", "Fisher Transform Turn", "Fisher (9) crosses its trigger from an extreme low (bullish) or high (bearish).",
       [P("length", "Length", 9, 2, 200), P("extreme", "Extreme level", 1.0, 0.1, 3.0)], lambda c, p: e_fisher(c, p["length"], p["extreme"]))
single("schaff", "Schaff Trend Cycle", "STC (23/50/10) climbs above 25 (bullish) or falls below 75 (bearish).",
       [P("fast", "Fast", 23, 2, 200), P("slow", "Slow", 50, 3, 400), P("cycle", "Cycle", 10, 2, 100), P("low", "Low level", 25, 1, 98), P("high", "High level", 75, 2, 99)],
       lambda c, p: e_schaff(c, p["fast"], p["slow"], p["cycle"], p["low"], p["high"]),
       lambda p: _fs(p) or _lohi("low", "high")(p))
single("connors_rsi", "Connors RSI", "Connors RSI (3/2/100) rebounds from below 10 (bullish) or falls back from above 90 (bearish).",
       [P("rsi_len", "RSI length", 3, 2, 50), P("streak_len", "Streak length", 2, 2, 50), P("rank_len", "Rank length", 100, 10, 400),
        P("low", "Low level", 10, 1, 98), P("high", "High level", 90, 2, 99)],
       lambda c, p: e_connors(c, p["rsi_len"], p["streak_len"], p["rank_len"], p["low"], p["high"]), _lohi("low", "high"))
single("wavetrend", "WaveTrend Cross", "WaveTrend (10/21) crosses up below -53 (bullish) or crosses down above +53 (bearish).",
       [P("n1", "Channel length", 10, 2, 100), P("n2", "Average length", 21, 2, 200), P("level", "Level", 53, 10, 150)],
       lambda c, p: e_wavetrend(c, p["n1"], p["n2"], p["level"]))
single("qqe", "QQE Flip", "The smoothed RSI crosses the QQE line: up (bullish) or down (bearish).",
       [P("rsi_len", "RSI length", 14, 2, 100), P("smooth", "Smoothing", 5, 1, 50), P("factor", "Factor", 4.236, 1.0, 10.0)],
       lambda c, p: e_qqe(c, p["rsi_len"], p["smooth"], p["factor"]))
single("obv", "OBV Cross", "On-Balance Volume crosses above (bullish) or below (bearish) its 20-candle average.",
       [_len("length", "Average length", 20, 2, 300)], lambda c, p: e_obv(c, p["length"]))
single("pivot", "Pivot Point Reclaim", "Price closes above (bullish) or below (bearish) the pivot of the previous UTC day.",
       [P("days", "Days used", 1, 1, 7)], lambda c, p: e_pivot(c, p["days"]))
single("vwap", "VWAP Reclaim", "Price closes above (bullish) or below (bearish) the VWAP of the day (UTC). Not for candles as long as the VWAP's day.",
       [P("hours", "Restart every (hours)", 24, 1, 168)], lambda c, p: e_vwap(c, p["hours"]))
single("anchored_vwap", "Anchored VWAP", "Price bounces from, or breaks through, the VWAP anchored at the last swing.",
       [P("swing", "Swing size (x ATR)", 2.5, 1.0, 8.0)], lambda c, p: e_avwap(c, p["swing"]))
single("value_area", "Volume Profile Breakout", "Price closes out of the value area (70%) of the volume profile of the last 100 candles: above (bullish) or below (bearish).",
       [P("window", "Candles in the profile", 100, 20, 500), P("bins", "Price steps", 40, 10, 200), P("share", "Value area %", 70, 50, 95)],
       lambda c, p: e_value_area(c, p["window"], p["bins"], p["share"]))
single("atr_stop", "ATR Trailing Stop Flip", "Price closes through the ATR trailing stop (14, 3 x ATR): up (bullish) or down (bearish).",
       [P("length", "ATR length", 14, 2, 100), P("mult", "Factor (x ATR)", 3.0, 0.5, 10.0)], lambda c, p: e_atr_stop(c, p["length"], p["mult"]))
single("renko", "Renko Reversal", "Renko bricks (size = ATR 14) turn: the first up brick after down bricks (bullish), or the reverse (bearish).",
       [P("length", "ATR length", 14, 2, 100), P("mult", "Brick (x ATR)", 1.0, 0.2, 5.0)], lambda c, p: e_renko(c, p["length"], p["mult"]))
single("ttm_squeeze", "TTM Squeeze Release", "The squeeze (Bollinger inside Keltner) lasts 6 candles or more, then ends: price pushes up (bullish) or down (bearish).",
       [P("bb_len", "Bollinger length", 20, 2, 200), P("bb_mult", "Bollinger width", 2.0, 0.5, 5.0), P("kc_len", "Keltner length", 20, 2, 200),
        P("kc_mult", "Keltner width", 1.5, 0.5, 5.0), P("min_squeeze", "Least squeeze candles", 6, 1, 50)],
       lambda c, p: e_ttm(c, p["bb_len"], p["bb_mult"], p["kc_len"], p["kc_mult"], p["min_squeeze"]))
single("squeeze_momentum", "Squeeze Momentum Zero Cross", "The squeeze momentum (20) crosses above (bullish) or below (bearish) zero.",
       [_len("length", "Length", 20, 2, 200)], lambda c, p: e_sqmom(c, p["length"]))

single("crt", "CRT (Candle Range Theory)", "A big range candle; the next candle goes past its low and closes back inside (bullish), or goes past its high and closes back inside (bearish).",
       [P("min_range", "Range candle at least (x ATR)", 1.5, 0.0, 10.0), P("within", "Candles to close back (1 = the next one)", 1, 1, 3)],
       lambda c, p: e_crt(c, p["min_range"], p["within"]))
single("silver_bullet", "Silver Bullet (New York)", "A fair value gap forms in the New York window (10:00 to 11:00 by default); the first return into it in the same window says bullish (gap up) or bearish (gap down). For 1m to 30m candles.",
       [P("start", "Window starts (New York hour)", 10, 0, 23), P("length", "Window length (hours)", 1, 1, 4)],
       lambda c, p: e_silver(c, p["start"], p["length"]),
       lambda p: None if p["start"] + p["length"] <= 24 else "The window must end by midnight")
single("power_of_3", "Power of 3 (Accumulate, Manipulate, Distribute)", "The first 8 hours of the UTC day make a range; price sweeps one side, closes back inside, then closes past the middle: bullish after a low sweep, bearish after a high sweep. Once a day. Under 4h.",
       [P("hours", "Range hours (from 00:00 UTC)", 8, 1, 12)], lambda c, p: e_po3(c, p["hours"]))


# ---------------------------------------------------------------- mixes: one event + another event or a state, close together
def win(ctx, arr, b, i, w):
    return any(arr[j] == b for j in range(max(1, i - w + 1), i + 1) if ctx.ok(j))


def side(x, b, level):
    """The state x is on the side b of `level` (bullish = above)."""
    return bool(x > level) if b == 1 else bool(x < level)


def named(ctx, i, pred, b, w):
    want = BIAS[b]
    for j in range(max(1, i - w + 1), i + 1):
        if ctx.ok(j) and any(pred(d) and d["bias"] == want for d in scan.base_raw(ctx, j)):
            return True
    return False


def _above(ctx, i, b, n):
    e = ema_(ctx, n)
    return bool(ctx.np_c[i] > e[i]) if b == 1 else bool(ctx.np_c[i] < e[i])


def _hist(ctx, p):
    return macd_(ctx, p["macd_fast"], p["macd_slow"], p["macd_signal"])[2]


mix("mix_ema_rsi", "EMA Cross + RSI", "EMA 9/21 cross, and RSI 14 is on the same side of 50.",
    FAST_SLOW(9, 21) + [WINDOW(), RSI_LEN(), RSI_LEVEL()],
    lambda c, i, b, p: win(c, e_ema_cross(c, p["fast"], p["slow"]), b, i, p["window"]) and side(rsi_(c, p["rsi_len"])[i], b, p["rsi_level"]), _fs)
mix("mix_ema_adx", "EMA Cross + ADX", "EMA 9/21 cross, and ADX 14 is above 25 (a real trend).",
    FAST_SLOW(9, 21) + [WINDOW(), ADX_LEN(), ADX_LEVEL()],
    lambda c, i, b, p: win(c, e_ema_cross(c, p["fast"], p["slow"]), b, i, p["window"]) and bool(adx_(c, p["adx_len"])[i] > p["adx_level"]), _fs)
mix("mix_macd_rsi", "MACD Cross + RSI", "MACD signal cross, and RSI 14 is on the same side of 50.",
    MACD_P() + [WINDOW(), RSI_LEN(), RSI_LEVEL()],
    lambda c, i, b, p: win(c, e_macd_cross(c, p["macd_fast"], p["macd_slow"], p["macd_signal"]), b, i, p["window"]) and side(rsi_(c, p["rsi_len"])[i], b, p["rsi_level"]), _macd_rule)
mix("mix_macd_ema200", "MACD Cross + EMA 200", "MACD signal cross in the direction of the EMA 200 (price above it for bullish, below for bearish).",
    MACD_P() + [WINDOW(), P("ema_len", "EMA length", 200, 2, 500)],
    lambda c, i, b, p: win(c, e_macd_cross(c, p["macd_fast"], p["macd_slow"], p["macd_signal"]), b, i, p["window"]) and _above(c, i, b, p["ema_len"]), _macd_rule)


def _boll_rsi(c, i, b, p):
    r = rsi_(c, p["rsi_len"])[max(0, i - p["window"] + 1):i + 1]
    r = r[~np.isnan(r)]
    if not len(r) or not win(c, e_boll_bounce(c, p["bb_len"], p["bb_mult"]), b, i, p["window"]):
        return False
    return bool(r.min() <= p["rsi_low"]) if b == 1 else bool(r.max() >= p["rsi_high"])


mix("mix_bollinger_rsi", "Bollinger + RSI", "A Bollinger band bounce, and RSI 14 was at 30 or lower (bullish) or 70 or higher (bearish) in the last 3 candles.",
    [_len("bb_len", "Bollinger length", 20), P("bb_mult", "Bollinger width", 2.0, 0.5, 5.0), WINDOW(), RSI_LEN(),
     P("rsi_low", "RSI low level", 30, 1, 98), P("rsi_high", "RSI high level", 70, 2, 99)], _boll_rsi, _lohi("rsi_low", "rsi_high", "RSI low"))
mix("mix_squeeze_volume", "Bollinger Squeeze + Volume", "A Bollinger squeeze breakout and a volume breakout (2 x the average volume, beyond the 20-candle high or low) in the same direction.",
    [_len("bb_len", "Bollinger length", 20), P("bb_mult", "Bollinger width", 2.0, 0.5, 5.0), P("pct", "Tight = lowest % of 100 candles", 20, 1, 50), WINDOW(),
     _len("vol_len", "Volume average length", 20, 2, 200), P("vol_mult", "Volume x average", 2.0, 1.0, 10.0), P("bars", "Breakout candles", 20, 2, 200)],
    lambda c, i, b, p: win(c, e_boll_squeeze(c, p["bb_len"], p["bb_mult"], p["pct"]), b, i, p["window"])
    and win(c, e_volbreak(c, p["vol_len"], p["vol_mult"], p["bars"]), b, i, p["window"]))
mix("mix_stoch_macd", "Stochastic + MACD", "Stochastic cross, and the MACD histogram is on the same side of zero.",
    [P("k_len", "%K length", 14, 2, 200), P("d_len", "%D length", 3, 1, 50), P("low", "Low level", 20, 1, 98), P("high", "High level", 80, 2, 99), WINDOW()] + MACD_P(),
    lambda c, i, b, p: win(c, e_stoch(c, p["k_len"], p["d_len"], p["low"], p["high"]), b, i, p["window"]) and side(_hist(c, p)[i], b, 0),
    lambda p: _lohi("low", "high")(p) or _macd_rule(p))
mix("mix_ichimoku_rsi", "Ichimoku + RSI", "Ichimoku cloud break or TK cross, and RSI 14 is on the same side of 50.",
    [P("tenkan", "Tenkan", 9, 2, 100), P("kijun", "Kijun", 26, 3, 200), P("senkou", "Senkou B", 52, 4, 400), WINDOW(), RSI_LEN(), RSI_LEVEL()],
    lambda c, i, b, p: win(c, e_ichimoku(c, p["tenkan"], p["kijun"], p["senkou"]), b, i, p["window"]) and side(rsi_(c, p["rsi_len"])[i], b, p["rsi_level"]),
    lambda p: None if p["tenkan"] < p["kijun"] < p["senkou"] else "Tenkan < Kijun < Senkou B")
mix("mix_vwap_ema", "VWAP + EMA 50", "VWAP reclaim, and price is on the same side of the EMA 50. Not for candles as long as the VWAP's day.",
    [P("hours", "VWAP restarts every (hours)", 24, 1, 168), WINDOW(), P("ema_len", "EMA length", 50, 2, 500)],
    lambda c, i, b, p: win(c, e_vwap(c, p["hours"]), b, i, p["window"]) and _above(c, i, b, p["ema_len"]))
mix("mix_vwap_rsi", "VWAP + RSI", "VWAP reclaim, and RSI 14 is on the same side of 50. Not for candles as long as the VWAP's day.",
    [P("hours", "VWAP restarts every (hours)", 24, 1, 168), WINDOW(), RSI_LEN(), RSI_LEVEL()],
    lambda c, i, b, p: win(c, e_vwap(c, p["hours"]), b, i, p["window"]) and side(rsi_(c, p["rsi_len"])[i], b, p["rsi_level"]))
mix("mix_ttm_momentum", "Squeeze Release + Momentum", "The squeeze ends, and the squeeze momentum points the same way.",
    [P("bb_len", "Bollinger length", 20, 2, 200), P("bb_mult", "Bollinger width", 2.0, 0.5, 5.0), P("kc_len", "Keltner length", 20, 2, 200),
     P("kc_mult", "Keltner width", 1.5, 0.5, 5.0), P("min_squeeze", "Least squeeze candles", 6, 1, 50), WINDOW()],
    lambda c, i, b, p: win(c, e_ttm(c, p["bb_len"], p["bb_mult"], p["kc_len"], p["kc_mult"], p["min_squeeze"]), b, i, p["window"]) and side(sqmom_(c, p["bb_len"])[i], b, 0))
mix("mix_sar_adx", "Parabolic SAR + ADX", "Parabolic SAR flip, and ADX 14 is above 25.",
    [P("start", "SAR start", 0.02, 0.001, 0.5), P("step", "SAR step", 0.02, 0.001, 0.5), P("max", "SAR maximum", 0.2, 0.01, 1.0), WINDOW(), ADX_LEN(), ADX_LEVEL()],
    lambda c, i, b, p: win(c, e_psar(c, p["start"], p["step"], p["max"]), b, i, p["window"]) and bool(adx_(c, p["adx_len"])[i] > p["adx_level"]),
    lambda p: None if p["start"] <= p["max"] and p["step"] <= p["max"] else "SAR maximum must not be below start or step")
mix("mix_ribbon_macd", "MA Ribbon + MACD", "The EMA ribbon fans out, and the MACD histogram is on the same side of zero.",
    [P(f"l{k}", f"EMA {k}", d, 2, 500) for k, d in enumerate((8, 13, 21, 34, 55, 89), 1)] + [WINDOW()] + MACD_P(),
    lambda c, i, b, p: win(c, e_ribbon(c, *[p[f"l{k}"] for k in range(1, 7)]), b, i, p["window"]) and side(_hist(c, p)[i], b, 0),
    lambda p: _ribbon_rule(p) or _macd_rule(p))
mix("mix_rsidiv_sr", "RSI Divergence + Support / Resistance", "An RSI divergence and a support or resistance signal in the same direction (the app's own signals; only the window can be changed).",
    [WINDOW()],
    lambda c, i, b, p: named(c, i, lambda d: d["family"] == "Divergence" and "RSI" in d["name"], b, p["window"])
    and named(c, i, lambda d: d["family"] == "Support & Resistance", b, p["window"]))
mix("mix_donchian_atr", "Donchian Breakout + ATR Stop", "A Donchian 20 breakout and an ATR trailing stop flip in the same direction.",
    [_len("length", "Donchian length", 20, 2, 300), P("atr_len", "ATR length", 14, 2, 100), P("mult", "Factor (x ATR)", 3.0, 0.5, 10.0), WINDOW()],
    lambda c, i, b, p: win(c, e_donchian(c, p["length"]), b, i, p["window"]) and win(c, e_atr_stop(c, p["atr_len"], p["mult"]), b, i, p["window"]))
mix("mix_obv_trend", "OBV Cross + Trendline Break", "OBV crosses its average, and a trendline is broken in the same direction (the app's own trendline signal; the OBV length and window can be changed).",
    [_len("length", "OBV average length", 20, 2, 300), WINDOW()],
    lambda c, i, b, p: win(c, e_obv(c, p["length"]), b, i, p["window"])
    and named(c, i, lambda d: d["family"] == "Trendline & Channels" and "Break" in d["name"], b, p["window"]))

mix("mix_sweep_fvg", "Liquidity Sweep + FVG", "A liquidity sweep and a fair value gap formed in the same direction (the app's own ICT signals; only the window can be changed).",
    [WINDOW()],
    lambda c, i, b, p: named(c, i, lambda d: d["family"] == "ICT" and "Liquidity Sweep" in d["name"], b, p["window"])
    and named(c, i, lambda d: d["family"] == "ICT" and d["name"].endswith("FVG formed"), b, p["window"]))


# ---------------------------------------------------------------- settings: check, save, canonical form
KEYS = list(ORDER)
NAME = {k: SPECS[k]["name"] for k in KEYS}
SINGLE_KEYS = [k for k in KEYS if SPECS[k]["group"] == GROUP_SINGLE]
MIX_KEYS = [k for k in KEYS if SPECS[k]["group"] == GROUP_MIX]
MAX_CANON = 800


def defaults(key):
    return {p.name: p.default for p in SPECS[key]["params"]}


def clean_params(key, raw):
    """The full settings of one strategy from a (partial) dict: checked, filled with the defaults. Raises ValueError."""
    spec = SPECS.get(key)
    if spec is None:
        raise ValueError("no such strategy")
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("the settings are not right")
    known = {p.name: p for p in spec["params"]}
    for k in raw:
        if k not in known:
            raise ValueError("that setting does not exist")
    out = {}
    for name, par in known.items():
        out[name] = par.clean(raw[name]) if name in raw else par.default
    if spec["rule"]:
        bad = spec["rule"](out)
        if bad:
            raise ValueError(bad[:1].upper() + bad[1:])
    return out


def canon(p):
    return json.dumps(p, sort_keys=True, separators=(",", ":"))


def describe(key, p):
    """The numbers of a strategy as words: "Fast 12, Slow 26" (only the ones that differ from the defaults)."""
    d = defaults(key)
    bits = [f"{par.label} {p[par.name]}" for par in SPECS[key]["params"] if p.get(par.name) != d[par.name]]
    return ", ".join(bits)


def catalog(keys=None):
    """The strategies as the screens show them. keys = only these (None = all)."""
    return [{"key": k, "name": SPECS[k]["name"], "text": SPECS[k]["text"], "group": SPECS[k]["group"],
             "params": [p.info() for p in SPECS[k]["params"]]} for k in KEYS if keys is None or k in keys]


# ---------------------------------------------------------------- what fires
def ev(ctx, key, j, p=None):
    """+1 / -1 / 0: what single strategy `key` says on candle j (with settings p, the defaults when not given)."""
    if j < 1 or j >= ctx.n or not ctx.ok(j):
        return 0
    spec = SPECS[key]
    return int(spec["fn"](ctx, p or defaults(key))[j])


def mix_true(ctx, key, i, b, p=None):
    try:
        return bool(SPECS[key]["fn"](ctx, i, b, p or defaults(key)))
    except (IndexError, ValueError, TypeError):
        return False


def fires(ctx, key, i, p):
    """[bias, ...] this strategy gives on candle i with settings p. A mix gives its answer only on the candle where it first holds."""
    spec = SPECS[key]
    if spec["group"] == GROUP_SINGLE:
        b = ev(ctx, key, i, p)
        return [BIAS[b]] if b else []
    return [BIAS[b] for b in (1, -1) if mix_true(ctx, key, i, b, p) and not mix_true(ctx, key, i - 1, b, p)]


def at_for(ctx, i, wanted):
    """wanted = [(key, canonical settings), ...]. Returns [[key, bias, canonical settings], ...] for the ones met on candle i."""
    out = []
    if not ctx.ok(i):
        return out
    for key, cn in wanted:
        if key not in SPECS:
            continue
        try:
            p = json.loads(cn)
        except ValueError:
            continue
        for bias in fires(ctx, key, i, p):
            out.append([key, bias, cn])
    return out


def at(ctx, i):
    """[(key, bias)] with every strategy on its default settings (used for testing and as the reference)."""
    return [(k, b) for k, b, _ in at_for(ctx, i, [(k, canon(defaults(k))) for k in KEYS])]


# ---------------------------------------------------------------- what a person switched on, and what fired for them
KEEP_HITS = 100
SHOW_HITS = 30


def allowed(u):
    from . import plans
    return bool(plans.of(u).get("strategies"))


def keys_of(plan):
    """The strategies a plan (as a dict) can use: none if its tab is off, else every one or only the ticked ones."""
    if not plan.get("strategies"):
        return []
    ticked = plan.get("strategy_keys")
    return list(KEYS) if ticked is None else [k for k in KEYS if k in set(ticked)]


def available(u):
    """The strategies this person's plan can use now (a promotion counts)."""
    from . import plans
    return keys_of(plans.of(u))


def shown_to(u):
    """What the Strategies screen lists: the person's own ones, or (if the tab is off for them) what the Pro Max plan has."""
    from . import plans
    return available(u) if allowed(u) else keys_of(plans.effective("max"))


def enabled(uid):
    from . import users
    rows = users._run(lambda s: s.scalars(sa.select(UserStrategy.key).where(UserStrategy.user_id == uid)).all())
    on = set(rows)
    return [k for k in KEYS if k in on]


def saved(uid):
    """{key: full settings} for the strategies where the person changed something."""
    from . import users
    rows = users._run(lambda s: s.execute(sa.select(UserStrategyParams.key, UserStrategyParams.params).where(UserStrategyParams.user_id == uid)).all())
    out = {}
    for k, raw in rows:
        if k not in SPECS:
            continue
        try:
            out[k] = clean_params(k, json.loads(raw))
        except ValueError:
            continue                     # a saved number that no longer fits the limits: the defaults are used
    return out


def settings_of(uid, key, _saved=None):
    got = (_saved if _saved is not None else saved(uid)).get(key)
    return got if got is not None else defaults(key)


def set_enabled(u, key, on):
    from . import users
    if not allowed(u):
        raise ValueError("the Common Strategy tab is in the Pro Max plan")
    if not isinstance(on, bool) or not isinstance(key, str) or key not in NAME:
        raise ValueError("no such strategy")
    if on:
        if key not in available(u):
            raise ValueError("that strategy is not in your plan")
        users._run(lambda s: db.insert_ignore(s, UserStrategy, {"user_id": u["id"], "key": key}))
    else:
        users._run(lambda s: s.execute(sa.delete(UserStrategy).where(UserStrategy.user_id == u["id"], UserStrategy.key == key)))


def set_all(u, on):
    from . import users
    if not allowed(u):
        raise ValueError("the Common Strategy tab is in the Pro Max plan")
    if not isinstance(on, bool):
        raise ValueError("on or off?")

    can = available(u)

    def go(s):
        s.execute(sa.delete(UserStrategy).where(UserStrategy.user_id == u["id"]))
        if on and can:
            s.execute(sa.insert(UserStrategy), [{"user_id": u["id"], "key": k} for k in can])
    users._run(go)


def set_params(u, key, raw):
    """Save the person's own numbers for one strategy. Only what differs from the defaults is kept. Returns the full settings."""
    from . import plans, users
    if not allowed(u):
        raise ValueError("the Common Strategy tab is in the Pro Max plan")
    if not plans.can_edit_params(u):
        raise ValueError("changing the numbers is in the Pro Max plan")
    if not isinstance(key, str) or key not in SPECS:
        raise ValueError("no such strategy")
    if key not in available(u):
        raise ValueError("that strategy is not in your plan")
    p = clean_params(key, raw)
    d = defaults(key)
    diff = {k: v for k, v in p.items() if v != d[k]}
    if diff:
        row = {"user_id": u["id"], "key": key, "params": json.dumps(diff)}
        users._run(lambda s: db.upsert(s, UserStrategyParams, row))
    else:
        users._run(lambda s: s.execute(sa.delete(UserStrategyParams).where(UserStrategyParams.user_id == u["id"], UserStrategyParams.key == key)))
    return p


def reset_params(u, key):
    from . import users
    if not allowed(u):
        raise ValueError("the Common Strategy tab is in the Pro Max plan")
    if not isinstance(key, str) or key not in SPECS:
        raise ValueError("no such strategy")
    users._run(lambda s: s.execute(sa.delete(UserStrategyParams).where(UserStrategyParams.user_id == u["id"], UserStrategyParams.key == key)))


def needs(u):
    """[(key, canonical settings)] this person wants checked."""
    s = saved(u["id"])
    can = set(available(u))
    return [(k, canon(settings_of(u["id"], k, s))) for k in enabled(u["id"]) if k in can]


def wanted(symbol, tf):
    """Everything somebody wants checked for this pair and timeframe: sorted, no repeats. (Nothing = no need to calculate.)"""
    from . import users
    out = set()
    for u in users.recipients(symbol, tf):
        if allowed(u):
            out.update(needs(u))
    return sorted(out)


def hits(uid, limit_=SHOW_HITS):
    from . import users
    q = (sa.select(StrategyHit.key, StrategyHit.symbol, StrategyHit.tf, StrategyHit.close_t, StrategyHit.bias)
         .where(StrategyHit.user_id == uid).order_by(StrategyHit.created.desc(), StrategyHit.close_t.desc()).limit(limit_))
    rows = users._run(lambda s: s.execute(q).all())
    return [{"key": r[0], "name": NAME.get(r[0], r[0]), "symbol": r[1], "tf": r[2], "close_t": r[3], "bias": r[4]} for r in rows]


def record_hit(uid, key, symbol, tf, close_t, bias, now=None):
    """Keep the hit. False if it was already kept (so nobody is told twice for the same close)."""
    import time
    from . import users
    now = now if now is not None else time.time()

    def go(s):
        n = db.insert_ignore(s, StrategyHit, {"user_id": uid, "key": key, "symbol": symbol, "tf": tf, "close_t": int(close_t),
                                              "bias": bias, "created": now})
        # keep only the newest KEEP_HITS hits of this person
        extra = s.execute(sa.select(StrategyHit.key, StrategyHit.symbol, StrategyHit.tf, StrategyHit.close_t)
                          .where(StrategyHit.user_id == uid).order_by(StrategyHit.created.desc(), StrategyHit.close_t.desc())
                          .offset(KEEP_HITS).limit(1_000_000)).all()
        for k_, sym, t_f, c_t in extra:
            s.execute(sa.delete(StrategyHit).where(StrategyHit.user_id == uid, StrategyHit.key == k_, StrategyHit.symbol == sym,
                                                   StrategyHit.tf == t_f, StrategyHit.close_t == c_t))
        return n == 1
    return users._run(go)


def clean_fired(fired):
    """The list the runner hands over, checked: [[key, bias, canonical settings], ...] with known keys and good text only."""
    out = []
    if not isinstance(fired, (list, tuple)):
        return out
    for f in fired:
        if isinstance(f, (list, tuple)) and len(f) == 3 and f[0] in NAME and f[1] in ("bullish", "bearish") \
                and isinstance(f[2], str) and len(f[2]) <= MAX_CANON and (f[0], f[1], f[2]) not in out:
            out.append((f[0], f[1], f[2]))
    return out
