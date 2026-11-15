"""Whale moves (Max). Information only: we relay what big players did, we do not say what to do about it.

Four kinds of event:
  trade   one big market order on Binance futures (read from the public trades of the pairs people follow)
  liq     one big position closed by force (from the liquidation stream, see liquidations.py)
  top     the biggest traders on Binance turned net long or net short (the top-trader long/short ratio crossed 1)
  chain   a big coin transfer on a blockchain (Whale Alert; needs WHALE_ALERT_KEY, off without it)

Events go into a short feed in memory. Each person who switched whales on, and follows that pair, is told when an event is at
least their chosen size (kinds without a dollar size, like `top`, are always told). Every person is told at most
WHALE_MAX_PER_HOUR times an hour; the feed still shows the rest.
"""
import hashlib
import json
import math
import re
import threading
import time
from collections import deque

import sqlalchemy as sa

from . import config, db, plans, users
from .models import WhalePrefs

KINDS = ("trade", "liq", "top", "chain")
MIN_OPTIONS = (100_000, 250_000, 500_000, 1_000_000, 5_000_000, 10_000_000)
DEFAULT_MIN = 1_000_000
FLOOR_USD = MIN_OPTIONS[0]                     # smaller events are never kept
FEED_SIZE = 300
SHOW = 30                                      # events shown in the app

_lock = threading.Lock()
_feed = deque(maxlen=FEED_SIZE)
_seen = deque(maxlen=FEED_SIZE * 4)
_seen_set = set()
_top_last = {}                                 # symbol -> last top-trader ratio
_told = {}                                     # uid -> deque of send times (for the hourly cap)
_seq = [0]
CTRL = re.compile(r"[\x00-\x1f\x7f<>]")


def reset():
    with _lock:
        _feed.clear()
        _seen.clear()
        _seen_set.clear()
        _top_last.clear()
        _told.clear()
        _seq[0] = 0


def _txt(x, n=30):
    return CTRL.sub("", str(x or "")).strip()[:n]


