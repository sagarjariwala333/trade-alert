"""Over the web: the notice at every login and every 4 hours, the Free Pack, signals, ads, languages."""
import json
import os
import shutil
import sqlite3
import time

import pytest
from helpers import *
from fakes import FakeNet
import dbq
from app import config, i18n, users, web
from app import runner as RN


class FakeRunner:
    def __init__(self):
        self.status = {}
        self.boots = 0

    def bootstrap_all(self):
        self.boots += 1


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "g.db"))
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT"])
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    monkeypatch.setattr(config, "VAPID_SUBJECT", "mailto:owner@example.com")
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", "")
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", "")
    monkeypatch.setattr(config, "DEFAULT_PLAN", "free")
    monkeypatch.setattr(config, "AD_SECONDS", 15)
    monkeypatch.setattr(config, "ACK_HOURS", 4.0)
    monkeypatch.setattr(users, "_DUMMY_HASH", None)
    return web.create_app(FakeRunner(), FakeNet(), FakeNet())


def signup(cl, email="f@x.com", pw="password1"):
    return cl.post("/api/signup", json={"email": email, "password": pw, "accept": True})


def login(cl, email="f@x.com", pw="password1"):
    return cl.post("/api/login", json={"email": email, "password": pw})


def set_ack_age(cl, seconds):
    with cl.session_transaction() as s:
        s["ack_at"] = time.time() - seconds


def uid(email="f@x.com"):
    return users.user_by_email(email)["id"]


def acks(email="f@x.com"):
    return [a["kind"] for a in users.acks(uid(email))]


def save(close_t, pats, tf="1h", sym="BTCUSDT", status="ok"):
    RN.save_analysis(sym, tf, close_t, {"symbol": sym, "tf": tf, "close_t": close_t, "close_label": f"L{close_t}",
                                        "next_close_label": "N", "price": 123.4, "status": status, "patterns": pats})


def pat(name, family):
    return {"name": name, "family": family, "bias": "bullish", "detail": "d", "target": None,
            "past": {"n": 40, "up": 55.0, "down": 20.0, "sideways": 25.0, "few": False, "candles": 3000, "counts": {}},
            "web": {"status": "off"}}


DIV = pat("Bullish RSI Divergence", "Indicators")
GART = pat("Bullish Gartley", "Harmonic")
HAM = pat("Hammer", "Candlestick")
DATA = (("get", "/api/latest"), ("get", "/api/history?symbol=BTCUSDT"), ("post", "/api/ad/start"), ("post", "/api/ad/complete"))


def call(cl, method, path, **kw):
    return cl.post(path, json=kw) if method == "post" else cl.get(path)


# ---------------------------------------------------------------- the notice: signup, login, every 4 hours
def test_signup_counts_as_accepted_and_is_recorded(env):
    cl = env.test_client()
    assert signup(cl).status_code == 200
    me = cl.get("/api/me").get_json()
    assert me["ack"]["needed"] is False and 4 * 3600 - 60 < me["ack"]["seconds_left"] <= 4 * 3600
    assert acks() == ["signup"]
    assert cl.get("/api/latest").status_code == 200


def test_signup_without_accepting_creates_nothing(env):
    cl = env.test_client()
    assert cl.post("/api/signup", json={"email": "n@x.com", "password": "password1", "accept": False}).status_code == 400
    assert cl.post("/api/signup", json={"email": "n@x.com", "password": "password1", "accept": "yes"}).status_code == 400
    assert cl.post("/api/signup", json={"email": "n@x.com", "password": "password1"}).status_code == 400
    assert users.user_by_email("n@x.com") is None


def test_every_login_asks_again(env):
    cl = env.test_client()
    signup(cl)
    cl.post("/api/logout", json={})
    assert login(cl).status_code == 200
    me = cl.get("/api/me").get_json()
    assert me["ack"] == {"needed": True, "seconds_left": 0}
    for method, path in DATA:
        r = call(cl, method, path)
        assert r.status_code == 403 and r.get_json()["ack_needed"] is True, path
    r = cl.post("/api/ack", json={})
    assert r.status_code == 200 and r.get_json()["needed"] is False
    assert cl.get("/api/latest").status_code == 200 and cl.get("/api/history?symbol=BTCUSDT").status_code == 200
    assert acks() == ["signup", "login"]


