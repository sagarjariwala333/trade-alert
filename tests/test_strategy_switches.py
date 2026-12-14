"""One switch for every strategy and every plan (the admin panel's tick list). Nothing ticked = off; all ticked = every strategy, also new ones."""
import pytest
from app import backtest as B, config, plans, strategies as S, users
from test_launch_fixes import make_app, signup, PW        # noqa: F401
from test_live import db                                    # noqa: F401  (autouse database)

BOSS = "boss@x.com"


def person(email, plan):
    u = users.create_user(email, PW, True)
    users.set_plan(u["id"], plan)
    return users.get_user(u["id"])


def test_the_starting_point_is_as_before_max_has_all_the_others_none():
    assert S.available(person("m@x.com", "max")) == S.KEYS
    assert S.available(person("b@x.com", "basic")) == [] and S.available(person("f@x.com", "free")) == []
    assert all(plans.PLANS[n]["strategy_keys"] is None for n in plans.PLANS)


def test_untick_one_and_it_is_gone_for_that_plan_only():
    plans.admin_set("o", "max", {"strategy_keys": [k for k in S.KEYS if k != "mix_stoch_macd"]})
    m = person("m@x.com", "max")
    assert "mix_stoch_macd" not in S.available(m) and len(S.available(m)) == len(S.KEYS) - 1
    assert plans.PLANS["max"]["strategy_keys"] is None and S.available(person("m2@x.com", "free")) == []


def test_all_ticked_is_saved_as_every_strategy_so_new_ones_come_by_themselves():
    plans.admin_set("o", "max", {"strategy_keys": [k for k in S.KEYS if k != "mix_stoch_macd"]})
    plans.admin_set("o", "max", {"strategy_keys": list(S.KEYS)})
    assert plans.effective("max")["strategy_keys"] is None


def test_a_strategy_can_be_given_to_basic_when_its_tab_is_on():
    plans.admin_set("o", "basic", {"strategies": True, "strategy_keys": ["ema_cross"] if "ema_cross" in S.KEYS else [S.KEYS[0]]})
    b = person("b@x.com", "basic")
    assert len(S.available(b)) == 1 and S.shown_to(b) == S.available(b)
    S.set_enabled(b, S.available(b)[0], True)
    assert S.enabled(b["id"]) == S.available(b)
    other = [k for k in S.KEYS if k not in S.available(b)][0]
    with pytest.raises(ValueError, match="not in your plan"):
        S.set_enabled(b, other, True)


def test_a_tab_that_is_off_gives_nothing_even_if_ticked():
    plans.admin_set("o", "basic", {"strategies": False, "strategy_keys": [S.KEYS[0]]})
    assert S.available(person("b@x.com", "basic")) == []


def test_switching_one_off_stops_the_scan_and_the_alerts_for_the_people_who_had_it_on():
    m = person("m@x.com", "max")
    S.set_all(m, True)
    assert len(S.needs(m)) == len(S.KEYS)
    plans.admin_set("o", "max", {"strategy_keys": [k for k in S.KEYS if k != S.KEYS[0]]})
    assert S.KEYS[0] not in [k for k, _ in S.needs(m)] and len(S.needs(m)) == len(S.KEYS) - 1
    plans.admin_set("o", "max", {"strategy_keys": []})
    assert S.needs(m) == []
    S.set_all(m, True)
    assert S.enabled(m["id"]) == []                                  # nothing to switch on
    plans.admin_set("o", "max", {"strategy_keys": None})
    assert S.needs(m) == []                                          # the ticks come back, the person's own switches do not


def test_the_list_a_person_sees_follows_the_ticks_and_a_closed_tab_shows_what_max_has():
    plans.admin_set("o", "max", {"strategy_keys": [k for k in S.KEYS if k != S.MIX_KEYS[0]]})
    f = person("f@x.com", "free")
    assert S.MIX_KEYS[0] not in S.shown_to(f) and len(S.shown_to(f)) == len(S.KEYS) - 1
    assert S.shown_to(person("m@x.com", "max")) == S.available(person("m2@x.com", "max"))


def test_the_backtest_refuses_a_strategy_that_is_switched_off():
    plans.admin_set("o", "max", {"strategy_keys": [k for k in S.KEYS if k != S.KEYS[0]]})
    m = person("m@x.com", "max")
    with pytest.raises(ValueError, match="not in your plan"):
        B.clean_source(m, {"kind": "strategy", "key": S.KEYS[0]})
    assert B.clean_source(m, {"kind": "strategy", "key": S.KEYS[1]})["key"] == S.KEYS[1]


def test_a_promotion_brings_the_other_plans_strategies():
    plans.admin_set("o", "basic", {"strategies": False})
    from datetime import timedelta
    t = plans.today()
    plans.admin_promo_add("o", {"target": "basic", "gets": "max", "start": t.isoformat(), "end": (t + timedelta(days=3)).isoformat()})
    assert S.available(person("b@x.com", "basic")) == S.KEYS


@pytest.mark.parametrize("bad", ["x", 5, {"a": 1}, ["no_such_strategy"], [5], ["ema_cross", None]])
def test_wrong_input_is_refused(bad):
    with pytest.raises(ValueError):
        plans.admin_set("o", "max", {"strategy_keys": bad})


def test_the_panel_reads_and_writes_it(monkeypatch):
    monkeypatch.setattr(config, "ADMIN_EMAILS", [BOSS])
    app = make_app()
    c = signup(app, BOSS)
    v = c.get("/api/admin/plans").get_json()
    assert len(v["strategies"]) == len(S.KEYS) and v["plans"]["max"]["now"]["strategy_keys"] is None
    r = c.post("/api/admin/plans/set", json={"plan": "max", "values": {"strategy_keys": S.KEYS[:5]}})
    assert r.status_code == 200 and r.get_json()["plans"]["max"]["now"]["strategy_keys"] == S.KEYS[:5]
    assert "5 ticked" in r.get_json()["log"][0]["what"]
    m = c.get("/api/strategies").get_json()
    assert [i["key"] for i in m["items"]] == S.KEYS[:5]