def _fin(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


# ---------------------------------------------------------------- reading events
def parse_agg_trade(symbol, row):
    """One Binance aggregated trade -> event, or None if it is small or not right."""
    try:
        price, qty = float(row["p"]), float(row["q"])
        usd = price * qty
        if not (price > 0 and qty > 0 and math.isfinite(usd)) or usd < FLOOR_USD:
            return None
        return {"id": f"t-{symbol}-{int(row['a'])}", "kind": "trade", "symbol": symbol,
                "side": "sell" if row.get("m") else "buy", "usd": usd, "price": price, "ts": float(row["T"]) / 1000}
    except (TypeError, ValueError, KeyError, AttributeError):
        return None


def parse_liq(ev):
    """An event from liquidations.parse -> whale event, or None if small."""
    try:
        if ev["usd"] < FLOOR_USD:
            return None
        return {"id": f"l-{ev['symbol']}-{int(ev['ts'] * 1000)}-{int(ev['usd'])}", "kind": "liq", "symbol": ev["symbol"],
                "side": ev["side"], "usd": float(ev["usd"]), "price": ev.get("price"), "ts": float(ev["ts"])}
    except (TypeError, ValueError, KeyError):
        return None


def parse_chain(tx):
    """One Whale Alert transaction -> event for a pair on our list, or None."""
    try:
        coin = _txt(tx["symbol"], 12).upper()
        sym = coin + "USDT"
        usd = float(tx["amount_usd"])
        amount = float(tx["amount"])
        if sym not in config.PAIR_CATALOG or not (usd >= FLOOR_USD and amount > 0 and math.isfinite(usd) and math.isfinite(amount)):
            return None
        fr, to = tx.get("from") or {}, tx.get("to") or {}
        return {"id": "c-" + _txt(tx.get("hash") or tx.get("id"), 80), "kind": "chain", "symbol": sym, "coin": coin,
                "usd": usd, "amount": amount, "src": _txt(fr.get("owner")), "dst": _txt(to.get("owner")),
                "ts": float(tx["timestamp"])}
    except (TypeError, ValueError, KeyError, AttributeError):
        return None


def top_cross(symbol, ratio, now=None):
    """The top-trader long/short ratio just read. Returns an event when it crossed 1 since the last time, else None."""
    if not _fin(ratio) or ratio <= 0:
        return None
    now = now if now is not None else time.time()
    with _lock:
        prev = _top_last.get(symbol)
        _top_last[symbol] = ratio
    if prev is None or not ((prev < 1 <= ratio) or (prev >= 1 > ratio)):
        return None
    side = "long" if ratio >= 1 else "short"
    return {"id": f"p-{symbol}-{int(now)}-{side}", "kind": "top", "symbol": symbol, "side": side, "usd": None, "ratio": ratio, "ts": now}


def add_event(ev):
    """Put an event in the feed. False if it was seen already."""
    with _lock:
        if not ev or ev["id"] in _seen_set:
            return False
        if len(_seen) == _seen.maxlen:
            _seen_set.discard(_seen[0])
        _seen.append(ev["id"])
        _seen_set.add(ev["id"])
        _seq[0] += 1
        ev["seq"] = _seq[0]
        _feed.append(ev)
        return True


# ---------------------------------------------------------------- the person's choices
def get_prefs(uid):
    q = sa.select(WhalePrefs.enabled, WhalePrefs.min_usd, WhalePrefs.kinds).where(WhalePrefs.user_id == uid)
    r = users._run(lambda s: s.execute(q).first())
    if not r:
        return {"enabled": False, "min_usd": DEFAULT_MIN, "kinds": list(KINDS)}
    return {"enabled": bool(r[0]), "min_usd": int(r[1]), "kinds": [k for k in json.loads(r[2]) if k in KINDS]}


def set_prefs(u, b):
    if not plans.of(u).get("whales"):
        raise ValueError("your plan does not have whale moves")
    en = b.get("enabled")
    if not isinstance(en, bool):
        raise ValueError("on or off?")
    try:
        mn = int(b.get("min_usd"))
    except (TypeError, ValueError):
        raise ValueError("pick a size from the list")
    if mn not in MIN_OPTIONS:
        raise ValueError("pick a size from the list")
    kinds = b.get("kinds")
    if not isinstance(kinds, list) or not kinds or any(k not in KINDS for k in kinds if isinstance(k, str)) or not all(isinstance(k, str) for k in kinds):
        raise ValueError("pick at least one kind")
    kinds = [k for k in KINDS if k in kinds]
    row = {"user_id": u["id"], "enabled": int(en), "min_usd": mn, "kinds": json.dumps(kinds)}
    users._run(lambda s: db.upsert(s, WhalePrefs, row))
    return get_prefs(u["id"])


def subscribers():
    """[(user, prefs)] for everyone who has whales on and a plan that has them."""
    q = sa.select(WhalePrefs.user_id, WhalePrefs.min_usd, WhalePrefs.kinds).where(WhalePrefs.enabled == 1).order_by(WhalePrefs.user_id)
    rows = users._run(lambda s: s.execute(q).all())
    out = []
    for uid, mn, kinds in rows:
        u = users.get_user(uid)
        if u and plans.of(u).get("whales"):
            out.append((u, {"enabled": True, "min_usd": int(mn), "kinds": [k for k in json.loads(kinds) if k in KINDS]}))
    return out


def wants(u, prefs, ev):
    return (ev["symbol"] in u["pairs"] and ev["kind"] in prefs["kinds"]
            and (ev.get("usd") is None or ev["usd"] >= prefs["min_usd"]))


def feed_for(u, prefs, limit=SHOW):
    with _lock:
        evs = list(_feed)
    out = [e for e in reversed(evs) if wants(u, prefs, e)]
    return out[:limit]


def symbols_for(kind):
    """Pairs somebody follows for this kind of event."""
    out = set()
    for u, p in subscribers():
        if kind in p["kinds"]:
            out |= set(u["pairs"])
    return {s for s in out if s in config.PAIR_CATALOG}


def may_tell(uid, now):
    with _lock:
        q = _told.setdefault(uid, deque())
        while q and q[0] < now - 3600:
            q.popleft()
        if len(q) >= config.WHALE_MAX_PER_HOUR:
            return False
        q.append(now)
        return True


# ---------------------------------------------------------------- chain feed (Whale Alert)
def fetch_chain(since, session=None, key=None):
    """Transactions since `since` (seconds). Raises if the service says no. Returns the raw list."""
    import requests
    s = session or requests
    r = s.get("https://api.whale-alert.io/v1/transactions",
              params={"api_key": key or config.WHALE_ALERT_KEY, "min_value": int(config.WHALE_ALERT_MIN), "start": int(since), "limit": 100}, timeout=10)
    if r.status_code != 200:
        raise RuntimeError(f"Whale Alert error {r.status_code}")
    j = r.json()
    if not isinstance(j, dict) or j.get("result") != "success":
        raise RuntimeError("Whale Alert said no")
    tx = j.get("transactions")
    return tx if isinstance(tx, list) else []


def seq_key(ev):
    """A number for the snooze table that is different for every event."""
    return int(ev["ts"] * 1000) * 1000 + ev["seq"] % 1000
