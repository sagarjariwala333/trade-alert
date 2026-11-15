"""Market tab: a watchlist, top movers and a screener of the coins on the catalog, and alerts on them. Show-only.

Numbers come from two places that are read for ALL coins on the catalog (not only the ones somebody watches):
  the 24h numbers   price, 24h change %, 24h volume (USD), 24h high and low. One Binance call, read every few seconds.
  candles           the last MARKET_CANDLES_KEEP closed candles of each coin on each of MARKET_TFS, in their own table
                    (market_candles), apart from the candles the pattern scan uses.
Every value worked out from candles uses the last CLOSED candle (and the ones before it) only.

  watchlist   coins a person stars: price, 24h change, 24h volume, RSI 14, trend (price against the EMA 50) on a timeframe.
  movers      gainers, losers, most active (volume) and most volatile (range) over 1h, 4h or 24h.
  screener    filters joined by AND over all coins. Each filter has numbers the person may change (a smallest and largest each).
  alerts      a coin's price makes a new 24h high or low; a coin's RSI crosses a level; a coin enters a top list; a coin moves
              more than X% in a window; a coin starts to match a saved screener.

The 1h and 4h changes use the nearest price stored (live reads kept for 25 hours, started from the hourly candles after a
restart, so they can be up to 30 minutes off until an hour has been read). The 24h numbers are Binance's own.
The 1h and 4h "most active" and "most volatile" use the last 1 or 4 closed hourly candles.
"""
import json
import math
import threading
import time
from collections import deque

import numpy as np
import sqlalchemy as sa

from . import alert_extras, config, data, db, indicators as I, plans, users
from .models import MarketAlert, MarketCandle, UserScreener, UserWatchlist
from .strategies import P

WINDOWS = {"1h": 60, "4h": 240, "24h": 1440}
LISTS = ("gainers", "losers", "active", "volatile")
TOP_N = 10
MAX_FILTERS = 10
NAME_MAX = 30
KEEP_FIRED = 20
MAX_EVENTS_PER_CHECK = 5           # one alert tells about at most this many coins at one check
HIST_KEEP = 25 * 3600
SEED_TOL = 1800                    # seconds a stored price may be away from the moment asked for
CTX_N = 600
CTX_TTL = 20.0                     # seconds a coin's candles are kept in memory before they are read again

_lock = threading.Lock()
_snap = {}
_snap_ts = 0.0
_hist = {}                         # symbol -> deque[(ts, price)]
_ctx = {}                          # (symbol, tf) -> (loaded at, Cx or None)


def reset():
    global _snap, _snap_ts
    with _lock:
        _snap, _snap_ts = {}, 0.0
        _hist.clear()
        _ctx.clear()


# ---------------------------------------------------------------- the 24h numbers
def record(stats, now):
    """Keep the 24h numbers just read ({symbol: {price, change, volume, high, low}})."""
    global _snap, _snap_ts
    with _lock:
        _snap = {s: dict(v) for s, v in stats.items()}
        _snap_ts = now
        for s, v in stats.items():
            q = _hist.setdefault(s, deque())
            q.append((now, v["price"]))
            while q and q[0][0] < now - HIST_KEEP:
                q.popleft()


def snapshot():
    with _lock:
        return {s: dict(v) for s, v in _snap.items()}, _snap_ts


def seed_history(now=None):
    """After a start: put the hourly closes of the last 26 hours under the live reads, so the 1h / 4h changes work at once."""
    if "1h" not in config.MARKET_TFS:
        return
    now = now if now is not None else time.time()
    for sym in config.PAIR_CATALOG:
        cd = load(sym, "1h", 30)
        pts = [(int(cd.t[i]) / 1000 + 3600, float(cd.c[i])) for i in range(len(cd)) if int(cd.t[i]) / 1000 + 3600 <= now]
        with _lock:
            q = list(_hist.get(sym, ()))
            first = q[0][0] if q else float("inf")
            mine = [p for p in pts if p[0] < first and p[0] >= now - HIST_KEEP]
            _hist[sym] = deque(sorted(mine) + q)


def reference(symbol, window_min, now):
    """The price `window_min` minutes ago (the stored one nearest to that moment), or None."""
    target = now - window_min * 60
    with _lock:
        q = list(_hist.get(symbol, ()))
    if not q:
        return None
    ts, v = min(q, key=lambda p: abs(p[0] - target))
    return v if abs(ts - target) <= SEED_TOL else None


def change_of(symbol, window, now=None):
    """% change of a coin over "1h", "4h" or "24h" (24h = Binance's own number), or None when it cannot be told yet."""
    snap, ts = snapshot()
    s = snap.get(symbol)
    if s is None:
        return None
    if window == "24h":
        return s["change"]
    if window not in WINDOWS:
        return None
    ref = reference(symbol, WINDOWS[window], now if now is not None else ts)
    return (s["price"] - ref) / ref * 100 if ref and ref > 0 else None


