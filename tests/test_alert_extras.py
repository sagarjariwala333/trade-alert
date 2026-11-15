"""Alert extras on Live and Market alerts: the own note, the end time, the silent switch and the range alert (enters / leaves a range)."""
import json
import math
import sqlite3
from app import db as appdb
import time

import numpy as np
import pytest

from app import alert_extras as AE, config, fcm, live, market_tools as mt, notify, plans, telegram, users, web
from fakes import FakeNet, decrypt_push
from test_live import FR, client, db, make, mk, person, px  # noqa: F401  (db is the autouse fixture)
from test_market_tools import NOW, feed, stat
import test_market_tools as TM


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    mt.reset()
    monkeypatch.setattr(config, "MARKET_TFS", ["1h", "4h", "1d"])
    yield
    mt.reset()


# ---------------------------------------------------------------- the checks
def test_note_is_cleaned_and_limited():
    assert AE.clean_note(None) == "" and AE.clean_note("") == "" and AE.clean_note("   ") == ""
    assert AE.clean_note("  buy   the\tdip  ") == "buy the dip"
    assert len(AE.clean_note("x" * AE.NOTE_MAX)) == AE.NOTE_MAX
    for bad in ("x" * (AE.NOTE_MAX + 1), 5, ["a"], True, {"a": 1}, "a\x00b", "a\x07b"):
        with pytest.raises(ValueError):
            AE.clean_note(bad)


def test_expiry_is_one_of_the_list():
    assert AE.EXPIRIES == (3600, 14400, 86400, 604800, 2592000)
    for none in (None, "", 0):
        assert AE.clean_expiry(none, 1000) == 0
    for s in AE.EXPIRIES:
        assert AE.clean_expiry(s, 1000.9) == 1000 + s
        assert AE.clean_expiry(float(s), 1000) == 1000 + s
    for bad in (True, False, 1, 3599, 3601, -3600, "3600", 3600.5, float("nan"), float("inf"), [3600], 99999999):
        with pytest.raises(ValueError):
            AE.clean_expiry(bad, 1000)


def test_silent_must_be_yes_or_no():
    assert AE.clean_silent(None) == 0 and AE.clean_silent(False) == 0 and AE.clean_silent(True) == 1
    for bad in (1, 0, "yes", "true", [True]):
        with pytest.raises(ValueError):
            AE.clean_silent(bad)


def test_parse_and_asked():
    assert AE.parse({}, 10) == ("", 0, 0)
    assert AE.parse({"note": " hi ", "expire_s": 3600, "silent": True}, 10) == ("hi", 3610, 1)
    assert not AE.asked({}) and not AE.asked({"note": "", "expire_s": 0, "silent": False})
    assert AE.asked({"note": "a"}) and AE.asked({"expire_s": 3600}) and AE.asked({"silent": True})


# ---------------------------------------------------------------- live alerts: the three extras
def test_a_live_alert_keeps_its_extras():
    u = mk("a@x.com")
    before = int(time.time())
    a = make(u, level=70000, note="  my   note ", expire_s=86400, silent=True)
    assert a["note"] == "my note" and a["silent"] is True and a["expired"] is False and a["level2"] is None
    assert before + 86400 <= a["expires"] <= int(time.time()) + 86400
    plain = make(u, level=71000)
    assert plain["note"] == "" and plain["silent"] is False and plain["expires"] == 0
    for kw in ({"note": "x" * 101}, {"note": 5}, {"expire_s": 5}, {"expire_s": True}, {"silent": "yes"}, {"silent": 1}):
        with pytest.raises(ValueError):
            make(u, level=72000, **kw)
    assert len(live.listing(u["id"])) == 2


