"""The owner's admin panel: change the numbers of a plan, promotions between two dates, put a person on a plan. Admin only."""
import calendar
from datetime import timedelta

import pytest
from app import config, plans, users
from test_launch_fixes import make_app, signup, login, PW        # noqa: F401
from test_live import db                                          # noqa: F401  (autouse database)

BOSS = "boss@x.com"


def ts(y, m, d, hh=12):
    """Seconds since 1970 for a UTC clock time."""
    return calendar.timegm((y, m, d, hh, 0, 0))


@pytest.fixture
def admin_app(monkeypatch):
    monkeypatch.setattr(config, "ADMIN_EMAILS", [BOSS])
    app = make_app()
    return app, signup(app, BOSS)


def test_nothing_changed_means_the_plans_as_written():
    for n in plans.PLANS:
        e = plans.effective(n)
        assert e["label"] == plans.PLANS[n]["label"] and e["max_pairs"] == plans.PLANS[n]["max_pairs"]
        assert e["alert_slots"] == plans.PLANS[n]["alert_slots"] and "promo" not in e


def test_effective_is_a_copy():
    plans.effective("free")["max_pairs"] = 999
    assert plans.PLANS["free"]["max_pairs"] == 2 and plans.effective("free")["max_pairs"] == 2


def test_a_change_reaches_the_plan_the_limits_and_the_person():
    u = users.create_user("a@x.com", PW, True)
    users.set_plan(u["id"], "free")
    plans.admin_set("o@x.com", "free", {"max_pairs": 1, "min_tf": "30m", "alert_slots": 3})
    p = plans.of(users.get_user(u["id"]))
    assert p["max_pairs"] == 1 and p["min_tf"] == "30m" and p["alert_slots"] == 3
    assert not plans.tf_ok(p, "5m") and not plans.tf_ok(p, "15m") and plans.tf_ok(p, "30m") and plans.tf_ok(p, "1h") and not plans.tf_ok(p, "4h")
    with pytest.raises(ValueError):
        users.save_prefs(u["id"], ["BTCUSDT"], ["5m"], False, False)               # the floor holds when a person saves
    assert plans.filter_tfs(p, ["1m", "30m", "1h", "1d"]) == ["30m", "1h"]
    assert plans.PLANS["free"]["max_pairs"] == 2                                     # the starting numbers are never rewritten


def test_a_person_on_the_plan_is_trimmed_to_the_new_numbers():
    u = users.create_user("a@x.com", PW, True)
    users.set_plan(u["id"], "basic")
    users.save_prefs(u["id"], ["BTCUSDT", "ETHUSDT"], ["15m", "1h"], False, False)
    plans.admin_set("o@x.com", "basic", {"min_tf": "1h", "max_pairs": 1})
    g = users.get_user(u["id"])
    assert g["tfs"] == ["1h"] and g["pairs"] == ["BTCUSDT"]


def test_blank_alert_number_means_no_limit():
    plans.admin_set("o@x.com", "free", {"max_pairs": None, "alert_slots": None})
    p = plans.effective("free")
    assert p["max_pairs"] is None and p["alert_slots"] is None
    assert plans.cap(p, "max_pairs", config.MAX_PAIRS_PER_USER) == config.MAX_PAIRS_PER_USER      # the server's own limit still holds


def test_same_as_starting_point_keeps_nothing_and_reset_brings_back():
    plans.admin_set("o@x.com", "free", {"max_pairs": 2})
    assert plans.admin_view()["plans"]["free"]["changed"] == []
    plans.admin_set("o@x.com", "free", {"max_pairs": 4, "label": "Starter"})
    assert plans.admin_view()["plans"]["free"]["changed"] == ["label", "max_pairs"] and plans.effective("free")["label"] == "Starter"
    plans.admin_reset("o@x.com", "free")
    assert plans.effective("free")["max_pairs"] == 2 and plans.effective("free")["label"] == "Free Pack"


@pytest.mark.parametrize("bad", [
    {"max_pairs": -1}, {"max_pairs": 1001}, {"max_pairs": "x"}, {"max_pairs": 1.5}, {"custom_rules": None}, {"ads": "yes"}, {"ads": 1},
    {"min_tf": "7m"}, {"label": ""}, {"label": "x" * 25}, {"nothing_like_this": 1}, {"signal_fixed": ["Divergence"]}, {"signal_slots": 2},
    {"min_tf": "1d", "max_tf": "1h"}, {"max_pairs": True}, {"max_pairs": [3]},
])
def test_wrong_input_is_refused_and_nothing_is_kept(bad):
    with pytest.raises(ValueError):
        plans.admin_set("o@x.com", "free", bad)
    assert plans.admin_view()["plans"]["free"]["changed"] == []


def test_unknown_plan_refused():
    for fn in (lambda: plans.admin_set("o", "gold", {}), lambda: plans.admin_reset("o", "gold")):
        with pytest.raises(ValueError):
            fn()


