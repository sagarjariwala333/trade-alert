"""What one person may see. Two rules, both from the person's plan (plans.py):
  1. signals: on a plan with a signal list, only those signals, and only from the moment they were picked.
  2. ads: on a plan with ads, a result is a locked "Signal Identified" card until an ad has run for it.
Everything is decided here, on the server. The app only draws what it is given.
"""
from . import plans, users, writeups

LOCKED_KEYS = ("symbol", "tf", "close_t", "close_label", "next_close_label")


def entitled(u, a):
    """The patterns of analysis `a` this person is allowed to see (all of them on a plan without a signal list)."""
    pats = a.get("patterns") or []
    if users.alert_slots(plans.of(u)) is not None:
        return _by_alerts(u, a, pats)
    starts = users.signal_starts(u)
    if starts is None:
        return pats
    ct = a.get("close_t", 0)
    out = []
    for p in pats:
        s = plans.signal_of(p)
        if s in starts and ct >= starts[s]:
            out.append(p)
    return out


def _by_alerts(u, a, pats):
    """On a plan with an alert limit: a pattern is the person's only if one of their alerts is for this timeframe and names its signal
    type or the pattern itself, and the candle closed after the alert was made."""
    mine = [x for x in users.alerts_of(u) if x["tf"] == a.get("tf")]
    if not mine:
        return []
    ct = a.get("close_t", 0)
    out = []
    for p in pats:
        fam, can = plans.signal_of(p), writeups.canonical(p.get("name"))
        for x in mine:
            if ct >= x["since_ms"] and (x["name"] == fam if x["kind"] == "family" else x["name"] == can):
                out.append(p)
                break
    return out


def restricted(u):
    """Does this person see only some signals? (an alert limit, or the older signal list)"""
    return users.alert_slots(plans.of(u)) is not None or users.signal_starts(u) is not None


def locked(a, count=0):
    """What is sent for a result that is hidden: where, when and how many, nothing about the signals themselves."""
    d = {k: a.get(k) for k in LOCKED_KEYS}
    d.update(status="locked", patterns=[], count=count)
    return d


def with_texts(a):
    """A copy of an analysis with the short write-up added to each pattern (the stored one is not changed)."""
    return dict(a, patterns=[dict(p, writeup=writeups.text(p.get("name"))) for p in a.get("patterns") or []])


def view(u, a, revealed, texts=False):
    """The analysis as this person may see it. `revealed` = {(tf, close_t)} already opened by an ad.
    texts=True adds the write-up to each pattern (for the pages that show one signal; the History table has no use for it)."""
    if a is None:
        return None
    if a.get("status") != "ok":
        return a
    pats = entitled(u, a)
    if not pats:
        return dict(a, status="no_pattern", patterns=[])
    if plans.of(u)["ads"] and (a.get("tf"), int(a.get("close_t", 0))) not in revealed:
        return locked(a, len(pats))
    out = a if len(pats) == len(a.get("patterns") or []) else dict(a, patterns=pats)
    return with_texts(out) if texts else out


def history(u, rows, revealed):
    """The History tab: this person's view of each row, and on a plan with a small history only the last few signals."""
    plan = plans.of(u)
    out = [view(u, a, revealed) for a in rows]
    n = plan.get("history_items")
    if n is None:
        return out
    return [v for v in out if v and v.get("status") in ("ok", "locked")][:n]


def alert_payload(u, payload):
    """The payload to tell this person about, or None if none of its patterns is theirs."""
    if not restricted(u):
        return payload
    pats = entitled(u, payload)
    if not pats:
        return None
    return payload if len(pats) == len(payload.get("patterns") or []) else dict(payload, patterns=pats)