def test_an_alert_ends_by_itself_and_never_fires_after_its_time():
    u = mk("a@x.com")
    live.record(px(btc=69000), 1000)
    a = make(u, level=70000, expire_s=3600)
    b = make(u, level=70000)
    t_end = live.listing(u["id"])[1]["expires"]                                # the list is newest first: [b, a]
    got = []
    assert live.step(px(btc=69500), t_end - 5, lambda *x: got.append(x)) == []
    fired = live.step(px(btc=71000), t_end, lambda uu, al, v, ch: got.append(al["id"]))       # its time is up at that very second
    assert [f[1]["id"] for f in fired] == [b["id"]] and got == [b["id"]]
    rows = {r["id"]: r for r in live.listing(u["id"])}
    assert rows[a["id"]]["active"] is False and rows[a["id"]]["expired"] is True and rows[a["id"]]["fired_at"] is None
    assert rows[b["id"]]["expired"] is False and rows[b["id"]]["fired_at"] == int(t_end)
    assert live.step(px(btc=72000), t_end + 10) == []


def test_an_alert_ends_even_when_its_number_was_not_read():
    u = mk("a@x.com")
    live.record(px(btc=69000), 1000)
    a = make(u, level=70000, expire_s=3600)
    live.step({}, live.listing(u["id"])[0]["expires"] + 1)
    assert live.listing(u["id"])[0]["expired"] is True
    assert live.symbols_wanted() == set()


def test_an_ended_alert_gives_its_place_back(monkeypatch):
    u = mk("a@x.com")
    monkeypatch.setitem(plans.PLANS["max"], "live_alerts", 1)
    live.record(px(btc=69000), 1000)
    make(u, level=70000, expire_s=3600)
    with pytest.raises(ValueError, match="at most 1"):
        make(u, level=71000)
    live.step(px(btc=69000), time.time() + 3601)
    make(u, level=71000)


def test_the_plan_can_switch_the_extras_off(monkeypatch):
    u = mk("a@x.com")
    monkeypatch.setitem(plans.PLANS["max"], "alert_extras", False)
    for kw in ({"note": "a"}, {"expire_s": 3600}, {"silent": True}):
        with pytest.raises(ValueError, match="plan"):
            make(u, level=70000, **kw)
    make(u, level=70000, note="", expire_s=0, silent=False)                      # asking for nothing is fine
    mt_alert = {"kind": "high24", "symbol": "BTCUSDT"}
    feed(btc=stat())
    for kw in ({"note": "a"}, {"expire_s": 3600}, {"silent": True}):
        with pytest.raises(ValueError, match="plan"):
            mt.create_alert(u, {**mt_alert, **kw})
    mt.create_alert(u, mt_alert)


# ---------------------------------------------------------------- the range alert
def r_make(u, op="enter_range", low=100.0, high=200.0, **kw):
    return live.create(u, {"symbol": "BTCUSDT", "metric": "price", "op": op, "level": low, "level2": high, **kw})


def test_a_range_alert_is_checked():
    u = mk("a@x.com")
    for bad in ({"level": 200, "level2": 100}, {"level": 100, "level2": 100}, {"level": 0, "level2": 100}, {"level": -5, "level2": 100},
                {"level": 1, "level2": 1e12 + 1}, {"level": 1, "level2": None}, {"level": 1, "level2": "x"}, {"level": 1, "level2": True},
                {"level": float("nan"), "level2": 5}, {"level": 1, "level2": float("inf")}, {"level": "a", "level2": 5}):
        for op in live.RANGE_OPS:
            with pytest.raises(ValueError):
                live.create(u, {"symbol": "BTCUSDT", "metric": "price", "op": op, **bad})
    for metric in ("open_interest", "funding_rate"):
        with pytest.raises(ValueError):
            live.create(u, {"symbol": "BTCUSDT", "metric": metric, "op": "enter_range", "level": 1, "level2": 2})
    a = r_make(u, low=1, high=1e12)
    assert a["level"] == 1 and a["level2"] == 1e12 and a["op"] == "enter_range" and a["metric"] == "price"


