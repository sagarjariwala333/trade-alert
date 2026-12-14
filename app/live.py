"""Live alerts. Not at candle close: a person sets a level on a market number (price now; futures numbers later) and is
told the moment it is crossed, or when it moves X% within a time. One shot: after it fires it is listed as fired.

  cross_up / cross_down   fires when the number goes from the other side of the level to the level or beyond. It does not
                          fire if it was already beyond the level when the alert was made, or when the app was started
                          (it must first be seen on the other side, so it is a real cross).
  enter_range / exit_range  a low and a high (price only): fires when the number goes from outside the range to inside it
                          (enter), or from inside to outside (exit). Same rule as a cross: it must first be seen on the other side.
  move_up / move_down     fires when the number is X% higher / lower than it was `window` minutes ago.

The numbers are read every few seconds by the runner (market.py) and handed to step(). History for the % moves is kept
in memory only, so after a restart a move alert waits until the window has been seen again.
"""
import math
import threading
import time
from collections import deque

import sqlalchemy as sa

from . import alert_extras, config, plans, users
from .models import LiveAlert

# metric -> {"signed": may be negative, "moves": %-move alerts allowed, "futures": Max-style futures number}.
METRICS = {
    "price": {"signed": False, "moves": True, "futures": False, "range": True},
    "open_interest": {"signed": False, "moves": True, "futures": True},
    "funding_rate": {"signed": True, "moves": False, "futures": True},
    "long_short_ratio": {"signed": False, "moves": False, "futures": True},
    "top_trader_ratio": {"signed": False, "moves": False, "futures": True},
    "taker_ratio": {"signed": False, "moves": False, "futures": True},
    "cvd_1h": {"signed": True, "moves": False, "futures": True},
    "liq_long": {"signed": False, "moves": False, "futures": True, "stream": True},
    "liq_short": {"signed": False, "moves": False, "futures": True, "stream": True},
}
OPS = ("cross_up", "cross_down", "move_up", "move_down", "enter_range", "exit_range")
RANGE_OPS = ("enter_range", "exit_range")
WINDOWS = (5, 15, 60, 240, 1440)             # minutes
MAX_LEVEL = 1e12
KEEP_FIRED = 20                              # fired alerts kept in the list per person

_lock = threading.Lock()
_hist = {}                                   # (symbol, metric) -> deque[(ts, value)]
_last = {}                                   # (symbol, metric) -> latest value


def _finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def reset():
    with _lock:
        _hist.clear()
        _last.clear()


def record(values, now):
    """Remember the numbers just read ({symbol: {metric: value}})."""
    keep = max(WINDOWS) * 60 + 600
    with _lock:
        for sym, d in values.items():
            for m, v in d.items():
                if not _finite(v):
                    continue
                q = _hist.setdefault((sym, m), deque())
                q.append((now, float(v)))
                while q and q[0][0] < now - keep:
                    q.popleft()
                _last[(sym, m)] = float(v)


def last(symbol, metric):
    with _lock:
        return _last.get((symbol, metric))


def reference(symbol, metric, window_min, now):
    """The number `window_min` minutes ago, or None if that moment was not seen (history too short)."""
    target = now - window_min * 60
    tol = max(30.0, 3 * config.LIVE_POLL_SECONDS)
    with _lock:
        q = list(_hist.get((symbol, metric), ()))
    if not q:
        return None
    ts, v = min(q, key=lambda p: abs(p[0] - target))
    return v if abs(ts - target) <= tol else None


# ---------------------------------------------------------------- the person's alerts
def _num(x, what):
    if isinstance(x, bool) or not isinstance(x, (int, float, str)):
        raise ValueError(f"{what} must be a number")
    try:
        v = float(x)
    except ValueError:
        raise ValueError(f"{what} must be a number")
    if not math.isfinite(v):
        raise ValueError(f"{what} must be a number")
    return v


