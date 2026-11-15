"""Economic calendar alerts: a heads-up before big scheduled events (rates, inflation, jobs ...).

We pass on the event name, the country (currency), the time and, if the feed has them, "forecast" and "previous".
Nothing else: no opinion, no advice. Source: a weekly JSON calendar (config.CALENDAR_URL). The format (Forex Factory style:
title, country, date with offset, impact, forecast, previous) was written from public descriptions and is NOT tested against
the live feed: if it differs, only parse() needs a change.

Like news, on a plan with ads (Free) the alert and the list show only the label and the time; the event opens after an
ad has run for it (ads.py, pseudo pair CAL / tf "calendar").
"""
import hashlib
import json
import math
import re
import threading
import time
from collections import deque

import sqlalchemy as sa

from . import config, db, news, plans, users
from .models import EconEvent, EconPrefs, EconSent

SYMBOL, TF = "CAL", "calendar"                    # how ads.py knows a calendar event
IMPACTS = {"high": 3, "medium": 2, "low": 1}
KEEP_SECONDS = 2 * 86400
SHOW = 40
MAX_BYTES = 2_000_000
CODE = re.compile(r"^[A-Z]{2,5}$")


def _text(x, n):
    return news.clean_title(x)[:n]


def event_id(country, title, day):
    """Same event -> same number (48 bits: safe as a JavaScript number)."""
    return int(hashlib.sha1(f"{country}|{title}|{day}".encode("utf-8", "replace")).hexdigest()[:12], 16)


def parse(data):
    """JSON (bytes, text or already a list) -> list of events. Never raises: bad input gives []."""
    try:
        if isinstance(data, (bytes, bytearray)):
            if len(data) > MAX_BYTES:
                return []
            data = json.loads(bytes(data).decode("utf-8", "replace"))
        elif isinstance(data, str):
            if len(data) > MAX_BYTES:
                return []
            data = json.loads(data)
    except ValueError:
        return []
    if not isinstance(data, list):
        return []
    out = []
    for r in data:
        if not isinstance(r, dict):
            continue
        title, country = _text(r.get("title"), 120), _text(r.get("country"), 5).upper()
        impact = str(r.get("impact") or "").strip().lower()
        ts = news.when_ts(r.get("date"))
        if not title or not CODE.match(country) or impact not in IMPACTS or ts is None:
            continue
        out.append({"id": event_id(country, title, str(r.get("date"))[:10]), "title": title, "country": country, "ts": float(ts),
                    "impact": impact, "forecast": _text(r.get("forecast"), 30), "previous": _text(r.get("previous"), 30)})
    return out


def fetch(session=None):
    import requests
    s = session or requests
    r = s.get(config.CALENDAR_URL, headers={"User-Agent": "TradeAlert/1.0 (+calendar reader)", "Accept": "application/json"}, timeout=10)
    if r.status_code != 200:
        raise RuntimeError(f"calendar: error {r.status_code}")
    return parse(r.content)


# ---------------------------------------------------------------- the list we keep
def store(events, now=None):
    """Save (a changed forecast or time replaces the old row) and forget old events. Returns how many are kept."""
    now = now if now is not None else time.time()

    def go(s):
        for e in events:
            db.upsert(s, EconEvent, {"id": e["id"], "title": e["title"], "country": e["country"], "ts": e["ts"],
                                     "impact": e["impact"], "forecast": e["forecast"], "previous": e["previous"]})
        s.execute(sa.delete(EconEvent).where(EconEvent.ts < now - KEEP_SECONDS))
        s.execute(sa.delete(EconSent).where(EconSent.event_id.not_in(sa.select(EconEvent.id))))
        return db.count(s, EconEvent)
    return users._run(go)


def _cols():
    e = EconEvent
    return (e.id, e.title, e.country, e.ts, e.impact, e.forecast, e.previous)


def _row(r):
    return {"id": r[0], "title": r[1], "country": r[2], "ts": r[3], "impact": r[4], "forecast": r[5], "previous": r[6]}