def test_enter_waits_to_be_outside_first_and_fires_on_the_way_in():
    u = mk("a@x.com")
    live.record(px(btc=50), 1000)
    a = r_make(u, "enter_range", 100, 200)
    assert a["armed"] is True
    got = []
    send = lambda uu, al, v, ch: got.append((al["op"], v))      # noqa: E731
    assert live.step(px(btc=99.99), 1010, send) == []
    assert live.step(px(btc=100), 1020, send)                     # the low edge is inside
    assert got == [("enter_range", 100.0)]
    assert live.listing(u["id"])[0]["fired_value"] == 100.0 and live.listing(u["id"])[0]["active"] is False


def test_enter_does_not_fire_when_already_inside_until_it_has_been_outside():
    u = mk("a@x.com")
    live.record(px(btc=150), 1000)
    a = r_make(u, "enter_range", 100, 200)
    assert a["armed"] is False
    assert live.step(px(btc=160), 1010) == [] and live.step(px(btc=199), 1020) == []
    assert live.step(px(btc=201), 1030) == []                                   # outside: now it is ready
    assert live.listing(u["id"])[0]["armed"] is True
    assert len(live.step(px(btc=200), 1040)) == 1                               # the high edge is inside


def test_exit_fires_on_the_way_out_from_either_side():
    for start, out in ((150, 99.99), (150, 200.01)):
        users_db_reset()
        u = mk(f"a{out}@x.com")
        live.record(px(btc=start), 1000)
        a = r_make(u, "exit_range", 100, 200)
        assert a["armed"] is True
        assert live.step(px(btc=100), 1010) == [] and live.step(px(btc=200), 1020) == []       # the edges are still inside
        assert len(live.step(px(btc=out), 1030)) == 1


def users_db_reset():
    live.reset()


def test_exit_waits_to_be_inside_first_when_made_outside():
    u = mk("a@x.com")
    live.record(px(btc=300), 1000)
    a = r_make(u, "exit_range", 100, 200)
    assert a["armed"] is False
    assert live.step(px(btc=400), 1010) == []
    assert live.step(px(btc=150), 1020) == []
    assert len(live.step(px(btc=250), 1030)) == 1


def test_a_range_alert_made_before_any_price_was_read_waits():
    u = mk("a@x.com")
    a = r_make(u, "enter_range", 100, 200)
    assert a["armed"] is False
    assert live.step(px(btc=150), 1000) == []                                    # first seen inside: not a real entry
    assert live.step(px(btc=250), 1010) == [] and len(live.step(px(btc=150), 1020)) == 1


def test_range_alerts_against_a_plain_loop_on_a_random_walk():
    rng = np.random.default_rng(4)
    walk = 150 + np.cumsum(rng.normal(0, 12, 400))
    walk = np.clip(walk, 1, None)
    for op in live.RANGE_OPS:
        live.reset()
        u = mk(f"{op}@x.com")
        live.record(px(btc=float(walk[0])), 1000)
        got = []
        want_ev = []
        armed = (walk[0] < 100 or walk[0] > 200) if op == "enter_range" else (100 <= walk[0] <= 200)
        r_make(u, op, 100, 200)
        t, active = 1001, True
        for v in walk[1:]:
            inside = 100 <= v <= 200
            fired_now = live.step(px(btc=float(v)), t)
            if active:                                                          # the plain version of the rule
                ready = (not inside) if op == "enter_range" else inside
                if ready:
                    armed = True
                elif armed:
                    want_ev.append(t)
                    active = False
            got.extend(t for f in fired_now if f[0] == u["id"])
            if not active:
                break
            t += 1
        assert got == want_ev and len(want_ev) == 1, op


def test_the_plan_can_switch_the_range_off(monkeypatch):
    u = mk("a@x.com")
    monkeypatch.setitem(plans.PLANS["max"], "live_range", False)
    with pytest.raises(ValueError, match="plan"):
        r_make(u)
    make(u, level=70000)


def test_range_alert_text():
    a = {"id": 7, "symbol": "BTCUSDT", "metric": "price", "op": "enter_range", "level": 68000.0, "level2": 70000.0, "window_min": 0}
    m = notify.build_live("en", a, 69000.0, None)
    assert m["title"] == "BTCUSDT Price entered 68,000.00 to 70,000.00" and m["push_body"] == "Price now 69,000.00"
    m = notify.build_live("en", {**a, "op": "exit_range"}, 71000.0, None)
    assert m["title"] == "BTCUSDT Price left 68,000.00 to 70,000.00"


