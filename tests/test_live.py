"""Live alerts: a price level or a % move, told at once, one shot, sent again until the app is opened (Max only)."""
import json
import time

import pytest
from helpers import *
from fakes import FakeNet, new_device, decrypt_push, Resp
from app import config, live, market, notify, plans, users, web, runner as RN


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "l.db"))
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT"])
    monkeypatch.setattr(config, "VAPID_SUBJECT", "mailto:owner@example.com")
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", "")
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", "")
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setattr(config, "TELEGRAM_BOT_USERNAME", "trade_alert_bot")
    monkeypatch.setattr(config, "DEFAULT_PLAN", "max")
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    monkeypatch.setattr(config, "LIVE_POLL_SECONDS", 5.0)
    monkeypatch.setattr(notify, "RETRY_SLEEP", 0)
    monkeypatch.setattr(users, "_DUMMY_HASH", None)
    live.reset()


def mk(email="a@x.com", plan=None):
    u = users.create_user(email, "password1", True)
    return users.set_plan(u["id"], plan) if plan else u


def px(btc=None, eth=None):
    d = {}
    if btc is not None:
        d["BTCUSDT"] = {"price": btc}
    if eth is not None:
        d["ETHUSDT"] = {"price": eth}
    return d


def make(u, **kw):
    b = {"symbol": "BTCUSDT", "metric": "price", "op": "cross_up", "level": 70000}
    b.update(kw)
    return live.create(u, b)


# ---------------------------------------------------------------- making an alert
def test_plans_have_live_limits():
    assert plans.PLANS["free"]["live_alerts"] == 0 and plans.PLANS["max"]["live_alerts"] == 20 and plans.PLANS["basic"]["live_alerts"] == 5


def test_a_free_person_cannot_make_one():
    u = mk(plan="free")
    with pytest.raises(ValueError, match="does not have live alerts"):
        make(u)


@pytest.mark.parametrize("bad", [
    {"symbol": "DOGEUSDT"}, {"symbol": ""}, {"metric": "volume"}, {"op": "boom"}, {"op": ""},
    {"level": 0}, {"level": -5}, {"level": "abc"}, {"level": float("nan")}, {"level": float("inf")}, {"level": True},
    {"level": None}, {"level": 1e13}, {"level": [1]},
    {"op": "move_up", "level": 0.05, "window_min": 60}, {"op": "move_up", "level": 101, "window_min": 60},
    {"op": "move_up", "level": 3, "window_min": 7}, {"op": "move_up", "level": 3}, {"op": "move_up", "level": 3, "window_min": "x"},
])
def test_bad_input_is_refused(bad):
    with pytest.raises(ValueError):
        make(mk(), **bad)


def test_numbers_as_text_are_fine_and_the_alert_is_listed():
    u = mk()
    a = make(u, level="70000.5", symbol="btcusdt")
    assert a["level"] == 70000.5 and a["symbol"] == "BTCUSDT" and a["active"] is True and a["fired_at"] is None
    assert [x["id"] for x in live.listing(u["id"])] == [a["id"]]


def test_the_most_alerts_at_once_and_fired_ones_do_not_count(monkeypatch):
    monkeypatch.setitem(plans.PLANS["max"], "live_alerts", 2)
    u = mk()
    a = make(u, level=1)
    make(u, level=2)
    with pytest.raises(ValueError, match="at most 2"):
        make(u, level=3)
    live.step(px(btc=0.5), 1000)                           # arms both
    live.step(px(btc=5), 1010)                             # both fire
    assert [x["active"] for x in live.listing(u["id"])] == [False, False]
    make(u, level=3)                                       # room again
    assert len(live.listing(u["id"])) == 3


def test_only_the_latest_fired_alerts_are_kept(monkeypatch):
    monkeypatch.setattr(live, "KEEP_FIRED", 3)
    u = mk()
    for k in range(6):
        make(u, level=10 + k)
    live.step(px(btc=1), 1000)
    live.step(px(btc=99), 1010)
    make(u, level=1000)                                    # making one prunes the old fired ones
    got = live.listing(u["id"])
    assert len([a for a in got if not a["active"]]) == 3 and len([a for a in got if a["active"]]) == 1


