"""Whale moves (Max): big trades, big liquidations, top traders turning, on-chain moves. Information only."""
import json
import time

import pytest
from fakes import FakeNet, new_device, decrypt_push, Resp
import dbq
from app import config, liquidations as LQ, market, notify, plans, users, web, whales, runner as RN
from test_live import db, mk, FR, client      # noqa: F401  (db is the autouse fixture)
from test_futures import Fut


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    whales.reset()
    LQ.reset()
    monkeypatch.setattr(config, "WHALE_ALERT_KEY", "")
    yield
    whales.reset()


def person(email="a@x.com", plan=None, on=True, mn=1_000_000, kinds=None, pairs=("BTCUSDT",)):
    u = mk(email, plan)
    users.save_prefs(u["id"], list(pairs), ["1h"], True, True)
    u = users.get_user(u["id"])
    priv, sub, auth = new_device()
    users.add_push(u["id"], f"https://push.example/{email}", sub["p256dh"], sub["auth"])
    users.link_telegram(users.new_tg_token(u["id"]), 100)
    if plan != "free":
        whales.set_prefs(u, {"enabled": on, "min_usd": mn, "kinds": kinds or list(whales.KINDS)})
    return u, priv, auth


def trade(a=1, p="50000", q="30", m=False, t=1700000000000):
    return {"a": a, "p": p, "q": q, "m": m, "T": t}


# ---------------------------------------------------------------- reading events
def test_a_big_trade_is_an_event_with_the_right_side():
    e = whales.parse_agg_trade("BTCUSDT", trade())
    assert e["kind"] == "trade" and e["side"] == "buy" and e["usd"] == 1_500_000 and e["price"] == 50000 and e["ts"] == 1700000000
    assert e["id"] == "t-BTCUSDT-1"
    assert whales.parse_agg_trade("BTCUSDT", trade(m=True))["side"] == "sell"     # buyer was the resting order: the seller hit it


@pytest.mark.parametrize("bad", [None, {}, "x", trade(q="0"), trade(p="0"), trade(q="1"), trade(p="x"), trade(q="nan"), trade(p="inf"),
                                 {"a": 1, "p": "50000", "q": "30"}, {"p": "5", "q": "5", "T": 1}, trade(q="-5")])
def test_small_or_broken_trades_are_ignored(bad):
    assert whales.parse_agg_trade("BTCUSDT", bad) is None


def test_liquidation_events_become_whale_events_only_when_big():
    ev = {"symbol": "BTCUSDT", "side": "long", "usd": 2_000_000, "price": 50000, "ts": 1700000000.5}
    w = whales.parse_liq(ev)
    assert w["kind"] == "liq" and w["side"] == "long" and w["usd"] == 2_000_000
    assert whales.parse_liq(dict(ev, usd=99_999)) is None and whales.parse_liq({}) is None and whales.parse_liq(None) is None


def chain(**kw):
    t = {"symbol": "btc", "amount": 100, "amount_usd": 6_000_000, "timestamp": 1700000000, "hash": "abc",
         "from": {"owner": "unknown", "owner_type": "unknown"}, "to": {"owner": "binance", "owner_type": "exchange"}}
    t.update(kw)
    return t


def test_chain_moves(monkeypatch):
    e = whales.parse_chain(chain())
    assert e["symbol"] == "BTCUSDT" and e["coin"] == "BTC" and e["usd"] == 6_000_000 and e["src"] == "unknown" and e["dst"] == "binance"
    assert whales.parse_chain(chain(symbol="shib")) is None                       # not on our list
    assert whales.parse_chain(chain(amount_usd=10)) is None
    assert whales.parse_chain(chain(amount=0)) is None and whales.parse_chain(chain(amount_usd="x")) is None
    assert whales.parse_chain(chain(timestamp=None)) is None and whales.parse_chain({}) is None and whales.parse_chain(None) is None
    e = whales.parse_chain(chain(**{"from": {"owner": "<b>evil</b>\x00" + "x" * 80}, "to": None}))
    assert "<" not in e["src"] and ">" not in e["src"] and "\x00" not in e["src"] and len(e["src"]) <= 30 and e["dst"] == ""


