"""A person's own rules (Max, and Basic for now): "tell me when THIS and THAT show up close together".

A rule is a name, a window (1 to 5 candles) and 2 or 3 parts. A part is a family (or any), a direction (or any) and,
if wanted, one word that the signal's name must contain. The rule is checked at every candle close for the pairs and
timeframes the person watches (combos.fires: same engine as the ready-made combos). When it fires the person gets a
small alert and the hit is kept in a list. A rule fires once per close.

Only the person's own plan decides how many rules they may have (plans.py, "custom_rules").
"""
import json
import re
import time

import sqlalchemy as sa

from . import combos, db, news, plans, users
from .models import RuleHit, UserRule

MAX_NAME = 40
MAX_WORD = 60
WORD_OK = re.compile(r"^[A-Za-z0-9 ()&/.%+'-]*$")
BIAS = ("bullish", "bearish", "any")
KEEP_HITS = 100
SHOW_HITS = 30
MIN_PARTS, MAX_PARTS = 2, 3


def families():
    """The families a part can ask for (the ready-made combos are not offered: a rule is built from single signals)."""
    from .patterns import load_all
    return sorted({f for f, _s, _fn in load_all()})


def clean_parts(raw):
    if not isinstance(raw, list) or not MIN_PARTS <= len(raw) <= MAX_PARTS:
        raise ValueError(f"a rule has {MIN_PARTS} or {MAX_PARTS} parts")
    fams, out = families(), []
    for p in raw:
        if not isinstance(p, dict):
            raise ValueError("a part is not right")
        fam, bias, word = p.get("family"), p.get("bias"), p.get("word", "")
        if fam != "Any" and fam not in fams:
            raise ValueError("pick a family")
        if bias not in BIAS:
            raise ValueError("pick a direction")
        if not isinstance(word, str) or len(word.strip()) > MAX_WORD or not WORD_OK.match(word.strip()):
            raise ValueError("that word cannot be used")
        word = word.strip()
        if fam == "Any" and bias == "any" and not word:
            raise ValueError("each part needs a family, a direction or a word")
        out.append({"family": fam, "bias": bias, "word": word})
    return out


def to_legs(parts):
    return [combos.leg(None if p["family"] == "Any" else p["family"], None if p["bias"] == "any" else p["bias"],
                       (p["word"],) if p["word"] else ()) for p in parts]


def _row(r):
    return {"id": r[0], "name": r[1], "parts": json.loads(r[2]), "window": r[3], "enabled": bool(r[4])}


def mine(uid):
    q = sa.select(UserRule.id, UserRule.name, UserRule.parts, UserRule.window, UserRule.enabled).where(UserRule.user_id == uid).order_by(UserRule.id)
    rows = users._run(lambda s: s.execute(q).all())
    return [_row(r) for r in rows]


def limit(u):
    return int(plans.of(u).get("custom_rules") or 0)


def create(u, b):
    if limit(u) <= 0:
        raise ValueError("your plan does not have your own rules")
    name = news.clean_title(b.get("name"))[:MAX_NAME].strip() if isinstance(b.get("name"), str) else ""
    window = b.get("window")
    if not name:
        raise ValueError("give the rule a name")
    if isinstance(window, bool) or not isinstance(window, int) or not 1 <= window <= combos.RECENT:
        raise ValueError(f"the window is 1 to {combos.RECENT} candles")
    parts = clean_parts(b.get("parts"))

    def go(s):
        if db.count(s, UserRule, UserRule.user_id == u["id"]) >= limit(u):
            raise ValueError(f"you can have {limit(u)} rules")
        row = UserRule(user_id=u["id"], name=name, parts=json.dumps(parts), window=window, enabled=1, created=int(time.time()))
        s.add(row)
        s.flush()
        return row.id
    rid = users._run(go)
    return next(r for r in mine(u["id"]) if r["id"] == rid)


def set_enabled(u, rid, enabled):
    if not isinstance(enabled, bool) or isinstance(rid, bool) or not isinstance(rid, int):
        raise ValueError("on or off?")
    q = sa.update(UserRule).where(UserRule.id == rid, UserRule.user_id == u["id"]).values(enabled=int(enabled))
    if users._run(lambda s: s.execute(q).rowcount) != 1:
        raise ValueError("no such rule")


def delete(u, rid):
    if isinstance(rid, bool) or not isinstance(rid, int):
        raise ValueError("no such rule")
    q = sa.delete(UserRule).where(UserRule.id == rid, UserRule.user_id == u["id"])
    if users._run(lambda s: s.execute(q).rowcount) != 1:
        raise ValueError("no such rule")


def hits(uid, limit_=SHOW_HITS):
    q = (sa.select(RuleHit.rule_id, UserRule.name, RuleHit.symbol, RuleHit.tf, RuleHit.close_t, RuleHit.detail)
         .join(UserRule, UserRule.id == RuleHit.rule_id).where(RuleHit.user_id == uid)
         .order_by(RuleHit.created.desc(), RuleHit.close_t.desc()).limit(limit_))
    rows = users._run(lambda s: s.execute(q).all())
    return [{"rule_id": r[0], "name": r[1], "symbol": r[2], "tf": r[3], "close_t": r[4], "detail": r[5]} for r in rows]


def fired(uid, recent):
    """[(rule, detail)] for this person's switched-on rules that this close completes. recent[k] = signals k candles back."""
    def lists(k):
        try:
            return [tuple(s) for s in recent[k] if isinstance(s, (list, tuple)) and len(s) == 3 and all(isinstance(x, str) for x in s)]
        except (IndexError, TypeError):
            return []
    out = []
    for r in mine(uid):
        if not r["enabled"]:
            continue
        got = combos.fires(to_legs(r["parts"]), lists, r["window"])
        if got:
            out.append((r, " + ".join(got)))
    return out


def record_hit(uid, rid, symbol, tf, close_t, detail, now=None):
    """Keep the hit. False if it was already kept (so nobody is told twice for the same close)."""
    now = now if now is not None else time.time()

    def go(s):
        n = db.insert_ignore(s, RuleHit, {"user_id": uid, "rule_id": rid, "symbol": symbol, "tf": tf, "close_t": int(close_t),
                                          "detail": detail[:300], "created": now})
        # keep only the newest KEEP_HITS hits of this person
        extra = s.execute(sa.select(RuleHit.rule_id, RuleHit.symbol, RuleHit.tf, RuleHit.close_t)
                          .where(RuleHit.user_id == uid).order_by(RuleHit.created.desc(), RuleHit.close_t.desc())
                          .offset(KEEP_HITS).limit(1_000_000)).all()
        for r_id, sym, t_f, c_t in extra:
            s.execute(sa.delete(RuleHit).where(RuleHit.user_id == uid, RuleHit.rule_id == r_id, RuleHit.symbol == sym,
                                               RuleHit.tf == t_f, RuleHit.close_t == c_t))
        return n == 1
    return users._run(go)
