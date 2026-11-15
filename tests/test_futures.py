"""Futures numbers (Max): open interest, funding, long/short, top traders, taker, net buying, liquidations.
Read from Binance public data (faked here), shown in the Futures tab, and usable in live alerts."""
import time

import pytest
from fakes import FakeNet, Resp
from app import config, live, liquidations as LQ, market, notify, plans, users, web, runner as RN
import test_live as TL
from test_live import db, mk, make, FR, client   # noqa: F401  (db is the autouse fixture)


class Fut:
    """A fake Binance. routes: path -> data, or an int status code to fail with."""
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, params=None, timeout=None):
        path = url.split("fapi.binance.com")[-1] if "fapi" in url else url[url.index("/", 8):]
        self.calls.append((path, dict(params or {})))
        r = self.routes.get(path)
        if r is None:
            return Resp(404, {})
        return Resp(r, {}) if isinstance(r, int) else Resp(200, r)


FULL = {
    "/fapi/v1/premiumIndex": {"markPrice": "50000", "lastFundingRate": "0.0001", "nextFundingTime": 1700000000000},
    "/fapi/v1/openInterest": {"openInterest": "2000"},
    "/futures/data/globalLongShortAccountRatio": [{"longShortRatio": "1.50"}],
    "/futures/data/topLongShortPositionRatio": [{"longShortRatio": "0.80"}],
    "/futures/data/takerlongshortRatio": [{"buySellRatio": "1.1", "buyVol": "10", "sellVol": "4"},
                                           {"buySellRatio": "0.5", "buyVol": "3", "sellVol": "6"}],
}


# ---------------------------------------------------------------- reading the numbers
def test_all_numbers_are_read_and_worked_out():
    s = Fut(FULL)
    got = market.fetch_futures("BTCUSDT", s)
    v = got["values"]
    assert v["open_interest"] == pytest.approx(2000 * 50000)
    assert v["funding_rate"] == pytest.approx(0.01)                 # 0.0001 = 0.01 %
    assert v["long_short_ratio"] == 1.5 and v["top_trader_ratio"] == 0.8
    assert v["taker_ratio"] == 0.5                                  # the newest row
    assert v["cvd_1h"] == pytest.approx((10 - 4) + (3 - 6))
    assert got["next_funding"] == 1700000000000
    assert all(p["symbol"] == "BTCUSDT" for _, p in s.calls)
    assert set(v) == set(market.FUTURES_METRICS)


def test_a_number_binance_does_not_give_is_left_out_and_the_rest_stay():
    for gone in FULL:
        routes = {k: v for k, v in FULL.items() if k != gone}
        got = market.fetch_futures("ETHUSDT", Fut(routes))
        assert got["values"]                                        # something is still there
    got = market.fetch_futures("NEWUSDT", Fut({"/fapi/v1/premiumIndex": FULL["/fapi/v1/premiumIndex"]}))
    assert set(got["values"]) == {"funding_rate"}                   # new coin: no ratios, no open interest
    assert market.fetch_futures("X", Fut({})) == {"values": {}, "next_funding": None}


def test_errors_and_rubbish_never_break_it():
    bad = {k: 500 for k in FULL}
    assert market.fetch_futures("BTCUSDT", Fut(bad))["values"] == {}
    junk = {"/fapi/v1/premiumIndex": {"markPrice": "x", "lastFundingRate": "nan", "nextFundingTime": None},
            "/fapi/v1/openInterest": {"openInterest": "5"},
            "/futures/data/globalLongShortAccountRatio": [{"longShortRatio": "0"}],
            "/futures/data/topLongShortPositionRatio": "oops",
            "/futures/data/takerlongshortRatio": [{"buySellRatio": "inf", "buyVol": "a", "sellVol": 1}, "x", None]}
    got = market.fetch_futures("BTCUSDT", Fut(junk))
    assert "open_interest" not in got["values"]                     # no mark price: no USD value
    assert "funding_rate" not in got["values"] and "long_short_ratio" not in got["values"] and "top_trader_ratio" not in got["values"]
    assert "taker_ratio" not in got["values"] and got["values"]["cvd_1h"] == 0 and got["next_funding"] is None


def test_store_and_get_keep_a_copy():
    market.futures_reset()
    assert market.futures_get("BTCUSDT") is None
    got = {"values": {"funding_rate": 0.01}, "next_funding": 5}
    market.futures_store("BTCUSDT", got, now=100)
    got["values"]["funding_rate"] = 99
    d = market.futures_get("BTCUSDT")
    assert d == {"ts": 100, "values": {"funding_rate": 0.01}, "next_funding": 5}
    d["values"]["x"] = 1
    assert "x" not in market.futures_get("BTCUSDT")["values"]