# ---------------------------------------------------------------- candles of every coin
def _last_t(symbol, tf):
    """Open time (ms) of the newest candle kept for this coin and timeframe, or None."""
    with data._lock:
        return db.run(lambda s: s.scalar(sa.select(sa.func.max(MarketCandle.t)).where(MarketCandle.symbol == symbol, MarketCandle.tf == tf)))


def sync(symbol, tf, session=None, now_ms=None):
    """Download the closed candles that are new and keep the last MARKET_CANDLES_KEEP. Returns rows added."""
    now_ms = now_ms or int(time.time() * 1000)
    step = config.tf_ms(tf)
    keep_n = config.MARKET_CANDLES_KEEP
    last_t = _last_t(symbol, tf)
    start = (last_t + step) if last_t is not None else (now_ms // step - keep_n) * step
    added = 0
    while True:
        rows = data.fetch_klines(symbol, tf, start, session=session)
        if not rows:
            break
        keep = [{"symbol": symbol, "tf": tf, "t": int(r[0]), "o": float(r[1]), "h": float(r[2]), "l": float(r[3]), "c": float(r[4]), "v": float(r[5])}
                for r in rows if int(r[0]) + step <= now_ms]
        if keep:
            with data._lock:
                db.run(lambda s: db.upsert_many(s, MarketCandle, keep))
            added += len(keep)
        last_open = int(rows[-1][0])
        if len(rows) < 1500 or last_open + step > now_ms:
            break
        start = last_open + step
    if added:
        def trim(s):
            cutoff = s.scalar(sa.select(MarketCandle.t).where(MarketCandle.symbol == symbol, MarketCandle.tf == tf)
                              .order_by(MarketCandle.t.desc()).offset(keep_n).limit(1))
            if cutoff is not None:
                s.execute(sa.delete(MarketCandle).where(MarketCandle.symbol == symbol, MarketCandle.tf == tf, MarketCandle.t <= cutoff))
        with data._lock:
            db.run(trim)
    return added


def sync_all(session=None, now_ms=None):
    """Look at every coin and timeframe and download what has closed since. Returns the rows added."""
    now_ms = now_ms or int(time.time() * 1000)
    total = 0
    for sym in config.PAIR_CATALOG:
        for tf in config.MARKET_TFS:
            step = config.tf_ms(tf)
            last = _last_t(sym, tf)
            if last is not None and last + 2 * step > now_ms:
                continue                                    # the next candle has not closed yet
            try:
                total += sync(sym, tf, session, now_ms)
            except Exception:       # noqa: BLE001 - one coin failing must not stop the others
                continue
    return total


def load(symbol, tf, last_n=None):
    q = (sa.select(MarketCandle.t, MarketCandle.o, MarketCandle.h, MarketCandle.l, MarketCandle.c, MarketCandle.v)
         .where(MarketCandle.symbol == symbol, MarketCandle.tf == tf).order_by(MarketCandle.t.desc()))
    if last_n:
        q = q.limit(last_n)
    with data._lock:
        rows = [tuple(r) for r in db.run(lambda s: s.execute(q).all())]
    if not rows:
        z = np.zeros(0)
        return data.Candles(z.astype(np.int64), z, z, z, z, z)
    a = np.array(rows[::-1], dtype=float)
    return data.Candles(a[:, 0].astype(np.int64), a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5])


def load_best(symbol, tf, last_n):
    """The candles the pattern scan keeps if it has enough of them, else the Market tab's own (whichever is longer)."""
    main = data.load(symbol, tf, last_n=last_n)
    if len(main) >= last_n:
        return main
    mine = load(symbol, tf, last_n)
    return mine if len(mine) > len(main) else main


class Cx:
    """The candles of one coin and timeframe, with the indicators memorised."""
    def __init__(self, symbol, tf, cd):
        self.symbol, self.tf = symbol, tf
        self.t, self.o, self.h, self.l, self.c, self.v = (np.asarray(x) for x in (cd.t, cd.o, cd.h, cd.l, cd.c, cd.v))
        self.n = len(self.c)
        self._m = {}

    def memo(self, key, fn):
        if key not in self._m:
            self._m[key] = fn()
        return self._m[key]

    def rsi(self, n):
        return self.memo(("rsi", n), lambda: I.rsi(self.c, n))

    def ema(self, n):
        return self.memo(("ema", n), lambda: I.ema(self.c, n))

    def macd(self, f, s, g):
        return self.memo(("macd", f, s, g), lambda: I.macd(self.c, f, s, g))

    def adx(self, n):
        return self.memo(("adx", n), lambda: I.adx(self.h, self.l, self.c, n)[0])

    def boll(self, n, k):
        return self.memo(("boll", n, k), lambda: I.bollinger(self.c, n, k))