def test_promotion_runs_between_the_dates_in_singapore_time_and_stops_by_itself():
    n0 = ts(2026, 12, 1)
    plans.admin_promo_add("o@x.com", {"target": "basic", "gets": "max", "start": "2026-12-05", "end": "2026-12-31", "note": "December"}, now=n0)
    assert not plans.effective("basic", now=ts(2026, 12, 4))["strategies"]                 # not yet
    e = plans.effective("basic", now=ts(2026, 12, 5, 0))
    assert e["strategies"] and e["label"] == "Pro" and e["max_pairs"] is None and e["promo"]["gets"] == "max"
    assert plans.effective("basic", now=ts(2026, 12, 31, 12))["strategies"]                # the last day counts
    assert not plans.effective("basic", now=ts(2027, 1, 1, 17))["strategies"]              # 1 Jan 17:00 UTC = 2 Jan 01:00 in Singapore: over
    assert not plans.effective("free", now=ts(2026, 12, 10))["strategies"]                 # other plans are not touched
    assert plans.effective("max", now=ts(2026, 12, 10))["strategies"] and "promo" not in plans.effective("max", now=ts(2026, 12, 10))


def test_promotion_uses_the_owners_changes_of_the_other_plan():
    plans.admin_set("o@x.com", "max", {"max_pairs": 7})
    t = plans.today()
    plans.admin_promo_add("o@x.com", {"target": "free", "gets": "max", "start": (t - timedelta(days=1)).isoformat(), "end": (t + timedelta(days=30)).isoformat()})
    assert plans.effective("free")["max_pairs"] == 7 and plans.effective("free")["label"] == "Free Pack"


def test_promotion_checks():
    ok = {"target": "basic", "gets": "max", "start": "2026-12-01", "end": "2026-12-31"}
    now = ts(2026, 11, 1)
    for bad in ({}, dict(ok, target="gold"), dict(ok, gets="gold"), dict(ok, gets="basic"), dict(ok, start="x"), dict(ok, end="2026-11-30"),
                dict(ok, end="2028-12-31"), dict(ok, start="2026-12-31", end="2026-12-01"), "text", None):
        with pytest.raises(ValueError):
            plans.admin_promo_add("o", bad, now=now)
    plans.admin_promo_add("o", ok, now=now)
    with pytest.raises(ValueError):
        plans.admin_promo_add("o", dict(ok, start="2026-12-20", end="2027-01-05"), now=now)       # same plan, overlapping dates
    plans.admin_promo_add("o", dict(ok, target="free"), now=now)                                   # another plan is fine
    with pytest.raises(ValueError):
        plans.admin_promo_delete("o", 9)
    v = plans.admin_promo_delete("o", 0, now=now)
    assert [p["target"] for p in v["promos"]] == ["free"]


def test_the_log_keeps_what_was_changed_newest_first():
    plans.admin_set("boss@x.com", "free", {"max_pairs": 3})
    plans.admin_reset("boss@x.com", "free")
    log = plans.admin_view()["log"]
    assert [l["what"] for l in log][0].startswith("free: back to") and "max_pairs=3" in log[1]["what"] and log[0]["who"] == "boss@x.com"
    for i in range(60):
        plans.admin_set("boss@x.com", "free", {"max_pairs": 3 + i % 2})
    assert len(plans.admin_view()["log"]) == plans.MAX_LOG


def test_a_broken_store_never_stops_the_plans():
    users.kv_set(plans.KV_KEY, "not json {{")
    plans._cache.clear()
    assert plans.effective("free")["max_pairs"] == 2
    users.kv_set(plans.KV_KEY, '{"overrides": 5, "promos": "x"}')
    plans._cache.clear()
    assert plans.effective("basic")["max_pairs"] == 8


# ---------------------------------------------------------------- the web side
def test_only_the_admin_gets_in(admin_app):
    app, boss = admin_app
    other = signup(app, "u@x.com")
    anon = app.test_client()
    calls = [("get", "/api/admin/plans", None), ("get", "/api/admin/people", None), ("post", "/api/admin/plans/set", {"plan": "free", "values": {"max_pairs": 1}}),
             ("post", "/api/admin/plans/reset", {"plan": "free"}), ("post", "/api/admin/promo", {}), ("post", "/api/admin/promo/delete", {"id": 0}),
             ("post", "/api/admin/person-plan", {"user_id": 1, "plan": "max"})]
    for verb, url, js in calls:
        assert getattr(anon, verb)(url, **({"json": js} if js is not None else {})).status_code == 401, url
        assert getattr(other, verb)(url, **({"json": js} if js is not None else {})).status_code == 403, url
    assert plans.effective("free")["max_pairs"] == 2
    assert users.user_by_email("u@x.com")["plan"] == "max"


