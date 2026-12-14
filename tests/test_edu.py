"""Tips of the week: the two alphabetical lists, the Monday change, the kept history, the page and the archive."""
import re
import os
import time
from datetime import datetime, timedelta

import pytest
from helpers import *
from fakes import FakeNet
from app import config, edu, users, web, writeups
from app import runner as RN


def tip(cur, kind):
    """The slide of one kind in what edu.current / an archive week returns."""
    return next(s for s in cur["slides"] if s["kind"] == kind)


def at(y, m, d, hh=0, mm=0):
    """Unix time of a Singapore clock time."""
    return datetime(y, m, d, hh, mm, tzinfo=edu.SGT).timestamp()


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "e.db"))


# ------------------------------------------------------------------------------------------ the two lists
def test_lists_are_alphabetical_and_do_not_overlap():
    p, c, i = edu.names("pattern"), edu.names("candle"), edu.names("indicator")
    for lst in (p, c, i):
        assert lst == sorted(lst, key=lambda s: (s.lower(), s)) and len(set(lst)) == len(lst)
    assert not (set(p) & set(c)) and not (set(p) & set(i)) and not (set(c) & set(i))
    assert (len(c), len(p), len(i)) == (42, 114, 59) and len(p) + len(i) == 173


def test_every_name_has_a_text_and_no_blank_or_combo_names():
    for n in edu.names("pattern") + edu.names("candle") + edu.names("indicator"):
        assert writeups.text(n).strip(), n
        assert "[x]" not in n and not n.startswith("Combo:")


def test_candle_list_is_complete_against_the_detectors():
    """If a new candlestick is added to patterns/candles.py with a write-up, it must also be added to edu.CANDLE_NAMES."""
    src = open(os.path.join(os.path.dirname(edu.__file__), "patterns", "candles.py"), encoding="utf-8").read()
    lits = set(re.findall(r'"([A-Z][A-Za-z\- ]+)"', src))
    have = {n for n in writeups._load() if n in lits}
    assert have == set(edu.CANDLE_NAMES)
    assert edu.CANDLE_NAMES <= set(writeups._load())


def test_candles_known_by_name_are_in_the_right_list():
    c, p = edu.names("candle"), edu.names("pattern")
    for n in ("Hammer", "Doji", "Morning Star", "Tweezer Top"):
        assert n in c and n not in p
    for n in ("Double Top", "Head and Shoulders", "Bearish Bat"):
        assert n in p and n not in c
    for n in ("MACD crosses above zero", "Golden Cross (EMA 50/200)", "Bearish Divergence", "Supertrend Flip Up"):
        assert n in edu.names("indicator") and n not in p and n not in c


# ------------------------------------------------------------------------------------------ weeks
def test_week_changes_on_monday_midnight_singapore_time():
    assert edu.week_of(at(2026, 12, 14, 0, 0)) == 1
    assert edu.week_of(at(2026, 12, 20, 23, 59)) == 1       # Sunday night
    assert edu.week_of(at(2026, 12, 21, 0, 0)) == 2         # next Monday
    assert edu.week_of(at(2026, 12, 13, 12, 0)) == 1        # before the launch Monday: still the first tip
    assert edu.week_of(at(2027, 12, 13, 0, 0)) == 53
    assert edu.week_start(1).isoformat() == "2026-12-14" and edu.week_start(2).weekday() == 0


def test_first_week_is_the_first_name_in_each_list_and_week_two_the_second(db):
    one, two = edu.current(at(2026, 12, 14, 9)), edu.current(at(2026, 12, 21, 9))
    for k in edu.KINDS:
        assert tip(one, k)["name"] == edu.names(k)[0] and tip(two, k)["name"] == edu.names(k)[1]
    assert [s["kind"] for s in one["slides"]] == ["candle", "pattern", "indicator"]
    assert tip(one, "pattern")["pos"] == 1 and tip(one, "pattern")["of"] == 114 and tip(one, "candle")["of"] == 42
    assert tip(one, "indicator")["of"] == 59
    assert tip(one, "candle")["name"] == "Advance Block" and tip(one, "pattern")["name"] == "Ascending Triangle Breakout (down)"
    assert tip(one, "indicator")["name"] == "ADX crosses above 25 (trend starts)"
    assert all(tip(one, k)["img"].startswith("<svg") for k in edu.KINDS)              # week 1 has all three pictures