def ctx(symbol, tf, now=None):
    """The candles of a coin as a Cx (kept for CTX_TTL seconds), or None when it has none."""
    now = now if now is not None else time.time()
    with _lock:
        got = _ctx.get((symbol, tf))
    if got and now - got[0] < CTX_TTL:
        return got[1]
    cd = load_best(symbol, tf, CTX_N)
    c = Cx(symbol, tf, cd) if len(cd) else None
    with _lock:
        _ctx[(symbol, tf)] = (now, c)
    return c


# ---------------------------------------------------------------- the screener's filters
FILTERS = {}
F_ORDER = []


def _last(a, k=1):
    return float(a[-k]) if len(a) >= k and math.isfinite(a[-k]) else math.nan


def filt(key, name, text, params, fn, rule=None, candles=True):
    """fn(c, s, p) -> bool. c = Cx of the coin on the timeframe (or None), s = its 24h numbers, p = the person's numbers."""
    FILTERS[key] = {"name": name, "text": text, "params": params, "fn": fn, "rule": rule, "candles": candles}
    F_ORDER.append(key)


def _need(f):
    def w(c, s, p):
        if c is None:
            return False
        try:
            return bool(f(c, s, p))
        except (IndexError, ValueError):
            return False
    return w


def _gt(a, b):
    return bool(math.isfinite(a) and math.isfinite(b) and a > b)


filt("change_above", "24h change above", "The coin is up more than this many % in 24 hours.", [P("value", "24h change above (%)", 5.0, -100.0, 1000.0)],
     lambda c, s, p: s["change"] > p["value"], candles=False)
filt("change_below", "24h change below", "The coin is down more than this many % (or up less) in 24 hours.", [P("value", "24h change below (%)", -5.0, -100.0, 1000.0)],
     lambda c, s, p: s["change"] < p["value"], candles=False)
filt("volume_above", "24h volume above", "The coin traded more than this much in 24 hours (million USD).", [P("value", "24h volume above (million USD)", 100.0, 0.0, 1000000.0)],
     lambda c, s, p: s["volume"] / 1e6 > p["value"], candles=False)
filt("near_high", "Near the 24h high", "The price is within this many % of the 24h high.", [P("pct", "Within (% of the 24h high)", 1.0, 0.01, 50.0)],
     lambda c, s, p: s["price"] >= s["high"] * (1 - p["pct"] / 100), candles=False)
filt("near_low", "Near the 24h low", "The price is within this many % of the 24h low.", [P("pct", "Within (% of the 24h low)", 1.0, 0.01, 50.0)],
     lambda c, s, p: s["price"] <= s["low"] * (1 + p["pct"] / 100), candles=False)
filt("rsi_above", "RSI above", "RSI of the last closed candle is above the level.", [P("length", "RSI length", 14, 2, 200), P("level", "Level", 70, 1, 99)],
     _need(lambda c, s, p: _gt(_last(c.rsi(p["length"])), p["level"])))
filt("rsi_below", "RSI below", "RSI of the last closed candle is below the level.", [P("length", "RSI length", 14, 2, 200), P("level", "Level", 30, 1, 99)],
     _need(lambda c, s, p: _gt(p["level"], _last(c.rsi(p["length"])))))
filt("above_ema", "Price above EMA", "The last close is above the EMA.", [P("length", "EMA length", 50, 2, 500)],
     _need(lambda c, s, p: _gt(_last(c.c), _last(c.ema(p["length"])))))
filt("below_ema", "Price below EMA", "The last close is below the EMA.", [P("length", "EMA length", 50, 2, 500)],
     _need(lambda c, s, p: _gt(_last(c.ema(p["length"])), _last(c.c))))
_fs = lambda p: None if p["fast"] < p["slow"] else "fast must be smaller than slow"      # noqa: E731
filt("ema_up", "Fast EMA above slow EMA", "The fast EMA is above the slow EMA (an up trend).", [P("fast", "Fast EMA", 50, 2, 400), P("slow", "Slow EMA", 200, 3, 500)],
     _need(lambda c, s, p: _gt(_last(c.ema(p["fast"])), _last(c.ema(p["slow"])))), rule=_fs)
filt("ema_down", "Fast EMA below slow EMA", "The fast EMA is below the slow EMA (a down trend).", [P("fast", "Fast EMA", 50, 2, 400), P("slow", "Slow EMA", 200, 3, 500)],
     _need(lambda c, s, p: _gt(_last(c.ema(p["slow"])), _last(c.ema(p["fast"])))), rule=_fs)
_macd_p = lambda: [P("fast", "MACD fast", 12, 2, 200), P("slow", "MACD slow", 26, 3, 400), P("signal", "MACD signal", 9, 2, 100)]      # noqa: E731
filt("macd_above", "MACD above its signal", "The MACD line is above its signal line.", _macd_p(),
     _need(lambda c, s, p: _gt(_last(c.macd(p["fast"], p["slow"], p["signal"])[0]), _last(c.macd(p["fast"], p["slow"], p["signal"])[1]))), rule=_fs)