def test_top_traders_turning():
    assert whales.top_cross("BTCUSDT", 0.8, 100) is None                           # first look: no change known
    assert whales.top_cross("BTCUSDT", 0.9, 110) is None                           # still short
    e = whales.top_cross("BTCUSDT", 1.2, 120)
    assert e["kind"] == "top" and e["side"] == "long" and e["usd"] is None and e["ratio"] == 1.2
    assert whales.top_cross("BTCUSDT", 1.5, 130) is None                           # still long
    assert whales.top_cross("BTCUSDT", 0.99, 140)["side"] == "short"
    assert whales.top_cross("BTCUSDT", 1.0, 150)["side"] == "long"                 # exactly 1 counts as long
    for bad in (None, 0, -1, float("nan"), float("inf"), "1.5", True):
        assert whales.top_cross("ETHUSDT", bad, 1) is None
    assert whales.top_cross("ETHUSDT", 0.5, 1) is None and whales.top_cross("ETHUSDT", 2, 2)["side"] == "long"   # the bad ones left no trace


def test_the_feed_keeps_each_event_once_and_has_a_limit():
    e = whales.parse_agg_trade("BTCUSDT", trade())
    assert whales.add_event(dict(e)) is True and whales.add_event(dict(e)) is False and whales.add_event(None) is False
    for i in range(2, whales.FEED_SIZE + 50):
        whales.add_event(whales.parse_agg_trade("BTCUSDT", trade(a=i)))
    assert len(whales._feed) == whales.FEED_SIZE and whales._feed[-1]["seq"] == whales.FEED_SIZE + 49 - 0 and len(whales._seen) == len(whales._seen_set)


# ---------------------------------------------------------------- the person's choices
def test_defaults_and_saving():
    u = mk()
    assert whales.get_prefs(u["id"]) == {"enabled": False, "min_usd": 1_000_000, "kinds": ["trade", "liq", "top", "chain"]}
    p = whales.set_prefs(u, {"enabled": True, "min_usd": 250000, "kinds": ["top", "trade"]})
    assert p == {"enabled": True, "min_usd": 250000, "kinds": ["trade", "top"]}      # kept in the usual order
    assert whales.get_prefs(u["id"]) == p
    assert whales.set_prefs(u, {"enabled": False, "min_usd": "500000", "kinds": ["liq"]})["min_usd"] == 500000


@pytest.mark.parametrize("bad", [{}, {"enabled": 1, "min_usd": 1000000, "kinds": ["trade"]}, {"enabled": True, "min_usd": 12345, "kinds": ["trade"]},
                                 {"enabled": True, "min_usd": "x", "kinds": ["trade"]}, {"enabled": True, "min_usd": None, "kinds": ["trade"]},
                                 {"enabled": True, "min_usd": 1000000, "kinds": []}, {"enabled": True, "min_usd": 1000000, "kinds": ["nope"]},
                                 {"enabled": True, "min_usd": 1000000, "kinds": "trade"}, {"enabled": True, "min_usd": 1000000, "kinds": [1]},
                                 {"enabled": True, "min_usd": 1000000}])
def test_bad_choices_are_refused(bad):
    u = mk()
    with pytest.raises(ValueError):
        whales.set_prefs(u, bad)
    assert whales.get_prefs(u["id"])["enabled"] is False


def test_free_cannot_and_basic_can(monkeypatch):
    with pytest.raises(ValueError, match="does not have whale"):
        whales.set_prefs(mk("f@x.com", "free"), {"enabled": True, "min_usd": 1000000, "kinds": ["trade"]})
    assert plans.PLANS["basic"]["whales"] and plans.PLANS["max"]["whales"] and not plans.PLANS["free"]["whales"]
    whales.set_prefs(mk("b@x.com", "basic"), {"enabled": True, "min_usd": 1000000, "kinds": ["trade"]})