# ---------------------------------------------------------------- liquidations
def ev(sym="BTCUSDT", side="SELL", qty="2", price="50000", t=1700000000000):
    return {"e": "forceOrder", "E": t, "o": {"s": sym, "S": side, "q": qty, "z": qty, "p": price, "ap": price, "T": t}}


def test_parse_says_which_side_was_forced_out():
    a = LQ.parse(ev(side="SELL"))
    assert a["side"] == "long" and a["usd"] == 100000 and a["symbol"] == "BTCUSDT" and a["ts"] == 1700000000
    assert LQ.parse(ev(side="BUY"))["side"] == "short"
    import json
    assert LQ.parse(json.dumps(ev()))["usd"] == 100000


@pytest.mark.parametrize("bad", [None, "", "{", [], {}, {"e": "trade"}, {"e": "forceOrder"}, {"e": "forceOrder", "o": {}},
                                 ev(qty="0"), ev(qty="-1"), ev(price="0"), ev(price="x"), ev(side="HOLD"), ev(qty="nan"), 5, "text"])
def test_parse_refuses_rubbish(bad):
    assert LQ.parse(bad) is None


def test_parse_many_takes_one_or_a_list():
    import json
    assert len(LQ.parse_many(json.dumps([ev(), ev(side="BUY"), {"bad": 1}]))) == 2
    assert len(LQ.parse_many(json.dumps(ev()))) == 1 and LQ.parse_many("{") == [] and LQ.parse_many(None) == []


def test_totals_cover_only_the_last_five_minutes():
    LQ.reset()
    now = 1700000000
    LQ.add({"symbol": "BTCUSDT", "side": "long", "usd": 100, "ts": now - 400}, now)     # too old
    LQ.add({"symbol": "BTCUSDT", "side": "long", "usd": 200, "ts": now - 100}, now)
    LQ.add({"symbol": "BTCUSDT", "side": "long", "usd": 50, "ts": now - 10}, now)
    LQ.add({"symbol": "BTCUSDT", "side": "short", "usd": 7, "ts": now - 10}, now)
    LQ.add({"symbol": "ETHUSDT", "side": "short", "usd": 9, "ts": now - 10}, now)
    assert LQ.totals("BTCUSDT", now) == (250, 7)
    assert LQ.totals("ETHUSDT", now) == (0, 9) and LQ.totals("XRPUSDT", now) == (0, 0)
    assert LQ.totals("BTCUSDT", now + 301) == (0, 0)                                      # all aged out


def test_the_stream_is_off_unless_switched_on(monkeypatch):
    monkeypatch.setattr(config, "LIQ_STREAM", False)
    assert LQ.start() is None
    monkeypatch.setattr(config, "LIQ_STREAM", True)
    monkeypatch.setattr(LQ, "available", lambda: False)
    assert LQ.start() is None                                                              # no package: quietly off
    LQ.reset()
    assert LQ.connected() is False


def test_stream_run_loop_reads_messages_and_stops(monkeypatch):
    """A fake websocket module: one message, then a break, then stop."""
    import sys, types, threading, json
    seen = []

    class WS:
        def __init__(self, url, on_message=None, on_open=None):
            self.m, self.o = on_message, on_open

        def run_forever(self, **kw):
            self.o(self)
            self.m(self, json.dumps(ev(t=int(time.time() * 1000))))
            self.m(self, "not json")
            raise OSError("dropped")
    mod = types.ModuleType("websocket")
    mod.WebSocketApp = WS
    monkeypatch.setitem(sys.modules, "websocket", mod)
    LQ.reset()
    stop = threading.Event()
    th = threading.Thread(target=LQ.run_stream, args=(stop, seen.append), daemon=True)
    th.start()
    t0 = time.time()
    while not seen and time.time() - t0 < 3:
        time.sleep(0.01)
    stop.set()
    th.join(5)
    assert not th.is_alive() and len(seen) >= 1 and seen[0]["usd"] == 100000
    assert LQ.totals("BTCUSDT")[0] == 100000
    assert LQ.connected() is False                                                         # it dropped


# ---------------------------------------------------------------- alerts on these numbers
def test_plans_say_who_has_futures():
    assert plans.PLANS["max"]["futures"] and plans.PLANS["basic"]["futures"] and not plans.PLANS["free"]["futures"]


def test_futures_numbers_are_for_futures_plans_only(monkeypatch):
    monkeypatch.setattr(config, "LIQ_STREAM", True)
    u = mk()
    a = make(u, metric="funding_rate", op="cross_up", level=-0.01)       # funding can be negative
    assert a["metric"] == "funding_rate"
    for m in market.FUTURES_METRICS + ("liq_long", "liq_short"):
        assert m in live.metrics_for(u)
    monkeypatch.setitem(plans.PLANS["basic"], "futures", False)
    b = mk("b@x.com", "basic")
    assert set(live.metrics_for(b)) == {"price"}
    with pytest.raises(ValueError, match="not available"):
        make(b, metric="open_interest")
    make(b)                                                              # price still fine


