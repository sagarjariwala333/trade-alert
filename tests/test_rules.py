"""A person's own rules: this and that signal close together, checked at each candle close, small alert, list of hits."""
import json
import time

import pytest
from fakes import FakeNet, new_device, decrypt_push
import dbq
from app import combos, config, notify, plans, rules, users, web, runner as RN
from test_live import db, mk, FR, client      # noqa: F401  (db is the autouse fixture)

CT = 1_800_000_000_000


def parts(*specs):
    return [{"family": f, "bias": b, "word": w} for f, b, w in specs]


GOOD = {"name": "Dip buy", "window": 3, "parts": parts(("Indicators", "bullish", "oversold"), ("Candlestick", "bullish", ""))}


def recent(*per_candle):
    """recent[k] = signals k candles back, as the runner makes them: [[family, name, bias], ...]."""
    out = [[list(s) for s in c] for c in per_candle]
    return out + [[] for _ in range(combos.RECENT + 1 - len(out))]


RSI = ("Indicators", "RSI leaves oversold (30)", "bullish")
HAMMER = ("Candlestick", "Hammer", "bullish")


def person(email="a@x.com", plan="max", rule=True, pairs=("BTCUSDT",), tfs=("1h",)):
    u = mk(email, plan)
    users.save_prefs(u["id"], list(pairs), list(tfs), True, True)
    priv, sub, auth = new_device()
    users.add_push(u["id"], f"https://push.example/{email}", sub["p256dh"], sub["auth"])
    users.link_telegram(users.new_tg_token(u["id"]), 100)
    if rule:
        rules.create(u, GOOD)
    return users.get_user(u["id"]), priv, auth


# ---------------------------------------------------------------- making a rule
def test_a_rule_is_made_and_listed():
    u = mk()
    r = rules.create(u, GOOD)
    assert r == {"id": r["id"], "name": "Dip buy", "parts": GOOD["parts"], "window": 3, "enabled": True}
    assert rules.mine(u["id"]) == [r] and rules.limit(u) == 5


def test_text_in_the_name_is_made_safe():
    u = mk()
    r = rules.create(u, dict(GOOD, name="  <b>My</b>\x00 rule\n" + "x" * 80))
    assert "<" not in r["name"] and "\x00" not in r["name"] and "\n" not in r["name"] and len(r["name"]) <= 40 and r["name"].startswith("My rule")


@pytest.mark.parametrize("change", [
    {"name": ""}, {"name": "  "}, {"name": None}, {"name": 5}, {"window": 0}, {"window": 6}, {"window": "3"}, {"window": True}, {"window": 2.5}, {"window": None},
    {"parts": None}, {"parts": []}, {"parts": parts(("Indicators", "bullish", ""))}, {"parts": "x"}, {"parts": parts(*[("Indicators", "bullish", "")] * 4)},
    {"parts": [1, 2]},
    {"parts": parts(("Nope", "bullish", ""), ("Candlestick", "bullish", ""))},
    {"parts": parts(("Combos", "bullish", ""), ("Candlestick", "bullish", ""))},
    {"parts": parts(("Indicators", "up", ""), ("Candlestick", "bullish", ""))},
    {"parts": parts(("Indicators", "bullish", "<b>"), ("Candlestick", "bullish", ""))},
    {"parts": parts(("Indicators", "bullish", "x" * 61), ("Candlestick", "bullish", ""))},
    {"parts": [{"family": "Indicators", "bias": "bullish", "word": 5}, {"family": "Candlestick", "bias": "bullish", "word": ""}]},
    {"parts": parts(("Any", "any", ""), ("Candlestick", "bullish", ""))},
    {"parts": parts(("Any", "any", "   "), ("Candlestick", "bullish", ""))},
])
def test_bad_rules_are_refused(change):
    u = mk()
    with pytest.raises(ValueError):
        rules.create(u, dict(GOOD, **change))
    assert rules.mine(u["id"]) == []