def test_the_notice_comes_back_after_4_hours_even_if_the_app_stays_open(env):
    cl = env.test_client()
    signup(cl)
    set_ack_age(cl, 3 * 3600 + 59 * 60)
    assert cl.get("/api/latest").status_code == 200
    left = cl.get("/api/me").get_json()["ack"]["seconds_left"]
    assert 0 < left <= 60
    set_ack_age(cl, 4 * 3600 + 5)
    assert cl.get("/api/me").get_json()["ack"]["needed"] is True
    assert cl.get("/api/latest").status_code == 403
    assert cl.post("/api/ack", json={}).status_code == 200
    assert cl.get("/api/latest").status_code == 200
    assert acks() == ["signup", "periodic"]


def test_hours_are_taken_from_the_setting(env, monkeypatch):
    cl = env.test_client()
    signup(cl)
    monkeypatch.setattr(config, "ACK_HOURS", 1.0)
    set_ack_age(cl, 90 * 60)
    assert cl.get("/api/latest").status_code == 403
    set_ack_age(cl, 30 * 60)
    assert cl.get("/api/latest").status_code == 200
    monkeypatch.setattr(config, "ACK_HOURS", 0)
    assert cl.get("/api/latest").status_code == 403


def test_a_wrong_or_future_time_does_not_count(env):
    cl = env.test_client()
    signup(cl)
    for bad in (time.time() + 10 * 3600, "now", None, True, [1], {"a": 1}, -1):
        with cl.session_transaction() as s:
            s["ack_at"] = bad
        assert cl.get("/api/latest").status_code == 403, bad
    cl.post("/api/ack", json={})
    assert cl.get("/api/latest").status_code == 200


def test_the_cookie_cannot_be_edited_to_skip_the_notice(env):
    cl = env.test_client()
    signup(cl)
    cl.post("/api/logout", json={})
    login(cl)
    cookie = cl.get_cookie("ta_session")
    assert cookie is not None
    forged = cookie.value[:-3] + ("AAA" if not cookie.value.endswith("AAA") else "BBB")
    other = env.test_client()
    other.set_cookie("ta_session", forged)
    assert other.get("/api/latest").status_code == 401


def test_two_devices_are_asked_separately(env):
    a, b = env.test_client(), env.test_client()
    signup(a)
    login(b)
    assert a.get("/api/latest").status_code == 200
    assert b.get("/api/latest").status_code == 403
    b.post("/api/ack", json={})
    assert b.get("/api/latest").status_code == 200
    login(b)                                                                  # a new login on b
    assert a.get("/api/latest").status_code == 200                            # does not disturb a
    assert b.get("/api/latest").status_code == 403


def test_the_ack_button_needs_a_login(env):
    assert env.test_client().post("/api/ack", json={}).status_code == 401


def test_pages_about_the_account_still_work_without_the_notice(env):
    cl = env.test_client()
    signup(cl)
    cl.post("/api/logout", json={})
    login(cl)
    assert cl.get("/api/me").status_code == 200
    assert cl.post("/api/prefs", json={"pairs": ["BTCUSDT"], "tfs": ["1h"]}).status_code == 200
    assert cl.post("/api/signals", json={"choose": []}).status_code == 200
    assert cl.post("/api/logout", json={}).status_code == 200


def test_the_notice_text_is_in_the_language_file_and_is_what_was_agreed():
    en = i18n.load("en")
    ideas = ("Anything you send us (requests, ideas, strategies, images) is shared by you freely. It becomes open to everyone "
             "on our team to use. You keep no ownership or rights over it, and we owe you nothing for it.")
    assert en["ack.text"] == ("This is for information only. We will never be responsible for your actions, "
                              "or for the results and outcome of using this information. " + ideas)
    assert en["auth.accept"].endswith(ideas) and en["terms.c4"].endswith(ideas)
    assert en["ack.button"] == "I understand and accept"
    assert "never be responsible" in en["auth.accept"] and "information only" in en["auth.accept"]


