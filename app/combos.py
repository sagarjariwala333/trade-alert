"""Combos: two different signals that show up close together. Also the engine for a person's own rules (rules.py).

A rule is a list of "legs" (2 or 3). A leg is matched by a signal that is
  - in the leg's family (or any family),
  - of the leg's direction (or any direction),
  - and has one of the leg's words in its name (or no words asked).
The rule fires on candle i when every leg has a DIFFERENT matching signal somewhere in the last `window` candles
(candle i included) and it did not already hold one candle earlier. So it fires once, on the candle that completes it.
It reads only candles up to i.

The 12 ready-made combos below are my own choice (6 and their opposite twins). The window of 3 candles is a placeholder
(config.COMBO_WINDOW). Change either, nowhere else.
"""
from . import config

FAMILY = "Combos"
PREFIX = "Combo: "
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


# ---------------------------------------------------------------- the ready-made combos
# name, bullish legs, bearish legs (the opposite twin)
READY = (
    ("Oversold Bounce", "Overbought Drop",
     [leg("Indicators", "bullish", ("RSI leaves oversold", "Stochastic Bullish Cross", "Lower Bollinger Band Rejection")), leg("Candlestick", "bullish")],
     [leg("Indicators", "bearish", ("RSI leaves overbought", "Stochastic Bearish Cross", "Upper Bollinger Band Rejection")), leg("Candlestick", "bearish")]),
    ("Uptrend Push", "Downtrend Push",
     [leg("Indicators", "bullish", ("MACD Bullish Cross", "MACD crosses above zero", "Golden Cross")), leg("Indicators", "bullish", ("ADX crosses above 25",))],
     [leg("Indicators", "bearish", ("MACD Bearish Cross", "MACD crosses below zero", "Death Cross")), leg("Indicators", "bearish", ("ADX crosses above 25",))]),
    ("Band Breakout Up", "Band Breakout Down",
     [leg("Indicators", "bullish", ("Bollinger Squeeze Breakout (up)",)), leg("Indicators", "bullish", ("Volume Breakout (up)",))],
     [leg("Indicators", "bearish", ("Bollinger Squeeze Breakout (down)",)), leg("Indicators", "bearish", ("Volume Breakout (down)",))]),
    ("Divergence Reversal Up", "Divergence Reversal Down",
     [leg("Indicators", "bullish", ("Divergence",), ("Hidden",)), leg("Candlestick", "bullish")],
     [leg("Indicators", "bearish", ("Divergence",), ("Hidden",)), leg("Candlestick", "bearish")]),
    ("Smart Money Confirm Up", "Smart Money Confirm Down",
     [leg("SMC", "bullish"), leg("Market Structure", "bullish", ("CHoCH", "MSS"))],
     [leg("SMC", "bearish"), leg("Market Structure", "bearish", ("CHoCH", "MSS"))]),
    ("Trend Flip Up", "Trend Flip Down",
     [leg("Indicators", "bullish", ("Supertrend Flip Up",)), leg("Indicators", "bullish", ("Parabolic SAR Flip Up", "Ichimoku TK Cross (bullish)", "Ichimoku Cloud Break (up)"))],
     [leg("Indicators", "bearish", ("Supertrend Flip Down",)), leg("Indicators", "bearish", ("Parabolic SAR Flip Down", "Ichimoku TK Cross (bearish)", "Ichimoku Cloud Break (down)"))]),
)


def all_names():
    out = []
    for up, down, _a, _b in READY:
        out += [PREFIX + up, PREFIX + down]
    return out


def window():
    return max(1, min(RECENT, int(config.COMBO_WINDOW)))


def at(lists):
    """[(name, bias, detail)] for the ready-made combos that are completed on this candle. lists(k): see fires()."""
    out = []
    w = window()
    for up, down, ul, dl in READY:
        for name, bias, legs in ((up, "bullish", ul), (down, "bearish", dl)):
            got = fires(legs, lists, w)
            if got:
                out.append((PREFIX + name, bias, " + ".join(got)))
    return out