@pytest.mark.parametrize("kw", [
    {"metric": "long_short_ratio", "level": -1}, {"metric": "open_interest", "level": 0},
    {"metric": "funding_rate", "op": "move_up", "level": 3, "window_min": 60},
    {"metric": "taker_ratio", "op": "move_down", "level": 3, "window_min": 60},
    {"metric": "cvd_1h", "op": "move_up", "level": 3, "window_min": 60},
    {"metric": "liq_long", "op": "move_up", "level": 3, "window_min": 60},
    {"metric": "funding_rate", "level": 1e13}, {"metric": "funding_rate", "level": "x"},
])
def test_bad_futures_alerts_are_refused(kw):
    with pytest.raises(ValueError):
        make(mk(), **kw)


def test_funding_cross_fires_once_with_the_right_text():
    u = mk()
    users.save_prefs(u["id"], ["BTCUSDT"], ["1h"], False, False)
    live.record({"BTCUSDT": {"funding_rate": 0.005}}, 100)
    a = make(u, metric="funding_rate", op="cross_up", level=0.01)
    assert a["armed"] is True
    sent = []
    fired = live.step({"BTCUSDT": {"funding_rate": 0.012}}, 110, sender=lambda *x: sent.append(x))
    assert len(fired) == 1 and sent[0][2] == 0.012
    assert live.step({"BTCUSDT": {"funding_rate": 0.02}}, 120, sender=lambda *x: sent.append(x)) == []
    msg = notify.build_live("en", sent[0][1], sent[0][2], None)
    assert msg["title"] == "BTCUSDT Funding rate crossed up 0.0100%" and "Funding rate now 0.0120%" in msg["push_body"]


def test_open_interest_move_uses_history():
    u = mk()
    make(u, metric="open_interest", op="move_up", level=5, window_min=15)
    assert live.step({"BTCUSDT": {"open_interest": 1_000_000_000}}, 5000) == []             # first look: no past yet
    assert live.step({"BTCUSDT": {"open_interest": 1_040_000_000}}, 5900) == []              # +4 % in 15 min: not enough
    f = live.step({"BTCUSDT": {"open_interest": 1_060_000_000}}, 5900 + 5)                   # +6 % against the sample 15 min back
    assert len(f) == 1 and f[0][2] == pytest.approx(6.0, abs=0.1)
    msg = notify.build_live("en", f[0][1], 1_060_000_000, f[0][2])
    assert msg["title"].startswith("BTCUSDT Open interest rose ") and msg["title"].endswith("% in 15 min") and "now 1.06B" in msg["push_body"]


def test_liquidation_alert_fires_from_the_totals(monkeypatch):
    monkeypatch.setattr(config, "LIQ_STREAM", True)
    u = mk()
    live.record({"BTCUSDT": {"liq_long": 0}}, 100)
    make(u, metric="liq_long", op="cross_up", level=1_000_000)
    f = live.step({"BTCUSDT": {"liq_long": 2_500_000}}, 110)
    assert len(f) == 1 and notify.fmt_metric("liq_long", 2_500_000) == "2.50M"


@pytest.mark.parametrize("m,x,out", [
    ("funding_rate", 0.01, "0.0100%"), ("funding_rate", -0.0123, "-0.0123%"), ("taker_ratio", 1.2345, "1.23"),
    ("long_short_ratio", 2, "2.00"), ("open_interest", 3.5e9, "3.50B"), ("open_interest", 2.5e6, "2.50M"),
    ("cvd_1h", -4200, "-4.2K"), ("cvd_1h", 12.5, "12.50"), ("price", 70000, "70,000.00"), ("price", 0.5, "0.500000"),
])
def test_number_text(m, x, out):
    assert notify.fmt_metric(m, x) == out


# ---------------------------------------------------------------- the runner
def test_runner_reads_the_pairs_people_have_and_fires(monkeypatch):
    market.futures_reset()
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT"])
    u = mk()                                                           # Max, pair BTCUSDT
    free = mk("f@x.com", "free")
    users.save_prefs(free["id"], ["ETHUSDT"], ["1h"], False, False)
    rn = RN.Runner(session=Fut(FULL))
    assert rn.futures_symbols() == {"BTCUSDT"}                         # a Free person's pair is not read
    make(u, symbol="ETHUSDT", metric="funding_rate", op="cross_down", level=0.5)
    assert rn.futures_symbols() == {"BTCUSDT", "ETHUSDT"}
    make(u, metric="price")
    assert rn.futures_symbols() == {"BTCUSDT", "ETHUSDT"}
    rn.futures_tick(2000)
    assert market.futures_get("BTCUSDT")["values"]["long_short_ratio"] == 1.5 and market.futures_get("ETHUSDT")
    sent = []
    monkeypatch.setattr(notify, "send_live", lambda uu, a, v, ch: sent.append((a["metric"], v)))
    rn.futures_tick(2060)                                              # funding 0.01 is below 0.5 but was never above: no cross
    assert sent == []


