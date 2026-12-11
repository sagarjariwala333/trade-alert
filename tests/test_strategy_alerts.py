"""Common Strategy: who may switch strategies on, the alert, the list of alerts, the web calls and the runner."""
import json

import pytest

from fakes import FakeNet, new_device, decrypt_push
import dbq
from app import config, notify, plans, strategies as S, users, web, runner as RN
from test_live import db, mk, FR, client      # noqa: F401  (db is the autouse fixture)

CT = 1_800_000_000_000
def D(k, **kw):
    return S.canon(S.clean_params(k, kw))


FIRED = [("ema_9_21", "bullish", D("ema_9_21")), ("rsi_levels", "bearish", D("rsi_levels"))]


def person(email="a@x.com", plan="max", on=("ema_9_21",), pairs=("BTCUSDT",), tfs=("1h",)):
    u = mk(email, plan)
    users.save_prefs(u["id"], list(pairs), list(tfs), True, True)
    priv, sub, auth = new_device()
    users.add_push(u["id"], f"https://push.example/{email}", sub["p256dh"], sub["auth"])
    users.link_telegram(users.new_tg_token(u["id"]), 100)
    u = users.get_user(u["id"])
    if plan == "max":
        for k in on:
            S.set_enabled(u, k, True)
    return u, priv, auth


# ---------------------------------------------------------------- switching on and off
def test_only_max_has_the_tab():
    assert [plans.PLANS[p]["strategies"] for p in ("free", "basic", "max")] == [False, False, True]
    for p in ("free", "basic"):
        u = mk(f"{p}@x.com", p)
        assert S.allowed(u) is False
        with pytest.raises(ValueError, match="Max plan"):
            S.set_enabled(u, "ema_9_21", True)
        with pytest.raises(ValueError, match="Max plan"):
            S.set_all(u, True)
        assert S.enabled(u["id"]) == []


def test_switch_on_and_off():
    u = mk("m@x.com", "max")
    assert S.allowed(u) and S.enabled(u["id"]) == []                 # everything starts off
    S.set_enabled(u, "ema_9_21", True)
    S.set_enabled(u, "mix_ema_rsi", True)
    S.set_enabled(u, "ema_9_21", True)                               # twice is fine
    assert S.enabled(u["id"]) == ["ema_9_21", "mix_ema_rsi"]
    S.set_enabled(u, "ema_9_21", False)
    S.set_enabled(u, "ema_9_21", False)
    assert S.enabled(u["id"]) == ["mix_ema_rsi"]
    S.set_all(u, True)
    assert S.enabled(u["id"]) == S.KEYS
    S.set_all(u, False)
    assert S.enabled(u["id"]) == []


@pytest.mark.parametrize("key,on", [("nope", True), ("", True), (None, True), (5, True), ("ema_9_21", "yes"), ("ema_9_21", 1), ("ema_9_21", None), (["ema_9_21"], True)])
def test_bad_switches_are_refused(key, on):
    u = mk("m@x.com", "max")
    with pytest.raises(ValueError):
        S.set_enabled(u, key, on)
    assert S.enabled(u["id"]) == []


@pytest.mark.parametrize("on", ["yes", 1, 0, None, "true"])
def test_bad_switch_all_is_refused(on):
    u = mk("m@x.com", "max")
    with pytest.raises(ValueError):
        S.set_all(u, on)


def test_people_do_not_share_switches_and_deleting_the_account_removes_them():
    a, b = mk("a@x.com", "max"), mk("b@x.com", "max")
    S.set_enabled(a, "ema_9_21", True)
    assert S.enabled(b["id"]) == []
    S.record_hit(a["id"], "ema_9_21", "BTCUSDT", "1h", CT, "bullish")
    assert len(S.hits(a["id"])) == 1 and S.enabled(b["id"]) == []
    users.delete_user(a["id"], "password1")
    assert S.enabled(a["id"]) == [] and S.hits(a["id"]) == []
    assert dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM user_strategies").fetchone()[0]) == 0


