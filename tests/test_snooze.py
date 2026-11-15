"""Snooze: an alert that was sent is sent again (3 more times, 5 minutes apart) until the person opens the app."""
import json
import threading
import time

import pytest
from helpers import *
from fakes import FakeNet, new_device, decrypt_push
from app import config, notify, users, web, runner as RN


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "s.db"))
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT"])
    monkeypatch.setattr(config, "VAPID_SUBJECT", "mailto:owner@example.com")
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", "")
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", "")
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setattr(config, "TELEGRAM_BOT_USERNAME", "trade_alert_bot")
    monkeypatch.setattr(config, "DEFAULT_PLAN", "max")
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    monkeypatch.setattr(config, "SNOOZE_TIMES", 3)
    monkeypatch.setattr(config, "SNOOZE_MINUTES", 5.0)
    monkeypatch.setattr(notify, "RETRY_SLEEP", 0)
    monkeypatch.setattr(users, "_DUMMY_HASH", None)


def pat(name="Hammer"):
    return {"name": name, "family": "Candlestick", "bias": "bullish", "detail": "d", "target": None,
            "past": {"n": 0}, "web": {"status": "off"}}


def payload(close_t=6000, tf="1h", sym="BTCUSDT"):
    return {"symbol": sym, "tf": tf, "close_t": close_t, "close_label": "L", "price": 100.0, "status": "ok", "patterns": [pat()]}


def person(email="a@x.com", n=0):
    u = users.create_user(email, "password1", True)
    priv, sub, auth = new_device()
    users.add_push(u["id"], f"https://push.example/{email}", sub["p256dh"], sub["auth"])
    users.link_telegram(users.new_tg_token(u["id"]), 100 + n)
    return u, priv, auth


def first_send(p=None):
    push, tg = FakeNet(), FakeNet()
    out = notify.dispatch(p or payload(), push, tg)
    return push, tg, out


def tick(at, push, tg):
    return notify.snooze_tick(now=at, push_session=push, tg_session=tg)


def test_a_sent_alert_is_sent_3_more_times_5_minutes_apart():
    u, priv, auth = person()
    t0 = time.time()
    push, tg, _ = first_send()
    assert len(push.posts) == 1 and len(tg.posts) == 1 and users.snooze_count(u["id"]) == 1
    assert tick(t0 + 60, push, tg) == 0 and len(push.posts) == 1                      # too early
    assert tick(t0 + 5 * 60 + 1, push, tg) == 1 and len(push.posts) == 2 and len(tg.posts) == 2
    assert tick(t0 + 5 * 60 + 2, push, tg) == 0                                        # not again at once
    assert tick(t0 + 10 * 60 + 5, push, tg) == 1 and len(push.posts) == 3
    assert tick(t0 + 15 * 60 + 9, push, tg) == 1 and len(push.posts) == 4
    assert users.snooze_count() == 0                                                   # that was the last one
    assert tick(t0 + 99 * 60, push, tg) == 0 and len(push.posts) == 4 and len(tg.posts) == 4   # 1 + 3, never more


def test_the_repeat_is_the_same_alert():
    u, priv, auth = person()
    t0 = time.time()
    push, tg, _ = first_send()
    tick(t0 + 301, push, tg)
    a, b = (json.loads(decrypt_push(p["data"], priv, auth)) for p in push.posts)
    assert a == b and a["url"] == "/?s=BTCUSDT&tf=1h&c=6000"
    assert tg.posts[0]["json"]["text"] == tg.posts[1]["json"]["text"]


def test_opening_the_app_stops_it():
    u, priv, auth = person()
    t0 = time.time()
    push, tg, _ = first_send()
    users.ack_snooze(u["id"])
    assert users.snooze_count() == 0
    assert tick(t0 + 400, push, tg) == 0 and len(push.posts) == 1


def test_it_is_one_person_at_a_time():
    a, _, _ = person("a@x.com", 0)
    b, _, _ = person("b@x.com", 1)
    t0 = time.time()
    push, tg, _ = first_send()
    assert len(push.posts) == 2 and users.snooze_count() == 2
    users.ack_snooze(a["id"])
    assert users.snooze_count(a["id"]) == 0 and users.snooze_count(b["id"]) == 1
    tick(t0 + 301, push, tg)
    assert [p["url"] for p in push.posts[2:]] == ["https://push.example/b@x.com"]       # only b is told again


def test_each_close_is_its_own_alert_and_opening_stops_all():
    u, _, _ = person()
    first_send(payload(6000))
    first_send(payload(9000, tf="4h"))
    assert users.snooze_count(u["id"]) == 2
    users.ack_snooze(u["id"])
    assert users.snooze_count() == 0


def test_nothing_is_kept_when_nothing_was_sent():
    u = users.create_user("n@x.com", "password1", True)                                # no phone, no Telegram
    first_send()
    assert users.snooze_count() == 0


