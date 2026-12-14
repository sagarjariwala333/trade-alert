import re
import sys

import pytest
from helpers import *
from app import scan, writeups
from test_no_lookahead import synth

DIV_IND = ("RSI", "MACD", "Stochastic", "OBV", "MFI", "CCI")


def all_names_from_the_list():
    """The 243 concrete names the app can show, written out from the same rules as the code (divergence, Fib) + the file."""
    t = writeups._load()
    explicit = [n for n in t if n not in ("Bullish Divergence", "Bearish Divergence", "Bullish Hidden Divergence", "Bearish Hidden Divergence")
                and not n.startswith("Fib [x]")]
    div = [f"{s} {h}{i} Divergence" for i in DIV_IND for s in ("Bullish", "Bearish") for h in ("", "Hidden ")]
    fib = [f"Fib {l} Retracement {w}" for l in ("38.2%", "50.0%", "61.8%", "78.6%") for w in ("Bounce (up leg)", "Rejection (down leg)")]
    return explicit, div, fib


def test_counts_match_the_printed_list():
    explicit, div, fib = all_names_from_the_list()
    assert (len(explicit), len(div), len(fib)) == (211, 24, 8)
    assert len(explicit) + len(div) + len(fib) == 243
    assert len(writeups._load()) == 217


def test_every_name_has_a_text_and_every_text_is_short_and_plain():
    explicit, div, fib = all_names_from_the_list()
    for n in explicit + div + fib:
        s = writeups.text(n)
        assert s and len(s) <= 260, n
        assert s.rstrip().endswith("."), n
        assert not re.search(r"\byou (should|must|need)\b|\b(buy|sell) (now|it|this)\b|guarantee|will (rise|fall)", s, re.I), (n, s)


def test_every_name_the_scanner_finds_has_a_text():
    seen = set()
    for seed in range(1, 9):
        ctx = ctx_from(synth(5000, seed))
        for i, ds in scan.scan_range(ctx, 60, ctx.n - 1):
            seen.update(d["name"] for d in ds)
    assert len(seen) > 100
    assert [n for n in seen if not writeups.text(n)] == []


def test_unknown_name_gives_nothing_and_divergence_adds_the_indicator():
    assert writeups.text("Nothing Like This") == "" and writeups.text(None) == ""
    assert writeups.text("Bearish Hidden OBV Divergence").startswith("OBV: Price made a lower high")
    assert writeups.text("Bearish Hidden Foo Divergence") == ""
    assert writeups.text("Fib 50.0% Retracement Rejection (down leg)").startswith("After a fall")
    assert writeups.text("Fib 50.0% Retracement Wobble") == ""