def test_a_move_down_to_a_smaller_plan_stops_the_alerts_but_keeps_the_choice():
    u, *_ = person()
    users.set_plan(u["id"], "basic")
    assert notify.strategies_dispatch(FIRED, "BTCUSDT", "1h", CT, FakeNet(), FakeNet()) == 0
    users.set_plan(u["id"], "max")
    assert S.enabled(u["id"]) == ["ema_9_21"]
    assert notify.strategies_dispatch(FIRED, "BTCUSDT", "1h", CT, FakeNet(), FakeNet()) == 1


# ---------------------------------------------------------------- the list of hits
def test_hits_are_kept_once_and_the_newest_100():
    u = mk("m@x.com", "max")
    assert S.record_hit(u["id"], "ema_9_21", "BTCUSDT", "1h", CT, "bullish", now=1000) is True
    assert S.record_hit(u["id"], "ema_9_21", "BTCUSDT", "1h", CT, "bullish", now=1001) is False
    assert S.record_hit(u["id"], "ema_9_21", "BTCUSDT", "4h", CT, "bullish", now=1002) is True       # other timeframe
    assert S.hits(u["id"])[0] == {"key": "ema_9_21", "name": "EMA Cross 9/21", "symbol": "BTCUSDT", "tf": "4h", "close_t": CT, "bias": "bullish"}
    for k in range(S.KEEP_HITS + 10):
        S.record_hit(u["id"], "rsi_levels", "ETHUSDT", "1h", CT + k, "bearish", now=2000 + k)
    con_rows = dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM strategy_hits WHERE user_id=?", (u["id"],)).fetchone()[0])
    assert con_rows == S.KEEP_HITS
    got = S.hits(u["id"])
    assert len(got) == S.SHOW_HITS and got[0]["close_t"] == CT + S.KEEP_HITS + 9
    other = mk("o@x.com", "max")
    S.record_hit(other["id"], "obv", "BTCUSDT", "1h", CT, "bullish", now=5)
    assert len(S.hits(other["id"])) == 1


def test_clean_fired_keeps_only_good_entries():
    e, r = D("ema_9_21"), D("rsi_levels")
    assert S.clean_fired([["ema_9_21", "bullish", e], ("rsi_levels", "bearish", r), ["ema_9_21", "bullish", e]]) == [("ema_9_21", "bullish", e), ("rsi_levels", "bearish", r)]
    assert S.clean_fired([["ema_9_21", "bullish", D("ema_9_21", fast=5)], ["ema_9_21", "bullish", e]]) == [("ema_9_21", "bullish", D("ema_9_21", fast=5)), ("ema_9_21", "bullish", e)]
    for bad in (None, 5, "x", {}, [["nope", "bullish", e]], [["ema_9_21", "up", e]], [["ema_9_21", "bullish"]], [["ema_9_21", "bullish", 5]], [["ema_9_21", "bullish", "x" * 801]],
                [[1, 2, 3]], ["ema_9_21"], [None], [["ema_9_21", "bullish"]]):
        assert S.clean_fired(bad) == []


# ---------------------------------------------------------------- the alert
def test_the_person_is_told_once_per_close():
    u, priv, auth = person()
    push, tg = FakeNet(), FakeNet()
    assert notify.strategies_dispatch(FIRED, "BTCUSDT", "1h", CT, push, tg) == 1        # only ema_9_21 is on; rsi_levels is not
    m = json.loads(decrypt_push(push.posts[0]["data"], priv, auth))
    assert m == {"title": "Strategy: EMA Cross 9/21", "body": "BTCUSDT 1h: Bullish", "tag": "strategy-ema_9_21-BTCUSDT-1h", "url": "/?tab=strategy"}
    assert tg.posts[0]["json"]["text"] == f"Strategy: EMA Cross 9/21\nBTCUSDT 1h: Bullish\n{config.NOTICE}"
    assert notify.strategies_dispatch(FIRED, "BTCUSDT", "1h", CT, push, tg) == 0           # the same close again
    assert len(push.posts) == 1 and [h["key"] for h in S.hits(u["id"])] == ["ema_9_21"]
    assert notify.strategies_dispatch(FIRED, "BTCUSDT", "1h", CT + 3600_000, push, tg) == 1  # the next close can


def test_a_bearish_alert_says_bearish():
    u, priv, auth = person(on=("rsi_levels",))
    push = FakeNet()
    notify.strategies_dispatch(FIRED, "BTCUSDT", "1h", CT, push, FakeNet())
    m = json.loads(decrypt_push(push.posts[0]["data"], priv, auth))
    assert m["title"] == "Strategy: RSI 30 / 70" and m["body"] == "BTCUSDT 1h: Bearish"