# ---------------------------------------------------------------- the words and the silent switch
def test_a_note_goes_under_the_title_in_the_phone_text_and_in_telegram():
    a = {"id": 1, "symbol": "BTCUSDT", "metric": "price", "op": "cross_up", "level": 70000.0, "window_min": 0, "note": "take profit", "silent": False}
    m = notify.build_live("en", a, 70100.0, None)
    assert m["push_body"] == "Price now 70,100.00\nNote: take profit"
    assert m["text"] == f"BTCUSDT Price crossed up 70,000.00\nNote: take profit\nPrice now 70,100.00\n{config.NOTICE}"
    assert "silent" not in m
    quiet = notify.build_live("en", {**a, "note": "", "silent": True}, 70100.0, None)
    assert quiet["silent"] is True and "Note" not in quiet["text"] and quiet["push_body"] == "Price now 70,100.00"


def test_a_market_alert_text_has_the_note_and_silent():
    ev = {"kind": "high24", "symbol": "ETHUSDT", "price": 3500.0, "at": NOW, "id": 1, "note": "watch this", "silent": True}
    m = notify.build_market("en", ev)
    assert m["push_body"].endswith("\nNote: watch this") and m["text"].split("\n")[1] == "Note: watch this" and m["silent"] is True
    plain = notify.build_market("en", {k: v for k, v in ev.items() if k not in ("note", "silent")})
    assert "Note" not in plain["text"] and "silent" not in plain


def test_silent_reaches_telegram_and_the_phone_and_the_snooze_keeps_it():
    u, priv, auth = person()
    live.record(px(btc=69000), 1000)
    make(u, level=70000, silent=True, note="hi")
    make(u, level=72000)
    push, tg = FakeNet(), FakeNet()
    send = lambda uu, al, v, ch: notify.send_live(uu, al, v, ch, push, tg)      # noqa: E731
    live.step(px(btc=71000), 1010, send)
    live.step(px(btc=73000), 1020, send)
    sent = {bool(p["json"].get("disable_notification")): p for p in tg.posts}
    assert set(sent) == {True, False}
    assert "Note: hi" in sent[True]["json"]["text"] and "disable_notification" not in sent[False]["json"]
    msgs = [json.loads(decrypt_push(p["data"], priv, auth)) for p in push.posts]
    assert sorted(bool(m.get("silent")) for m in msgs) == [False, True] and all("silent" not in m or m["silent"] is True for m in msgs)
    stored = [s["msg"] for s in users.due_snoozes(time.time() + 10 ** 6)]
    assert sorted(bool(m.get("silent")) for m in stored) == [False, True]


def test_telegram_silent_payload_and_fcm_body():
    class Net:
        def __init__(self):
            self.sent = []

        def post(self, url, json=None, **kw):
            self.sent.append(json)

            class R:
                status_code = 200
            return R()
    n = Net()
    assert telegram.send(5, "hi", n) == "ok" and telegram.send(5, "hi", n, silent=True) == "ok"
    assert "disable_notification" not in n.sent[0] and n.sent[1]["disable_notification"] is True
    loud = fcm._body("tok", {"title": "t", "body": "b", "tag": "x"})["message"]["android"]["notification"]
    quiet = fcm._body("tok", {"title": "t", "body": "b", "tag": "x", "silent": True})["message"]["android"]["notification"]
    assert loud == {"tag": "x"} and quiet["default_sound"] is False and quiet["notification_priority"] == "PRIORITY_LOW" and quiet["tag"] == "x"


def test_the_service_worker_honours_silent():
    import os
    src = open(os.path.join(os.path.dirname(web.__file__), "static", "sw.js"), encoding="utf-8").read()
    assert "d.silent === true" in src and "opts.silent = true" in src