def test_subscribers_need_the_plan_and_the_switch():
    a, _, _ = person("a@x.com")
    person("off@x.com", on=False)
    b, _, _ = person("b@x.com")
    users.set_plan(b["id"], "free")                                  # lost the plan after switching on
    assert [u["email"] for u, _ in whales.subscribers()] == ["a@x.com"]


# ---------------------------------------------------------------- telling people
def test_the_message_and_who_gets_it():
    u, priv, auth = person()
    big = whales.parse_agg_trade("BTCUSDT", trade(q="60"))                           # 3M buy
    whales.add_event(big)
    push, tg = FakeNet(), FakeNet()
    assert notify.whale_dispatch(big, 1000, push, tg) == 1
    m = json.loads(decrypt_push(push.posts[0]["data"], priv, auth))
    assert m == {"title": "BTCUSDT big buy $3.00M", "body": "At 50,000.00", "tag": f"whale-{big['seq']}", "url": "/?tab=whales"}
    assert tg.posts[0]["json"]["text"] == f"BTCUSDT big buy $3.00M\nAt 50,000.00\n{config.NOTICE}"
    assert users.snooze_count(u["id"]) == 1
    assert users.due_snoozes(time.time() + 301)[0]["tf"] == "whale"


def test_texts_for_each_kind():
    base = {"symbol": "ETHUSDT", "seq": 4, "ts": 1.0}
    cases = [
        (dict(kind="trade", side="sell", usd=2.5e6, price=3000.0), "ETHUSDT big sell $2.50M", "At 3,000.00"),
        (dict(kind="liq", side="long", usd=1.2e6, price=3000.0), "ETHUSDT longs liquidated $1.20M", "At 3,000.00"),
        (dict(kind="liq", side="short", usd=1.2e6, price=None), "ETHUSDT shorts liquidated $1.20M", ""),
        (dict(kind="top", side="long", usd=None, ratio=1.234), "ETHUSDT top traders turned net long", "Top traders long/short now 1.23"),
        (dict(kind="top", side="short", usd=None, ratio=0.9), "ETHUSDT top traders turned net short", "Top traders long/short now 0.90"),
        (dict(kind="chain", usd=6e6, coin="ETH", src="", dst="binance"), "ETH $6.00M moved on-chain", "From unknown wallet to binance"),
    ]
    for ev, title, body in cases:
        m = notify.build_whale("en", dict(base, **ev))
        assert (m["title"], m["push_body"]) == (title, body), ev
        assert m["text"].endswith(config.NOTICE) and "\n\n" not in m["text"]


def test_size_pair_kind_and_plan_filters():
    small_pref, _, _ = person("s@x.com", mn=250_000)
    big_pref, _, _ = person("b@x.com", mn=5_000_000)
    eth_only, _, _ = person("e@x.com", pairs=("ETHUSDT",))
    trades_off, _, _ = person("t@x.com", kinds=["liq"])
    off, _, _ = person("o@x.com", on=False)
    ev = whales.parse_agg_trade("BTCUSDT", trade(q="30"))                                # 1.5M
    whales.add_event(ev)
    push, tg = FakeNet(), FakeNet()
    assert notify.whale_dispatch(ev, 1000, push, tg) == 1                                  # only the 250K person
    assert {p["url"] for p in push.posts} == {"https://push.example/s@x.com"}
    top = whales.top_cross("BTCUSDT", 0.5, 1) or whales.top_cross("BTCUSDT", 2, 2)
    whales.add_event(top)
    push2 = FakeNet()
    assert notify.whale_dispatch(top, 1000, push2, FakeNet()) == 2                         # no size on this one: both BTC followers with "top" on
    assert {p["url"] for p in push2.posts} == {"https://push.example/s@x.com", "https://push.example/b@x.com"}