def test_runner_futures_tick_survives_a_pair_failing_and_nothing_to_do():
    market.futures_reset()
    rn = RN.Runner(session=Fut({}))
    assert rn.futures_tick(1) == []                                    # nobody: no call
    assert rn.session.calls == []
    mk()
    assert rn.futures_tick(1) == []                                    # Binance gives nothing: nothing stored
    assert market.futures_get("BTCUSDT") is None


def test_runner_adds_liquidation_totals_to_live_tick(monkeypatch):
    LQ.reset()
    monkeypatch.setattr(config, "LIQ_STREAM", True)
    LQ._state["connected"] = True
    now = time.time()
    LQ.add({"symbol": "BTCUSDT", "side": "long", "usd": 3_000_000, "ts": now - 5}, now)
    u = mk()
    live.record({"BTCUSDT": {"liq_long": 0}}, now - 10)
    make(u, metric="liq_long", op="cross_up", level=1_000_000)
    sent = []
    monkeypatch.setattr(notify, "send_live", lambda uu, a, v, ch: sent.append((a["metric"], v)))
    rn = RN.Runner(session=Fut({"/fapi/v1/ticker/price": [{"symbol": "BTCUSDT", "price": "1"}]}))
    rn.live_tick(now)
    assert sent == [("liq_long", 3_000_000)]
    LQ.reset()


# ---------------------------------------------------------------- the web
def test_web_futures_page_for_max_only_and_only_my_pairs():
    market.futures_reset()
    LQ.reset()
    cl = client()
    u = users.user_by_email("w@x.com")
    users.save_prefs(u["id"], ["BTCUSDT", "ETHUSDT"], ["1h"], False, False)
    market.futures_store("BTCUSDT", {"values": {"funding_rate": 0.01}, "next_funding": 7}, now=1234)
    market.futures_store("XRPUSDT", {"values": {"funding_rate": 0.5}, "next_funding": 7}, now=1234)
    j = cl.get("/api/futures").get_json()
    assert set(j["pairs"]) == {"BTCUSDT", "ETHUSDT"} and j["liq_on"] is False
    assert j["pairs"]["BTCUSDT"] == {"values": {"funding_rate": 0.01}, "ts": 1234, "next_funding": 7}
    assert j["pairs"]["ETHUSDT"] == {"values": {}, "ts": None, "next_funding": None}
    LQ._state["connected"] = True
    LQ.add({"symbol": "BTCUSDT", "side": "short", "usd": 5, "ts": time.time()})
    j = cl.get("/api/futures").get_json()
    assert j["liq_on"] is True and j["pairs"]["BTCUSDT"]["liq"] == {"long": 0, "short": 5}
    LQ.reset()
    assert cl.get("/api/me").get_json()["plan"]["futures"] is True
    assert "open_interest" in cl.get("/api/live").get_json()["metrics"]


def test_web_free_person_gets_no_futures():
    cl = client("fr@x.com", "free")
    assert cl.get("/api/futures").status_code == 403
    assert cl.get("/api/me").get_json()["plan"]["futures"] is False


def test_web_futures_needs_login_and_the_notice():
    cl = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    assert cl.get("/api/futures").status_code == 401
    cl = client()
    with cl.session_transaction() as s:
        s["ack_at"] = time.time() - 5 * 3600
    assert cl.get("/api/futures").status_code == 403


def test_web_a_basic_person_without_futures_cannot_make_a_futures_alert(monkeypatch):
    monkeypatch.setitem(plans.PLANS["basic"], "futures", False)
    cl = client("b@x.com", "basic")
    r = cl.post("/api/live", json={"symbol": "BTCUSDT", "metric": "funding_rate", "op": "cross_up", "level": 0.01})
    assert r.status_code == 400
    assert set(cl.get("/api/live").get_json()["metrics"]) == {"price"}


def test_liquidation_numbers_are_offered_only_when_the_stream_is_on(monkeypatch):
    u = mk()
    monkeypatch.setattr(config, "LIQ_STREAM", False)
    assert "liq_long" not in live.metrics_for(u) and "liq_short" not in live.metrics_for(u) and "open_interest" in live.metrics_for(u)
    with pytest.raises(ValueError, match="not available"):
        make(u, metric="liq_long", level=1000)
    monkeypatch.setattr(config, "LIQ_STREAM", True)
    assert {"liq_long", "liq_short"} <= set(live.metrics_for(u))
    make(u, metric="liq_short", level=1000)