def row_to_dict(r):
    (i, sym, metric, op, level, window, armed, active, created, fired_at, fired_value, level2, note, expires, silent) = r
    return {"id": i, "symbol": sym, "metric": metric, "op": op, "level": level, "level2": level2, "window_min": window,
            "armed": bool(armed), "active": bool(active), "created": created, "fired_at": fired_at, "fired_value": fired_value,
            "note": note or "", "expires": expires or 0, "silent": bool(silent), "expired": (not active) and fired_at is None}


def _cols():
    a = LiveAlert
    return (a.id, a.symbol, a.metric, a.op, a.level, a.window_min, a.armed, a.active, a.created, a.fired_at, a.fired_value,
            a.level2, a.note, a.expires, a.silent)


def _set_alert(alert_id, **values):
    """Change one alert; True if it was changed."""
    return users._run(lambda s: s.execute(sa.update(LiveAlert).where(LiveAlert.id == alert_id).values(**values)).rowcount) == 1


def listing(uid):
    q = sa.select(*_cols()).where(LiveAlert.user_id == uid).order_by(LiveAlert.id.desc())
    rows = users._run(lambda s: s.execute(q).all())
    return [row_to_dict(r) for r in rows]


def metrics_for(u):
    """The numbers this person may set alerts on. The liquidation numbers need the live stream (LIQ_STREAM), or they would never fire."""
    fut = bool(plans.of(u).get("futures"))
    return {m: i for m, i in METRICS.items() if (fut or not i["futures"]) and (config.LIQ_STREAM or not i.get("stream"))}


def limit_for(u):
    return int(plans.of(u).get("live_alerts") or 0)


def create(u, b):
    """Add one alert for person `u` from the request `b`. Raises ValueError with a plain message."""
    mx = limit_for(u)
    if mx <= 0:
        raise ValueError("your plan does not have live alerts")
    sym = str(b.get("symbol") or "").upper()
    metric = str(b.get("metric") or "price")
    op = str(b.get("op") or "")
    if not config.valid_pair(sym):
        raise ValueError("that pair is not on the list")
    if metric not in METRICS or metric not in metrics_for(u):
        raise ValueError("that number is not available")
    if config.is_spot(sym) and METRICS[metric].get("futures"):
        raise ValueError("that number is only for futures pairs")
    if op not in OPS:
        raise ValueError("pick a type of alert")
    now = time.time()
    if alert_extras.asked(b) and not plans.of(u).get("alert_extras"):
        raise ValueError("a note, an end time and silent are not in your plan")
    note, expires, silent = alert_extras.parse(b, now)
    if op in RANGE_OPS and not plans.of(u).get("live_range"):
        raise ValueError("range alerts are not in your plan")
    level = _num(b.get("level"), "the level" if op not in RANGE_OPS else "the low")
    level2 = None
    window = 0
    if op in RANGE_OPS:
        if not METRICS[metric].get("range"):
            raise ValueError("a range is only for the price")
        level2 = _num(b.get("level2"), "the high")
        if not 0 < level < level2 <= MAX_LEVEL:
            raise ValueError("the low must be above 0 and below the high")
    elif op.startswith("move"):
        if not METRICS[metric]["moves"]:
            raise ValueError("a % move is not available for that number")
        if not 0.1 <= level <= 100:
            raise ValueError("the % move must be from 0.1 to 100")
        window = int(_num(b.get("window_min"), "the time"))
        if window not in WINDOWS:
            raise ValueError("pick a time from the list")
    else:
        if abs(level) > MAX_LEVEL or (level <= 0 and not METRICS[metric]["signed"]):
            raise ValueError("the level is not right")
    seen = last(sym, metric)
    if op in RANGE_OPS:
        inside = seen is not None and level <= seen <= level2
        armed = int(seen is not None and (inside if op == "exit_range" else not inside))
    else:
        armed = 1 if op.startswith("move") else int(seen is not None and ((op == "cross_up" and seen < level) or (op == "cross_down" and seen > level)))

    def go(s):
        n = s.scalar(sa.select(sa.func.count()).select_from(LiveAlert).where(LiveAlert.user_id == u["id"], LiveAlert.active == 1))
        if n >= mx:
            raise ValueError(f"at most {mx} live alerts at once")
        row = LiveAlert(user_id=u["id"], symbol=sym, metric=metric, op=op, level=level, level2=level2, window_min=window,
                        armed=armed, active=1, created=int(now), note=note, expires=expires, silent=silent)
        s.add(row)
        s.flush()
        keep = sa.select(LiveAlert.id).where(LiveAlert.user_id == u["id"], LiveAlert.active == 0).order_by(LiveAlert.id.desc()).limit(KEEP_FIRED)
        s.execute(sa.delete(LiveAlert).where(LiveAlert.user_id == u["id"], LiveAlert.active == 0, LiveAlert.id.not_in(keep)))
        return row.id
    new_id = users._run(go)
    return [a for a in listing(u["id"]) if a["id"] == new_id][0]


