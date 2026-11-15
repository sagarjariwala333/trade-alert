"""Forced closes (liquidations) on Binance futures, read from the public stream wss://fstream.binance.com/ws/!forceOrder@arr.

Every event is one position closed by the exchange. SELL = a LONG was forced out, BUY = a SHORT was forced out. The last
5 minutes are added up per pair (in USD). Big single ones are handed to `on_big` (the whale feed).

The stream needs the `websocket-client` package and is switched on with LIQ_STREAM=1. Without it nothing here runs, the
liquidation numbers are simply not offered, and everything else works. parse() and Window are tested; the live connection
could not be tested away from Binance.
"""
import json
import threading
import time
from collections import deque

from . import config

WINDOW_SECONDS = 300
_lock = threading.Lock()
_events = {}                 # (symbol, "long"|"short") -> deque[(ts, usd)]
_state = {"connected": False}


def parse(msg):
    """One stream message -> {"symbol","side","usd","price","ts"} or None. side is the position that was closed."""
    try:
        d = json.loads(msg) if isinstance(msg, (str, bytes)) else msg
        if isinstance(d, list):                       # an array of events: take them one by one through parse_many
            return None
        o = d["o"] if d.get("e") == "forceOrder" else None
        if not o:
            return None
        qty = float(o.get("z") or o.get("q"))
        price = float(o.get("ap") or o.get("p"))
        if not (qty > 0 and price > 0) or o.get("S") not in ("SELL", "BUY"):
            return None
        return {"symbol": str(o["s"]), "side": "long" if o["S"] == "SELL" else "short", "usd": qty * price, "price": price,
                "ts": float(o.get("T") or d.get("E") or time.time() * 1000) / 1000}
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def parse_many(msg):
    try:
        d = json.loads(msg) if isinstance(msg, (str, bytes)) else msg
    except ValueError:
        return []
    items = d if isinstance(d, list) else [d]
    return [e for e in (parse(i) for i in items) if e]


def add(ev, now=None):
    now = now if now is not None else time.time()
    with _lock:
        q = _events.setdefault((ev["symbol"], ev["side"]), deque())
        q.append((ev["ts"], ev["usd"]))
        while q and q[0][0] < now - WINDOW_SECONDS:
            q.popleft()


def totals(symbol, now=None):
    """(long USD, short USD) closed by force in the last 5 minutes."""
    now = now if now is not None else time.time()
    out = []
    with _lock:
        for side in ("long", "short"):
            q = _events.get((symbol, side), ())
            out.append(sum(usd for ts, usd in q if ts >= now - WINDOW_SECONDS))
    return tuple(out)


def connected():
    return _state["connected"]


def reset():
    with _lock:
        _events.clear()
    _state["connected"] = False


def available():
    try:
        import websocket   # noqa: F401
        return True
    except ImportError:
        return False


def run_stream(stop, on_event=None, url="wss://fstream.binance.com/ws/!forceOrder@arr"):
    """Keep the stream open until `stop` (a threading.Event) is set. Reconnects after a break."""
    import websocket
    delay = 1
    while not stop.is_set():
        def on_message(_ws, message):
            for ev in parse_many(message):
                add(ev)
                if on_event:
                    on_event(ev)

        def on_open(_ws):
            _state["connected"] = True

        ws = websocket.WebSocketApp(url, on_message=on_message, on_open=on_open)
        try:
            ws.run_forever(ping_interval=20, ping_timeout=10)
        except Exception:      # noqa: BLE001 - any break: try again
            pass
        _state["connected"] = False
        if stop.wait(delay):
            break
        delay = min(delay * 2, 60)


def start(on_event=None):
    """Start the stream in the background if it is switched on and possible. Returns (thread, stop_event) or None."""
    if not config.LIQ_STREAM or not available():
        return None
    stop = threading.Event()
    th = threading.Thread(target=run_stream, args=(stop, on_event), daemon=True)
    th.start()
    return th, stop