def upcoming(now=None, limit=SHOW):
    """Events from one hour ago on, soonest first."""
    now = now if now is not None else time.time()
    q = sa.select(*_cols()).where(EconEvent.ts >= now - 3600).order_by(EconEvent.ts, EconEvent.id).limit(limit)
    rows = users._run(lambda s: s.execute(q).all())
    return [_row(r) for r in rows]


def get(eid):
    r = users._run(lambda s: s.execute(sa.select(*_cols()).where(EconEvent.id == eid)).first())
    return _row(r) if r else None


# ---------------------------------------------------------------- the person's choices
DEFAULT = {"enabled": False, "lead": 15, "impact": "high", "currency": "USD"}


def get_prefs(uid):
    q = sa.select(EconPrefs.enabled, EconPrefs.lead_min, EconPrefs.impact, EconPrefs.currency).where(EconPrefs.user_id == uid)
    r = users._run(lambda s: s.execute(q).first())
    return {"enabled": bool(r[0]), "lead": r[1], "impact": r[2], "currency": r[3]} if r else dict(DEFAULT)


def set_prefs(u, b):
    if not plans.of(u).get("calendar"):
        raise ValueError("your plan does not have the calendar")
    en, lead, imp, cur = b.get("enabled"), b.get("lead"), b.get("impact"), b.get("currency")
    if not isinstance(en, bool):
        raise ValueError("on or off?")
    if isinstance(lead, bool) or lead not in config.CALENDAR_LEADS:
        raise ValueError("pick how early to be told")
    if imp not in ("high", "medium"):
        raise ValueError("pick which events")
    if cur not in config.CALENDAR_CURRENCIES and cur != "ALL":
        raise ValueError("pick a country")
    row = {"user_id": u["id"], "enabled": int(en), "lead_min": lead, "impact": imp, "currency": cur}
    users._run(lambda s: db.upsert(s, EconPrefs, row))
    return get_prefs(u["id"])


def wants(prefs, ev):
    return (IMPACTS[ev["impact"]] >= IMPACTS[prefs["impact"]]) and (prefs["currency"] == "ALL" or prefs["currency"] == ev["country"])


def pending(now=None):
    """[(user, event, minutes_left)] for events that start within a person's lead time and were not told yet."""
    now = now if now is not None else time.time()
    horizon = max(config.CALENDAR_LEADS)
    q = sa.select(*_cols()).where(EconEvent.ts > now, EconEvent.ts <= now + horizon * 60).order_by(EconEvent.ts, EconEvent.id)
    evs = users._run(lambda s: s.execute(q).all())
    evs = [_row(r) for r in evs]
    if not evs:
        return []
    q = sa.select(EconPrefs.user_id, EconPrefs.lead_min, EconPrefs.impact, EconPrefs.currency).where(EconPrefs.enabled == 1).order_by(EconPrefs.user_id)
    rows = users._run(lambda s: s.execute(q).all())
    out = []
    for uid, lead, imp, cur in rows:
        u = users.get_user(uid)
        if not u or not plans.of(u).get("calendar"):
            continue
        prefs = {"lead": lead, "impact": imp, "currency": cur}
        for ev in evs:
            if ev["ts"] - now <= lead * 60 and wants(prefs, ev) and not _was_sent(uid, ev["id"]):
                out.append((u, ev, max(1, math.ceil((ev["ts"] - now) / 60))))
    return out


def _was_sent(uid, eid):
    return users._run(lambda s: s.get(EconSent, (uid, eid))) is not None


def mark_sent(uid, eid):
    users._run(lambda s: db.insert_ignore(s, EconSent, {"user_id": uid, "event_id": eid}))


_told = {}
_tlock = threading.Lock()


def may_tell(uid, now):
    with _tlock:
        q = _told.setdefault(uid, deque())
        while q and q[0] < now - 3600:
            q.popleft()
        if len(q) >= config.CALENDAR_MAX_PER_HOUR:
            return False
        q.append(now)
        return True


def reset_caps():
    with _tlock:
        _told.clear()