def test_two_strategies_at_once_give_two_alerts():
    person(on=("ema_9_21", "rsi_levels"))
    push = FakeNet()
    assert notify.strategies_dispatch(FIRED, "BTCUSDT", "1h", CT, push, FakeNet()) == 2
    assert len({p["data"] for p in push.posts}) == 2


def test_only_max_people_who_watch_that_pair_and_timeframe_and_switched_it_on():
    person("a@x.com")
    person("b@x.com", pairs=("ETHUSDT",))
    person("c@x.com", tfs=("4h",))
    person("d@x.com", on=())
    u = mk("e@x.com", "basic")
    users.save_prefs(u["id"], ["BTCUSDT"], ["1h"], True, True)
    dbq.run(lambda c: c.execute("INSERT INTO user_strategies(user_id,key) VALUES(?,?)", (u["id"], "ema_9_21")))   # a stale row
    push = FakeNet()
    assert notify.strategies_dispatch(FIRED, "BTCUSDT", "1h", CT, push, FakeNet()) == 1
    assert [p["url"] for p in push.posts] == ["https://push.example/a@x.com"]
    assert S.hits(u["id"]) == []


def test_nothing_fired_means_nothing_is_done(monkeypatch):
    person()
    monkeypatch.setattr(users, "recipients", lambda *a: (_ for _ in ()).throw(AssertionError("looked at people for nothing")))
    for empty in ([], None, "x", [["nope", "bullish"]]):
        assert notify.strategies_dispatch(empty, "BTCUSDT", "1h", CT, FakeNet(), FakeNet()) == 0


def test_a_hit_is_kept_even_if_nobody_could_be_reached():
    u, *_ = person()
    users.save_prefs(u["id"], ["BTCUSDT"], ["1h"], False, False)
    assert notify.strategies_dispatch(FIRED, "BTCUSDT", "1h", CT, FakeNet(), FakeNet()) == 0
    assert len(S.hits(u["id"])) == 1


def test_one_failing_person_does_not_stop_the_rest(monkeypatch):
    person("a@x.com")
    person("b@x.com")
    real = S.needs
    calls = []

    def boom(u):
        calls.append(u["id"])
        if len(calls) == 1:
            raise OSError("x")
        return real(u)
    monkeypatch.setattr(S, "needs", boom)
    assert notify.strategies_dispatch(FIRED, "BTCUSDT", "1h", CT, FakeNet(), FakeNet()) == 1 and len(calls) == 2


def test_the_alert_follows_the_persons_language(monkeypatch):
    u, *_ = person()
    seen = []
    monkeypatch.setattr(notify.i18n, "lang_of", lambda user: seen.append(user["id"]) or "en")
    notify.strategies_dispatch(FIRED, "BTCUSDT", "1h", CT, FakeNet(), FakeNet())
    assert seen == [u["id"]]
    m = notify.build_strategy("en", "ema_9_21", "BTCUSDT", "1h", "bullish")
    assert m["title"] == "Strategy: EMA Cross 9/21" and m["push_body"] == "BTCUSDT 1h: Bullish" and m["text"].endswith(config.NOTICE)
    assert notify.build_strategy("en", "zzz", "BTCUSDT", "1h", "bearish")["title"] == "Strategy: zzz"


# ---------------------------------------------------------------- the web
def test_web_free_sees_the_list_only():
    cl = client("f@x.com", "free")
    got = cl.get("/api/strategies").get_json()
    assert got["allowed"] is False and got["on"] == [] and got["hits"] == [] and len(got["items"]) == 63
    assert got["items"][0]["key"] == "ema_price" and got["items"][0]["name"] == "EMA 20: Price Cross" and got["items"][0]["group"] == "single"
    assert got["items"][0]["params"] == [{"name": "length", "label": "EMA length", "default": 20, "min": 2, "max": 500, "kind": "int"}] and got["mine"] == {}
    r = cl.post("/api/strategies", json={"key": "ema_9_21", "enabled": True})
    assert r.status_code == 400 and "Max" in r.get_json()["error"]
    assert cl.post("/api/strategies", json={"all": True}).status_code == 400
    assert cl.post("/api/strategies", json={"key": "ema_9_21", "params": {"fast": 5}}).status_code == 400
    assert cl.post("/api/strategies", json={"key": "ema_9_21", "reset": True}).status_code == 400
    me = cl.get("/api/me").get_json()
    assert me["plan"]["strategies"] is False and me["plan"]["requests"] is False