def test_a_rule_without_a_name_or_window_or_parts_is_refused():
    u = mk()
    for key in ("name", "window", "parts"):
        with pytest.raises(ValueError):
            rules.create(u, {k: v for k, v in GOOD.items() if k != key})


def test_any_family_or_any_direction_is_fine_if_something_else_is_asked():
    u = mk()
    rules.create(u, dict(GOOD, parts=parts(("Any", "bullish", ""), ("Candlestick", "any", ""))))
    rules.create(u, dict(GOOD, parts=parts(("Any", "any", "hammer"), ("Any", "any", "doji"), ("Indicators", "any", ""))))
    assert len(rules.mine(u["id"])) == 2


def test_only_so_many_rules(monkeypatch):
    monkeypatch.setitem(plans.PLANS["max"], "custom_rules", 2)
    u = mk()
    rules.create(u, GOOD)
    rules.create(u, GOOD)
    with pytest.raises(ValueError):
        rules.create(u, GOOD)
    other = mk("b@x.com")
    rules.create(other, GOOD)                                                        # the limit is per person
    assert len(rules.mine(u["id"])) == 2 and len(rules.mine(other["id"])) == 1


def test_free_has_no_rules():
    u = mk("f@x.com", "free")
    assert rules.limit(u) == 0
    with pytest.raises(ValueError):
        rules.create(u, GOOD)


def test_the_word_may_have_the_usual_signs():
    u = mk()
    for w in ("RSI leaves oversold (30)", "Fib 38.2%", "Golden Cross (EMA 50/200)", "5-0", "Head & Shoulders", "Bullish Cypher", "Stochastic Bullish Cross (oversold)"):
        rules.create(u, dict(GOOD, parts=parts(("Any", "any", w), ("Candlestick", "bullish", ""))))
        rules.delete(u, rules.mine(u["id"])[-1]["id"])


# ---------------------------------------------------------------- switch off, delete, other people's rules
def test_switch_off_on_and_delete():
    u, o = mk(), mk("b@x.com")
    r = rules.create(u, GOOD)
    rules.set_enabled(u, r["id"], False)
    assert rules.mine(u["id"])[0]["enabled"] is False and rules.fired(u["id"], recent([RSI], [HAMMER])) == []
    rules.set_enabled(u, r["id"], True)
    assert [x["name"] for x, _ in rules.fired(u["id"], recent([HAMMER], [RSI]))] == ["Dip buy"]
    for bad in (("x", True), (r["id"], 1), (r["id"], None), (True, True), (999, True)):
        with pytest.raises(ValueError):
            rules.set_enabled(u, *bad)
    with pytest.raises(ValueError):
        rules.set_enabled(o, r["id"], False)                                     # not their rule
    with pytest.raises(ValueError):
        rules.delete(o, r["id"])
    for bad in ("x", True, None, 999):
        with pytest.raises(ValueError):
            rules.delete(u, bad)
    rules.delete(u, r["id"])
    assert rules.mine(u["id"]) == []


# ---------------------------------------------------------------- when it fires
def test_it_fires_on_the_candle_that_completes_it_with_the_names_that_matched():
    u = mk()
    rules.create(u, GOOD)
    got = rules.fired(u["id"], recent([HAMMER], [], [RSI]))
    assert [(r["name"], d) for r, d in got] == [("Dip buy", "RSI leaves oversold (30) + Hammer")]
    assert rules.fired(u["id"], recent([HAMMER])) == [] and rules.fired(u["id"], recent([RSI])) == []
    assert rules.fired(u["id"], recent([HAMMER], [], [], [RSI])) == []                  # too far apart for a window of 3


def test_it_does_not_fire_again_while_it_stays_true():
    u = mk()
    rules.create(u, GOOD)
    assert rules.fired(u["id"], recent([], [HAMMER], [RSI]))  == []                    # it completed one candle ago: already told then
    assert rules.fired(u["id"], recent([HAMMER], [RSI]))


