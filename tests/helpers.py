import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
from app.data import Candles
from app.engine import Ctx

TF_MS = 3600_000


def make_candles(rows, tf_ms=TF_MS):
    a = np.array(rows, float)           # rows of (o, h, l, c, v?)
    n = len(a)
    v = a[:, 4] if a.shape[1] > 4 else np.full(n, 100.0)
    t = (np.arange(n) * tf_ms + 1_600_000_000_000).astype(np.int64)
    return Candles(t, a[:, 0], a[:, 1], a[:, 2], a[:, 3], v)


def trend_prefix(direction, n=60, start=200.0, step=1.0, wick=0.3):
    rows, p = [], start
    for _ in range(n):
        o, c = p, p + direction * step
        rows.append((o, max(o, c) + wick, min(o, c) - wick, c))
        p = c
    return rows


def ctx_from(rows, tf="1h"):
    return Ctx(make_candles(rows), tf)


def names_at(ctx, i, fn):
    return [r[0] for r in fn(ctx, i)]


def path_rows(waypoints, wick=0.2):
    """Candles that follow straight lines between (index, price) waypoints."""
    xs = [w[0] for w in waypoints]
    ys = [w[1] for w in waypoints]
    n = xs[-1] + 1
    closes = np.interp(np.arange(n), xs, ys)
    rows, prev = [], closes[0]
    for k in range(n):
        o, c = prev, closes[k]
        rows.append((o, max(o, c) + wick, min(o, c) - wick, c))
        prev = c
    return rows


def fires(ctx, fn, name):
    return [i for i in range(ctx.n) if any(r[0] == name for r in fn(ctx, i))]