def test_web_basic_sees_the_list_and_can_request():
    cl = client("b@x.com", "basic")
    assert cl.get("/api/strategies").get_json()["allowed"] is False
    me = cl.get("/api/me").get_json()
    assert me["plan"]["strategies"] is False and me["plan"]["requests"] is True


def test_web_max_switches_on_and_sees_hits():
    cl = client("m@x.com", "max")
    assert cl.get("/api/me").get_json()["plan"]["strategies"] is True
    r = cl.post("/api/strategies", json={"key": "ema_9_21", "enabled": True})
    assert r.status_code == 200 and r.get_json()["on"] == ["ema_9_21"] and r.get_json()["allowed"] is True
    uid = users.user_by_email("m@x.com")["id"]
    S.record_hit(uid, "ema_9_21", "BTCUSDT", "1h", CT, "bullish")
    got = cl.get("/api/strategies").get_json()
    assert got["hits"][0]["name"] == "EMA Cross 9/21" and got["on"] == ["ema_9_21"]
    assert cl.post("/api/strategies", json={"all": True}).get_json()["on"] == S.KEYS
    assert cl.post("/api/strategies", json={"all": False}).get_json()["on"] == []
    assert cl.post("/api/strategies", json={"key": "ema_9_21", "enabled": False}).get_json()["on"] == []
    for bad in ({"key": "x", "enabled": True}, {"key": "ema_9_21", "enabled": "yes"}, {"key": "ema_9_21"}, {"all": "yes"}, {}):
        assert cl.post("/api/strategies", json=bad).status_code == 400, bad


def test_web_needs_a_login_and_the_notice():
    app = web.create_app(FR(), FakeNet(), FakeNet())
    cl = app.test_client()
    assert cl.get("/api/strategies").status_code == 401
    assert cl.post("/api/strategies", json={"all": True}).status_code == 401


def test_web_is_slowed_down_after_many_changes():
    cl = client("m@x.com", "max")
    codes = [cl.post("/api/strategies", json={"key": "ema_9_21", "enabled": k % 2 == 0}).status_code for k in range(70)]
    assert codes[:60] == [200] * 60 and 429 in codes[60:]


def test_the_app_screen_has_the_tab():
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    js = open(os.path.join(root, "app", "static", "app.js"), encoding="utf-8").read()
    for needle in ("items.push(['strategy', 'nav.strategy'])", "async function strategyView()", "/api/strategies", "strat-toggle", "strat-all", "strat-save", "strat-reset", "data-skey", "data-smsg", "tab === 'strategy'"):
        assert needle in js, needle
    en = json.load(open(os.path.join(root, "app", "static", "i18n", "en.json"), encoding="utf-8"))
    assert en["nav.strategy"] == "Common Strategy" and en["strategy.title"] == "Common Strategy"


# ---------------------------------------------------------------- the runner
def run_process(monkeypatch, payload):
    import app.runner as R
    rn = RN.Runner(notifier=lambda p: None)
    rn.retries, rn.retry_sleep = 1, 0
    monkeypatch.setattr(R, "analyse", lambda *a, **k: payload)
    monkeypatch.setattr(R.data, "sync", lambda *a, **k: 0)
    monkeypatch.setattr(R.stats, "update", lambda *a, **k: 0)

    class C:
        t = [CT - 3600_000]
        def __len__(self): return 1
    monkeypatch.setattr(R.data, "load", lambda *a, **k: C())
    return rn.process("BTCUSDT", "1h", CT)