def test_delete_is_only_for_the_owner():
    a, b = mk("a@x.com"), mk("b@x.com")
    x = make(a)
    with pytest.raises(ValueError):
        live.delete(b["id"], x["id"])
    with pytest.raises(ValueError):
        live.delete(a["id"], "zzz")
    live.delete(a["id"], x["id"])
    assert live.listing(a["id"]) == []


# ---------------------------------------------------------------- crossing a level
def test_cross_up_needs_a_real_cross_and_fires_once():
    u = mk()
    live.record(px(btc=69000), 1000)
    a = make(u, level=70000)
    assert a["armed"] is True                              # it is below the level now
    got = []
    send = lambda uu, al, v, ch: got.append((uu["id"], al["id"], v, ch))
    assert live.step(px(btc=69500), 1010, send) == [] and got == []
    fired = live.step(px(btc=70010), 1020, send)
    assert len(fired) == 1 and got == [(u["id"], a["id"], 70010.0, None)]
    live.step(px(btc=71000), 1030, send)
    live.step(px(btc=69000), 1040, send)
    live.step(px(btc=72000), 1050, send)
    assert len(got) == 1                                   # one shot
    row = live.listing(u["id"])[0]
    assert row["active"] is False and row["fired_at"] == 1020 and row["fired_value"] == 70010.0


def test_cross_up_does_not_fire_if_it_was_already_above():
    u = mk()
    live.record(px(btc=71000), 1000)
    a = make(u, level=70000)
    assert a["armed"] is False
    got = []
    live.step(px(btc=71500), 1010, lambda *x: got.append(1))
    assert got == []                                       # already above: no cross
    live.step(px(btc=69000), 1020, lambda *x: got.append(1))   # goes below: now armed
    assert got == []
    live.step(px(btc=70000), 1030, lambda *x: got.append(1))   # touches the level from below: a cross
    assert got == [1]


def test_cross_up_with_no_price_seen_waits_for_one_below():
    u = mk()
    a = make(u, level=70000)
    assert a["armed"] is False
    got = []
    live.step(px(btc=71000), 1000, lambda *x: got.append(1))
    assert got == []
    live.step(px(btc=69999), 1010, lambda *x: got.append(1))
    live.step(px(btc=70001), 1020, lambda *x: got.append(1))
    assert got == [1]


def test_cross_down_is_the_mirror():
    u = mk()
    live.record(px(btc=71000), 1000)
    a = make(u, op="cross_down", level=70000)
    assert a["armed"] is True
    got = []
    live.step(px(btc=70500), 1010, lambda *x: got.append(x[2]))
    live.step(px(btc=69990), 1020, lambda *x: got.append(x[2]))
    live.step(px(btc=60000), 1030, lambda *x: got.append(x[2]))
    assert got == [69990.0]


def test_other_pairs_and_missing_prices_are_ignored():
    u = mk()
    live.record(px(btc=69000), 1000)
    make(u, level=70000)
    got = []
    live.step(px(eth=99999), 1010, lambda *x: got.append(1))        # ETH moved, not BTC
    live.step({"BTCUSDT": {}}, 1020, lambda *x: got.append(1))
    live.step({"BTCUSDT": {"price": float("nan")}}, 1030, lambda *x: got.append(1))
    live.step({"BTCUSDT": {"price": "70001"}}, 1040, lambda *x: got.append(1))   # text is not a number from the feed
    assert got == []


# ---------------------------------------------------------------- % moves
def feed(prices, start=0, every=10):
    for k, p in enumerate(prices):
        live.step(px(btc=p), start + k * every, None)


def test_a_rise_of_3_percent_in_an_hour():
    u = mk()
    a = make(u, op="move_up", level=3, window_min=60)
    got = []
    send = lambda uu, al, v, ch: got.append((v, round(ch, 2)))
    t = 0
    for k in range(361):                                   # 1 hour of readings every 10 seconds, flat at 100
        live.step(px(btc=100), t, send); t += 10
    assert got == []
    live.step(px(btc=102.9), t, send)
    assert got == []                                       # +2.9%: not enough
    live.step(px(btc=103.0), t + 10, send)
    assert got == [(103.0, 3.0)]