def test_a_person_is_told_at_most_so_many_times_an_hour(monkeypatch):
    monkeypatch.setattr(config, "WHALE_MAX_PER_HOUR", 3)
    u, _, _ = person()
    push = FakeNet()
    told = []
    for i in range(5):
        ev = whales.parse_agg_trade("BTCUSDT", trade(a=i + 1))
        whales.add_event(ev)
        told.append(notify.whale_dispatch(ev, 1000 + i, push, FakeNet()))
    assert told == [1, 1, 1, 0, 0] and len(whales.feed_for(u, whales.get_prefs(u["id"]))) == 5     # the feed still shows all
    ev = whales.parse_agg_trade("BTCUSDT", trade(a=99))
    whales.add_event(ev)
    assert notify.whale_dispatch(ev, 1000 + 3601, push, FakeNet()) == 1                    # an hour later: fine again


def test_one_failing_person_does_not_stop_the_rest(monkeypatch):
    person("a@x.com")
    person("b@x.com")
    calls = []

    def boom(u, ev, *a):
        calls.append(u["email"])
        raise OSError("down")
    monkeypatch.setattr(notify, "send_whale", boom)
    ev = whales.parse_agg_trade("BTCUSDT", trade())
    whales.add_event(ev)
    assert notify.whale_dispatch(ev, 1) == 0 and sorted(calls) == ["a@x.com", "b@x.com"]


def test_the_feed_shows_my_pairs_my_size_newest_first():
    u, _, _ = person(mn=1_000_000)
    for i, q in enumerate(["30", "1", "40"], 1):                                           # 1.5M, 50K (dropped), 2M
        whales.add_event(whales.parse_agg_trade("BTCUSDT", trade(a=i, q=q)))
    whales.add_event(whales.parse_agg_trade("ETHUSDT", trade(a=9, p="3000", q="5000")))      # other pair
    got = whales.feed_for(u, whales.get_prefs(u["id"]))
    assert [round(e["usd"]) for e in got] == [2_000_000, 1_500_000]
    assert len(whales.feed_for(u, whales.get_prefs(u["id"]), limit=1)) == 1


# ---------------------------------------------------------------- the runner
class Trades:
    """Fake Binance trades for the runner: a list of rows, served by fromId."""
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url.split("fapi.binance.com")[-1], dict(params or {})))
        if "whale-alert" in url:
            return Resp(200, self.chain)
        if params.get("fromId") is None:
            return Resp(200, self.rows[-1:])
        return Resp(200, [r for r in self.rows if r["a"] >= params["fromId"]][:params["limit"]])


def test_runner_starts_from_now_then_finds_new_big_trades(monkeypatch):
    person()
    monkeypatch.setattr(notify, "whale_dispatch", lambda ev, now=None, *a: None)
    old = trade(a=1, q="90", t=int(1000 * 1000))
    sess = Trades([old])
    rn = RN.Runner(session=sess)
    assert rn.whale_tick(1000) == []                                                      # first look: only learns where "now" is
    assert rn._agg_last == {"BTCUSDT": 1}
    sess.rows += [trade(a=2, q="40", t=1001 * 1000), trade(a=3, q="1", t=1002 * 1000), trade(a=4, q="50", m=True, t=1003 * 1000)]
    got = rn.whale_tick(1005)
    assert [(e["id"], e["side"]) for e in got] == [("t-BTCUSDT-2", "buy"), ("t-BTCUSDT-4", "sell")]
    assert rn._agg_last["BTCUSDT"] == 4 and rn.whale_tick(1010) == []                    # nothing new, nothing repeated
    assert sess.calls[0][1] == {"symbol": "BTCUSDT", "limit": 1}