filt("macd_below", "MACD below its signal", "The MACD line is below its signal line.", _macd_p(),
     _need(lambda c, s, p: _gt(_last(c.macd(p["fast"], p["slow"], p["signal"])[1]), _last(c.macd(p["fast"], p["slow"], p["signal"])[0]))), rule=_fs)
filt("adx_above", "ADX above", "ADX of the last closed candle is above the level (a strong trend).", [P("length", "ADX length", 14, 2, 100), P("level", "Level", 25, 1, 99)],
     _need(lambda c, s, p: _gt(_last(c.adx(p["length"])), p["level"])))
_bp = lambda: [P("length", "Length", 20, 2, 300), P("mult", "Width (x deviation)", 2.0, 0.5, 5.0)]      # noqa: E731
filt("boll_above", "Close above the Bollinger band", "The last close is above the upper Bollinger band.", _bp(),
     _need(lambda c, s, p: _gt(_last(c.c), _last(c.boll(p["length"], p["mult"])[1]))))
filt("boll_below", "Close below the Bollinger band", "The last close is below the lower Bollinger band.", _bp(),
     _need(lambda c, s, p: _gt(_last(c.boll(p["length"], p["mult"])[2]), _last(c.c))))
filt("new_high", "New high", "The last closed candle made a higher high than the candles before it.", [P("length", "Candles", 20, 2, 300)],
     _need(lambda c, s, p: c.n > p["length"] and c.h[-1] > c.h[-p["length"] - 1:-1].max()))
filt("new_low", "New low", "The last closed candle made a lower low than the candles before it.", [P("length", "Candles", 20, 2, 300)],
     _need(lambda c, s, p: c.n > p["length"] and c.l[-1] < c.l[-p["length"] - 1:-1].min()))


def signal_count(symbol, tf, last_close_t, candles):
    """How many closes in the last `candles` candles found at least one signal for this coin and timeframe (only coins somebody watches have any)."""
    from . import runner
    since = last_close_t - candles * config.tf_ms(tf)
    return sum(1 for a in runner.history(300, symbol) if a.get("tf") == tf and a.get("status") == "ok" and a.get("patterns") and int(a.get("close_t", 0)) > since)


filt("signal_found", "A signal was found", "The app found a signal for this coin in the last candles (only coins somebody watches have signals).", [P("window", "Last candles", 3, 1, 50)],
     _need(lambda c, s, p: signal_count(c.symbol, c.tf, int(c.t[-1]) + config.tf_ms(c.tf), p["window"]) > 0))
F_KEYS = list(F_ORDER)


def defaults(key):
    return {p.name: p.default for p in FILTERS[key]["params"]}


def clean_params(key, raw):
    sp = FILTERS.get(key)
    if sp is None:
        raise ValueError("no such filter")
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("the numbers are not right")
    known = {p.name: p for p in sp["params"]}
    for k in raw:
        if k not in known:
            raise ValueError("that number does not exist")
    out = {n: (par.clean(raw[n]) if n in raw else par.default) for n, par in known.items()}
    if sp["rule"]:
        bad = sp["rule"](out)
        if bad:
            raise ValueError(bad[:1].upper() + bad[1:])
    return out


def clean_filters(raw):
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("the filters are not right")
    if len(raw) > MAX_FILTERS:
        raise ValueError(f"at most {MAX_FILTERS} filters")
    out = []
    for it in raw:
        if not isinstance(it, dict) or set(it) - {"key", "params"}:
            raise ValueError("the filters are not right")
        key = it.get("key")
        if not isinstance(key, str) or key not in FILTERS:
            raise ValueError("no such filter")
        out.append({"key": key, "params": clean_params(key, it.get("params"))})
    return out


def clean_tf(tf):
    if tf not in config.MARKET_TFS:
        raise ValueError("pick a timeframe from the list")
    return tf


def catalog():
    return [{"key": k, "name": FILTERS[k]["name"], "text": FILTERS[k]["text"], "candles": FILTERS[k]["candles"], "params": [p.info() for p in FILTERS[k]["params"]]} for k in F_KEYS]


def matches(symbol, tf, filters, snap, now=None):
    """True when the coin passes every filter. A coin without its 24h numbers never matches."""
    s = snap.get(symbol)
    if s is None:
        return False
    c = ctx(symbol, tf, now)
    for f in filters:
        sp = FILTERS[f["key"]]
        try:
            if not sp["fn"](c if sp["candles"] else None, s, f["params"]):
                return False
        except (IndexError, ValueError, KeyError):
            return False
    return True