def test_the_window_is_the_one_the_person_chose():
    u = mk()
    rules.create(u, dict(GOOD, window=5))
    assert rules.fired(u["id"], recent([HAMMER], [], [], [], [RSI]))
    rules.create(mk("b@x.com"), dict(GOOD, window=1))
    b = users.user_by_email("b@x.com")
    assert rules.fired(b["id"], recent([HAMMER], [RSI])) == [] and rules.fired(b["id"], recent([HAMMER, RSI]))


def test_direction_and_family_and_word_all_count():
    u = mk()
    rules.create(u, GOOD)
    wrong_dir = ("Indicators", "RSI leaves overbought (70)", "bearish")
    assert rules.fired(u["id"], recent([HAMMER], [wrong_dir])) == []
    assert rules.fired(u["id"], recent([HAMMER], [("Indicators", "MACD Bullish Cross", "bullish")])) == []        # right family, wrong word
    assert rules.fired(u["id"], recent([HAMMER], [("Chart Pattern", "oversold thing", "bullish")])) == []        # right word, wrong family
    assert rules.fired(u["id"], recent([("Candlestick", "Doji", "neutral")], [RSI])) == []                       # wrong direction on the second part


def test_a_rule_with_three_parts():
    u = mk()
    rules.create(u, dict(GOOD, parts=parts(("Indicators", "bullish", "oversold"), ("Candlestick", "bullish", ""), ("SMC", "bullish", ""))))
    ob = ("SMC", "Bullish Order Block retest", "bullish")
    assert rules.fired(u["id"], recent([ob], [HAMMER], [RSI]))
    assert rules.fired(u["id"], recent([HAMMER], [RSI])) == []


def test_two_parts_asking_the_same_thing_need_two_signals():
    u = mk()
    rules.create(u, dict(GOOD, parts=parts(("Candlestick", "bullish", ""), ("Candlestick", "bullish", ""))))
    assert rules.fired(u["id"], recent([HAMMER])) == []
    assert rules.fired(u["id"], recent([HAMMER, ("Candlestick", "Engulfing", "bullish")]))


def test_odd_recent_lists_never_crash():
    u = mk()
    rules.create(u, GOOD)
    for bad in (None, [], [[]], "x", [None, None], [[["a"]]], 5, [[1, 2, 3]]):
        assert rules.fired(u["id"], bad) == []


# ---------------------------------------------------------------- hits are kept once
def test_a_hit_is_kept_once_per_rule_and_close():
    u = mk()
    r = rules.create(u, GOOD)
    assert rules.record_hit(u["id"], r["id"], "BTCUSDT", "1h", CT, "a + b") is True
    assert rules.record_hit(u["id"], r["id"], "BTCUSDT", "1h", CT, "a + b") is False
    assert rules.record_hit(u["id"], r["id"], "ETHUSDT", "1h", CT, "a + b") is True
    assert rules.record_hit(u["id"], r["id"], "BTCUSDT", "4h", CT, "a + b") is True
    assert rules.record_hit(u["id"], r["id"], "BTCUSDT", "1h", CT + 1, "a + b") is True
    assert len(rules.hits(u["id"])) == 4


def test_only_the_newest_hits_are_kept(monkeypatch):
    u = mk()
    r = rules.create(u, GOOD)
    for k in range(rules.KEEP_HITS + 20):
        rules.record_hit(u["id"], r["id"], "BTCUSDT", "1h", CT + k, f"d{k}", now=1000 + k)
    assert dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM rule_hits").fetchone()[0]) == rules.KEEP_HITS
    shown = rules.hits(u["id"])
    assert len(shown) == rules.SHOW_HITS and shown[0]["detail"] == f"d{rules.KEEP_HITS + 19}" and shown[0]["name"] == "Dip buy"