def test_process_tells_the_strategies_and_keeps_them_out_of_the_saved_analysis(monkeypatch):
    told = []
    monkeypatch.setattr(notify, "strategies_dispatch", lambda f, s, t, c, *a: told.append((f, s, t, c)))
    out = run_process(monkeypatch, {"symbol": "BTCUSDT", "tf": "1h", "close_t": CT, "close_label": "x", "status": "no_pattern", "patterns": [],
                                    "strategies": [["ema_9_21", "bullish", D("ema_9_21")]]})
    assert "strategies" not in out and "strategies" not in RN.latest("BTCUSDT", "1h") and told == [([["ema_9_21", "bullish", D("ema_9_21")]], "BTCUSDT", "1h", CT)]
    assert RN.get_analysis("BTCUSDT", "1h", CT)["status"] == "no_pattern"


def test_a_strategy_problem_never_loses_the_analysis_or_the_normal_alert(monkeypatch):
    import app.runner as R
    sent = []
    monkeypatch.setattr(notify, "strategies_dispatch", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    rn = RN.Runner(notifier=lambda p: sent.append(p))
    rn.retries, rn.retry_sleep = 1, 0
    pat = {"family": "F", "scale": "candle", "name": "Doji", "bias": "neutral", "detail": "", "target": None, "past": {"n": 0}, "web": {"status": "off"}}
    monkeypatch.setattr(R, "analyse", lambda *a, **k: {"symbol": "BTCUSDT", "tf": "1h", "close_t": CT, "close_label": "x", "status": "ok", "patterns": [pat],
                                                       "strategies": [["ema_9_21", "bullish", D("ema_9_21")]]})
    monkeypatch.setattr(R.data, "sync", lambda *a, **k: 0)
    monkeypatch.setattr(R.stats, "update", lambda *a, **k: 0)

    class C:
        t = [CT - 3600_000]
        def __len__(self): return 1
    monkeypatch.setattr(R.data, "load", lambda *a, **k: C())
    rn.process("BTCUSDT", "1h", CT)
    assert len(sent) == 1 and RN.get_analysis("BTCUSDT", "1h", CT)["status"] == "ok"


def test_the_runner_not_telling_when_nothing_fired(monkeypatch):
    told = []
    monkeypatch.setattr(notify, "strategies_dispatch", lambda *a, **k: told.append(a))
    run_process(monkeypatch, {"symbol": "BTCUSDT", "tf": "1h", "close_t": CT, "close_label": "x", "status": "no_pattern", "patterns": [], "strategies": []})
    assert told == []


def test_a_person_who_moved_down_sees_no_switches_or_alerts_in_the_tab():
    cl = client("m@x.com", "max")
    uid = users.user_by_email("m@x.com")["id"]
    cl.post("/api/strategies", json={"key": "ema_9_21", "enabled": True})
    S.record_hit(uid, "ema_9_21", "BTCUSDT", "1h", CT, "bullish")
    assert len(cl.get("/api/strategies").get_json()["hits"]) == 1
    users.set_plan(uid, "basic")
    got = cl.get("/api/strategies").get_json()
    assert got["allowed"] is False and got["on"] == [] and got["hits"] == []
    users.set_plan(uid, "max")
    assert cl.get("/api/strategies").get_json()["on"] == ["ema_9_21"]


def test_wanted_lists_only_what_a_max_person_who_switched_it_on_needs_for_that_pair_and_timeframe():
    assert S.wanted("BTCUSDT", "1h") == []
    person("n@x.com", on=())
    assert S.wanted("BTCUSDT", "1h") == []                            # nothing switched on
    person("a@x.com", on=("ema_9_21",), pairs=("BTCUSDT",), tfs=("1h",))
    assert S.wanted("BTCUSDT", "1h") == [("ema_9_21", D("ema_9_21"))]
    assert S.wanted("ETHUSDT", "1h") == [] and S.wanted("BTCUSDT", "4h") == []
    u = mk("b@x.com", "basic")
    users.save_prefs(u["id"], ["ETHUSDT"], ["1h"], True, True)
    dbq.run(lambda c: c.execute("INSERT INTO user_strategies(user_id,key) VALUES(?,?)", (u["id"], "ema_9_21")))
    assert S.wanted("ETHUSDT", "1h") == []                            # a plan without the tab does not count


# ================================================================ the editable numbers
def raw_params(uid):
    return dict(dbq.run(lambda c: c.execute("SELECT key,params FROM user_strategy_params WHERE user_id=?", (uid,)).fetchall()))


def test_save_numbers_keeps_only_what_differs_from_the_default():
    u = mk("m@x.com", "max")
    assert S.saved(u["id"]) == {} and S.settings_of(u["id"], "ema_9_21") == {"fast": 9, "slow": 21}
    full = S.set_params(u, "ema_9_21", {"fast": 5})
    assert full == {"fast": 5, "slow": 21} and raw_params(u["id"]) == {"ema_9_21": '{"fast": 5}'}
    assert S.saved(u["id"]) == {"ema_9_21": {"fast": 5, "slow": 21}} and S.settings_of(u["id"], "ema_9_21") == {"fast": 5, "slow": 21}
    S.set_params(u, "ema_9_21", {"fast": 5, "slow": 34})
    assert S.settings_of(u["id"], "ema_9_21") == {"fast": 5, "slow": 34}
    S.set_params(u, "ema_9_21", {"fast": 9, "slow": 21})                    # back to the defaults: nothing kept
    assert raw_params(u["id"]) == {} and S.saved(u["id"]) == {}
    S.set_params(u, "ema_9_21", {"fast": 5})
    S.set_params(u, "ema_9_21", {})                                         # a save with nothing = the defaults (the old numbers are not kept)
    assert raw_params(u["id"]) == {}
    S.set_params(u, "ema_9_21", {"fast": 5})
    S.reset_params(u, "ema_9_21")
    assert raw_params(u["id"]) == {} and S.settings_of(u["id"], "ema_9_21") == S.defaults("ema_9_21")
    S.reset_params(u, "ema_9_21")                                           # twice is fine


def test_numbers_are_checked_and_a_bad_save_changes_nothing():
    u = mk("m@x.com", "max")
    S.set_params(u, "ema_9_21", {"fast": 5})
    for bad in ({"fast": 1}, {"fast": 401}, {"fast": 30}, {"fast": "5"}, {"fast": True}, {"fast": 5.5}, {"nope": 1}, {"fast": None}, [], "x", {"fast": float("nan")}):
        with pytest.raises(ValueError):
            S.set_params(u, "ema_9_21", bad)
    assert S.settings_of(u["id"], "ema_9_21") == {"fast": 5, "slow": 21}
    for key in ("nope", "", None, 5, ["ema_9_21"]):
        with pytest.raises(ValueError):
            S.set_params(u, key, {})
        with pytest.raises(ValueError):
            S.reset_params(u, key)
    assert list(raw_params(u["id"])) == ["ema_9_21"]


@pytest.mark.parametrize("plan", ["free", "basic"])
def test_only_max_can_save_numbers(plan):
    u = mk(f"{plan}@x.com", plan)
    with pytest.raises(ValueError, match="Max plan"):
        S.set_params(u, "ema_9_21", {"fast": 5})
    with pytest.raises(ValueError, match="Max plan"):
        S.reset_params(u, "ema_9_21")
    assert raw_params(u["id"]) == {}


def test_people_do_not_share_numbers_and_deleting_the_account_removes_them():
    a, b = mk("a@x.com", "max"), mk("b@x.com", "max")
    S.set_params(a, "ema_9_21", {"fast": 5})
    S.set_params(b, "ema_9_21", {"fast": 7})
    assert S.settings_of(a["id"], "ema_9_21")["fast"] == 5 and S.settings_of(b["id"], "ema_9_21")["fast"] == 7
    S.set_params(b, "rsi_levels", {"low": 20})
    S.reset_params(a, "rsi_levels")
    assert S.settings_of(b["id"], "rsi_levels")["low"] == 20
    users.delete_user(a["id"], "password1")
    assert raw_params(a["id"]) == {} and S.settings_of(b["id"], "ema_9_21")["fast"] == 7
    assert dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM user_strategy_params WHERE user_id=?", (a["id"],)).fetchone()[0]) == 0


def test_a_saved_number_that_no_longer_fits_the_limits_falls_back_to_the_defaults():
    u = mk("m@x.com", "max")
    for key, raw in (("ema_9_21", '{"fast": 9999}'), ("rsi_levels", "not json"), ("macd_signal", "[1,2]"), ("obv", '{"zzz": 1}'), ("nope", '{"a": 1}'), ("hull", '{"length": 3, "x": 2}'),
                     ("ema_20_50", '{"fast": 60}')):
        dbq.run(lambda c, key=key, raw=raw: c.execute("INSERT INTO user_strategy_params(user_id,key,params) VALUES(?,?,?)", (u["id"], key, raw)))
    assert S.saved(u["id"]) == {}
    dbq.run(lambda c: c.execute("INSERT OR REPLACE INTO user_strategy_params(user_id,key,params) VALUES(?,?,?)", (u["id"], "hull", '{"length": 30}')))
    assert S.saved(u["id"]) == {"hull": {"length": 30}}
    assert S.settings_of(u["id"], "ema_9_21") == S.defaults("ema_9_21")


def test_needs_and_wanted_follow_the_numbers():
    a, *_ = person("a@x.com", on=("ema_9_21", "rsi_levels"))
    b, *_ = person("b@x.com", on=("ema_9_21",))
    c, *_ = person("c@x.com", on=("ema_9_21",))
    S.set_params(b, "ema_9_21", {"fast": 5})
    S.set_params(c, "ema_9_21", {"fast": 5})                                # the same numbers as b: calculated once
    S.set_params(a, "obv", {"length": 10})                                  # numbers for one that is off: not calculated
    assert dict(S.needs(a)) == {"ema_9_21": D("ema_9_21"), "rsi_levels": D("rsi_levels")}
    w = S.wanted("BTCUSDT", "1h")
    assert w == sorted(w) and len(w) == len(set(w))
    assert w == sorted([("ema_9_21", D("ema_9_21")), ("ema_9_21", D("ema_9_21", fast=5)), ("rsi_levels", D("rsi_levels"))])


def test_each_person_is_told_by_their_own_numbers_and_sees_which():
    a, pa, aa = person("a@x.com", on=("ema_9_21",))
    b, pb, ab = person("b@x.com", on=("ema_9_21",))
    S.set_params(b, "ema_9_21", {"fast": 5, "slow": 34})
    fired = [("ema_9_21", "bullish", D("ema_9_21", fast=5, slow=34))]
    push = FakeNet()
    assert notify.strategies_dispatch(fired, "BTCUSDT", "1h", CT, push, FakeNet()) == 1            # only b's numbers fired
    assert [p["url"] for p in push.posts] == ["https://push.example/b@x.com"]
    m = json.loads(decrypt_push(push.posts[0]["data"], pb, ab))
    assert m["title"] == "Strategy: EMA Cross 9/21" and m["body"] == "BTCUSDT 1h: Bullish (your numbers: Fast 5, Slow 34)"
    assert S.hits(a["id"]) == [] and len(S.hits(b["id"])) == 1
    push2 = FakeNet()
    fired2 = [("ema_9_21", "bearish", D("ema_9_21"))]
    assert notify.strategies_dispatch(fired2, "BTCUSDT", "1h", CT + 3600_000, push2, FakeNet()) == 1
    assert [p["url"] for p in push2.posts] == ["https://push.example/a@x.com"]
    m2 = json.loads(decrypt_push(push2.posts[0]["data"], pa, aa))
    assert m2["body"] == "BTCUSDT 1h: Bearish"                                                      # default numbers: nothing extra said


def test_numbers_that_changed_after_the_calculation_get_no_alert():
    u, *_ = person()
    fired = [("ema_9_21", "bullish", D("ema_9_21"))]
    S.set_params(u, "ema_9_21", {"fast": 5})
    assert notify.strategies_dispatch(fired, "BTCUSDT", "1h", CT, FakeNet(), FakeNet()) == 0 and S.hits(u["id"]) == []
    S.reset_params(u, "ema_9_21")
    assert notify.strategies_dispatch(fired, "BTCUSDT", "1h", CT, FakeNet(), FakeNet()) == 1


def test_a_strategy_that_is_off_gives_no_alert_even_with_numbers():
    u, *_ = person(on=())
    S.set_params(u, "ema_9_21", {"fast": 5})
    assert notify.strategies_dispatch([("ema_9_21", "bullish", D("ema_9_21", fast=5))], "BTCUSDT", "1h", CT, FakeNet(), FakeNet()) == 0


def test_a_move_down_to_a_smaller_plan_keeps_the_numbers():
    u, *_ = person()
    S.set_params(u, "ema_9_21", {"fast": 5})
    users.set_plan(u["id"], "basic")
    assert notify.strategies_dispatch([("ema_9_21", "bullish", D("ema_9_21", fast=5))], "BTCUSDT", "1h", CT, FakeNet(), FakeNet()) == 0
    users.set_plan(u["id"], "max")
    assert S.settings_of(u["id"], "ema_9_21")["fast"] == 5
    assert notify.strategies_dispatch([("ema_9_21", "bullish", D("ema_9_21", fast=5))], "BTCUSDT", "1h", CT, FakeNet(), FakeNet()) == 1


def test_build_strategy_shows_numbers_only_when_given():
    m = notify.build_strategy("en", "ema_9_21", "BTCUSDT", "1h", "bullish", "Fast 5")
    assert m["push_body"] == "BTCUSDT 1h: Bullish (your numbers: Fast 5)" and m["text"].splitlines()[1] == m["push_body"]
    assert notify.build_strategy("en", "ema_9_21", "BTCUSDT", "1h", "bullish")["push_body"] == "BTCUSDT 1h: Bullish"


# ---------------------------------------------------------------- the web
def test_web_max_saves_and_resets_numbers():
    cl = client("m@x.com", "max")
    uid = users.user_by_email("m@x.com")["id"]
    r = cl.post("/api/strategies", json={"key": "ema_9_21", "params": {"fast": 5}})
    assert r.status_code == 200 and r.get_json()["mine"] == {"ema_9_21": {"fast": 5, "slow": 21}}
    assert cl.get("/api/strategies").get_json()["mine"] == {"ema_9_21": {"fast": 5, "slow": 21}}
    assert S.settings_of(uid, "ema_9_21")["fast"] == 5
    r = cl.post("/api/strategies", json={"key": "ema_9_21", "params": {"fast": 9}})
    assert r.get_json()["mine"] == {}
    cl.post("/api/strategies", json={"key": "rsi_levels", "params": {"low": 20, "high": 80}})
    assert cl.post("/api/strategies", json={"key": "rsi_levels", "reset": True}).get_json()["mine"] == {}
    for bad in ({"key": "ema_9_21", "params": {"fast": 0}}, {"key": "ema_9_21", "params": {"fast": 30}}, {"key": "ema_9_21", "params": {"x": 1}},
                {"key": "ema_9_21", "params": "x"}, {"key": "ema_9_21", "params": [1]}, {"key": "nope", "params": {}}, {"key": "ema_9_21", "params": {"fast": "7"}},
                {"key": "nope", "reset": True}, {"params": {"fast": 5}}):
        r = cl.post("/api/strategies", json=bad)
        assert r.status_code == 400 and r.get_json()["error"], bad
    assert cl.get("/api/strategies").get_json()["mine"] == {}
    assert cl.post("/api/strategies", json={"key": "ema_9_21", "reset": "yes"}).status_code == 400             # only a real true resets


def test_web_the_spec_covers_every_strategy_and_the_basic_and_free_see_no_numbers():
    cl = client("m@x.com", "max")
    got = cl.get("/api/strategies").get_json()
    assert len(got["items"]) == 63 and all(it["params"] for it in got["items"])
    for it in got["items"]:
        for p in it["params"]:
            assert set(p) == {"name", "label", "default", "min", "max", "kind"} and p["min"] < p["max"]
    b = client("b@x.com", "basic").get("/api/strategies").get_json()
    assert b["mine"] == {}


def test_the_numbers_of_a_person_who_moved_down_are_hidden_but_kept():
    cl = client("m@x.com", "max")
    uid = users.user_by_email("m@x.com")["id"]
    cl.post("/api/strategies", json={"key": "ema_9_21", "params": {"fast": 5}})
    users.set_plan(uid, "basic")
    assert cl.get("/api/strategies").get_json()["mine"] == {}
    users.set_plan(uid, "max")
    assert cl.get("/api/strategies").get_json()["mine"] == {"ema_9_21": {"fast": 5, "slow": 21}}


def test_the_settings_share_the_same_slow_down_as_the_switches():
    cl = client("m@x.com", "max")
    codes = [cl.post("/api/strategies", json={"key": "ema_9_21", "params": {"fast": 5 + k % 2}}).status_code for k in range(70)]
    assert codes[:60] == [200] * 60 and 429 in codes[60:]