def run_screener(tf, filters, now=None):
    """Every coin that passes all the filters, biggest 24h volume first: [{symbol, price, change, volume, rsi}]. Also how many coins were looked at."""
    snap, ts = snapshot()
    rows = []
    for sym in config.PAIR_CATALOG:
        if sym in snap and matches(sym, tf, filters, snap, now):
            s = snap[sym]
            c = ctx(sym, tf, now)
            r = _last(c.rsi(14)) if c is not None else math.nan
            rows.append({"symbol": sym, "price": s["price"], "change": s["change"], "volume": s["volume"], "rsi": r if math.isfinite(r) else None})
    rows.sort(key=lambda r: -r["volume"])
    return {"tf": tf, "rows": rows, "looked_at": len(snap), "ts": ts}


# ---------------------------------------------------------------- the plan
def allowed(u):
    return bool(plans.of(u).get("market"))


def _cap(u, key):
    v = plans.of(u).get(key)
    return 0 if isinstance(v, bool) or not isinstance(v, int) else max(0, v)


def watch_max(u):
    return min(_cap(u, "watchlist_pairs"), len(config.PAIR_CATALOG)) if allowed(u) else 0


def alerts_max(u):
    return _cap(u, "market_alerts") if allowed(u) else 0


def screeners_max(u):
    return _cap(u, "screeners") if allowed(u) else 0


def clean_name(v):
    if not isinstance(v, str):
        raise ValueError("give it a name")
    s = " ".join(v.split())
    if not s or any(ord(ch) < 32 for ch in s):
        raise ValueError("give it a name")
    if len(s) > NAME_MAX:
        raise ValueError(f"the name is at most {NAME_MAX} letters")
    return s


# ---------------------------------------------------------------- watchlist
def watchlist(uid):
    q = sa.select(UserWatchlist.symbol).where(UserWatchlist.user_id == uid).order_by(UserWatchlist.added, UserWatchlist.symbol)
    rows = users._run(lambda ses: ses.scalars(q).all())
    return [r for r in rows if r in config.PAIR_CATALOG]


def set_watch(u, symbol, on):
    if not allowed(u):
        raise ValueError("the market tools are not in your plan")
    if not isinstance(symbol, str) or symbol not in config.PAIR_CATALOG:
        raise ValueError("that pair is not on the list")
    if not isinstance(on, bool):
        raise ValueError("say on or off")
    have = watchlist(u["id"])
    if on:
        if symbol not in have:
            if len(have) >= watch_max(u):
                raise ValueError(f"you can star {watch_max(u)} pairs")
            users._run(lambda ses: db.insert_ignore(ses, UserWatchlist, {"user_id": u["id"], "symbol": symbol, "added": time.time()}))
    else:
        users._run(lambda ses: ses.execute(sa.delete(UserWatchlist).where(UserWatchlist.user_id == u["id"], UserWatchlist.symbol == symbol)))
    return watchlist(u["id"])


def coin_row(symbol, tf, snap, now=None):
    s = snap.get(symbol)
    c = ctx(symbol, tf, now)
    r = _last(c.rsi(14)) if c is not None else math.nan
    e = _last(c.ema(50)) if c is not None else math.nan
    trend = None if not (math.isfinite(e) and s) else ("up" if s["price"] > e else "down")
    if s is None:
        return {"symbol": symbol, "price": None, "change": None, "volume": None, "rsi": None, "trend": None}
    return {"symbol": symbol, "price": s["price"], "change": s["change"], "volume": s["volume"], "rsi": r if math.isfinite(r) else None, "trend": trend}


def watch_rows(u, tf, now=None):
    snap, ts = snapshot()
    return {"tf": tf, "ts": ts, "rows": [coin_row(s, tf, snap, now) for s in watchlist(u["id"])]}


# ---------------------------------------------------------------- movers
def mover_values(window, now=None):
    snap, ts = snapshot()
    out = {}
    k = 1 if window == "1h" else 4
    for sym, s in snap.items():
        if window == "24h":
            act, vol = s["volume"], (s["high"] - s["low"]) / s["low"] * 100
        else:
            c = ctx(sym, "1h", now) if "1h" in config.MARKET_TFS else None
            if c is not None and c.n >= k:
                act = float(np.sum(c.c[-k:] * c.v[-k:]))
                lo = float(c.l[-k:].min())
                vol = (float(c.h[-k:].max()) - lo) / lo * 100 if lo > 0 else None
            else:
                act = vol = None
        out[sym] = {"symbol": sym, "price": s["price"], "change": change_of(sym, window, now), "active": act, "volatile": vol}
    return out, ts


def movers(window, n=TOP_N, now=None):
    if window not in WINDOWS:
        raise ValueError("pick 1h, 4h or 24h")
    vals, ts = mover_values(window, now)

    def top(key, desc):
        rows = [v for v in vals.values() if v[key] is not None]
        rows.sort(key=lambda v: (-v[key] if desc else v[key], v["symbol"]))
        return [{"symbol": v["symbol"], "price": v["price"], "change": v["change"], "value": v[key]} for v in rows[:n]]
    return {"window": window, "ts": ts, "gainers": top("change", True), "losers": top("change", False),
            "active": top("active", True), "volatile": top("volatile", True)}