def delete(uid, alert_id):
    try:
        alert_id = int(alert_id)
    except (TypeError, ValueError):
        raise ValueError("no such alert")
    q = sa.delete(LiveAlert).where(LiveAlert.id == alert_id, LiveAlert.user_id == uid)
    n = users._run(lambda s: s.execute(q).rowcount)
    if n != 1:
        raise ValueError("no such alert")


def symbols_wanted(futures_only=False):
    """Pairs that have at least one active live alert (only these need reading). futures_only: only alerts on futures numbers."""
    q = sa.select(LiveAlert.symbol, LiveAlert.metric).where(LiveAlert.active == 1).distinct()
    rows = users._run(lambda s: s.execute(q).all())
    return {s for s, m in rows if (not futures_only or METRICS.get(m, {}).get("futures"))}


# ---------------------------------------------------------------- the check
def step(values, now=None, sender=None):
    """Take the numbers just read, remember them, and fire what has been reached. Returns the alerts that fired."""
    now = now if now is not None else time.time()
    record(values, now)
    q = sa.select(*_cols(), LiveAlert.user_id).where(LiveAlert.active == 1).order_by(LiveAlert.id)
    rows = users._run(lambda s: s.execute(q).all())
    fired = []
    for r in rows:
        a, uid = row_to_dict(tuple(r)[:-1]), r[-1]
        if a["expires"] and a["expires"] <= now:                         # its time is over: it ends without telling
            users._run(lambda s, i=a["id"]: s.execute(sa.update(LiveAlert).where(LiveAlert.id == i, LiveAlert.active == 1).values(active=0, armed=0)))
            continue
        v = values.get(a["symbol"], {}).get(a["metric"])
        if not _finite(v):
            continue
        hit, change = False, None
        if a["op"] == "cross_up":
            if v < a["level"]:
                if not a["armed"]:
                    _set_alert(a["id"], armed=1)
            elif a["armed"] and v >= a["level"]:
                hit = True
        elif a["op"] == "cross_down":
            if v > a["level"]:
                if not a["armed"]:
                    _set_alert(a["id"], armed=1)
            elif a["armed"] and v <= a["level"]:
                hit = True
        elif a["op"] in RANGE_OPS:
            inside = a["level"] <= v <= a["level2"]
            want_in = a["op"] == "enter_range"
            if inside != want_in:                                        # on the starting side: ready
                if not a["armed"]:
                    _set_alert(a["id"], armed=1)
            elif a["armed"]:
                hit = True
        else:
            ref = reference(a["symbol"], a["metric"], a["window_min"], now)
            if ref and ref > 0:
                change = (v - ref) / ref * 100
                hit = change >= a["level"] if a["op"] == "move_up" else change <= -a["level"]
        if not hit:
            continue
        q = (sa.update(LiveAlert).where(LiveAlert.id == a["id"], LiveAlert.active == 1)
             .values(active=0, armed=0, fired_at=int(now), fired_value=float(v)))
        n = users._run(lambda s: s.execute(q).rowcount)
        if n != 1:
            continue
        a.update(active=False, armed=False, fired_at=int(now), fired_value=float(v))
        fired.append((uid, a, change))
        if sender:
            u = users.get_user(uid)
            if u and limit_for(u) > 0:
                try:
                    sender(u, a, float(v), change)
                except Exception:      # noqa: BLE001 - one person's failure must not stop the others
                    pass
    return fired
