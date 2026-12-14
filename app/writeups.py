"""The short write-up shown under a signal (information only, never says buy or sell).

Texts are in writeups.json, one per pattern name. Two groups share a text:
  - "Fib 38.2% Retracement Bounce (up leg)" (and the other levels / the rejection) use the one Fib text
  - "<Bullish|Bearish> [Hidden] <RSI|MACD|Stochastic|OBV|MFI|CCI> Divergence" use the four divergence texts, with the indicator in front
"""
import json
import os
import re

_PATH = os.path.join(os.path.dirname(__file__), "writeups.json")
_texts = None
_FIB = re.compile(r"^Fib [0-9.]+% Retracement (Bounce \(up leg\)|Rejection \(down leg\))$")
_DIV = re.compile(r"^(Bullish|Bearish) (Hidden )?(RSI|MACD|Stochastic|OBV|MFI|CCI) Divergence$")


def _load():
    global _texts
    if _texts is None:
        with open(_PATH, encoding="utf-8") as f:
            _texts = json.load(f)
    return _texts


def canonical(name):
    """The name a pattern is known by in this file (the Fib levels and the divergences of each indicator share one name)."""
    t = _load()
    if name in t:
        return name
    m = _FIB.match(name or "")
    if m:
        return "Fib [x]% Retracement " + m.group(1)
    m = _DIV.match(name or "")
    if m:
        return f"{m.group(1)} {m.group(2) or ''}Divergence"
    return name


def names():
    """Every single pattern name a person can pick."""
    return sorted(_load())


def text(name):
    """The write-up for one pattern name, or "" if there is none."""
    t = _load()
    if name in t:
        return t[name]
    m = _FIB.match(name or "")
    if m:
        return t["Fib [x]% Retracement " + m.group(1)]
    m = _DIV.match(name or "")
    if m:
        base = t.get(f"{m.group(1)} {m.group(2) or ''}Divergence")
        return f"{m.group(3)}: {base}" if base else ""
    return ""