def test_a_fall_and_the_wrong_direction():
    u = mk()
    make(u, op="move_down", level=2, window_min=15)
    got = []
    send = lambda uu, al, v, ch: got.append(round(ch, 2))
    t = 0
    for k in range(91):
        live.step(px(btc=100), t, send); t += 10
    live.step(px(btc=110), t, send)                        # a big RISE does not fire a fall alert
    assert got == []
    for k in range(100):
        live.step(px(btc=110), t + 10 * (k + 1), send)
    assert got == []
    live.step(px(btc=107.8), t + 1010, send)               # 15 minutes ago it was 110: 110 -> 107.8 is -2.00%
    assert got == [-2.0]


def test_a_move_alert_waits_when_the_history_is_too_short():
    u = mk()
    make(u, op="move_up", level=1, window_min=60)
    got = []
    send = lambda *x: got.append(1)
    live.step(px(btc=100), 0, send)
    live.step(px(btc=150), 600, send)                      # only 10 minutes seen: a 1-hour move cannot be judged
    assert got == []
    live.reset()
    assert live.reference("BTCUSDT", "price", 60, 5000) is None


def test_reference_picks_the_reading_nearest_the_start_of_the_window():
    live.record(px(btc=100), 1000)
    live.record(px(btc=200), 1500)
    live.record(px(btc=300), 2000)
    assert live.reference("BTCUSDT", "price", 5, 1800) == 200.0               # 300 s before 1800 = 1500
    assert live.reference("BTCUSDT", "price", 5, 1850) is None                # nothing within the tolerance of 1550


def test_history_is_trimmed():
    live.record(px(btc=1), 0)
    live.record(px(btc=2), 10 * 24 * 3600)
    assert list(live._hist[("BTCUSDT", "price")]) == [(10 * 24 * 3600, 2.0)]


# ---------------------------------------------------------------- the alert itself
def person(email="a@x.com", plan=None):
    u = mk(email, plan)
    priv, sub, auth = new_device()
    users.add_push(u["id"], f"https://push.example/{email}", sub["p256dh"], sub["auth"])
    users.link_telegram(users.new_tg_token(u["id"]), 100)
    return u, priv, auth


def test_the_alert_text_and_the_snooze():
    u, priv, auth = person()
    live.record(px(btc=69000), 1000)
    a = make(u, level=70000)
    push, tg = FakeNet(), FakeNet()
    live.step(px(btc=70123.456), 1010.5, lambda uu, al, v, ch: notify.send_live(uu, al, v, ch, push, tg))
    m = json.loads(decrypt_push(push.posts[0]["data"], priv, auth))
    assert m == {"title": "BTCUSDT Price crossed up 70,000.00", "body": "Price now 70,123.46", "tag": f"live-{a['id']}", "url": "/?tab=live"}
    assert tg.posts[0]["json"]["text"] == f"BTCUSDT Price crossed up 70,000.00\nPrice now 70,123.46\n{config.NOTICE}"
    assert users.snooze_count(u["id"]) == 1                                    # sent again until the app is opened
    due = users.due_snoozes(time.time() + 301)
    assert due[0]["tf"] == "live" and due[0]["msg"]["url"] == "/?tab=live"


def test_move_alert_text():
    u, priv, auth = person()
    msg = notify.build_live("en", {"id": 1, "symbol": "ETHUSDT", "metric": "price", "op": "move_down", "level": 2.5, "window_min": 240}, 95.0, -2.61)
    assert msg["title"] == "ETHUSDT Price fell 2.61% in 4 hours" and msg["push_body"] == "Price now 95.0000"


def test_a_person_who_lost_the_plan_gets_nothing_but_the_alert_is_used_up():
    u, _, _ = person()
    live.record(px(btc=69000), 1000)
    make(u, level=70000)
    users.set_plan(u["id"], "free")
    got = []
    fired = live.step(px(btc=71000), 1010, lambda *x: got.append(1))
    assert len(fired) == 1 and got == []


def test_one_failing_send_does_not_stop_the_others():
    a, b = mk("a@x.com"), mk("b@x.com")
    live.record(px(btc=1), 1000)
    make(a, level=5)
    make(b, level=5)
    calls = []

    def send(u, al, v, ch):
        calls.append(u["id"])
        raise OSError("down")
    fired = live.step(px(btc=9), 1010, send)
    assert len(fired) == 2 and len(calls) == 2


