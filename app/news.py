"""News Alert / Breaking News. Headlines from reliable crypto news outlets (RSS) and, if a key is set, CoinMarketCap.

We pass on the headline and a link to the source. Nothing else: no summary, no opinion, no advice.
"Breaking News" is a headline with one of config.BREAKING_WORDS in it (our own list); anything else new is a "News Alert".

On a plan with ads (Free) the alert and the list show only the label and the time; the headline and link open after an ad
has run for that item (ads.py, pseudo pair NEWS / tf "news"). Paid plans see everything at once.

Safety: feeds are read with a size limit, documents that declare entities or a DOCTYPE are refused, titles are stripped of
markup and control characters, and only http/https links are kept.
"""
import hashlib
import html
import json
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET

import sqlalchemy as sa

from . import config, db, plans, users
from .models import News, NewsPrefs

MAX_BYTES = 2_000_000
KEEP = 200
SHOW = 30
CTRL = re.compile(r"[\x00-\x1f\x7f]")
TAG = re.compile(r"<[^>]*>")
LINK_OK = re.compile(r"^https?://[^\s<>\"']{3,480}$", re.I)
UA = {"User-Agent": "TradeAlert/1.0 (+news reader)", "Accept": "application/rss+xml, application/xml, text/xml"}
SYMBOL, TF = "NEWS", "news"                      # how ads.py knows a news item


def clean_title(x):
    t = html.unescape(TAG.sub("", str(x or "")))
    return re.sub(r"\s+", " ", CTRL.sub(" ", t)).strip()[:200]


def clean_link(x):
    x = str(x or "").strip()
    return x if LINK_OK.match(x) else ""


