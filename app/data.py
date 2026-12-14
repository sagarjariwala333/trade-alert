"""Candle data: Binance USDT-M futures klines (or SPOT klines for a pair written BTCUSDT.SPOT), cached in SQLite.

Only CLOSED candles are stored. Times are UTC milliseconds (Binance open time).
"""
import time
import threading
import numpy as np
from sqlalchemy import func, select

from . import config, db
from .models import Candle

DEFAULT_START_MS = 1567296000000  # 2019-09-01 UTC (Binance futures launch; spot coins that are younger simply start later)
_lock = threading.Lock()


class Candles:
    def __init__(self, t, o, h, l, c, v):
        self.t, self.o, self.h, self.l, self.c, self.v = t, o, h, l, c, v

    def __len__(self):
        return len(self.t)

    def tail(self, n):
        return Candles(*(a[-n:] for a in (self.t, self.o, self.h, self.l, self.c, self.v)))


def fetch_klines(symbol, tf, start_ms, end_ms=None, session=None, limit=1500):
    """One page of klines from Binance. Retries on rate limits / server errors."""
    import requests
    s = session or requests
    params = {"symbol": symbol, "interval": tf, "startTime": int(start_ms), "limit": limit}
    if end_ms:
        params["endTime"] = int(end_ms)
    if config.is_spot(symbol):
        url, params["symbol"] = config.BINANCE_SPOT + "/api/v3/klines", config.base_of(symbol)
    else:
        url = config.BINANCE_FAPI + "/fapi/v1/klines"
    last_err = None
    for attempt in range(6):
        try:
            r = s.get(url, params=params, timeout=20)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (418, 429):
                wait = float(r.headers.get("Retry-After", 5)) if hasattr(r, "headers") else 5
                time.sleep(min(wait, 60))
                last_err = f"HTTP {r.status_code}"
                continue
            if r.status_code >= 500:
                time.sleep(2 ** attempt)
                last_err = f"HTTP {r.status_code}"
                continue
            raise RuntimeError(f"Binance error {r.status_code}: {r.text[:200]}")
        except (OSError, ValueError) as e:  # network error, bad json
            last_err = str(e)
            time.sleep(2 ** attempt)
    raise RuntimeError(f"Binance not reachable: {last_err}")


def sync(symbol, tf, session=None, now_ms=None):
    """Download everything new (closed candles only) and store it. Returns rows added."""
    now_ms = now_ms or int(time.time() * 1000)
    step = config.tf_ms(tf)
    with _lock:
        last = db.run(lambda s: s.scalar(select(func.max(Candle.t)).where(Candle.symbol == symbol, Candle.tf == tf)))
        start = (last + step) if last is not None else DEFAULT_START_MS
        added = 0
        while True:
            rows = fetch_klines(symbol, tf, start, session=session)
            if not rows:
                break
            keep = [{"symbol": symbol, "tf": tf, "t": int(r[0]), "o": float(r[1]), "h": float(r[2]), "l": float(r[3]),
                     "c": float(r[4]), "v": float(r[5])}
                    for r in rows if int(r[0]) + step <= now_ms]   # closed only
            if keep:
                db.run(lambda s: db.upsert_many(s, Candle, keep))
                added += len(keep)
            last_open = int(rows[-1][0])
            if len(rows) < 1500 or last_open + step > now_ms:
                break
            start = last_open + step
        return added


def load(symbol, tf, last_n=None):
    with _lock:
        q = select(Candle.t, Candle.o, Candle.h, Candle.l, Candle.c, Candle.v).where(Candle.symbol == symbol, Candle.tf == tf).order_by(Candle.t)
        rows = [tuple(r) for r in db.run(lambda s: s.execute(q).all())]
    if last_n:
        rows = rows[-last_n:]
    if not rows:
        z = np.zeros(0)
        return Candles(z.astype(np.int64), z, z, z, z, z)
    a = np.array(rows, dtype=float)
    return Candles(a[:, 0].astype(np.int64), a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5])


def count_gaps(candles, tf):
    if len(candles) < 2:
        return 0
    d = np.diff(candles.t)
    return int((d != config.tf_ms(tf)).sum())


def is_few(tf, n_candles):
    ref = config.BTC_REFERENCE_CANDLES.get(tf)
    if not ref:   # any other timeframe: scale from the 1h figure
        ref = config.BTC_REFERENCE_CANDLES["1h"] * 60 / config.TF_MINUTES[tf]
    return n_candles < config.FEW_FRACTION * ref
