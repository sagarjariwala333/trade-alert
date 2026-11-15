"""Chart drawings: lines, shapes and notes a person puts on the chart. Show-only: they are only drawn, they never trigger anything.

A drawing belongs to one person and one pair, and is shown on every timeframe of that pair (its points are a time and a price, so they sit
at the same place on any timeframe).
Kinds and how many points each has:
  trend  trend line (2)      ray   a line that goes on to the right (2)   hline  horizontal line at a price (1)
  vline  vertical line at a time (1)   rect  rectangle (2 corners)   fib  Fibonacci retracement (2)   text  a note (1, with words)
"""
import math

from sqlalchemy import delete as _delete, select, update

from . import chart, config, plans, users
from .models import UserDrawing

KINDS = {"trend": 2, "ray": 2, "hline": 1, "vline": 1, "rect": 2, "fib": 2, "text": 1}
COLORS = ["blue", "green", "red", "orange", "purple", "grey"]
TEXT_MAX = 60
T_MIN, T_MAX = 946684800, 4102444800                  # year 2000 .. 2100, in seconds
P_MAX = 1e12


def per_pair(u):
    return int(plans.of(u).get("chart_drawings") or 0)


def allowed(u):
    return chart.allowed(u) and per_pair(u) > 0


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError("a point is not a number")
    return float(v)


def clean_pts(kind, pts):
    if not isinstance(pts, list) or len(pts) != KINDS[kind]:
        raise ValueError("this drawing needs %d point(s)" % KINDS[kind])
    out = []
    for p in pts:
        if not isinstance(p, (list, tuple)) or len(p) != 2:
            raise ValueError("a point is a time and a price")
        t, y = _num(p[0]), _num(p[1])
        if not T_MIN <= t <= T_MAX:
            raise ValueError("a point has a time that is out of range")
        if not 0 < y <= P_MAX:
            raise ValueError("a point has a price that is out of range")
        out.append([int(round(t)), round(y, 8)])
    return out


def clean_text(kind, v):
    if kind != "text":
        return ""
    if not isinstance(v, str):
        raise ValueError("write the note")
    s = " ".join(v.split())
    if not s or any(ord(ch) < 32 for ch in s):
        raise ValueError("write the note")
    if len(s) > TEXT_MAX:
        raise ValueError("the note is at most %d letters" % TEXT_MAX)
    return s


def clean_color(v):
    if v is None or v == "":
        return COLORS[0]
    if v not in COLORS:
        raise ValueError("that colour is not on the list")
    return v


def _row(r):
    import json
    try:
        pts = json.loads(r[3])
    except ValueError:
        pts = []
    return {"id": r[0], "symbol": r[1], "kind": r[2], "pts": pts, "text": r[4], "color": r[5]}


def listing(u, symbol):
    """The drawings of this person on this pair (none when the plan has no drawings)."""
    if not allowed(u):
        return []
    q = (select(UserDrawing.id, UserDrawing.symbol, UserDrawing.kind, UserDrawing.pts, UserDrawing.text, UserDrawing.color)
         .where(UserDrawing.user_id == u["id"], UserDrawing.symbol == symbol).order_by(UserDrawing.id))
    rows = users._run(lambda s: s.execute(q).all())
    return [_row(r) for r in rows]


def _check_symbol(u, symbol):
    if not isinstance(symbol, str) or not (symbol in u["pairs"] or (plans.of(u).get("market") and symbol in config.PAIR_CATALOG)):
        raise ValueError("that pair is not on your list")


def save(u, symbol, kind, pts, text=None, color=None, did=None):
    """Adds a drawing, or (with `did`) changes one of this person's own. Gives back all the drawings on the pair."""
    import json
    if not allowed(u):
        raise ValueError("drawings are not in your plan")
    _check_symbol(u, symbol)
    if not isinstance(kind, str) or kind not in KINDS:
        raise ValueError("no such drawing")
    pts = clean_pts(kind, pts)
    text, color = clean_text(kind, text), clean_color(color)
    js = json.dumps(pts)
    if did is None:
        if len(listing(u, symbol)) >= per_pair(u):
            raise ValueError("you can keep %d drawings on a pair" % per_pair(u))
        users._run(lambda s: s.add(UserDrawing(user_id=u["id"], symbol=symbol, kind=kind, pts=js, text=text, color=color)))
    else:
        if isinstance(did, bool) or not isinstance(did, int):
            raise ValueError("no such drawing")
        q = (update(UserDrawing).where(UserDrawing.id == did, UserDrawing.user_id == u["id"], UserDrawing.symbol == symbol, UserDrawing.kind == kind)
             .values(pts=js, text=text, color=color))
        n = users._run(lambda s: s.execute(q).rowcount)
        if not n:
            raise ValueError("no such drawing")
    return listing(u, symbol)


def delete(u, symbol, did):
    if isinstance(did, bool) or not isinstance(did, int):
        raise ValueError("no such drawing")
    q = _delete(UserDrawing).where(UserDrawing.id == did, UserDrawing.user_id == u["id"], UserDrawing.symbol == (symbol if isinstance(symbol, str) else ""))
    users._run(lambda s: s.execute(q))
    return listing(u, symbol)


def clear(u, symbol):
    """Removes all of this person's drawings on the pair."""
    if not isinstance(symbol, str):
        raise ValueError("that pair is not on your list")
    users._run(lambda s: s.execute(_delete(UserDrawing).where(UserDrawing.user_id == u["id"], UserDrawing.symbol == symbol)))
    return listing(u, symbol)