# ---------------------------------------------------------------- market alerts
def test_a_market_alert_keeps_its_extras_and_ends_by_itself():
    u = mk("a@x.com")
    feed(btc=stat(price=95, high=100, low=80))
    a = mt.create_alert(u, {"kind": "high24", "symbol": "BTCUSDT", "note": " go ", "expire_s": 3600, "silent": True})
    assert a["note"] == "go" and a["silent"] is True and a["expired"] is False and a["expires"] > time.time()
    plain = mt.create_alert(u, {"kind": "low24", "symbol": "BTCUSDT"})
    assert plain["note"] == "" and plain["silent"] is False and plain["expires"] == 0
    for kw in ({"note": "x" * 101}, {"expire_s": 7}, {"silent": "no"}):
        with pytest.raises(ValueError):
            mt.create_alert(u, {"kind": "high24", "symbol": "BTCUSDT", **kw})
    sent = []
    assert mt.step(a["expires"] - 1, lambda p, e: sent.append(e)) == []
    feed(btc=stat(price=100, high=100, low=80), now=a["expires"] + 1)
    fired = mt.step(a["expires"], lambda p, e: sent.append(e))                   # its time is up: no message
    assert fired == [] and sent == []
    row = {r["id"]: r for r in mt.alerts(u["id"])}[a["id"]]
    assert row["active"] is False and row["expired"] is True and row["fired_at"] is None


def test_every_kind_of_market_event_carries_the_note_and_silent():
    u = mk("a@x.com")
    r = TM.series(60, 2)
    TM.put_market(r[:59])
    feed(btc=stat(price=95, high=100, low=80, change=9.0), eth=stat(change=1.0, price=50), now=NOW)
    ex = {"note": "n", "silent": True}
    mt.create_alert(u, {"kind": "high24", "symbol": "BTCUSDT", **ex})
    mt.create_alert(u, {"kind": "move_any", "params": {"pct": 5.0, "window": "24h"}, **ex})
    mt.create_alert(u, {"kind": "top_enter", "params": {"n": 1, "window": "24h", "list": "gainers"}, **ex})
    cl = np.asarray(r[:, 3])
    rs = mt.I.rsi(cl, 14)
    level = int((rs[58] + rs[59]) / 2)
    kind = "rsi_up" if rs[58] < level <= rs[59] or rs[58] <= level < rs[59] else "rsi_down"
    if rs[58] != rs[59]:
        mt.create_alert(u, {"kind": kind, "symbol": "BTCUSDT", "tf": "1h", "params": {"level": level}, **ex})
    sent = []
    mt.step(NOW, lambda p, e: sent.append(e))                                   # the first look records the top list
    feed(btc=stat(price=100, high=100, low=80, change=9.0), eth=stat(change=20.0, price=50), now=NOW + 5)
    TM.put_market(r[:60])
    mt.step(NOW + 60, lambda p, e: sent.append(e))
    kinds = {e["kind"] for e in sent}
    assert {"high24", "top_enter", "move_up"} <= kinds
    assert all(e["note"] == "n" and e["silent"] is True for e in sent)