def test_one_persons_hits_do_not_push_out_anothers():
    a, b = mk(), mk("b@x.com")
    ra, rb = rules.create(a, GOOD), rules.create(b, GOOD)
    for k in range(rules.KEEP_HITS + 5):
        rules.record_hit(a["id"], ra["id"], "BTCUSDT", "1h", CT + k, "x", now=1000 + k)
    rules.record_hit(b["id"], rb["id"], "BTCUSDT", "1h", CT, "mine", now=5)
    assert len(rules.hits(b["id"])) == 1


# ---------------------------------------------------------------- the alert
def test_the_person_is_told_once_per_close():
    u, priv, auth = person()
    push, tg = FakeNet(), FakeNet()
    assert notify.rules_dispatch(recent([HAMMER], [RSI]), "BTCUSDT", "1h", CT, push, tg) == 1
    m = json.loads(decrypt_push(push.posts[0]["data"], priv, auth))
    rid = rules.mine(u["id"])[0]["id"]
    assert m == {"title": "My rule: Dip buy", "body": "BTCUSDT 1h: RSI leaves oversold (30) + Hammer", "tag": f"rule-{rid}-BTCUSDT-1h", "url": "/?tab=rules"}
    assert tg.posts[0]["json"]["text"] == f"My rule: Dip buy\nBTCUSDT 1h: RSI leaves oversold (30) + Hammer\n{config.NOTICE}"
    assert notify.rules_dispatch(recent([HAMMER], [RSI]), "BTCUSDT", "1h", CT, push, tg) == 0       # the same close again
    assert len(push.posts) == 1 and rules.hits(u["id"])[0]["detail"] == "RSI leaves oversold (30) + Hammer"
    assert notify.rules_dispatch(recent([HAMMER], [RSI]), "BTCUSDT", "1h", CT + 3600_000, push, tg) == 1  # the next close can


def test_only_people_who_watch_that_pair_and_timeframe_and_have_rules():
    person("a@x.com", pairs=("BTCUSDT",), tfs=("1h",))
    person("b@x.com", pairs=("ETHUSDT",), tfs=("1h",))
    person("c@x.com", pairs=("BTCUSDT",), tfs=("4h",))
    person("d@x.com", rule=False)
    push = FakeNet()
    assert notify.rules_dispatch(recent([HAMMER], [RSI]), "BTCUSDT", "1h", CT, push, FakeNet()) == 1
    assert [p["url"] for p in push.posts] == ["https://push.example/a@x.com"]


def test_a_switched_off_rule_and_a_plan_without_rules_say_nothing(monkeypatch):
    u, *_ = person()
    rules.set_enabled(u, rules.mine(u["id"])[0]["id"], False)
    assert notify.rules_dispatch(recent([HAMMER], [RSI]), "BTCUSDT", "1h", CT, FakeNet(), FakeNet()) == 0
    rules.set_enabled(u, rules.mine(u["id"])[0]["id"], True)
    monkeypatch.setitem(plans.PLANS["max"], "custom_rules", 0)
    assert notify.rules_dispatch(recent([HAMMER], [RSI]), "BTCUSDT", "1h", CT, FakeNet(), FakeNet()) == 0
    assert rules.hits(u["id"]) == []


def test_two_rules_that_fire_together_give_two_alerts():
    u, *_ = person()
    rules.create(u, dict(GOOD, name="Second", parts=parts(("Any", "bullish", "hammer"), ("Any", "bullish", "oversold"))))
    push = FakeNet()
    assert notify.rules_dispatch(recent([HAMMER], [RSI]), "BTCUSDT", "1h", CT, push, FakeNet()) == 2
    assert len({p["data"] for p in push.posts}) == 2


def test_a_hit_is_kept_even_if_nobody_could_be_reached():
    u, *_ = person()
    users.save_prefs(u["id"], ["BTCUSDT"], ["1h"], False, False)
    assert notify.rules_dispatch(recent([HAMMER], [RSI]), "BTCUSDT", "1h", CT, FakeNet(), FakeNet()) == 0
    assert len(rules.hits(u["id"])) == 1