def test_snooze_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(config, "SNOOZE_TIMES", 0)
    person()
    first_send()
    assert users.snooze_count() == 0


def test_a_person_who_turned_alerts_off_is_not_sent_more_but_it_ends():
    u, _, _ = person()
    t0 = time.time()
    push, tg, _ = first_send()
    users.save_prefs(u["id"], ["BTCUSDT"], ["1h"], False, False)
    assert tick(t0 + 301, push, tg) == 0 and len(push.posts) == 1 and len(tg.posts) == 1
    for k in (2, 3, 4):
        tick(t0 + 301 * k + k, push, tg)
    assert users.snooze_count() == 0                                                   # it counted down and was dropped


def test_a_failing_network_does_not_stop_the_others_or_loop_forever():
    a, _, _ = person("a@x.com", 0)
    b, _, _ = person("b@x.com", 1)
    t0 = time.time()
    push, tg, _ = first_send()
    push.fail = True
    tg.fail = True
    assert tick(t0 + 301, push, tg) == 0                                               # nothing got through, no crash
    for k in (2, 3, 4):
        tick(t0 + 301 * k + k, push, tg)
    assert users.snooze_count() == 0


def test_a_deleted_account_leaves_nothing():
    u, _, _ = person()
    first_send()
    users.delete_user(u["id"], "password1")
    assert users.snooze_count() == 0


def test_old_ones_are_cleaned_up(monkeypatch):
    u, _, _ = person()
    users.add_snooze(u["id"], "BTCUSDT", "1h", 1000, {"title": "t"}, now=1.0)
    assert users.snooze_count() == 1
    users.prune_alert_log(30)
    assert users.snooze_count() == 0


def test_the_app_opening_stops_it_over_the_web(tmp_path):
    class FR:
        status = {}
        def bootstrap_all(self): pass
    app = web.create_app(FR(), FakeNet(), FakeNet())
    cl = app.test_client()
    assert cl.post("/api/signup", json={"email": "w@x.com", "password": "password1", "accept": True}).status_code == 200
    u = users.user_by_email("w@x.com")
    priv, sub, auth = new_device()
    users.add_push(u["id"], "https://push.example/w", sub["p256dh"], sub["auth"])
    first_send()
    assert users.snooze_count(u["id"]) == 1
    assert cl.get("/api/me").status_code == 200 and users.snooze_count(u["id"]) == 1       # just being logged in is not opening it
    assert cl.get("/api/latest").status_code == 200
    assert users.snooze_count(u["id"]) == 0
    first_send(payload(7000))
    assert users.snooze_count(u["id"]) == 1
    cl.get("/api/analysis?symbol=BTCUSDT&tf=1h&close_t=7000")                              # a tap on the alert (even if nothing is there)
    assert users.snooze_count(u["id"]) == 0


def test_the_notice_screen_does_not_count_as_opening_it(tmp_path):
    class FR:
        status = {}
        def bootstrap_all(self): pass
    cl = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    cl.post("/api/signup", json={"email": "w@x.com", "password": "password1", "accept": True})
    u = users.user_by_email("w@x.com")
    priv, sub, auth = new_device()
    users.add_push(u["id"], "https://push.example/w", sub["p256dh"], sub["auth"])
    first_send()
    with cl.session_transaction() as s:
        s["ack_at"] = time.time() - 5 * 3600
    assert cl.get("/api/latest").status_code == 403
    assert users.snooze_count(u["id"]) == 1                                                # still waiting to be sent again


def test_the_runner_loop_looks_for_alerts_to_send_again(monkeypatch):
    calls = []
    monkeypatch.setattr(notify, "snooze_tick", lambda *a, **k: calls.append(1) or 0)
    monkeypatch.setattr(RN.Runner, "tick", lambda self, now_ms=None: None)
    rn = RN.Runner()
    rn.snooze_every = 0.0
    th = threading.Thread(target=rn.loop, daemon=True)
    th.start()
    deadline = time.time() + 5
    while not calls and time.time() < deadline:
        time.sleep(0.05)
    rn.stop()
    th.join(3)
    assert calls


def test_every_repeat_waits_a_full_5_minutes_after_the_one_before():
    u, _, _ = person()
    t0 = time.time()
    push, tg, _ = first_send()
    assert tick(t0 + 301, push, tg) == 1                                               # repeat 1
    assert tick(t0 + 301 + 4 * 60, push, tg) == 0                                      # 4 minutes later: too early
    assert tick(t0 + 301 + 5 * 60 + 1, push, tg) == 1                                  # repeat 2
    assert tick(t0 + 301 + 5 * 60 + 1 + 4 * 60, push, tg) == 0
    assert tick(t0 + 301 + 10 * 60 + 2, push, tg) == 1                                 # repeat 3
    assert len(push.posts) == 4 and users.snooze_count() == 0