def test_runner_ignores_stale_trades_and_forgets_unfollowed_pairs(monkeypatch):
    u, _, _ = person()
    monkeypatch.setattr(notify, "whale_dispatch", lambda *a, **k: None)
    sess = Trades([trade(a=1, t=1000 * 1000)])
    rn = RN.Runner(session=sess)
    rn.whale_tick(1000)
    sess.rows.append(trade(a=2, q="40", t=1001 * 1000))
    assert rn.whale_tick(1001 + 400) == []                                                # 400 s old: too late to be news
    whales.set_prefs(u, {"enabled": False, "min_usd": 1000000, "kinds": ["trade"]})
    rn.whale_tick(2000)
    assert rn._agg_last == {}


def test_runner_makes_no_call_when_nobody_follows():
    rn = RN.Runner(session=Trades([]))
    assert rn.whale_tick(1) == [] and rn.session.calls == []


def test_runner_survives_a_failing_pair():
    person(pairs=("BTCUSDT", "ETHUSDT"))
    rn = RN.Runner(session=Fut({}))                                                       # every call 404s
    assert rn.whale_tick(1) == []


def test_runner_chain_needs_the_key_and_a_follower(monkeypatch):
    person()
    monkeypatch.setattr(notify, "whale_dispatch", lambda *a, **k: None)
    sess = Trades([])
    sess.chain = {"result": "success", "count": 2, "transactions": [chain(timestamp=995, hash="h1"), chain(timestamp=996, hash="h2", amount_usd=5)]}
    import requests
    monkeypatch.setattr(requests, "get", sess.get, raising=False)
    rn = RN.Runner(session=sess)
    assert rn.whale_tick(1000) == []                                                      # no key: off
    monkeypatch.setattr(config, "WHALE_ALERT_KEY", "k")
    got = rn.whale_tick(1000)
    assert [e["id"] for e in got] == ["c-h1"] and rn._chain_since == 996
    assert rn.whale_tick(1010) == []                                                      # asked too soon
    assert rn.whale_tick(1070) == []                                                      # asked again: same one is not repeated
    call = [c for c in sess.calls if "whale-alert" in c[0]][0]
    assert call[1]["api_key"] == "k" and call[1]["min_value"] == 500000 and call[1]["start"] == 880


def test_chain_service_errors_are_handled(monkeypatch):
    monkeypatch.setattr(config, "WHALE_ALERT_KEY", "k")
    with pytest.raises(RuntimeError):
        whales.fetch_chain(1, type("S", (), {"get": lambda self, *a, **k: Resp(401, {})})())
    with pytest.raises(RuntimeError):
        whales.fetch_chain(1, type("S", (), {"get": lambda self, *a, **k: Resp(200, {"result": "error"})})())
    assert whales.fetch_chain(1, type("S", (), {"get": lambda self, *a, **k: Resp(200, {"result": "success", "transactions": "x"})})()) == []
    person()
    rn = RN.Runner(session=type("S", (), {"get": lambda self, *a, **k: Resp(500, {})})())
    assert rn.whale_tick(1) == []


def test_top_traders_turning_comes_from_the_futures_reading(monkeypatch):
    person(kinds=["top"])
    sent = []
    monkeypatch.setattr(notify, "whale_dispatch", lambda ev, now=None, *a: sent.append(ev["side"]))
    market.futures_reset()
    for ratio in ("0.8", "0.9", "1.3"):
        routes = dict(__import__("test_futures").FULL)
        routes["/futures/data/topLongShortPositionRatio"] = [{"longShortRatio": ratio}]
        RN.Runner(session=Fut(routes)).futures_tick(100)
    assert sent == ["long"]


def test_a_big_liquidation_from_the_stream_is_a_whale_event(monkeypatch):
    person()
    sent = []
    monkeypatch.setattr(notify, "whale_dispatch", lambda ev, now=None, *a: sent.append(ev))
    rn = RN.Runner(session=FakeNet())
    ev = {"symbol": "BTCUSDT", "side": "short", "usd": 3e6, "price": 50000.0, "ts": time.time()}
    rn.on_liquidation(ev)
    rn.on_liquidation(ev)                                                                  # the same again: once
    rn.on_liquidation(dict(ev, usd=500, ts=ev["ts"] + 1))
    assert len(sent) == 1 and sent[0]["kind"] == "liq" and sent[0]["side"] == "short"