# ---------------------------------------------------------------- old data and the web
def test_alerts_made_before_the_extras_get_the_columns(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "old.db"))
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    con = sqlite3.connect(config.DB_PATH)
    con.execute("CREATE TABLE users(id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT)")
    con.execute("""CREATE TABLE live_alerts(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, symbol TEXT NOT NULL, metric TEXT NOT NULL,
        op TEXT NOT NULL, level REAL NOT NULL, window_min INTEGER NOT NULL DEFAULT 0, armed INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1,
        created INTEGER NOT NULL, fired_at INTEGER, fired_value REAL)""")
    con.execute("""CREATE TABLE market_alerts(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, kind TEXT NOT NULL, symbol TEXT NOT NULL DEFAULT '',
        tf TEXT NOT NULL DEFAULT '', params TEXT NOT NULL, state TEXT NOT NULL DEFAULT '{}', active INTEGER NOT NULL DEFAULT 1, created INTEGER NOT NULL,
        fired_at INTEGER, fired_value REAL)""")
    con.execute("INSERT INTO live_alerts(user_id,symbol,metric,op,level,created) VALUES(1,'BTCUSDT','price','cross_up',70000,5)")
    con.execute("INSERT INTO market_alerts(user_id,kind,params,created) VALUES(1,'high24','{}',5)")
    con.commit(); con.close()
    appdb.init()
    appdb.dispose_all()
    appdb.init()                                                                  # twice is fine (a restart)
    con = sqlite3.connect(config.DB_PATH)
    live_cols = {r[1] for r in con.execute("PRAGMA table_info(live_alerts)")}
    mk_cols = {r[1] for r in con.execute("PRAGMA table_info(market_alerts)")}
    row = con.execute("SELECT level2, note, expires, silent FROM live_alerts").fetchone()
    mrow = con.execute("SELECT note, expires, silent FROM market_alerts").fetchone()
    con.close()
    assert {"level2", "note", "expires", "silent"} <= live_cols and {"note", "expires", "silent"} <= mk_cols
    assert row == (None, "", 0, 0) and mrow == ("", 0, 0)


def test_web_live_and_market_with_the_extras():
    cl = client("m@x.com")
    live.record(px(btc=69000), 1000)
    r = cl.post("/api/live", json={"symbol": "BTCUSDT", "metric": "price", "op": "enter_range", "level": 70000, "level2": 72000, "note": "range", "expire_s": 3600, "silent": True})
    got = r.get_json()
    assert r.status_code == 200 and got["op"] == "enter_range" and got["level2"] == 72000 and got["note"] == "range" and got["silent"] is True and got["expires"] > 0
    assert cl.post("/api/live", json={"symbol": "BTCUSDT", "metric": "price", "op": "enter_range", "level": 72000, "level2": 70000}).status_code == 400
    assert cl.post("/api/live", json={"symbol": "BTCUSDT", "metric": "price", "op": "cross_up", "level": 80000, "expire_s": 12}).status_code == 400
    L = cl.get("/api/live").get_json()
    assert L["expiries"] == list(AE.EXPIRIES) and L["note_max"] == AE.NOTE_MAX and L["range_metrics"] == ["price"] and len(L["alerts"]) == 1
    feed(btc=stat())
    r = cl.post("/api/market/alerts", json={"kind": "high24", "symbol": "BTCUSDT", "note": "hello", "expire_s": 86400, "silent": False})
    assert r.status_code == 200 and r.get_json()["alert"]["note"] == "hello"
    assert cl.post("/api/market/alerts", json={"kind": "high24", "symbol": "BTCUSDT", "note": 7}).status_code == 400
    A = cl.get("/api/market/alerts").get_json()
    assert A["expiries"] == list(AE.EXPIRIES) and A["note_max"] == AE.NOTE_MAX
    pl = cl.get("/api/me").get_json()["plan"]
    assert pl["alert_extras"] is True and pl["live_range"] is True


def test_all_three_plans_have_the_switches_on_for_now():
    for p in ("free", "basic", "max"):
        assert plans.PLANS[p]["alert_extras"] is True and plans.PLANS[p]["live_range"] is True


def test_a_price_on_the_edge_when_the_alert_is_made_counts_as_inside():
    for edge in (100.0, 200.0):
        live.reset()
        u = mk(f"e{edge}@x.com")
        live.record(px(btc=edge), 1000)
        assert r_make(u, "enter_range", 100, 200)["armed"] is False
        assert r_make(u, "exit_range", 100, 200)["armed"] is True


def test_me_shows_the_switches_when_they_are_off(monkeypatch):
    cl = client("m@x.com")
    monkeypatch.setitem(plans.PLANS["max"], "alert_extras", False)
    monkeypatch.setitem(plans.PLANS["max"], "live_range", False)
    pl = cl.get("/api/me").get_json()["plan"]
    assert pl["alert_extras"] is False and pl["live_range"] is False
