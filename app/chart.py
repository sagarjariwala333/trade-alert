"""Chart tab: the candles of a pair + timeframe as the person asked to see them, the signals found marked on them, and saved layouts.

Show-only. The data is what the app already stores. A chart is drawn from the last `n` candles in one of these types:
  candles, bars, line, area   the candles as they are
  heikin                      Heikin Ashi (smoothed candles), worked out from the candles
  renko                       Renko bricks (brick size = the last ATR 14), worked out from the candles
A signal is marked on the candle it formed on, but only the signals this person may see (their plan, their ad reveals):
a hidden one is marked as "locked" with a count only.
Indicators (chart_ind.py) are worked out on the real candles and drawn on the chart or in panels under it. They are not drawn on Renko
(its bricks are not one per candle).
"""
import json
import math

import numpy as np
import sqlalchemy as sa

from . import access, ads, chart_ind, config, data, indicators as I, market_tools, plans, runner as runner_mod, users
from .models import UserChartLayout

TYPES = ["candles", "bars", "line", "area", "heikin", "renko"]
DEFAULT_N, MAX_N = 300, 1000
WARM = 600              # extra candles read before the first one shown, so Heikin Ashi and the Renko size do not depend on where the chart starts
NAME_MAX = 30
DISCLAIMER_KEY = "chart.disclaimer"


def allowed(u):
    return bool(plans.of(u).get("chart"))


def types_of(u):
    t = plans.of(u).get("chart_types")
    return [x for x in TYPES if t is None or x in t]


def max_layouts(u):
    return int(plans.of(u).get("chart_layouts") or 0)


# ---------------------------------------------------------------- the drawn series: rows of [t_seconds, o, h, l, c, v]
def heikin(o, h, l, c):
    n = len(c)
    ho, hc = np.zeros(n), (o + h + l + c) / 4.0
    for i in range(n):
        ho[i] = (o[0] + c[0]) / 2.0 if i == 0 else (ho[i - 1] + hc[i - 1]) / 2.0
    hh, hl = np.maximum.reduce([h, ho, hc]), np.minimum.reduce([l, ho, hc])
    return ho, hh, hl, hc


def renko(t, c, size):
    """Bricks [(t_seconds, open, close)]. A new brick when the close is a whole brick beyond the last brick's close in its direction,
    or two bricks beyond it against the direction (the usual rule)."""
    out = []
    if not len(c) or not size > 0:
        return out
    last, d = float(c[0]), 0                       # last = the close of the last brick; d = 1 up, -1 down, 0 none yet
    for k in range(len(c)):
        x = float(c[k])
        while True:
            if d >= 0 and x >= last + size:
                out.append((int(t[k]), last, last + size)); last += size; d = 1
            elif d == 1 and x <= last - 2 * size:
                out.append((int(t[k]), last - size, last - 2 * size)); last -= 2 * size; d = -1
            elif d <= 0 and x <= last - size:
                out.append((int(t[k]), last, last - size)); last -= size; d = -1
            elif d == -1 and x >= last + 2 * size:
                out.append((int(t[k]), last + size, last + 2 * size)); last += 2 * size; d = 1
            else:
                break
    return out