# ---------------------------------------------------------------- the web
def test_web_page_and_saving():
    cl = client()
    u = users.user_by_email("w@x.com")
    ev = whales.parse_agg_trade("BTCUSDT", trade(q="60"))
    whales.add_event(ev)
    j = cl.get("/api/whales").get_json()
    assert j["prefs"]["enabled"] is False and j["options"] == list(whales.MIN_OPTIONS) and j["kinds"] == list(whales.KINDS)
    assert j["chain_on"] is False and j["liq_on"] is False
    assert j["feed"] == [{"kind": "trade", "symbol": "BTCUSDT", "ts": 1700000000, "title": "BTCUSDT big buy $3.00M", "body": "At 50,000.00"}]
    r = cl.post("/api/whales", json={"enabled": True, "min_usd": 5000000, "kinds": ["trade", "chain"]})
    assert r.status_code == 200 and r.get_json() == {"enabled": True, "min_usd": 5000000, "kinds": ["trade", "chain"]}
    assert whales.get_prefs(u["id"])["min_usd"] == 5000000
    assert cl.get("/api/whales").get_json()["feed"] == []                                # 3M is under the new 5M
    assert cl.post("/api/whales", json={"enabled": True, "min_usd": 7, "kinds": ["trade"]}).status_code == 400
    assert cl.get("/api/me").get_json()["plan"]["whales"] is True


def test_web_free_person_and_login_and_notice():
    assert client("f@x.com", "free").get("/api/whales").status_code == 403
    f = client("g@x.com", "free")
    assert f.post("/api/whales", json={"enabled": True, "min_usd": 1000000, "kinds": ["trade"]}).status_code == 400
    assert f.get("/api/me").get_json()["plan"]["whales"] is False
    anon = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    assert anon.get("/api/whales").status_code == 401 and anon.post("/api/whales", json={}).status_code == 401
    cl = client()
    with cl.session_transaction() as s:
        s["ack_at"] = time.time() - 5 * 3600
    assert cl.get("/api/whales").status_code == 403 and cl.post("/api/whales", json={}).status_code == 403


def test_web_opening_the_page_stops_the_snooze():
    cl = client()
    u = users.user_by_email("w@x.com")
    users.add_snooze(u["id"], "BTCUSDT", "whale", 5, {"title": "t"})
    assert users.snooze_count(u["id"]) == 1
    cl.get("/api/whales")
    assert users.snooze_count(u["id"]) == 0


def test_web_chain_switch_shows_when_a_key_is_set(monkeypatch):
    monkeypatch.setattr(config, "WHALE_ALERT_KEY", "k")
    assert client().get("/api/whales").get_json()["chain_on"] is True


def test_deleting_the_account_removes_the_choices():
    cl = client()
    u = users.user_by_email("w@x.com")
    cl.post("/api/whales", json={"enabled": True, "min_usd": 1000000, "kinds": ["trade"]})
    assert cl.post("/api/account/delete", json={"password": "password1"}).status_code == 200
    assert dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM whale_prefs").fetchone()[0]) == 0


def test_a_trade_exactly_the_chosen_size_counts():
    u, _, _ = person(mn=1_000_000)
    ev = whales.parse_agg_trade("BTCUSDT", trade(p="50000", q="20"))                        # exactly 1,000,000
    assert ev["usd"] == 1_000_000
    assert whales.wants(u, whales.get_prefs(u["id"]), ev) is True
    assert whales.wants(u, whales.get_prefs(u["id"]), dict(ev, usd=999_999)) is False


def test_only_pairs_on_the_list_are_read(monkeypatch):
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT"])
    u, _, _ = person()
    dbq.run(lambda c: c.execute("UPDATE users SET pairs=? WHERE id=?", (json.dumps(["BTCUSDT", "XYZUSDT"]), u["id"])))
    assert whales.symbols_for("trade") == {"BTCUSDT"}
