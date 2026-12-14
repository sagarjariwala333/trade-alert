"""The guided start: three plain questions, then the first pair, timeframe and alert are set up with the normal rules."""
import pytest

from app import config, guide, plans, users
from test_launch_fixes import make_app, signup, PW            # noqa: F401
from test_live import db                                       # noqa: F401  (autouse database)


@pytest.fixture(autouse=True)
def slots(monkeypatch):
    for name, n in (("free", 2), ("basic", 6), ("max", 24)):                 # the real numbers (the test set-up turns them off)
        monkeypatch.setitem(plans.PLANS[name], "alert_slots", n)


def person(plan="max", email=None):
    u = users.create_user(email or plan + "@x.com", PW, True)
    return users.set_plan(u["id"], plan)


def test_a_new_person_is_shown_the_guide_and_a_set_up_person_is_not():
    u = person("max")
    assert guide.is_open(u)
    users.save_alerts(u["id"], [{"kind": "family", "name": "Candlestick", "tf": "1h"}])
    assert not guide.is_open(users.get_user(u["id"]))


def test_finishing_sets_up_the_pair_the_timeframe_and_one_alert():
    u = person("max")
    out = guide.finish(u, "BTCUSDT", "futures", "4h", "Candlestick")
    assert out == {"pair": "BTCUSDT", "tf": "4h", "kind": "Candlestick", "pairs": ["BTCUSDT"]}
    me = users.get_user(u["id"])
    assert me["pairs"] == ["BTCUSDT"] and me["tfs"] == ["4h"]
    assert [(a["kind"], a["name"], a["tf"]) for a in users.alerts_of(users.get_user(u["id"]))] == [("family", "Candlestick", "4h")]
    assert not guide.is_open(me)


def test_an_investor_gets_the_spot_pair():
    u = person("max")
    assert guide.finish(u, "ETHUSDT", "spot", "1d", "Chart Pattern")["pair"] == "ETHUSDT.SPOT"
    assert users.get_user(u["id"])["pairs"] == ["ETHUSDT.SPOT", "BTCUSDT"]


@pytest.mark.parametrize("args,msg", [
    (("NOPEUSDT", "futures", "1h", "Candlestick"), "choose a coin"),
    ((None, "futures", "1h", "Candlestick"), "choose a coin"),
    (("BTCUSDT", "margin", "1h", "Candlestick"), "spot or futures"),
    (("BTCUSDT", "spot", "1h", "Big Pattern"), "what you want"),
    (("BTCUSDT", "spot", "7h", "Candlestick"), "how often"),
    (("BTCUSDT", "spot", None, "Candlestick"), "how often"),
])
def test_wrong_answers_are_refused_and_nothing_is_saved(args, msg):
    u = person("max")
    with pytest.raises(ValueError, match=msg):
        guide.finish(u, *args)
    assert users.alerts_of(users.get_user(u["id"])) == [] and guide.is_open(users.get_user(u["id"]))


def test_a_coin_with_no_spot_market_is_refused_for_spot(monkeypatch):
    monkeypatch.setattr(config, "SPOT_CATALOG", [p for p in config.PAIR_CATALOG if p != "ETHUSDT"])
    with pytest.raises(ValueError, match="no spot market"):
        guide.finish(person("max"), "ETHUSDT", "spot", "1h", "Candlestick")


def test_the_plans_timeframe_rule_still_counts(monkeypatch):
    plans.admin_set("o", "free", {"min_tf": "4h", "max_tf": "1d"})
    u = person("free")
    with pytest.raises(ValueError, match="not in the"):
        guide.finish(u, "BTCUSDT", "futures", "1h", "Candlestick")
    assert guide.finish(u, "BTCUSDT", "futures", "4h", "Candlestick")["tf"] == "4h"


def test_skipping_closes_it_without_setting_anything_up():
    u = person("max")
    guide.mark(u["id"])
    assert not guide.is_open(users.get_user(u["id"])) and users.alerts_of(users.get_user(u["id"])) == []


