"""The engine for a person's own rules (rules.py): two or three different signals that show up close together.

A rule is a list of "legs" (2 or 3). A leg is matched by a signal that is
  - in the leg's family (or any family),
  - of the leg's direction (or any direction),
  - and has one of the leg's words in its name (or no words asked).
The rule fires on candle i when every leg has a DIFFERENT matching signal somewhere in the last `window` candles
(candle i included) and it did not already hold one candle earlier. So it fires once, on the candle that completes it.
It reads only candles up to i.

There are no ready-made combos in the app: every rule is made by the person who uses it.
"""
RECENT = 5                        # candles kept for a person's own rules (so a window can be 1 to 5)


def leg(family=None, bias=None, any_=(), none=()):
    return {"family": family, "bias": bias, "any": tuple(w.lower() for w in any_), "none": tuple(w.lower() for w in none)}


def leg_ok(lg, s):
    """Does signal s = (family, name, bias) fit this leg?"""
    fam, name, bias = s
    low = name.lower()
    if lg["family"] is not None and lg["family"] != fam:
        return False
    if lg["bias"] is not None and lg["bias"] != bias:
        return False
    if lg["any"] and not any(w in low for w in lg["any"]):
        return False
    return not any(w in low for w in lg["none"])


def _pick(options, used=()):
    """One option per leg, all different. options[j] = list of (candle, name). Returns the names or None."""
    if not options:
        return []
    for o in options[0]:
        if o in used:
            continue
        rest = _pick(options[1:], used + (o,))
        if rest is not None:
            return [o[1]] + rest
    return None


def _matched(legs, lists, lo, hi):
    opts = [[(k, s[1]) for k in range(lo, hi) for s in lists(k) if leg_ok(lg, s)] for lg in legs]
    return None if not all(opts) else _pick(opts)


def fires(legs, lists, window):
    """The names that completed the rule on this candle, or None. lists(k) = signals of the candle k steps back."""
    now = _matched(legs, lists, 0, window)
    if now is None or _matched(legs, lists, 1, window + 1) is not None:
        return None
    return now
