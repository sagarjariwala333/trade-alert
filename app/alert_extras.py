"""What a person may add to a Live or Market alert: their own note, a time after which it ends by itself, and a silent switch.
All three are checked here for both kinds of alert, so the rules are the same."""
import math

NOTE_MAX = 100
EXPIRIES = (3600, 4 * 3600, 24 * 3600, 7 * 24 * 3600, 30 * 24 * 3600)      # seconds; 0 = no end


def clean_note(v):
    if v is None:
        return ""
    if not isinstance(v, str):
        raise ValueError("the note must be text")
    s = " ".join(v.split())
    if any(ord(ch) < 32 for ch in s):
        raise ValueError("the note must be plain text")
    if len(s) > NOTE_MAX:
        raise ValueError(f"the note is at most {NOTE_MAX} letters")
    return s


def clean_expiry(v, now):
    """Seconds from now (one of EXPIRIES, or 0 / empty for none) -> the moment it ends (unix seconds), 0 = never."""
    if isinstance(v, bool):
        raise ValueError("pick a time from the list")
    if v is None or v == "" or v == 0:
        return 0
    if not isinstance(v, (int, float)) or not math.isfinite(v) or v != int(v) or int(v) not in EXPIRIES:
        raise ValueError("pick a time from the list")
    return int(now) + int(v)


def clean_silent(v):
    if v is None:
        return 0
    if not isinstance(v, bool):
        raise ValueError("say yes or no for silent")
    return int(v)


def parse(b, now):
    """(note, expires, silent) from a request. Raises ValueError with a plain message."""
    return clean_note(b.get("note")), clean_expiry(b.get("expire_s"), now), clean_silent(b.get("silent"))


def asked(b):
    """True when the request uses any of the three (so a plan without them can refuse)."""
    return bool(b.get("note")) or bool(b.get("expire_s")) or bool(b.get("silent"))