def test_candle_list_starts_again_after_42_weeks(db):
    c = edu.names("candle")
    assert edu._scheduled("candle", 42) == c[41]
    assert edu._scheduled("candle", 43) == c[0]
    assert edu._scheduled("candle", 85) == c[0]
    assert edu._scheduled("pattern", 115) == edu.names("pattern")[0] and edu._scheduled("pattern", 114) == edu.names("pattern")[-1]
    assert edu._scheduled("indicator", 60) == edu.names("indicator")[0] and edu._scheduled("indicator", 59) == edu.names("indicator")[-1]


def test_same_week_gives_the_same_tip_to_everyone(db):
    a, b = edu.current(at(2026, 12, 15, 1)), edu.current(at(2026, 12, 20, 22))
    assert a == b


# ------------------------------------------------------------------------------------------ kept history
def test_a_shown_tip_is_kept_when_the_list_grows(db, monkeypatch):
    first = tip(edu.current(at(2026, 12, 14, 9)), "pattern")["name"]
    second = tip(edu.current(at(2026, 12, 21, 9)), "pattern")["name"]
    t = dict(writeups._load())
    t["AAA New Pattern"] = "A new pattern for the test."
    monkeypatch.setattr(writeups, "_texts", t)
    assert edu.names("pattern")[0] == "AAA New Pattern"
    assert tip(edu.current(at(2026, 12, 14, 9)), "pattern")["name"] == first          # week 1 is still what was shown
    arch = edu.archive(at(2026, 12, 28, 9))                                     # in week 3
    assert [w["week"] for w in arch] == [2, 1]
    assert tip(arch[0], "pattern")["name"] == second and tip(arch[1], "pattern")["name"] == first
    assert tip(edu.current(at(2026, 12, 28, 9)), "pattern")["name"] == edu.names("pattern")[2]   # the new list decides new weeks


def test_new_pattern_joins_in_alphabetical_place(db, monkeypatch):
    t = dict(writeups._load())
    t["Zzz New Pattern"] = "A new pattern for the test."
    monkeypatch.setattr(writeups, "_texts", t)
    p = edu.names("pattern")
    assert p[-1] == "Zzz New Pattern" and len(p) == 115 and "Zzz New Pattern" not in edu.names("indicator")


def test_archive_is_empty_in_the_first_week_and_newest_first_later(db):
    assert edu.archive(at(2026, 12, 14, 9)) == []
    arch = edu.archive(at(2027, 1, 12, 9))                                      # week 5
    assert [w["week"] for w in arch] == [4, 3, 2, 1]
    assert arch[-1]["starts"] == "2026-12-14" and arch[0]["starts"] == "2027-01-04"


# ------------------------------------------------------------------------------------------ over the web
@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "w.db"))
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT"])
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    monkeypatch.setattr(config, "VAPID_SUBJECT", "mailto:owner@example.com")
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", "")
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", "")
    monkeypatch.setattr(users, "_DUMMY_HASH", None)

    class R:
        status = {}
        boots = 0

        def bootstrap_all(self):
            pass
    return web.create_app(R(), FakeNet(), FakeNet())


def signup(cl):
    return cl.post("/api/signup", json={"email": "t@x.com", "password": "password1", "accept": True})


def test_edu_needs_a_login(env):
    assert env.test_client().get("/api/edu").status_code == 401


def test_edu_needs_the_notice_accepted(env):
    cl = env.test_client()
    assert signup(cl).status_code == 200
    with cl.session_transaction() as s:
        s["ack_at"] = time.time() - 5 * 3600
    r = cl.get("/api/edu")
    assert r.status_code == 403 and r.get_json()["ack_needed"] is True