# ---------------------------------------------------------------- the feed and the runner
class Feed:
    def __init__(self, rows, code=200):
        self.rows, self.code, self.calls = rows, code, []

    def get(self, url, params=None, timeout=None):
        self.calls.append(url)
        return Resp(self.code, self.rows)


def test_prices_are_read_from_the_ticker():
    f = Feed([{"symbol": "BTCUSDT", "price": "70000.10", "time": 1}, {"symbol": "ETHUSDT", "price": "3500"},
              {"symbol": "XXXUSDT", "price": "1"}, {"symbol": "BTCUSDT_250101", "price": "5"},
              {"symbol": "ETHUSDT", "price": "abc"}, "junk", {"symbol": "BTCUSDT", "price": "-1"}])
    got = market.fetch_prices(f)
    assert got == {"BTCUSDT": 70000.10, "ETHUSDT": 3500.0}
    assert f.calls == ["https://fapi.binance.com/fapi/v1/ticker/price"]
    assert market.fetch_prices(Feed({"not": "a list"})) == {}
    with pytest.raises(RuntimeError):
        market.fetch_prices(Feed([], code=503))


def test_the_runner_reads_prices_only_when_somebody_waits_for_one(monkeypatch):
    u, _, _ = person()
    rn = RN.Runner(session=Feed([{"symbol": "BTCUSDT", "price": "69000"}, {"symbol": "ETHUSDT", "price": "3000"}]))
    sent = []
    monkeypatch.setattr(notify, "send_live", lambda uu, a, v, ch, *x: sent.append((a["symbol"], v)))
    assert rn.live_tick(1000) == [] and rn.session.calls == []                # nobody has an alert: no call at all
    make(u, level=70000)
    rn.live_tick(1010)
    assert len(rn.session.calls) == 1 and sent == []
    rn.session.rows = [{"symbol": "BTCUSDT", "price": "70500"}, {"symbol": "ETHUSDT", "price": "3000"}]
    assert len(rn.live_tick(1020)) == 1 and sent == [("BTCUSDT", 70500.0)]


def test_a_dead_feed_does_not_kill_the_runner_loop(monkeypatch):
    u, _, _ = person()
    make(u, level=70000)
    rn = RN.Runner(session=Feed([], code=503))
    with pytest.raises(RuntimeError):
        rn.live_tick(1000)                                                    # the loop catches this and goes on
    import threading
    monkeypatch.setattr(RN.Runner, "tick", lambda self, now_ms=None: None)
    monkeypatch.setattr(config, "LIVE_POLL_SECONDS", 0.0)
    rn.snooze_every = 0.0
    hits = []
    monkeypatch.setattr(notify, "snooze_tick", lambda *a, **k: hits.append(1) or 0)
    th = threading.Thread(target=rn.loop, daemon=True)
    th.start()
    t0 = time.time()
    while len(hits) < 3 and time.time() - t0 < 5:
        time.sleep(0.05)
    rn.stop()
    th.join(3)
    assert len(hits) >= 3                                                     # still looping after the feed failed


# ---------------------------------------------------------------- over the web
class FR:
    status = {}

    def bootstrap_all(self):
        pass


def client(email="w@x.com", plan="max"):
    cl = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    assert cl.post("/api/signup", json={"email": email, "password": "password1", "accept": True}).status_code == 200
    users.set_plan(users.user_by_email(email)["id"], plan)
    return cl


def test_web_make_list_delete():
    cl = client()
    live.record(px(btc=69000), 1000)
    r = cl.post("/api/live", json={"symbol": "BTCUSDT", "metric": "price", "op": "cross_up", "level": 70000})
    assert r.status_code == 200 and r.get_json()["armed"] is True
    got = cl.get("/api/live").get_json()
    assert len(got["alerts"]) == 1 and got["max"] == 20 and got["windows"] == [5, 15, 60, 240, 1440] and got["prices"] == {"BTCUSDT": 69000.0}
    assert cl.post("/api/live", json={"symbol": "BTCUSDT", "op": "nope", "level": 1}).status_code == 400
    assert cl.post("/api/live/delete", json={"id": got["alerts"][0]["id"]}).status_code == 200
    assert cl.post("/api/live/delete", json={"id": 999}).status_code == 400
    assert cl.get("/api/live").get_json()["alerts"] == []