def test_each_acceptance_keeps_the_text_version(env, monkeypatch):
    monkeypatch.setattr(config, "ACK_VERSION", "7")
    cl = env.test_client()
    signup(cl)
    cl.post("/api/ack", json={})
    assert {a["version"] for a in users.acks(uid())} == {"7"}


# ---------------------------------------------------------------- Free Pack over the web
def test_free_account_shape(env):
    cl = env.test_client()
    signup(cl)
    me = cl.get("/api/me").get_json()
    assert me["tfs"] == ["1h"] and me["plan"]["name"] == "free" and me["plan"]["label"] == "Free Pack" and me["plan"]["ads"] is True
    assert me["plan"]["max_tf"] == "1h" and me["plan"]["history_items"] == 2
    sg = me["plan"]["signals"]
    assert sg["fixed"] == ["Divergence"] and sg["slots"] == 1 and sg["chosen"] == [] and "Harmonic" in sg["choosable"]
    assert "Divergence" not in sg["choosable"]
    assert me["config"]["timeframes"] == ["1m", "3m", "5m", "15m", "30m", "1h"]
    assert cl.get("/api/public").get_json()["languages"] == [{"code": "en", "name": "English"}]


def test_max_account_shape(env, monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_PLAN", "max")
    cl = env.test_client()
    signup(cl)
    me = cl.get("/api/me").get_json()
    assert me["plan"]["signals"] is None and me["plan"]["ads"] is False and me["plan"]["max_tf"] is None
    assert me["config"]["timeframes"] == list(config.ALLOWED_TIMEFRAMES)


def test_free_cannot_pick_a_big_timeframe(env):
    cl = env.test_client()
    signup(cl)
    r = cl.post("/api/prefs", json={"pairs": ["BTCUSDT"], "tfs": ["4h"]})
    assert r.status_code == 400 and "Free Pack" in r.get_json()["error"]
    assert cl.post("/api/prefs", json={"pairs": ["BTCUSDT"], "tfs": ["15m", "1h"]}).status_code == 200
    assert cl.get("/api/me").get_json()["tfs"] == ["15m", "1h"]


def test_picking_a_signal(env):
    cl = env.test_client()
    signup(cl)
    assert cl.post("/api/signals", json={"choose": ["Harmonic"]}).status_code == 200
    assert cl.get("/api/me").get_json()["plan"]["signals"]["chosen"] == ["Harmonic"]
    for bad in ({"choose": ["Harmonic", "Candlestick"]}, {"choose": ["Nope"]}, {"choose": "Harmonic"}, {"choose": None}, {}):
        assert cl.post("/api/signals", json=bad).status_code == 400, bad
    assert cl.get("/api/me").get_json()["plan"]["signals"]["chosen"] == ["Harmonic"]
    assert env.test_client().post("/api/signals", json={"choose": []}).status_code == 401


def test_signals_on_a_plan_without_a_choice(env, monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_PLAN", "max")
    cl = env.test_client()
    signup(cl)
    assert cl.post("/api/signals", json={"choose": ["Harmonic"]}).status_code == 400


def test_switching_the_pick_never_brings_the_past_back(env):
    cl = env.test_client()
    signup(cl)
    save(1_000, [GART])
    assert cl.post("/api/signals", json={"choose": ["Harmonic"]}).status_code == 200      # picked now, long after close 1000
    item = cl.get("/api/latest").get_json()["items"]["BTCUSDT"]["1h"]
    assert item["status"] == "no_pattern"                                                  # the old Harmonic is not shown
    after_pick = int(time.time() * 1000)                                                   # a close that comes after the pick
    save(after_pick, [GART])
    assert cl.get("/api/latest").get_json()["items"]["BTCUSDT"]["1h"]["status"] == "locked"
    time.sleep(0.05)
    cl.post("/api/signals", json={"choose": ["Candlestick"]})
    time.sleep(0.05)
    cl.post("/api/signals", json={"choose": ["Harmonic"]})                                 # toggled away and back
    assert cl.get("/api/latest").get_json()["items"]["BTCUSDT"]["1h"]["status"] == "no_pattern"   # it is "past" now


# ---------------------------------------------------------------- ads over the web
def watch(cl, close_t, tf="1h", sym="BTCUSDT"):
    r = cl.post("/api/ad/start", json={"symbol": sym, "tf": tf, "close_t": close_t})
    return r, (r.get_json() or {}).get("token")


def test_a_signal_is_locked_until_the_ad_is_watched(env, monkeypatch):
    cl = env.test_client()
    signup(cl)
    save(6000, [DIV, HAM])
    item = cl.get("/api/latest").get_json()["items"]["BTCUSDT"]["1h"]
    assert item["status"] == "locked" and item["patterns"] == [] and item["close_t"] == 6000
    raw = cl.get("/api/latest").get_data(as_text=True)
    for secret in ("Divergence", "RSI", "Hammer", "123.4", "Candlestick", "Indicators"):
        assert secret not in raw, secret
    r, token = watch(cl, 6000)
    assert r.status_code == 200 and r.get_json()["seconds"] == 15 and token
    early = cl.post("/api/ad/complete", json={"token": token})
    assert early.status_code == 400 and "not finished" in early.get_json()["error"]
    assert cl.get("/api/latest").get_json()["items"]["BTCUSDT"]["1h"]["status"] == "locked"
    # fast forward: the ad was started 20 seconds ago
    con = dbq.connect()
    con.execute("UPDATE ad_sessions SET started = started - 20")
    con.commit(); con.close()
    assert cl.post("/api/ad/complete", json={"token": token}).status_code == 200
    item = cl.get("/api/latest").get_json()["items"]["BTCUSDT"]["1h"]
    assert item["status"] == "ok" and [p["name"] for p in item["patterns"]] == ["Bullish RSI Divergence"]   # Hammer was never theirs
    assert cl.post("/api/ad/complete", json={"token": token}).status_code == 400                           # an ad opens one result once


def test_zero_second_ads_open_at_once(env, monkeypatch):
    monkeypatch.setattr(config, "AD_SECONDS", 0)
    cl = env.test_client()
    signup(cl)
    save(6000, [DIV])
    r, token = watch(cl, 6000)
    assert cl.post("/api/ad/complete", json={"token": token}).status_code == 200
    assert cl.get("/api/latest").get_json()["items"]["BTCUSDT"]["1h"]["status"] == "ok"


def test_what_was_opened_stays_open_after_a_new_login(env, monkeypatch):
    monkeypatch.setattr(config, "AD_SECONDS", 0)
    cl = env.test_client()
    signup(cl)
    save(6000, [DIV])
    _, token = watch(cl, 6000)
    cl.post("/api/ad/complete", json={"token": token})
    cl.post("/api/logout", json={})
    login(cl); cl.post("/api/ack", json={})
    assert cl.get("/api/latest").get_json()["items"]["BTCUSDT"]["1h"]["status"] == "ok"


def test_ads_are_refused_for_what_is_not_theirs(env, monkeypatch):
    monkeypatch.setattr(config, "AD_SECONDS", 0)
    cl = env.test_client()
    signup(cl)
    save(6000, [HAM])                                                  # not one of their signals
    save(7000, [DIV], tf="4h")                                         # a timeframe they do not watch
    save(8000, [DIV], sym="ETHUSDT")                                   # a pair they do not watch
    save(9000, [DIV])
    for body in ({"symbol": "BTCUSDT", "tf": "1h", "close_t": 6000}, {"symbol": "BTCUSDT", "tf": "4h", "close_t": 7000},
                 {"symbol": "ETHUSDT", "tf": "1h", "close_t": 8000}, {"symbol": "BTCUSDT", "tf": "1h", "close_t": 12345},
                 {"symbol": "BTCUSDT", "tf": "1h", "close_t": "9000"}, {"symbol": "BTCUSDT", "tf": "1h", "close_t": True},
                 {"symbol": "BTCUSDT", "tf": "1h", "close_t": 9000.5}, {"symbol": "BTCUSDT", "tf": "1h"}, {}):
        assert cl.post("/api/ad/start", json=body).status_code == 400, body
    assert watch(cl, 9000)[0].status_code == 200
    _, t = watch(cl, 9000)
    cl.post("/api/ad/complete", json={"token": t})
    assert watch(cl, 9000)[0].status_code == 400                       # already open: nothing to watch for


def test_someone_elses_ad_does_not_open_my_signal(env, monkeypatch):
    monkeypatch.setattr(config, "AD_SECONDS", 0)
    a, b = env.test_client(), env.test_client()
    signup(a, "a@x.com"); signup(b, "b@x.com")
    save(6000, [DIV])
    _, ta = watch(a, 6000)
    assert b.post("/api/ad/complete", json={"token": ta}).status_code == 400
    assert b.get("/api/latest").get_json()["items"]["BTCUSDT"]["1h"]["status"] == "locked"
    assert a.post("/api/ad/complete", json={"token": ta}).status_code == 200
    assert b.get("/api/latest").get_json()["items"]["BTCUSDT"]["1h"]["status"] == "locked"      # b still has to watch


def test_the_ad_pages_need_login_and_the_notice(env):
    assert env.test_client().post("/api/ad/start", json={}).status_code == 401
    assert env.test_client().post("/api/ad/complete", json={}).status_code == 401
    cl = env.test_client()
    signup(cl)
    set_ack_age(cl, 5 * 3600)
    assert cl.post("/api/ad/start", json={"symbol": "BTCUSDT", "tf": "1h", "close_t": 1}).status_code == 403


def test_ads_are_slowed(env):
    cl = env.test_client()
    signup(cl)
    codes = [cl.post("/api/ad/start", json={"symbol": "BTCUSDT", "tf": "1h", "close_t": 1}).status_code for _ in range(31)]
    assert codes[:30] == [400] * 30 and codes[30] == 429


def test_max_person_has_no_ads(env, monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_PLAN", "max")
    cl = env.test_client()
    signup(cl)
    save(6000, [DIV, GART, HAM])
    item = cl.get("/api/latest").get_json()["items"]["BTCUSDT"]["1h"]
    assert item["status"] == "ok" and len(item["patterns"]) == 3
    r = watch(cl, 6000)[0]
    assert r.status_code == 400 and r.get_json()["error"] == "your plan has no ads"


def test_history_for_free_is_two_signals(env, monkeypatch):
    monkeypatch.setattr(config, "AD_SECONDS", 0)
    cl = env.test_client()
    signup(cl)
    for t, pats in ((1000, [DIV]), (2000, [DIV]), (3000, []), (4000, [HAM]), (5000, [DIV]), (6000, [DIV])):
        save(t, pats, status="ok" if pats else "no_pattern")
    h = cl.get("/api/history?symbol=BTCUSDT").get_json()
    assert [r["close_t"] for r in h] == [6000, 5000] and [r["status"] for r in h] == ["locked", "locked"]
    assert "Divergence" not in json.dumps(h)
    _, t = watch(cl, 6000)
    cl.post("/api/ad/complete", json={"token": t})
    h = cl.get("/api/history?symbol=BTCUSDT").get_json()
    assert [r["status"] for r in h] == ["ok", "locked"] and h[0]["patterns"][0]["name"] == "Bullish RSI Divergence"
    assert cl.get("/api/history?symbol=ETHUSDT").status_code == 400


def test_history_for_max_is_the_full_list(env, monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_PLAN", "max")
    cl = env.test_client()
    signup(cl)
    for t in range(1000, 1010):
        save(t * 1000, [], status="no_pattern")
    save(99_000_000, [HAM])
    assert len(cl.get("/api/history?symbol=BTCUSDT").get_json()) == 11


# ---------------------------------------------------------------- languages over the web
@pytest.fixture
def two_langs(env, tmp_path, monkeypatch):
    static = tmp_path / "static"
    shutil.copytree(web.STATIC_DIR, static)
    (static / "i18n" / "zz.json").write_text(json.dumps({"lang.name": "Zed", "nav.now": "ZNow"}), encoding="utf-8")
    monkeypatch.setattr(web, "STATIC_DIR", str(static))
    monkeypatch.setattr(i18n, "DIR", str(static / "i18n"))
    return env


def test_language_files_are_served(env):
    cl = env.test_client()
    r = cl.get("/i18n/en.json")
    assert r.status_code == 200 and r.mimetype == "application/json" and r.get_json()["lang.name"] == "English"
    assert r.get_json()["ack.button"] == "I understand and accept"
    for bad in ("/i18n/xx.json", "/i18n/EN.json", "/i18n/..%2Fen.json", "/i18n/en.js", "/i18n/.json", "/i18n/e.json", "/i18n/%2e%2e.json"):
        assert cl.get(bad).status_code == 404, bad


def test_a_new_language_file_is_all_it_takes(two_langs):
    cl = two_langs.test_client()
    assert cl.get("/i18n/zz.json").get_json()["nav.now"] == "ZNow"
    assert cl.get("/api/public").get_json()["languages"] == [{"code": "en", "name": "English"}, {"code": "zz", "name": "Zed"}]
    signup(cl)
    assert cl.post("/api/prefs", json={"pairs": ["BTCUSDT"], "tfs": ["1h"], "lang": "zz"}).status_code == 200
    assert cl.get("/api/me").get_json()["lang"] == "zz"
    assert cl.post("/api/prefs", json={"pairs": ["BTCUSDT"], "tfs": ["1h"]}).status_code == 200
    assert cl.get("/api/me").get_json()["lang"] == "zz"                                    # not sent -> kept
    assert cl.post("/api/prefs", json={"pairs": ["BTCUSDT"], "tfs": ["1h"], "lang": "qq"}).status_code == 400
    assert cl.post("/api/prefs", json={"pairs": ["BTCUSDT"], "tfs": ["1h"], "lang": ""}).status_code == 200
    assert cl.get("/api/me").get_json()["lang"] == ""


def test_a_broken_language_file_is_ignored(two_langs):
    (os.path.join(web.STATIC_DIR, "i18n"))
    with open(os.path.join(web.STATIC_DIR, "i18n", "zz.json"), "w") as f:
        f.write("{ not json")
    i18n._cache.clear()
    assert i18n.t("zz", "nav.now") == "Now"                                  # falls back to English
    assert i18n.t("zz", "no.such.key") == "no.such.key"
    assert i18n.t("en", "card.loading_history", msg="x") == "loading history: x"


# ---------------------------------------------------------------- tapping an alert: the signals of ONE close
def analysis_of(cl, tf, close_t, sym="BTCUSDT"):
    return cl.get(f"/api/analysis?symbol={sym}&tf={tf}&close_t={close_t}")


def test_a_tap_opens_that_timeframe_and_close_only(env, monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_PLAN", "max")
    cl = env.test_client()
    signup(cl)
    save(6000, [HAM, DIV], tf="1h")
    save(6000, [GART], tf="4h")
    save(5000, [HAM], tf="1h")
    one = analysis_of(cl, "1h", 6000).get_json()
    assert one["status"] == "ok" and [p["name"] for p in one["patterns"]] == ["Hammer", "Bullish RSI Divergence"]
    four = analysis_of(cl, "4h", 6000).get_json()
    assert [p["name"] for p in four["patterns"]] == ["Bullish Gartley"]                 # nothing from the 1h chart
    older = analysis_of(cl, "1h", 5000).get_json()
    assert [p["name"] for p in older["patterns"]] == ["Hammer"]                         # nothing from the later close


def test_a_tap_for_a_free_person_is_locked_with_a_count_then_opens_after_the_ad(env, monkeypatch):
    monkeypatch.setattr(config, "AD_SECONDS", 0)
    cl = env.test_client()
    signup(cl)
    save(6000, [DIV, HAM])
    v = analysis_of(cl, "1h", 6000).get_json()
    assert v["status"] == "locked" and v["count"] == 1 and v["patterns"] == []          # Hammer is not theirs
    raw = json.dumps(v)
    for secret in ("Divergence", "RSI", "Hammer", "123.4"):
        assert secret not in raw, secret
    _, t = watch(cl, 6000)
    cl.post("/api/ad/complete", json={"token": t})
    v = analysis_of(cl, "1h", 6000).get_json()
    assert v["status"] == "ok" and [p["name"] for p in v["patterns"]] == ["Bullish RSI Divergence"]


def test_a_tap_cannot_open_what_is_not_theirs(env, monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_PLAN", "max")
    cl = env.test_client()
    signup(cl)
    save(6000, [HAM], tf="1h")
    save(6000, [HAM], tf="5m")
    save(6000, [HAM], sym="ETHUSDT")
    assert analysis_of(cl, "1h", 6000).status_code == 200
    assert analysis_of(cl, "5m", 6000).status_code == 400                               # a timeframe they did not choose
    assert analysis_of(cl, "1h", 6000, sym="ETHUSDT").status_code == 400                # a pair they did not choose
    assert analysis_of(cl, "1h", 7000).status_code == 404                               # nothing there
    assert analysis_of(cl, "1h", "abc").status_code == 400
    assert cl.get("/api/analysis?symbol=BTCUSDT&tf=1h").status_code == 400


def test_a_tap_needs_a_login_and_the_notice(env):
    cl = env.test_client()
    assert analysis_of(cl, "1h", 6000).status_code == 401
    signup(cl)
    set_ack_age(cl, 5 * 3600)
    r = analysis_of(cl, "1h", 6000)
    assert r.status_code == 403 and r.get_json()["ack_needed"] is True


def test_a_free_person_cannot_dig_into_old_closes_through_a_tap(env):
    cl = env.test_client()
    signup(cl)
    for t in (1000, 2000, 3000, 4000, 5000, 6000):
        save(t, [DIV])
    assert analysis_of(cl, "1h", 6000).status_code == 200
    assert analysis_of(cl, "1h", 5000).status_code == 200                               # the last two
    assert analysis_of(cl, "1h", 4000).status_code == 404                               # older: not for the Free Pack
    assert analysis_of(cl, "1h", 1000).status_code == 404


def test_a_free_person_can_still_open_the_newest_close_of_a_quiet_timeframe(env):
    cl = env.test_client()
    signup(cl)
    assert cl.post("/api/prefs", json={"pairs": ["BTCUSDT"], "tfs": ["30m", "1h"], "push_on": True, "tg_on": True}).status_code == 200
    save(1000, [DIV], tf="1h")
    for t in (5000, 6000, 7000):
        save(t, [DIV], tf="30m")
    assert analysis_of(cl, "1h", 1000).status_code == 200                               # the newest 1h, though older than the last two overall
    save(2000, [DIV], tf="1h")
    assert analysis_of(cl, "1h", 1000).status_code == 404                               # no longer the newest
    assert analysis_of(cl, "1h", 2000).status_code == 200


def test_the_page_links_and_service_worker_are_wired():
    js = open(os.path.join(web.STATIC_DIR, "app.js"), encoding="utf-8").read()
    sw = open(os.path.join(web.STATIC_DIR, "sw.js"), encoding="utf-8").read()
    assert "parseLink(location.href)" in js and "/api/analysis?symbol=" in js and "data-act=\"sig\"" in js
    assert "postMessage({ url: url })" in sw                                            # a tap on a running app is passed on to it


# ---------------------------------------------------------------- the short write-up under a signal
def test_signal_page_gets_the_write_up_and_history_does_not(env, monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_PLAN", "max")
    cl = env.test_client()
    signup(cl)
    save(6000, [HAM, DIV], tf="1h")
    one = analysis_of(cl, "1h", 6000).get_json()
    by = {p["name"]: p["writeup"] for p in one["patterns"]}
    assert by["Hammer"].startswith("A small body with a long lower wick")
    assert by["Bullish RSI Divergence"].startswith("RSI: Price made a lower low")
    hist = cl.get("/api/history?symbol=BTCUSDT").get_json()
    assert hist and all("writeup" not in p for a in hist for p in a.get("patterns", []))
    from app import runner as RN2
    assert "writeup" not in RN2.get_analysis("BTCUSDT", "1h", 6000)["patterns"][0]            # the stored result is not changed


def test_a_locked_result_carries_no_write_up(env, monkeypatch):
    cl = env.test_client()
    signup(cl)
    save(6000, [DIV], tf="1h")
    raw = json.dumps(analysis_of(cl, "1h", 6000).get_json())
    assert "writeup" not in raw and "lower low" not in raw
