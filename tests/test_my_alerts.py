"""A person's alerts: each one is a signal (a type like Divergence, or one single pattern) on one timeframe, up to the plan's number.
Free 2, Basic 6 (a placeholder), Max 24. The same signal on different timeframes counts as different alerts."""
import pytest

from app import access, config, plans, users, writeups
from test_launch_fixes import make_app, signup, PW            # noqa: F401
from test_live import db                                       # noqa: F401  (autouse database)
from test_plans import analysis, pat, DIV, HIDDEN_DIV, GART, HAM, IND

BOSS = "boss@x.com"


def person(plan, email=None):
    u = users.create_user(email or plan + "@x.com", PW, True)
    return users.set_plan(u["id"], plan)


def fam(name, tf):
    return {"kind": "family", "name": name, "tf": tf}


def one(name, tf):
    return {"kind": "pattern", "name": name, "tf": tf}


def names(u, a):
    return [p["name"] for p in access.entitled(users.get_user(u["id"]), a)]


def test_plan_numbers_and_the_free_person_starts_with_nothing():
    assert [users.alert_slots(plans.effective(n)) for n in ("free", "basic", "max")] == [2, 6, 24]
    u = person("free")
    assert users.alerts_of(u) == [] and names(u, analysis([DIV, GART])) == []             # nothing is sent until the person adds an alert


def test_a_type_alert_is_for_its_own_timeframe_only():
    u = person("max")
    users.save_alerts(u["id"], [fam("Divergence", "4h"), fam("Divergence", "8h")], now_ms=1000)
    assert names(u, analysis([DIV, GART], tf="4h", close_t=2000)) == ["Bullish RSI Divergence"]
    assert names(u, analysis([DIV, GART], tf="8h", close_t=2000)) == ["Bullish RSI Divergence"]
    assert names(u, analysis([DIV, GART], tf="1h", close_t=2000)) == []                    # not asked for on 1h
    assert len(users.alerts_of(u)) == 2                                                    # the same signal on 2 timeframes = 2 alerts


def test_a_single_pattern_alert_is_that_pattern_only():
    u = person("max")
    users.save_alerts(u["id"], [one("Bullish Gartley", "1h")], now_ms=0)
    assert names(u, analysis([DIV, GART, HAM], tf="1h")) == ["Bullish Gartley"]
    users.save_alerts(u["id"], [one("Bullish Divergence", "1h")], now_ms=0)               # the write-up name covers the divergence of every indicator
    assert names(u, analysis([DIV, HIDDEN_DIV, GART], tf="1h")) == ["Bullish RSI Divergence"]


def test_a_new_alert_does_not_show_the_past_and_a_kept_one_keeps_its_start():
    u = person("max")
    users.save_alerts(u["id"], [fam("Divergence", "1h")], now_ms=5000)
    assert names(u, analysis([DIV], close_t=4000)) == [] and names(u, analysis([DIV], close_t=5000)) == ["Bullish RSI Divergence"]
    users.save_alerts(u["id"], [fam("Divergence", "1h"), fam("Harmonic", "1h")], now_ms=9000)
    assert [a["since_ms"] for a in users.alerts_of(u)] == [5000, 9000]


def test_the_number_of_alerts_is_the_plans_number():
    f = person("free")
    with pytest.raises(ValueError):
        users.save_alerts(f["id"], [fam("Divergence", "1h"), fam("Harmonic", "1h"), fam("Candlestick", "1h")])
    users.save_alerts(f["id"], [fam("Divergence", "1h"), fam("Divergence", "1h"), fam("Harmonic", "1h")])      # a repeat is one alert
    assert len(users.alerts_of(f)) == 2
    m = person("max")
    many = [fam(x, tf) for x in plans.catalog() for tf in ("1h", "4h")]
    assert len(many) >= 25
    users.save_alerts(m["id"], many[:24])
    assert len(users.alerts_of(users.get_user(m["id"]))) == 24
    with pytest.raises(ValueError):
        users.save_alerts(m["id"], many[:25])


def test_wrong_alerts_are_refused_and_nothing_is_kept():
    u = person("max")
    users.save_alerts(u["id"], [fam("Divergence", "1h")])
    for bad in ("x", None, [None], [{"kind": "family"}], [fam("Nope", "1h")], [one("Nope", "1h")], [fam("Divergence", "7m")], [{"kind": "other", "name": "x", "tf": "1h"}],
                [dict(fam("Divergence", "1h"), extra=1)], [one("Divergence", "1h")], [fam("Hammer", "1h")], [fam(5, "1h")], [fam("Divergence", 5)]):
        with pytest.raises(ValueError):
            users.save_alerts(u["id"], bad)
    assert [(a["name"], a["tf"]) for a in users.alerts_of(u)] == [("Divergence", "1h")]


def test_the_lowest_timeframe_of_the_plan_holds():
    plans.admin_set("o", "free", {"min_tf": "1h"})
    f = person("free")
    with pytest.raises(ValueError):
        users.save_alerts(f["id"], [fam("Divergence", "15m")])
    with pytest.raises(ValueError):
        users.save_alerts(f["id"], [fam("Divergence", "4h")])                               # Free also stops at 1h at the top
    users.save_alerts(f["id"], [fam("Divergence", "1h")])
    plans.admin_set("o", "free", {"max_tf": None})
    users.save_alerts(f["id"], [fam("Divergence", "4h")])