def test_one_failing_person_does_not_stop_the_rest(monkeypatch):
    person("a@x.com")
    person("b@x.com")
    real = rules.fired
    calls = []

    def boom(uid, rec):
        calls.append(uid)
        if len(calls) == 1:
            raise OSError("x")
        return real(uid, rec)
    monkeypatch.setattr(rules, "fired", boom)
    assert notify.rules_dispatch(recent([HAMMER], [RSI]), "BTCUSDT", "1h", CT, FakeNet(), FakeNet()) == 1 and len(calls) == 2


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


def test_process_keeps_the_signals_of_the_last_candles_out_of_the_saved_analysis_and_tells_the_rules(monkeypatch):
    u, priv, auth = person()
    told = []
    monkeypatch.setattr(notify, "rules_dispatch", lambda rec, s, t, c, *a: told.append((rec, s, t, c)))
    rec = recent([HAMMER], [RSI])
    out = run_process(monkeypatch, {"symbol": "BTCUSDT", "tf": "1h", "close_t": CT, "close_label": "x", "status": "no_pattern", "patterns": [], "recent": rec})
    assert "recent" not in out and "recent" not in RN.latest("BTCUSDT", "1h") and told == [(rec, "BTCUSDT", "1h", CT)]
    assert RN.get_analysis("BTCUSDT", "1h", CT)["status"] == "no_pattern"                 # the rules ran although nothing was found by count-once


def test_a_rule_problem_never_loses_the_analysis_or_the_normal_alert(monkeypatch):
    sent = []

    def boom(*a, **k):
        raise RuntimeError("rules down")
    monkeypatch.setattr(notify, "rules_dispatch", boom)
    import app.runner as R
    rn = RN.Runner(notifier=lambda p: sent.append(p))
    rn.retries, rn.retry_sleep = 1, 0
    pat = {"family": "F", "scale": "candle", "name": "Doji", "bias": "neutral", "detail": "", "target": None, "past": {"n": 0}, "web": {"status": "off"}}
    monkeypatch.setattr(R, "analyse", lambda *a, **k: {"symbol": "BTCUSDT", "tf": "1h", "close_t": CT, "close_label": "x", "status": "ok", "patterns": [pat], "recent": recent([HAMMER])})
    monkeypatch.setattr(R.data, "sync", lambda *a, **k: 0)
    monkeypatch.setattr(R.stats, "update", lambda *a, **k: 0)

    class C:
        t = [CT - 3600_000]
        def __len__(self): return 1
    monkeypatch.setattr(R.data, "load", lambda *a, **k: C())
    rn.process("BTCUSDT", "1h", CT)
    assert len(sent) == 1 and RN.latest("BTCUSDT", "1h")["status"] == "ok"


def test_an_error_payload_has_no_rules_run(monkeypatch):
    told = []
    monkeypatch.setattr(notify, "rules_dispatch", lambda *a, **k: told.append(1))
    run_process(monkeypatch, {"symbol": "BTCUSDT", "tf": "1h", "close_t": CT, "close_label": "x", "status": "error", "message": "m", "patterns": []})
    assert told == []


# ---------------------------------------------------------------- the web
def test_web_make_list_switch_delete():
    cl = client()
    j = cl.get("/api/rules").get_json()
    assert j["rules"] == [] and j["hits"] == [] and j["max"] == 5 and j["window_max"] == 5 and j["parts"] == [2, 3]
    assert "Indicators" in j["families"] and "Combos" not in j["families"] and "Any" not in j["families"]
    r = cl.post("/api/rules", json=GOOD)
    assert r.status_code == 200 and r.get_json()["rules"][0]["name"] == "Dip buy"
    rid = r.get_json()["rules"][0]["id"]
    off = cl.post("/api/rules/toggle", json={"id": rid, "enabled": False}).get_json()
    assert off["rules"][0]["enabled"] is False
    assert cl.post("/api/rules/delete", json={"id": rid}).get_json()["rules"] == []
    assert cl.post("/api/rules", json=dict(GOOD, window=9)).status_code == 400
    assert cl.post("/api/rules/toggle", json={"id": 999, "enabled": True}).status_code == 400
    assert cl.post("/api/rules/delete", json={"id": 999}).status_code == 400
    assert cl.get("/api/me").get_json()["plan"]["custom_rules"] == 5


