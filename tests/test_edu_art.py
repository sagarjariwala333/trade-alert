"""Pictures of the tips: every candlestick drawing is accepted by the app's own detector, and every picture is safe and plain."""
import re
import xml.dom.minidom

import pytest
from helpers import *
from app import edu, edu_art, writeups
from app.patterns import candles


def detected(name):
    rows, i, _ = edu_art.candle_rows(name)
    ctx = ctx_from(rows)
    got = []
    for fn in (candles.single, candles.double, candles.triple, candles.three_methods, candles.extra):
        got += [d[0] for d in fn(ctx, i)]
    return got


def test_every_candlestick_has_a_drawing():
    assert sorted(edu_art.CANDLES) == sorted(edu.CANDLE_NAMES)
    for n in edu.names("candle"):
        assert edu_art.image("candle", n), n


@pytest.mark.parametrize("name", sorted(edu.CANDLE_NAMES))
def test_the_detector_names_what_is_drawn(name):
    assert name in detected(name)


def test_the_check_is_not_empty_a_wrong_trend_is_not_accepted():
    # the same Hammer shape after a RISE is a Hanging Man, never a Hammer
    assert "Hammer" in detected("Hammer") and "Hammer" not in detected("Hanging Man")
    assert "Hanging Man" in detected("Hanging Man") and "Hanging Man" not in detected("Hammer")


def all_images():
    out = [("candle", n) for n in edu.names("candle")]
    out += [("pattern", n) for n in edu_art.SHAPES] + [("indicator", n) for n in edu_art.INDICATORS]
    return out


def test_pictures_belong_to_names_in_their_own_list():
    for n in edu_art.SHAPES:
        assert n in edu.names("pattern"), n
    for n in edu_art.INDICATORS:
        assert n in edu.names("indicator"), n


@pytest.mark.parametrize("kind,name", all_images())
def test_pictures_are_plain_svg_with_no_script_no_style_and_no_links(kind, name):
    svg = edu_art.image(kind, name)
    assert svg.startswith("<svg ") and svg.endswith("</svg>")
    xml.dom.minidom.parseString(svg)                                   # well formed
    low = svg.lower()
    for bad in ("<script", "style=", "onload", "onclick", "href", "javascript", "<image", "<foreignobject"):
        assert bad not in low, (name, bad)
    assert f"<title>{name}</title>" in svg.replace("&amp;", "&") or name in svg.replace("&amp;", "&").replace("&#x27;", "'")
    assert 'role="img"' in svg and "aria-label=" in svg


def test_names_with_no_picture_give_nothing():
    assert edu_art.image("pattern", "No Such Pattern") == "" and edu_art.image("indicator", "No Such Thing") == ""
    assert edu_art.image("extra", "x") == ""


def test_how_many_weeks_are_covered_from_the_start():
    """Weeks 1..n where all three tips have a picture. A plain count, printed in the failure message if it drops."""
    n = 0
    for k in range(1, 60):
        trio = [edu._scheduled(kind, k) for kind in edu.KINDS]
        if all(edu_art.image(kind, nm) for kind, nm in zip(edu.KINDS, trio)):
            n = k
        else:
            break
    assert n >= 59, n


def test_every_tip_has_a_picture():
    for kind in edu.KINDS:
        missing = [nm for nm in edu.names(kind) if not edu_art.image(kind, nm)]
        assert not missing, (kind, missing)


def test_every_picture_is_clean_svg():
    for kind in ("pattern", "indicator"):
        for nm in edu.names(kind):
            svg = edu_art.image(kind, nm)
            assert svg.startswith("<svg") and svg.endswith("</svg>"), nm
            assert "style=" not in svg, nm          # the page rule forbids inline style
            assert "NaN" not in svg and "Infinity" not in svg, nm