def test_adding_an_alert_adds_its_timeframe_to_the_watched_ones_and_removing_a_timeframe_removes_its_alerts():
    m = person("max")
    assert "8h" not in users.get_user(m["id"])["tfs"]
    users.save_alerts(m["id"], [fam("Divergence", "8h"), fam("Harmonic", "1h")])
    tfs = users.get_user(m["id"])["tfs"]
    assert "8h" in tfs and "1h" in tfs
    users.save_prefs(m["id"], ["BTCUSDT"], [t for t in tfs if t != "8h"], False, False)
    assert [(a["name"], a["tf"]) for a in users.alerts_of(users.get_user(m["id"]))] == [("Harmonic", "1h")]


def test_too_many_timeframes_for_the_plan_is_refused():
    plans.admin_set("o", "max", {"max_tfs": 2})
    m = person("max")
    with pytest.raises(ValueError):
        users.save_alerts(m["id"], [fam("Divergence", t) for t in ("1h", "2h", "4h")])


def test_a_smaller_plan_keeps_the_first_alerts_and_a_plan_without_a_limit_needs_no_pick():
    m = person("max")
    users.save_alerts(m["id"], [fam("Divergence", "1h"), fam("Harmonic", "1h"), fam("Candlestick", "1h")], now_ms=0)
    users.set_plan(m["id"], "free")
    assert len(users.alerts_of(users.get_user(m["id"]))) == 2
    plans.admin_set("o", "free", {"alert_slots": None})                                     # blank = no limit: everything, as before
    f = users.get_user(m["id"])
    assert names(f, analysis([DIV, GART, HAM], tf="1h")) == ["Bullish RSI Divergence", "Bullish Gartley", "Hammer"]
    with pytest.raises(ValueError):
        users.save_alerts(f["id"], [fam("Divergence", "1h")])


def test_the_alert_payload_goes_only_to_people_who_have_that_alert():
    a, b = person("max", "a@x.com"), person("max", "b@x.com")
    users.save_alerts(a["id"], [fam("Harmonic", "1h")], now_ms=0)
    users.save_alerts(b["id"], [fam("Candlestick", "1h")], now_ms=0)
    pay = analysis([GART, HAM], tf="1h")
    got_a, got_b = access.alert_payload(users.get_user(a["id"]), pay), access.alert_payload(users.get_user(b["id"]), pay)
    assert [p["name"] for p in got_a["patterns"]] == ["Bullish Gartley"] and [p["name"] for p in got_b["patterns"]] == ["Hammer"]
    assert access.alert_payload(users.get_user(a["id"]), analysis([HAM], tf="1h")) is None


def test_every_single_pattern_name_is_a_valid_alert_and_the_names_match_the_writeups():
    m = person("max")
    allnames = writeups.names()
    assert len(allnames) == 217
    for i in range(0, len(allnames), 24):
        users.save_alerts(m["id"], [one(n, "1h") for n in allnames[i:i + 24]])
    assert writeups.canonical("Bullish RSI Divergence") == "Bullish Divergence"
    assert writeups.canonical("Bearish Hidden MACD Divergence") == "Bearish Hidden Divergence"
    assert writeups.canonical("Fib 38.2% Retracement Bounce (up leg)") == "Fib [x]% Retracement Bounce (up leg)"
    assert writeups.canonical("Hammer") == "Hammer"


# ---------------------------------------------------------------- the web side
@pytest.fixture
def web_app(monkeypatch):
    monkeypatch.setattr(config, "ADMIN_EMAILS", [BOSS])
    app = make_app()
    return app


def test_the_screen_gets_its_choices_and_saves_alerts(web_app):
    cl = signup(web_app, "f@x.com", plan="free")
    me = cl.get("/api/me").get_json()["plan"]
    assert me["alerts"] == {"slots": 2, "count": 0} and me["signals"] is None
    r = cl.get("/api/my-alerts").get_json()
    assert r["slots"] == 2 and r["items"] == [] and "Divergence" in r["families"] and len(r["patterns"]) == 217 and "1h" in r["timeframes"]
    assert cl.post("/api/my-alerts", json={"items": [fam("Divergence", "1h"), one("Hammer", "30m")]}).status_code == 200
    assert cl.get("/api/me").get_json()["plan"]["alerts"] == {"slots": 2, "count": 2}
    assert cl.get("/api/my-alerts").get_json()["items"] == [fam("Divergence", "1h"), one("Hammer", "30m")] or len(cl.get("/api/my-alerts").get_json()["items"]) == 2
    bad = cl.post("/api/my-alerts", json={"items": [fam("Divergence", "1h")] * 1 + [fam("Harmonic", "1h"), fam("Candlestick", "1h")]})
    assert bad.status_code == 400 and "2 alerts" in bad.get_json()["error"]
    assert cl.post("/api/my-alerts", json={"items": "x"}).status_code == 400
    assert web_app.test_client().get("/api/my-alerts").status_code == 401 and web_app.test_client().post("/api/my-alerts", json={}).status_code == 401


def test_the_admin_sets_the_number_and_it_reaches_the_person(web_app):
    boss = signup(web_app, BOSS)
    cl = signup(web_app, "f@x.com", plan="free")
    assert boss.post("/api/admin/plans/set", json={"plan": "free", "values": {"alert_slots": 5}}).status_code == 200
    assert cl.get("/api/my-alerts").get_json()["slots"] == 5
    assert boss.post("/api/admin/plans/set", json={"plan": "free", "values": {"alert_slots": None}}).status_code == 200
    assert cl.get("/api/me").get_json()["plan"]["alerts"] is None