def test_web_free_person_is_refused_and_me_says_so():
    cl = client(plan="free")
    assert cl.get("/api/live").status_code == 403
    assert cl.post("/api/live", json={"symbol": "BTCUSDT", "op": "cross_up", "level": 1}).status_code == 400
    assert cl.get("/api/me").get_json()["plan"]["live_alerts"] == 0
    cl2 = client("m@x.com", "max")
    assert cl2.get("/api/me").get_json()["plan"]["live_alerts"] == 20


def test_web_one_person_cannot_touch_anothers_alerts():
    a, b = client("a@x.com"), client("b@x.com")
    a.post("/api/live", json={"symbol": "BTCUSDT", "op": "cross_up", "level": 5})
    aid = a.get("/api/live").get_json()["alerts"][0]["id"]
    assert b.get("/api/live").get_json()["alerts"] == []
    assert b.post("/api/live/delete", json={"id": aid}).status_code == 400
    assert len(a.get("/api/live").get_json()["alerts"]) == 1


def test_web_needs_login_and_the_notice():
    cl = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    assert cl.get("/api/live").status_code == 401 and cl.post("/api/live", json={}).status_code == 401
    cl = client()
    with cl.session_transaction() as s:
        s["ack_at"] = time.time() - 5 * 3600
    assert cl.get("/api/live").status_code == 403 and cl.post("/api/live", json={}).status_code == 403
    assert cl.post("/api/live/delete", json={"id": 1}).status_code == 403


def test_web_opening_the_live_page_stops_the_snooze():
    cl = client()
    u = users.user_by_email("w@x.com")
    users.add_snooze(u["id"], "BTCUSDT", "live", 123, {"title": "t"})
    assert users.snooze_count(u["id"]) == 1
    cl.get("/api/live")
    assert users.snooze_count(u["id"]) == 0


def test_web_slowed_down():
    cl = client()
    codes = [cl.post("/api/live", json={"symbol": "BTCUSDT", "op": "cross_up", "level": 1 + k}).status_code for k in range(32)]
    assert 429 in codes


def test_the_page_has_the_live_tab_and_the_link():
    import os
    js = open(os.path.join(web.STATIC_DIR, "app.js"), encoding="utf-8").read()
    assert "'/api/live'" in js and "live-del" in js and "tab === 'live'" in js and "nav.live" in js


def test_cross_down_also_needs_a_real_cross():
    u = mk()
    live.record(px(btc=69000), 1000)
    a = make(u, op="cross_down", level=70000)
    assert a["armed"] is False                              # already below the level
    got = []
    live.step(px(btc=68000), 1010, lambda *x: got.append(1))
    assert got == []
    live.step(px(btc=70500), 1020, lambda *x: got.append(1))   # goes above: armed
    live.step(px(btc=70000), 1030, lambda *x: got.append(1))   # back down to the level: a cross
    assert got == [1]


def test_an_alert_that_was_used_up_or_deleted_meanwhile_does_not_fire_twice():
    u = mk()
    live.record(px(btc=69000), 1000)
    a = make(u, level=70000)

    class Racing(dict):                                     # the alert is deleted after it was read, before it is fired
        def get(self, k, d=None):
            live.delete(u["id"], a["id"])
            return super().get(k, d)
    got = []
    fired = live.step(Racing({"BTCUSDT": {"price": 71000.0}}), 1010, lambda *x: got.append(1))
    assert fired == [] and got == []


def test_numbers_typed_by_people_are_read_the_way_they_meant_them():
    import re, shutil, subprocess, os
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    js = open(os.path.join(web.STATIC_DIR, "app.js"), encoding="utf-8").read()
    fn = re.search(r"function numText\(t\) \{.*?\n\}\n", js, re.S).group(0)
    cases = {"70000": "70000", "70,000": "70000", "70 000": "70000", "70'000": "70000", "0,5": "0.5", "2.5": "2.5",
             "1.234,5": "1234.5", "1,234.5": "1234.5", "1,234,567": "1234567", "0.05": "0.05", "": "", "abc": "abc", "12,34": "12.34"}
    prog = fn + "const c = " + json.dumps(cases) + "; const bad = Object.keys(c).filter(k => numText(k) !== c[k]); console.log(JSON.stringify(bad));"
    out = subprocess.run(["node", "-e", prog], capture_output=True, text=True, timeout=20)
    assert out.stdout.strip() == "[]", (out.stdout, out.stderr)
