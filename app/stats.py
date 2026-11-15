"""Past-data side: for every pattern, count what happened 10 candles later.

up / down = candle i+10 closed more than 1 ATR(14) above / below the pattern candle's close,
sideways = anything in between. History is scanned once, then updated one candle at a time.
"""
import threading

from sqlalchemy import func, select

from . import config, data, db, scan
from .models import Candle, Event, ScanMeta
from .engine import Ctx, WARMUP

UPDATE_WINDOW = 1500        # candles rebuilt on each incremental update
_lock = threading.Lock()


def scanned_t(symbol, tf):
    with _lock:
        return db.run(lambda s: s.scalar(select(ScanMeta.scanned_t).where(ScanMeta.symbol == symbol, ScanMeta.tf == tf)))


def update(symbol, tf, progress=None):
    """Scan every candle that now has its 10-candle outcome and is not scanned yet.
    Returns the number of new events stored."""
    done_t = scanned_t(symbol, tf)
    full = done_t is None
    candles = data.load(symbol, tf) if full else data.load(symbol, tf, last_n=UPDATE_WINDOW)
    n = len(candles)
    if n < WARMUP + config.LOOK_AHEAD + 2:
        return 0
    ctx = Ctx(candles, tf)
    last_i = n - 1 - config.LOOK_AHEAD
    if full:
        start = WARMUP
    else:
        idx = [k for k in range(max(0, last_i - UPDATE_WINDOW), last_i + 1) if candles.t[k] > done_t]
        if not idx:
            return 0
        start = idx[0]
    if start > last_i:
        return 0
    rows = []
    total = last_i - start + 1
    for i, dets in scan.scan_range(ctx, start, last_i):
        if progress and (i - start) % 2000 == 0:
            progress(i - start, total)
        if not dets:
            continue
        oc = scan.outcome(ctx, i)
        if oc is None:
            continue
        for d in dets:
            rows.append({"symbol": symbol, "tf": tf, "pattern": d["name"], "family": d["family"], "t": int(ctx.t[i]), "outcome": oc})
    nc = candle_count(symbol, tf)          # read before taking the lock (it takes it too)
    meta = {"symbol": symbol, "tf": tf, "scanned_t": int(ctx.t[last_i]), "n_candles": nc}

    def go(ses):
        db.upsert_many(ses, Event, rows)
        db.upsert(ses, ScanMeta, meta)
    with _lock:
        db.run(go)
    return len(rows)


def candle_count(symbol, tf):
    with _lock:
        return int(db.run(lambda s: s.scalar(select(func.count()).select_from(Candle).where(Candle.symbol == symbol, Candle.tf == tf))) or 0)


def past_probabilities(symbol, tf, pattern):
    """{'n', 'up', 'down', 'sideways' (percent), 'counts', 'few', 'candles'}"""
    q = (select(Event.outcome, func.count()).where(Event.symbol == symbol, Event.tf == tf, Event.pattern == pattern)
         .group_by(Event.outcome))
    with _lock:
        rows = db.run(lambda s: s.execute(q).all())
    counts = {"up": 0, "down": 0, "sideways": 0}
    for oc, k in rows:
        counts[oc] = k
    n = sum(counts.values())
    nc = candle_count(symbol, tf)
    out = {"n": n, "counts": counts, "candles": nc, "few": data.is_few(tf, nc)}
    for k in counts:
        out[k] = round(100.0 * counts[k] / n, 1) if n else None
    return out