# ---------------------------------------------------------------- saved screeners
def _scr(r):
    return {"id": r[0], "name": r[1], "tf": r[2], "filters": json.loads(r[3]), "alert": bool(r[4])}


def screeners(uid):
    q = sa.select(UserScreener.id, UserScreener.name, UserScreener.tf, UserScreener.filters, UserScreener.alert).where(UserScreener.user_id == uid).order_by(UserScreener.id)
    rows = users._run(lambda ses: ses.execute(q).all())
    out = []
    for r in rows:
        try:
            out.append(_scr(r))
        except ValueError:
            continue
    return out


def alert_count(u):
    n = users._run(lambda ses: db.count(ses, MarketAlert, MarketAlert.user_id == u["id"], MarketAlert.active == 1))
    s = users._run(lambda ses: db.count(ses, UserScreener, UserScreener.user_id == u["id"], UserScreener.alert == 1))
    return n + s


def save_screener(u, name, tf, filters):
    if not allowed(u) or screeners_max(u) <= 0:
        raise ValueError("saved screeners are not in your plan")
    name, tf, filters = clean_name(name), clean_tf(tf), clean_filters(filters)
    if not filters:
        raise ValueError("add at least one filter")
    have = screeners(u["id"])
    same = next((x for x in have if x["name"].lower() == name.lower()), None)
    if same is None and len(have) >= screeners_max(u):
        raise ValueError(f"you can save {screeners_max(u)} screeners")
    text = json.dumps(filters, sort_keys=True, separators=(",", ":"))
    if same:
        q = (sa.update(UserScreener).where(UserScreener.id == same["id"], UserScreener.user_id == u["id"])
             .values(name=name, tf=tf, filters=text, state=""))
        users._run(lambda ses: ses.execute(q))
    else:
        users._run(lambda ses: ses.add(UserScreener(user_id=u["id"], name=name, tf=tf, filters=text, alert=0, state="")))
    return screeners(u["id"])


def delete_screener(u, sid):
    if isinstance(sid, bool) or not isinstance(sid, int):
        raise ValueError("no such screener")
    users._run(lambda ses: ses.execute(sa.delete(UserScreener).where(UserScreener.id == sid, UserScreener.user_id == u["id"])))
    return screeners(u["id"])


def set_screener_alert(u, sid, on, now=None):
    if not allowed(u):
        raise ValueError("the market tools are not in your plan")
    if isinstance(sid, bool) or not isinstance(sid, int) or not isinstance(on, bool):
        raise ValueError("no such screener")
    mine = next((x for x in screeners(u["id"]) if x["id"] == sid), None)
    if mine is None:
        raise ValueError("no such screener")
    if on and not mine["alert"]:
        if alert_count(u) >= alerts_max(u):
            raise ValueError(f"at most {alerts_max(u)} market alerts at once")
        snap, _ = snapshot()
        now_set = sorted(s for s in config.PAIR_CATALOG if matches(s, mine["tf"], mine["filters"], snap, now))
        q = sa.update(UserScreener).where(UserScreener.id == sid, UserScreener.user_id == u["id"]).values(alert=1, state=json.dumps(now_set))
        users._run(lambda ses: ses.execute(q))
    elif not on:
        q = sa.update(UserScreener).where(UserScreener.id == sid, UserScreener.user_id == u["id"]).values(alert=0, state="")
        users._run(lambda ses: ses.execute(q))
    return screeners(u["id"])


# ---------------------------------------------------------------- alerts
RSI_P = lambda lvl: [P("length", "RSI length", 14, 2, 200), P("level", "Level", lvl, 1, 99)]      # noqa: E731
KINDS = {
    "high24": {"symbol": True, "tf": False, "params": []},
    "low24": {"symbol": True, "tf": False, "params": []},
    "rsi_up": {"symbol": True, "tf": True, "params": RSI_P(70)},
    "rsi_down": {"symbol": True, "tf": True, "params": RSI_P(30)},
    "top_enter": {"symbol": False, "tf": False, "params": [P("n", "Top N", 10, 1, 20)], "window": True, "list": True},
    "move_any": {"symbol": False, "tf": False, "params": [P("pct", "Move (%)", 5.0, 0.5, 100.0)], "window": True, "list": False},
}


def kinds_info():
    return {k: {"symbol": v["symbol"], "tf": v["tf"], "window": bool(v.get("window")), "list": bool(v.get("list")), "params": [p.info() for p in v["params"]]} for k, v in KINDS.items()}


def _alert(r):
    (i, kind, sym, tf, params, active, created, fired_at, fired_value, note, expires, silent) = r
    return {"id": i, "kind": kind, "symbol": sym, "tf": tf, "params": json.loads(params), "active": bool(active), "created": created, "fired_at": fired_at, "fired_value": fired_value,
            "note": note or "", "expires": expires or 0, "silent": bool(silent), "expired": (not active) and fired_at is None}