def test_web_hits_are_listed():
    cl = client()
    u = users.user_by_email("w@x.com")
    rid = cl.post("/api/rules", json=GOOD).get_json()["rules"][0]["id"]
    rules.record_hit(u["id"], rid, "BTCUSDT", "1h", CT, "RSI leaves oversold (30) + Hammer")
    assert cl.get("/api/rules").get_json()["hits"] == [{"rule_id": rid, "name": "Dip buy", "symbol": "BTCUSDT", "tf": "1h", "close_t": CT,
                                                        "detail": "RSI leaves oversold (30) + Hammer"}]


def test_web_one_person_cannot_touch_anothers_rule():
    a, b = client("a@x.com"), client("b@x.com")
    rid = a.post("/api/rules", json=GOOD).get_json()["rules"][0]["id"]
    assert b.post("/api/rules/toggle", json={"id": rid, "enabled": False}).status_code == 400
    assert b.post("/api/rules/delete", json={"id": rid}).status_code == 400
    assert b.get("/api/rules").get_json()["rules"] == []
    assert a.get("/api/rules").get_json()["rules"][0]["enabled"] is True


def test_web_free_has_no_rules():
    f = client("f@x.com", "free")
    assert f.get("/api/rules").status_code == 403
    assert f.post("/api/rules", json=GOOD).status_code == 400
    assert f.get("/api/me").get_json()["plan"]["custom_rules"] == 0


def test_web_login_notice_and_odd_bodies():
    anon = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    assert anon.get("/api/rules").status_code == 401
    for path in ("/api/rules", "/api/rules/toggle", "/api/rules/delete"):
        assert anon.post(path, json={}).status_code == 401
    cl = client()
    for body in ([1, 2], "x", 5):
        for path in ("/api/rules", "/api/rules/toggle", "/api/rules/delete"):
            assert cl.post(path, json=body).status_code == 400, (path, body)
    with cl.session_transaction() as s:
        s["ack_at"] = time.time() - 5 * 3600
    assert cl.get("/api/rules").status_code == 403 and cl.post("/api/rules", json=GOOD).status_code == 403


def test_web_too_many_changes_in_a_minute():
    cl = client()
    codes = [cl.post("/api/rules", json=dict(GOOD, window=9)).status_code for _ in range(32)]
    assert codes[:30] == [400] * 30 and codes[30] == 429


def test_deleting_the_account_removes_rules_and_hits():
    cl = client("d@x.com")
    u = users.user_by_email("d@x.com")
    rid = cl.post("/api/rules", json=GOOD).get_json()["rules"][0]["id"]
    rules.record_hit(u["id"], rid, "BTCUSDT", "1h", CT, "x")
    assert cl.post("/api/account/delete", json={"password": "password1"}).status_code == 200
    for table in ("user_rules", "rule_hits"):
        assert dbq.run(lambda c: c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]) == 0


def test_deleting_a_rule_removes_its_hits():
    u = mk()
    r = rules.create(u, GOOD)
    rules.record_hit(u["id"], r["id"], "BTCUSDT", "1h", CT, "x")
    rules.delete(u, r["id"])
    assert rules.hits(u["id"]) == [] and dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM rule_hits").fetchone()[0]) == 0


def test_any_direction_matches_signals_of_every_direction():
    u = mk()
    rules.create(u, dict(GOOD, parts=parts(("Any", "any", "doji"), ("Any", "any", "rsi"))))
    doji = ("Candlestick", "Doji", "neutral")
    assert [d for _, d in rules.fired(u["id"], recent([doji], [RSI]))] == ["Doji + RSI leaves oversold (30)"]
    assert rules.fired(u["id"], recent([doji], [("Indicators", "RSI leaves overbought (70)", "bearish")]))