def when_ts(x):
    """A date as text (RSS style or ISO style) -> seconds, or None."""
    x = str(x or "").strip()
    try:
        return parsedate_to_datetime(x).timestamp()
    except (TypeError, ValueError, IndexError):
        pass
    try:
        d = datetime.fromisoformat(x.replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    except ValueError:
        return None


def item_id(key):
    """A number that is the same every time for the same headline link (48 bits: safe as a JavaScript number)."""
    return int(hashlib.sha1(str(key).encode("utf-8", "replace")).hexdigest()[:12], 16)


_words = [None, None]


def _breaking_re():
    key = tuple(config.BREAKING_WORDS)
    if _words[0] != key:
        _words[0] = key
        _words[1] = re.compile(r"(?<![a-z0-9])(?:" + "|".join(re.escape(w.lower()) for w in key if w.strip()) + r")(?![a-z0-9])", re.I) if any(w.strip() for w in key) else None
    return _words[1]


def is_breaking(title):
    r = _breaking_re()
    return bool(r and r.search(title or ""))


def parse_rss(data, source):
    """Bytes of an RSS (or Atom) document -> list of items. Never raises: a bad document gives []."""
    try:
        if not isinstance(data, (bytes, bytearray)) or len(data) > MAX_BYTES:
            return []
        low = bytes(data).lower()
        if b"<!entity" in low or b"<!doctype" in low:             # no tricks with entities; real feeds do not need them
            return []
        root = ET.fromstring(bytes(data))
    except (ET.ParseError, ValueError):
        return []
    out = []
    for it in list(root.iter("item")) + [e for e in root.iter() if e.tag.endswith("}entry")]:
        def get(*names):
            for ch in it:
                if ch.tag.split("}")[-1] in names and (ch.text or ch.attrib.get("href")):
                    return (ch.text or "").strip() or ch.attrib.get("href", "")
            return ""
        title = clean_title(get("title"))
        link = clean_link(get("link"))
        if not link:
            for ch in it:
                if ch.tag.split("}")[-1] == "link" and ch.attrib.get("href"):
                    link = clean_link(ch.attrib["href"])
        ts = when_ts(get("pubDate", "published", "updated", "date"))
        if title and link and ts:
            out.append({"id": item_id(link), "source": clean_title(source)[:40], "title": title, "link": link, "ts": float(ts)})
    return out


def parse_cmc(j):
    """CoinMarketCap content API answer -> items (format from memory: not tested against the real service)."""
    out = []
    for r in (j.get("data") if isinstance(j, dict) else None) or []:
        try:
            title, link = clean_title(r.get("title")), clean_link(r.get("source_url"))
            ts = when_ts(r["released_at"])
            if title and link and ts:
                out.append({"id": item_id(link), "source": "CoinMarketCap", "title": title, "link": link, "ts": float(ts)})
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return out


def fetch_feed(name, url, session=None):
    import requests
    s = session or requests
    r = s.get(url, headers=UA, timeout=10)
    if r.status_code != 200:
        raise RuntimeError(f"{name}: error {r.status_code}")
    return parse_rss(r.content, name)


def fetch_cmc(session=None):
    import requests
    s = session or requests
    r = s.get("https://pro-api.coinmarketcap.com/v1/content/latest", headers={"X-CMC_PRO_API_KEY": config.CMC_API_KEY, "Accept": "application/json"},
              params={"start": 1, "limit": 20, "content_type": "news"}, timeout=10)
    if r.status_code != 200:
        raise RuntimeError(f"CoinMarketCap: error {r.status_code}")
    return parse_cmc(r.json())


# ---------------------------------------------------------------- the list we keep
def store_new(items, now=None):
    """Keep items we have not seen. Returns the new ones (newest last). Old ones (config.NEWS_MAX_AGE_MIN) are kept
    quietly but not returned, so a first run or a long break does not flood anybody."""
    now = now if now is not None else time.time()
    fresh = []

    def go(s):
        for it in sorted(items, key=lambda x: x["ts"]):
            if s.get(News, it["id"]) is not None:
                continue
            br = int(is_breaking(it["title"]))
            s.add(News(id=it["id"], source=it["source"], title=it["title"], link=it["link"], ts=it["ts"], breaking=br, created=now))
            if it["ts"] >= now - config.NEWS_MAX_AGE_MIN * 60:
                fresh.append(dict(it, breaking=bool(br)))
        s.flush()
        keep_ids = sa.select(News.id).order_by(News.ts.desc(), News.id).limit(KEEP)
        s.execute(sa.delete(News).where(News.id.not_in(keep_ids)))
    users._run(go)
    return fresh


def count():
    return users._run(lambda s: db.count(s, News))


def latest(limit=SHOW):
    q = sa.select(News.id, News.source, News.title, News.link, News.ts, News.breaking).order_by(News.ts.desc(), News.id).limit(limit)
    rows = users._run(lambda s: s.execute(q).all())
    return [{"id": r[0], "source": r[1], "title": r[2], "link": r[3], "ts": r[4], "breaking": bool(r[5])} for r in rows]


def get(item_id_):
    q = sa.select(News.id, News.source, News.title, News.link, News.ts, News.breaking).where(News.id == item_id_)
    r = users._run(lambda s: s.execute(q).first())
    return {"id": r[0], "source": r[1], "title": r[2], "link": r[3], "ts": r[4], "breaking": bool(r[5])} if r else None


_told = {}
_tlock = threading.Lock()


def may_tell(uid, now):
    with _tlock:
        q = _told.setdefault(uid, deque())
        while q and q[0] < now - 3600:
            q.popleft()
        if len(q) >= config.NEWS_MAX_PER_HOUR:
            return False
        q.append(now)
        return True


def reset_caps():
    with _tlock:
        _told.clear()


# ---------------------------------------------------------------- the person's choices
def get_prefs(uid):
    r = users._run(lambda s: s.execute(sa.select(NewsPrefs.enabled, NewsPrefs.breaking_only).where(NewsPrefs.user_id == uid)).first())
    return {"enabled": bool(r[0]), "breaking_only": bool(r[1])} if r else {"enabled": False, "breaking_only": False}


def set_prefs(u, b):
    if not plans.of(u).get("news"):
        raise ValueError("your plan does not have news")
    en, bo = b.get("enabled"), b.get("breaking_only")
    if not isinstance(en, bool) or not isinstance(bo, bool):
        raise ValueError("on or off?")
    row = {"user_id": u["id"], "enabled": int(en), "breaking_only": int(bo)}
    users._run(lambda s: db.upsert(s, NewsPrefs, row))
    return get_prefs(u["id"])


def subscribers():
    q = sa.select(NewsPrefs.user_id, NewsPrefs.breaking_only).where(NewsPrefs.enabled == 1).order_by(NewsPrefs.user_id)
    rows = users._run(lambda s: s.execute(q).all())
    out = []
    for uid, bo in rows:
        u = users.get_user(uid)
        if u and plans.of(u).get("news"):
            out.append((u, bool(bo)))
    return out