def _acols():
    a = MarketAlert
    return (a.id, a.kind, a.symbol, a.tf, a.params, a.active, a.created, a.fired_at, a.fired_value, a.note, a.expires, a.silent)


def alerts(uid):
    q = sa.select(*_acols()).where(MarketAlert.user_id == uid).order_by(MarketAlert.id.desc())
    rows = users._run(lambda ses: ses.execute(q).all())
    return [_alert(r) for r in rows]


def create_alert(u, b, now=None):
    if not allowed(u) or alerts_max(u) <= 0:
        raise ValueError("market alerts are not in your plan")
    kind = b.get("kind")
    if not isinstance(kind, str) or kind not in KINDS:
        raise ValueError("pick a type of alert")
    k = KINDS[kind]
    if alert_extras.asked(b) and not plans.of(u).get("alert_extras"):
        raise ValueError("a note, an end time and silent are not in your plan")
    now_t = time.time()
    note, expires, silent = alert_extras.parse(b, now_t)
    sym, tf = "", ""
    if k["symbol"]:
        sym = b.get("symbol")
        if not isinstance(sym, str) or sym not in config.PAIR_CATALOG:
            raise ValueError("that pair is not on the list")
    if k["tf"]:
        tf = clean_tf(b.get("tf"))
    raw = b.get("params") if b.get("params") is not None else {}
    if not isinstance(raw, dict):
        raise ValueError("the numbers are not right")
    known = {p.name: p for p in k["params"]}
    extra = ({"window"} if k.get("window") else set()) | ({"list"} if k.get("list") else set())
    for n in raw:
        if n not in known and n not in extra:
            raise ValueError("that number does not exist")
    params = {n: (p.clean(raw[n]) if n in raw else p.default) for n, p in known.items()}
    if k.get("window"):
        w = raw.get("window", "24h")
        if w not in WINDOWS:
            raise ValueError("pick 1h, 4h or 24h")
        params["window"] = w
    if k.get("list"):
        ls = raw.get("list", "gainers")
        if ls not in LISTS:
            raise ValueError("pick a list")
        params["list"] = ls
    state = {}
    snap, _ = snapshot()
    s = snap.get(sym)
    if kind == "high24":
        state = {"armed": bool(s and s["price"] < s["high"] * 0.999)}
    elif kind == "low24":
        state = {"armed": bool(s and s["price"] > s["low"] * 1.001)}
    elif kind in ("rsi_up", "rsi_down"):
        c = ctx(sym, tf, now)
        state = {"last_t": int(c.t[-1]) if c is not None else 0}
    elif kind == "top_enter":
        state = {"set": [r["symbol"] for r in movers(params["window"], params["n"], now)[params["list"]]]}
    mx = alerts_max(u)

    def go(ses):
        n = db.count(ses, MarketAlert, MarketAlert.user_id == u["id"], MarketAlert.active == 1)
        n += db.count(ses, UserScreener, UserScreener.user_id == u["id"], UserScreener.alert == 1)
        if n >= mx:
            raise ValueError(f"at most {mx} market alerts at once")
        row = MarketAlert(user_id=u["id"], kind=kind, symbol=sym, tf=tf, params=json.dumps(params, sort_keys=True), state=json.dumps(state),
                          active=1, created=int(now_t), note=note, expires=expires, silent=silent)
        ses.add(row)
        ses.flush()
        keep = sa.select(MarketAlert.id).where(MarketAlert.user_id == u["id"], MarketAlert.active == 0).order_by(MarketAlert.id.desc()).limit(KEEP_FIRED)
        ses.execute(sa.delete(MarketAlert).where(MarketAlert.user_id == u["id"], MarketAlert.active == 0, MarketAlert.id.not_in(keep)))
        return row.id
    new_id = users._run(go)
    return [a for a in alerts(u["id"]) if a["id"] == new_id][0]


def delete_alert(uid, aid):
    try:
        aid = int(aid)
    except (TypeError, ValueError):
        raise ValueError("no such alert")
    q = sa.delete(MarketAlert).where(MarketAlert.id == aid, MarketAlert.user_id == uid)
    if users._run(lambda ses: ses.execute(q).rowcount) != 1:
        raise ValueError("no such alert")


def _save_state(aid, state):
    users._run(lambda ses: ses.execute(sa.update(MarketAlert).where(MarketAlert.id == aid).values(state=json.dumps(state))))


def _one_shot(aid, now, value):
    q = sa.update(MarketAlert).where(MarketAlert.id == aid, MarketAlert.active == 1).values(active=0, fired_at=int(now), fired_value=float(value))
    return users._run(lambda ses: ses.execute(q).rowcount) == 1