def test_edu_returns_both_tips_with_text(env):
    cl = env.test_client()
    signup(cl)
    j = cl.get("/api/edu").get_json()
    assert j["week"] >= 1 and j["starts"]
    assert [s["kind"] for s in j["slides"]] == ["candle", "pattern", "indicator"]
    for s in j["slides"]:
        assert s["name"] and s["text"] and 1 <= s["pos"] <= s["of"]
    assert "past" not in j
    assert tip(j, "pattern")["name"] not in edu.CANDLE_NAMES and tip(j, "candle")["name"] in edu.CANDLE_NAMES
    assert tip(j, "indicator")["name"] in edu.names("indicator")


def test_edu_archive_only_when_asked_and_never_holds_this_week(env):
    cl = env.test_client()
    signup(cl)
    j = cl.get("/api/edu?archive=1").get_json()
    assert isinstance(j["past"], list) and all(w["week"] < j["week"] for w in j["past"])


def test_edu_works_on_every_plan(env, monkeypatch):
    for plan in ("free", "basic", "max"):
        monkeypatch.setattr(config, "DEFAULT_PLAN", plan)
        cl = env.test_client()
        r = cl.post("/api/signup", json={"email": plan + "@x.com", "password": "password1", "accept": True})
        assert r.status_code == 200
        assert cl.get("/api/edu").status_code == 200


# ------------------------------------------------------------------------------------------ the page
def test_page_has_the_cards_the_disclaimer_the_icon_and_the_archive():
    js = open(os.path.join(os.path.dirname(edu.__file__), "static", "app.js"), encoding="utf-8").read()
    for k in ("edu.title", "edu.pattern", "edu.candle", "edu.indicator", "edu.news", "edu.disclaimer", "edu.past", "edu.back", "edu.empty", "tip.edu"):
        assert f"'{k}'" in js, k
    assert "tip('edu')" in js and "edu-past" in js and "edu-back" in js and "/api/edu" in js
    assert "eduslider" in js and "edu-go" in js and "eduWire()" in js and "edu.past_note" in js and "edu.go" in js
    assert "esc(it.name)" in js and "esc(it.text)" in js                     # names and texts are escaped


def test_three_line_strike_text_says_the_sources_disagree():
    for n in ("Bearish Three Line Strike", "Bullish Three Line Strike"):
        t = writeups.text(n)
        assert "Sources disagree" in t and "continuing" in t and "reversal" in t and len(t) <= 300


def test_no_write_up_speaks_in_our_voice_or_makes_a_promise():
    import re
    for n in writeups.names():
        t = writeups.text(n)
        assert "Market practice:" in t, n
        assert not re.search(r"\b(we|our|us|will|often shows|confirms|trap|real)\b", t, re.I), n


# ------------------------------------------------------------------------------------------------ slides the owner adds
def test_extra_slides_come_after_the_three_tips_and_respect_their_dates(db):
    import json
    users.kv_set("edu:extra", json.dumps([
        {"title": "Welcome", "text": "Thanks for testing Trade Alert."},
        {"title": "Later", "text": "Not yet.", "from": "2027-01-01"},
        {"title": "Over", "text": "Too late.", "to": "2026-12-01"},
        {"title": 5, "text": "bad"}, "bad", {"title": "No text"}]))
    cur = edu.current(at(2026, 12, 14, 9))
    assert [s["kind"] for s in cur["slides"]] == ["candle", "pattern", "indicator", "extra"]
    ex = cur["slides"][-1]
    assert ex["name"] == "Welcome" and ex["text"] == "Thanks for testing Trade Alert." and ex["img"] == ""
    assert [s["name"] for s in edu.current(at(2027, 1, 5, 9))["slides"] if s["kind"] == "extra"] == ["Welcome", "Later"]


def test_bad_extra_data_changes_nothing(db):
    users.kv_set("edu:extra", "{not json")
    assert [s["kind"] for s in edu.current(at(2026, 12, 14, 9))["slides"]] == ["candle", "pattern", "indicator"]
    users.kv_set("edu:extra", '{"a": 1}')
    assert len(edu.current(at(2026, 12, 14, 9))["slides"]) == 3


def test_extra_text_is_cut_to_a_safe_length(db):
    import json
    users.kv_set("edu:extra", json.dumps([{"title": "T" * 500, "text": "x" * 5000}]))
    ex = edu.current(at(2026, 12, 14, 9))["slides"][-1]
    assert len(ex["name"]) == 80 and len(ex["text"]) == 400