def test_the_admin_changes_a_plan_and_a_person(admin_app):
    app, boss = admin_app
    r = boss.get("/api/admin/plans").get_json()
    assert r["order"] == ["free", "basic", "max"] and r["plans"]["free"]["now"]["max_pairs"] == 2 and "15m" in r["timeframes"]
    keys = {f["key"] for f in r["fields"]}
    assert {"min_tf", "max_tf", "alert_slots", "strategies", "label", "edit_params"} <= keys
    r = boss.post("/api/admin/plans/set", json={"plan": "free", "values": {"min_tf": "1h", "max_pairs": 5}})
    assert r.status_code == 200 and r.get_json()["plans"]["free"]["now"]["min_tf"] == "1h"
    assert boss.post("/api/admin/plans/set", json={"plan": "free", "values": {"max_pairs": -4}}).status_code == 400
    assert boss.post("/api/admin/plans/set", json={"values": {}}).status_code == 400
    cl = signup(app, "f@x.com", plan="free")
    me = cl.get("/api/me").get_json()
    assert "5m" not in me["config"]["timeframes"] and "1h" in me["config"]["timeframes"] and me["config"]["max_pairs"] == 5 and me["plan"]["min_tf"] == "1h"
    ppl = boss.get("/api/admin/people").get_json()
    uid = [p["id"] for p in ppl["people"] if p["email"] == "f@x.com"][0]
    assert boss.post("/api/admin/person-plan", json={"user_id": uid, "plan": "basic"}).status_code == 200
    assert users.user_by_email("f@x.com")["plan"] == "basic"
    for bad in ({"user_id": uid, "plan": "gold"}, {"user_id": 9999, "plan": "max"}, {"user_id": True, "plan": "max"}, {"plan": "max"}):
        assert boss.post("/api/admin/person-plan", json=bad).status_code == 400
    t = plans.today()
    r = boss.post("/api/admin/promo", json={"target": "basic", "gets": "max", "start": (t - timedelta(days=1)).isoformat(), "end": (t + timedelta(days=30)).isoformat(), "note": "test"})
    assert r.status_code == 200
    assert signup(app, "g@x.com", plan="basic").get("/api/me").get_json()["plan"]["strategies"] is True
    assert boss.post("/api/admin/promo/delete", json={"id": 0}).status_code == 200
    assert boss.post("/api/admin/promo/delete", json={"id": 0}).status_code == 400
    assert login(app, "g@x.com")[0].get("/api/me").get_json()["plan"]["strategies"] is False


# ---------------------------------------------------------------- only a plan with "edit_params" changes the numbers of indicators
def _person(plan, email="p@x.com"):
    u = users.create_user(email, PW, True)
    return users.set_plan(u["id"], plan)


def test_free_and_basic_get_the_standard_numbers_only():
    from app import chart_ind as CI
    ask = [{"key": "ema", "params": {"length": 7}}]
    for plan, own in (("free", False), ("basic", False), ("max", True)):
        got = CI.clean_list(_person(plan, plan + "@x.com"), ask)
        assert got[0]["params"]["length"] == (7 if own else CI.defaults("ema")["length"]), plan


def test_a_wrong_number_is_not_an_error_for_a_plan_that_cannot_change_numbers():
    from app import chart_ind as CI
    got = CI.clean_list(_person("free"), [{"key": "ema", "params": {"length": 7}}, {"key": "rsi"}])
    assert [g["params"] for g in got][1] == CI.defaults("rsi")                # saved layouts of a smaller plan keep working


def test_strategy_numbers_need_the_switch():
    from app import strategies as S, backtest as B
    mx = _person("max", "m@x.com")
    assert S.set_params(mx, "ema_9_21", {"fast": 5})["fast"] == 5
    plans.admin_set("o", "max", {"edit_params": False})
    with pytest.raises(ValueError):
        S.set_params(users.get_user(mx["id"]), "ema_9_21", {"fast": 6})
    S.reset_params(users.get_user(mx["id"]), "ema_9_21")                       # going back to the standard numbers is always allowed
    src = B.clean_source(users.get_user(mx["id"]), {"kind": "strategy", "key": "ema_9_21", "params": {"fast": 5}})
    assert src["params"]["fast"] == S.defaults("ema_9_21")["fast"]
    plans.admin_set("o", "max", {"edit_params": True})
    assert B.clean_source(users.get_user(mx["id"]), {"kind": "strategy", "key": "ema_9_21", "params": {"fast": 5}})["params"]["fast"] == 5


def test_the_switch_follows_a_promotion_and_the_panel():
    free = _person("free")
    assert not plans.can_edit_params(free)
    plans.admin_set("o", "free", {"edit_params": True})
    assert plans.can_edit_params(users.get_user(free["id"]))
    plans.admin_reset("o", "free")
    t = plans.today()
    plans.admin_promo_add("o", {"target": "free", "gets": "max", "start": t.isoformat(), "end": (t + timedelta(days=5)).isoformat()})
    assert plans.can_edit_params(users.get_user(free["id"]))


def test_me_tells_the_screen_whether_numbers_can_change(admin_app):
    app, boss = admin_app
    assert boss.get("/api/me").get_json()["plan"]["edit_params"] is True
    assert signup(app, "f@x.com", plan="free").get("/api/me").get_json()["plan"]["edit_params"] is False
    assert signup(app, "b@x.com", plan="basic").get("/api/me").get_json()["plan"]["edit_params"] is False