def step(now=None, sender=None):
    """After a new reading: fire what was reached. Returns [(user id, event)] of everything that fired."""
    now = now if now is not None else time.time()
    snap, _ = snapshot()
    fired = []

    def fire(uid, ev, a=None):
        if a is not None:
            ev["note"], ev["silent"] = a["note"], a["silent"]
        fired.append((uid, ev))
        if sender:
            u = users.get_user(uid)
            if u and allowed(u):
                try:
                    sender(u, ev)
                except Exception:      # noqa: BLE001 - one person's failure must not stop the others
                    pass
    q = sa.select(*_acols(), MarketAlert.user_id, MarketAlert.state).where(MarketAlert.active == 1).order_by(MarketAlert.id)
    rows = users._run(lambda ses: ses.execute(q).all())
    for r in rows:
        a, uid, state = _alert(tuple(r)[:-2]), r[-2], json.loads(r[-1] or "{}")
        if a["expires"] and a["expires"] <= now:                         # its time is over: it ends without telling
            users._run(lambda ses, i=a["id"]: ses.execute(sa.update(MarketAlert).where(MarketAlert.id == i, MarketAlert.active == 1).values(active=0)))
            continue
        p, sym, kind = a["params"], a["symbol"], a["kind"]
        s = snap.get(sym)
        if kind in ("high24", "low24"):
            if s is None:
                continue
            hi = kind == "high24"
            edge = s["high"] if hi else s["low"]
            if hi and s["price"] < edge * 0.999 or (not hi and s["price"] > edge * 1.001):
                if not state.get("armed"):
                    _save_state(a["id"], {"armed": True})
            elif state.get("armed") and ((hi and s["price"] >= edge * (1 - 1e-9)) or (not hi and s["price"] <= edge * (1 + 1e-9))):
                if _one_shot(a["id"], now, s["price"]):
                    fire(uid, {"kind": kind, "symbol": sym, "price": s["price"], "id": a["id"], "at": now}, a)
        elif kind in ("rsi_up", "rsi_down"):
            c = ctx(sym, a["tf"], now)
            if c is None or c.n < 3 or int(c.t[-1]) <= int(state.get("last_t", 0)):
                continue
            rs = c.rsi(p["length"])
            prev, cur = _last(rs, 2), _last(rs, 1)
            _save_state(a["id"], {"last_t": int(c.t[-1])})
            up = kind == "rsi_up"
            if math.isfinite(prev) and math.isfinite(cur) and ((up and prev <= p["level"] < cur) or (not up and prev >= p["level"] > cur)):
                if _one_shot(a["id"], now, cur):
                    fire(uid, {"kind": kind, "symbol": sym, "tf": a["tf"], "level": p["level"], "value": cur, "id": a["id"], "at": now}, a)
        elif kind == "top_enter":
            top = movers(p["window"], p["n"], now)[p["list"]]
            by = {x["symbol"]: x for x in top}
            cur = [x["symbol"] for x in top]
            prev = state.get("set")
            _save_state(a["id"], {"set": cur})
            if prev is None:
                continue
            for sy in [x for x in cur if x not in prev][:MAX_EVENTS_PER_CHECK]:
                fire(uid, {"kind": kind, "symbol": sy, "list": p["list"], "n": p["n"], "window": p["window"], "change": by[sy]["change"], "price": by[sy]["price"], "id": a["id"], "at": now}, a)
        elif kind == "move_any":
            last = state.get("last", {})
            sent = 0
            for sy in config.PAIR_CATALOG:
                ch = change_of(sy, p["window"], now)
                if ch is None or abs(ch) < p["pct"] or now - last.get(sy, 0) < WINDOWS[p["window"]] * 60 or sent >= MAX_EVENTS_PER_CHECK:
                    continue
                last[sy] = now
                sent += 1
                fire(uid, {"kind": "move_up" if ch > 0 else "move_down", "symbol": sy, "window": p["window"], "change": ch, "price": snap[sy]["price"], "id": a["id"], "at": now}, a)
            if sent:
                _save_state(a["id"], {"last": last})
    sq = (sa.select(UserScreener.id, UserScreener.name, UserScreener.tf, UserScreener.filters, UserScreener.alert, UserScreener.user_id, UserScreener.state)
          .where(UserScreener.alert == 1).order_by(UserScreener.id))
    srows = users._run(lambda ses: ses.execute(sq).all())
    for r in srows:
        sc, uid = _scr(tuple(r)[:5]), r[5]
        try:
            prev = json.loads(r[6]) if r[6] else None
        except ValueError:
            prev = None
        cur = sorted(s for s in config.PAIR_CATALOG if matches(s, sc["tf"], sc["filters"], snap, now))
        users._run(lambda ses, i=sc["id"], v=json.dumps(cur): ses.execute(sa.update(UserScreener).where(UserScreener.id == i).values(state=v)))
        if prev is None:
            continue
        for sy in [x for x in cur if x not in prev][:MAX_EVENTS_PER_CHECK]:
            fire(uid, {"kind": "screener", "symbol": sy, "name": sc["name"], "tf": sc["tf"], "price": snap[sy]["price"], "id": sc["id"], "at": now})
    return fired