def series(cd, kind, n):
    """The last n candles of `cd` drawn as `kind`: rows of [t_sec, o, h, l, c, v] (a Renko brick has no volume)."""
    N = len(cd)
    if N == 0:
        return []
    t = (np.asarray(cd.t, np.int64) // 1000)
    o, h, l, c, v = (np.asarray(x, float) for x in (cd.o, cd.h, cd.l, cd.c, cd.v))
    if kind == "heikin":
        o, h, l, c = heikin(o, h, l, c)
    if kind == "renko":
        a = I.atr(np.asarray(cd.h, float), np.asarray(cd.l, float), np.asarray(cd.c, float), 14)
        size = float(a[-1]) if len(a) and math.isfinite(a[-1]) else 0.0
        if not size > 0:
            size = float(c[-1]) * 0.001
        return [[ts, o_, max(o_, c_), min(o_, c_), c_, 0.0] for ts, o_, c_ in renko(t, c, size)][-n:]
    k = min(n, N)
    return [[int(t[i]), float(o[i]), float(h[i]), float(l[i]), float(c[i]), float(v[i])] for i in range(N - k, N)]


# ---------------------------------------------------------------- the signals marked on the chart
def marker_of(a, step_s):
    """One mark for one analysis (already filtered by the person's plan): None when there is nothing to show."""
    t = int(a.get("close_t", 0)) // 1000 - step_s
    if a.get("status") == "locked":
        n = int(a.get("count") or 0)
        return {"t": t, "close_t": int(a["close_t"]), "bias": "locked", "n": n, "name": ""} if n else None
    pats = a.get("patterns") or []
    if a.get("status") != "ok" or not pats:
        return None
    up = sum(1 for p in pats if p.get("bias") == "bullish")
    dn = sum(1 for p in pats if p.get("bias") == "bearish")
    bias = "bullish" if up and not dn else "bearish" if dn and not up else "mixed"
    return {"t": t, "close_t": int(a["close_t"]), "bias": bias, "n": len(pats), "name": pats[0].get("name", "") if len(pats) == 1 else ""}


def markers(u, symbol, tf, first_t):
    """The marks for this pair + timeframe from candle time `first_t` (seconds) on, as this person may see them."""
    step = config.tf_ms(tf) // 1000
    rows = [a for a in runner_mod.history(300, symbol) if a.get("tf") == tf]
    rows = access.history(u, rows, ads.revealed(u["id"], symbol))
    out = []
    for a in rows:
        m = marker_of(a, step)
        if m and m["t"] >= first_t:
            out.append(m)
    return sorted(out, key=lambda m: m["t"])


# ---------------------------------------------------------------- one chart
def clean_n(v):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return DEFAULT_N
    return max(20, min(MAX_N, n))


def pair_ok(u, symbol, tf):
    """The person's own pairs and timeframes, and (with the Market tab) any pair on the catalog on the Market timeframes."""
    if isinstance(symbol, str) and isinstance(tf, str) and symbol in u["pairs"] and tf in u["tfs"]:
        return True
    return bool(market_tools.allowed(u)) and symbol in config.PAIR_CATALOG and tf in config.MARKET_TFS


def chart_allowed_replay(u):
    return bool(allowed(u) and plans.of(u).get("replay"))


def build(u, symbol, tf, kind, n=None, ind=None):
    """The answer of /api/chart. `ind` = the indicators the person has on (already cleaned by chart_ind). Raises ValueError for a choice the person may not make."""
    if not allowed(u):
        raise ValueError("the chart is not in your plan")
    if not pair_ok(u, symbol, tf):
        raise ValueError("that pair or timeframe is not on your list")
    avail = types_of(u)
    if kind not in avail:
        raise ValueError("that chart type is not in your plan")
    items = chart_ind.clean_list(u, ind)
    n = clean_n(n)
    cd = market_tools.load_best(symbol, tf, n + WARM)
    rows = series(cd, kind, n)
    first = rows[0][0] if rows else 0
    drawn = bool(rows) and kind != "renko"
    from . import drawings
    return {"symbol": symbol, "tf": tf, "type": kind, "types": avail, "bars": rows, "step": config.tf_ms(tf) // 1000,
            "markers": markers(u, symbol, tf, first) if rows else [], "layouts": layouts(u["id"], u), "max_layouts": max_layouts(u),
            "indicators": chart_ind.compute(items, cd.t, cd.o, cd.h, cd.l, cd.c, cd.v, len(rows)) if drawn and items else [],
            "ind_off": bool(items) and kind == "renko",
            "catalog": chart_ind.catalog(u) if chart_ind.allowed(u) else [], "ind_max": chart_ind.max_at_once(u) if chart_ind.allowed(u) else 0,
            "drawings": drawings.listing(u, symbol), "max_drawings": drawings.per_pair(u) if drawings.allowed(u) else 0, "replay": bool(chart_allowed_replay(u)), "draw_kinds": list(drawings.KINDS),
            "draw_colors": list(drawings.COLORS), "draw_text_max": drawings.TEXT_MAX}


# ---------------------------------------------------------------- saved layouts (pair + timeframe + type under a name)
def layouts(uid, u=None):
    """The saved layouts of a person. With `u` given, indicators the plan no longer allows are left out of them."""
    q = (sa.select(UserChartLayout.id, UserChartLayout.name, UserChartLayout.symbol, UserChartLayout.tf, UserChartLayout.type, UserChartLayout.ind)
         .where(UserChartLayout.user_id == uid).order_by(UserChartLayout.id))
    rows = users._run(lambda s: s.execute(q).all())
    out = []
    for r in rows:
        try:
            items = json.loads(r[5])
        except ValueError:
            items = []
        if not isinstance(items, list):
            items = []
        out.append({"id": r[0], "name": r[1], "symbol": r[2], "tf": r[3], "type": r[4], "ind": chart_ind.keep_allowed(u, items) if u is not None else items})
    return out


def clean_name(v):
    if not isinstance(v, str):
        raise ValueError("give the layout a name")
    s = " ".join(v.split())
    if not s or any(ord(ch) < 32 for ch in s):
        raise ValueError("give the layout a name")
    if len(s) > NAME_MAX:
        raise ValueError(f"the name is at most {NAME_MAX} letters")
    return s


def save_layout(u, name, symbol, tf, kind, ind=None):
    if not allowed(u) or max_layouts(u) <= 0:
        raise ValueError("saved layouts are not in your plan")
    name = clean_name(name)
    if not pair_ok(u, symbol, tf):
        raise ValueError("that pair or timeframe is not on your list")
    if kind not in types_of(u):
        raise ValueError("that chart type is not in your plan")
    items = chart_ind.canon(chart_ind.clean_list(u, ind))
    have = layouts(u["id"])
    same = next((x for x in have if x["name"].lower() == name.lower()), None)
    if same is None and len(have) >= max_layouts(u):
        raise ValueError(f"you can save {max_layouts(u)} layouts")
    if same:
        q = (sa.update(UserChartLayout).where(UserChartLayout.id == same["id"], UserChartLayout.user_id == u["id"])
             .values(name=name, symbol=symbol, tf=tf, type=kind, ind=items))
        users._run(lambda s: s.execute(q))
    else:
        users._run(lambda s: s.add(UserChartLayout(user_id=u["id"], name=name, symbol=symbol, tf=tf, type=kind, ind=items)))
    return layouts(u["id"], u)


def delete_layout(u, lid):
    if isinstance(lid, bool) or not isinstance(lid, int):
        raise ValueError("no such layout")
    q = sa.delete(UserChartLayout).where(UserChartLayout.id == lid, UserChartLayout.user_id == u["id"])
    users._run(lambda s: s.execute(q))
    return layouts(u["id"], u)
