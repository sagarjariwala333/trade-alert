"""Tips of the week: one candlestick tip, one chart-pattern tip and one indicator tip, all education only.

Each list is in alphabetical order. The tip changes every Monday (Singapore time), starting on the launch Monday.
When a list ends it starts again at the first name. New patterns that get a write-up in writeups.json join the
list on their own, in alphabetical place. The text of a tip is the write-up of that pattern, nothing else.

What was shown in each week is kept (table `kv`, key "edu:<kind>:<week>"), so the archive keeps showing the tip
that was really shown, even after the list grows.
"""
import json
import re
import time
from datetime import date, datetime, timedelta, timezone

from . import edu_art, users, writeups

SGT = timezone(timedelta(hours=8))
START = date(2026, 12, 14)                       # Monday: the first tip week (week 1)
KINDS = ("candle", "pattern", "indicator")    # the order of the slides

# every candlestick name (the detectors in patterns/candles.py); the test file checks this list stays complete
CANDLE_NAMES = frozenset("""
Advance Block|Bearish Belt Hold|Bearish Engulfing|Bearish Harami|Bearish Harami Cross|Bearish Hikkake|Bearish Marubozu
Bearish Stick Sandwich|Bearish Three Line Strike|Bullish Belt Hold|Bullish Engulfing|Bullish Harami|Bullish Harami Cross
Bullish Hikkake|Bullish Marubozu|Bullish Stick Sandwich|Bullish Three Line Strike|Dark Cloud Cover|Doji|Dragonfly Doji
Evening Doji Star|Evening Star|Falling Three Methods|Gravestone Doji|Hammer|Hanging Man|Inverted Hammer|Long-Legged Doji
Morning Doji Star|Morning Star|Piercing Line|Rising Three Methods|Shooting Star|Spinning Top|Three Black Crows
Three Inside Down|Three Inside Up|Three Outside Down|Three Outside Up|Three White Soldiers|Tweezer Bottom|Tweezer Top
""".replace("\n", "|").split("|")) - {""}

_LEFT_OUT = re.compile(r"\[x\]")        # the two name-with-a-blank texts are not tips
# a name is an indicator tip when it is built on one of these; every other name that is not a candle is a chart-pattern tip
_INDICATOR = re.compile(r"ADX|Awesome|MACD|Stochastic|RSI|Williams|Ichimoku|Parabolic|Supertrend|Bollinger|Squeeze|Donchian"
                        r"|Cross \(EMA|Divergence|Volume Breakout|^HA |VWAP|POC|Value Area")


def names(kind):
    """The alphabetical list for 'candle', 'pattern' (chart patterns) or 'indicator'."""
    allnames = writeups._load()
    if kind == "candle":
        out = [n for n in allnames if n in CANDLE_NAMES]
    else:
        rest = [n for n in allnames if n not in CANDLE_NAMES and not _LEFT_OUT.search(n)]
        out = [n for n in rest if bool(_INDICATOR.search(n)) == (kind == "indicator")]
    return sorted(out, key=lambda s: (s.lower(), s))


def week_of(now=None):
    """Week number, 1 on the launch Monday and before it. A new week starts every Monday 00:00 Singapore time."""
    d = datetime.fromtimestamp(time.time() if now is None else now, SGT).date()
    return max(0, (d - START).days // 7) + 1


def week_start(week):
    return START + timedelta(days=7 * (week - 1))


def _scheduled(kind, week):
    lst = names(kind)
    return lst[(week - 1) % len(lst)] if lst else ""


def shown(kind, week):
    """The name shown in that week. The first time a week is asked for, today's list decides and it is kept."""
    key = f"edu:{kind}:{week}"
    n = users.kv_get(key)
    if n and writeups.text(n):
        return n
    n = _scheduled(kind, week)
    if n:
        users.kv_set(key, n)
    return n


def _item(kind, week):
    n = shown(kind, week)
    lst = names(kind)
    pos = lst.index(n) + 1 if n in lst else 0
    return {"kind": kind, "name": n, "text": writeups.text(n), "img": edu_art.image(kind, n), "pos": pos, "of": len(lst)}


def extras(now=None):
    """Slides the owner adds by hand (announcements and the like): kv "edu:extra" holds a list of
    {"title", "text", "from": "YYYY-MM-DD", "to": "YYYY-MM-DD"} (from and to are optional). Bad data is ignored."""
    try:
        raw = json.loads(users.kv_get("edu:extra", "[]") or "[]")
    except ValueError:
        return []
    today = datetime.fromtimestamp(time.time() if now is None else now, SGT).date().isoformat()
    out = []
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, dict) or not isinstance(e.get("title"), str) or not isinstance(e.get("text"), str):
            continue
        if (e.get("from") and today < str(e["from"])) or (e.get("to") and today > str(e["to"])):
            continue
        out.append({"kind": "extra", "name": e["title"][:80], "text": e["text"][:400], "img": "", "pos": 0, "of": 0})
    return out[:10]


def current(now=None):
    w = week_of(now)
    return {"week": w, "starts": week_start(w).isoformat(), "slides": [_item(k, w) for k in KINDS] + extras(now)}


def archive(now=None):
    """Earlier weeks, newest first (not the current week)."""
    w = week_of(now)
    return [{"week": k, "starts": week_start(k).isoformat(), "slides": [_item(x, k) for x in KINDS]}
            for k in range(w - 1, 0, -1)]