def test_the_web_flow(monkeypatch):
    monkeypatch.setattr(config, "ADMIN_EMAILS", [])
    app = make_app()
    c = signup(app, "g@x.com")
    assert c.get("/api/me").get_json()["guide"] is True
    assert c.post("/api/guide", json={"coin": "BTCUSDT", "market": "spot", "tf": "9h", "kind": "Candlestick"}).status_code == 400
    r = c.post("/api/guide", json={"coin": "BTCUSDT", "market": "spot", "tf": "1h", "kind": "Indicators"})
    assert r.status_code == 200 and r.get_json()["pair"] == "BTCUSDT.SPOT"
    me = c.get("/api/me").get_json()
    assert me["guide"] is False and me["pairs"] == ["BTCUSDT.SPOT"]            # BTC futures is the twin of the chosen coin: skipped
    c2 = signup(app, "h@x.com")
    assert c2.post("/api/guide", json={"skip": True}).status_code == 200 and c2.get("/api/me").get_json()["guide"] is False
    assert app.test_client().post("/api/guide", json={"skip": True}).status_code == 401


def test_a_plan_with_no_alert_limit_only_gets_its_pair_and_timeframe(monkeypatch):
    monkeypatch.setitem(plans.PLANS["max"], "alert_slots", None)            # every signal on every watched timeframe: no alert to pick
    u = person("max")
    guide.finish(u, "BTCUSDT", "futures", "1h", "Candlestick")
    me = users.get_user(u["id"])
    assert me["pairs"] == ["BTCUSDT"] and me["tfs"] == ["1h"] and not guide.is_open(me)


@pytest.fixture
def real_list(monkeypatch):
    monkeypatch.setattr(config, "PAIR_CATALOG", list(config.TOP_PAIRS))                                  # the test set-up trims it to BTC and ETH
    monkeypatch.setattr(config, "SPOT_CATALOG", [p for p in config.PAIR_CATALOG if p not in config.FUTURES_ONLY])


def test_the_chosen_coin_comes_first_then_bitcoin_and_gold_if_the_plan_has_room(real_list):
    u = person("max")
    out = guide.finish(u, "SOLUSDT", "futures", "1h", "Candlestick")
    assert out["pairs"] == ["SOLUSDT", "BTCUSDT", "XAUUSDT"] and users.get_user(u["id"])["pairs"] == ["SOLUSDT", "BTCUSDT", "XAUUSDT"]


def test_choosing_bitcoin_adds_gold_and_choosing_gold_adds_bitcoin(real_list):
    a, b = person("max", "a@x.com"), person("max", "b@x.com")
    assert guide.finish(a, "BTCUSDT", "futures", "1h", "Candlestick")["pairs"] == ["BTCUSDT", "XAUUSDT"]
    assert guide.finish(b, "XAUUSDT", "futures", "1h", "Candlestick")["pairs"] == ["XAUUSDT", "BTCUSDT"]


def test_a_free_account_keeps_only_as_many_as_its_plan_allows(real_list):
    u = person("free")
    assert guide.finish(u, "ETHUSDT", "futures", "1h", "Candlestick")["pairs"] == ["ETHUSDT", "BTCUSDT"]          # Free: 2 pairs, the chosen coin first


def test_an_investor_on_spot_also_gets_gold_but_not_the_bitcoin_twin(real_list):
    u = person("max")
    assert guide.finish(u, "BTCUSDT", "spot", "1d", "Candlestick")["pairs"] == ["BTCUSDT.SPOT", "XAUUSDT"]


def test_the_person_can_replace_every_pair_afterwards(real_list):
    u = person("max")
    guide.finish(u, "BTCUSDT", "futures", "1h", "Candlestick")
    users.save_prefs(u["id"], ["ETHUSDT"], ["1h"], True, True)
    assert users.get_user(u["id"])["pairs"] == ["ETHUSDT"]
