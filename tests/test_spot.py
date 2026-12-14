"""Spot and Futures per followed pair. A futures pair is written BTCUSDT; the same coin on the SPOT market is BTCUSDT.SPOT.
Each one is its own pair: its own candles, its own alerts, and it counts against the plan's number of pairs."""
import pytest

from app import config, data, market, mock_trade, plans, users
from app import main as app_main
from test_launch_fixes import make_app, signup, PW            # noqa: F401
from test_live import db                                       # noqa: F401  (autouse database)


class Resp:
    def __init__(self, code, js):
        self.status_code, self._j, self.headers, self.text = code, js, {}, ""

    def json(self):
        return self._j


class Net:
    def __init__(self, **routes):
        self.calls, self.routes = [], routes

    def get(self, url, params=None, timeout=None, headers=None):
        self.calls.append((url, dict(params or {})))
        for k, v in self.routes.items():
            if k in url:
                return Resp(200, v)
        return Resp(404, {})


@pytest.fixture(autouse=True)
def lists(monkeypatch):
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT", "NOSPOTUSDT"])
    monkeypatch.setattr(config, "SPOT_CATALOG", ["BTCUSDT", "ETHUSDT"])


def follow(u, pairs, tfs=("1h",)):
    return users.save_prefs(u["id"], list(pairs), list(tfs), False, False)


def person(plan="max", email=None):
    u = users.create_user(email or plan + "@x.com", PW, True)
    return users.set_plan(u["id"], plan)


def test_the_names():
    assert config.is_spot("BTCUSDT.SPOT") and not config.is_spot("BTCUSDT")
    assert config.base_of("BTCUSDT.SPOT") == "BTCUSDT" and config.base_of("BTCUSDT") == "BTCUSDT"
    assert config.valid_pair("BTCUSDT") and config.valid_pair("BTCUSDT.SPOT") and config.valid_pair("NOSPOTUSDT")
    assert not config.valid_pair("NOSPOTUSDT.SPOT")                # a coin with no spot market cannot be followed on spot
    assert not config.valid_pair("FOOUSDT.SPOT") and not config.valid_pair("btcusdt.spot") and not config.valid_pair(None)
    assert config.spot_pairs() == ["BTCUSDT.SPOT", "ETHUSDT.SPOT"]


def test_labels_say_spot_and_say_futures_only_when_both_are_followed():
    assert config.pair_label("BTCUSDT.SPOT") == "BTCUSDT (Spot)"
    assert config.pair_label("BTCUSDT") == "BTCUSDT"
    assert config.pair_label("BTCUSDT", ["BTCUSDT", "BTCUSDT.SPOT"]) == "BTCUSDT (Futures)"
    assert config.pair_label("ETHUSDT", ["BTCUSDT", "BTCUSDT.SPOT", "ETHUSDT"]) == "ETHUSDT"


def test_a_person_can_follow_both_markets_of_one_coin_and_each_one_counts():
    u = person("max")
    assert users.clean_pairs(["BTCUSDT", "BTCUSDT.SPOT"]) == ["BTCUSDT", "BTCUSDT.SPOT"]
    with pytest.raises(ValueError, match="not on the list"):
        users.clean_pairs(["NOSPOTUSDT.SPOT"])
    free = person("free")
    with pytest.raises(ValueError, match="at most 2 pairs"):
        follow(free, ["BTCUSDT", "BTCUSDT.SPOT", "ETHUSDT"])
    follow(free, ["BTCUSDT", "BTCUSDT.SPOT"])                       # two markets of one coin = two pairs: fits Free's 2


def test_spot_candles_come_from_the_spot_market(monkeypatch):
    row = [1700000000000, "1", "2", "0.5", "1.5", "10", 0, 0, 0]
    net = Net(**{"/klines": [row]})
    data.fetch_klines("BTCUSDT.SPOT", "1h", 1700000000000, session=net)
    data.fetch_klines("BTCUSDT", "1h", 1700000000000, session=net)
    (u1, p1), (u2, p2) = net.calls
    assert u1 == config.BINANCE_SPOT + "/api/v3/klines" and p1["symbol"] == "BTCUSDT"
    assert u2 == config.BINANCE_FAPI + "/fapi/v1/klines" and p2["symbol"] == "BTCUSDT"


def test_the_two_markets_keep_separate_candles():
    step = config.tf_ms("1h")
    t = 1700000000000 - 1700000000000 % step - 5 * step
    mk = lambda c: [[t + i * step, "1", "2", "0.5", str(c), "10", 0, 0, 0] for i in range(3)]
    data.sync("BTCUSDT", "1h", session=Net(**{"/fapi/v1/klines": mk(1.5)}), now_ms=t + 10 * step)
    data.sync("BTCUSDT.SPOT", "1h", session=Net(**{"/api/v3/klines": mk(7.5)}), now_ms=t + 10 * step)
    assert list(data.load("BTCUSDT", "1h").c) == [1.5] * 3 and list(data.load("BTCUSDT.SPOT", "1h").c) == [7.5] * 3


def test_spot_prices_and_the_spot_list():
    net = Net(**{"/api/v3/ticker/price": [{"symbol": "BTCUSDT", "price": "100"}, {"symbol": "ETHUSDT", "price": "5"}, {"symbol": "XYZUSDT", "price": "1"},
                                            {"symbol": "NOSPOTUSDT", "price": "-1"}],
                 "/api/v3/exchangeInfo": {"symbols": [{"symbol": "BTCUSDT", "status": "TRADING", "quoteAsset": "USDT"},
                                                      {"symbol": "ETHUSDT", "status": "BREAK", "quoteAsset": "USDT"},
                                                      {"symbol": "BTCEUR", "status": "TRADING", "quoteAsset": "EUR"}]}})
    assert market.fetch_spot_prices(net) == {"BTCUSDT.SPOT": 100.0, "ETHUSDT.SPOT": 5.0}
    assert market.fetch_spot_symbols(net) == {"BTCUSDT"}


def test_start_up_leaves_out_the_coins_with_no_spot_market(monkeypatch):
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT", "NOSPOTUSDT"])
    monkeypatch.setattr(config, "SPOT_CATALOG", ["BTCUSDT", "ETHUSDT", "NOSPOTUSDT"])
    fut = {"symbols": [{"symbol": p, "status": "TRADING", "contractType": "PERPETUAL", "quoteAsset": "USDT"} for p in config.PAIR_CATALOG]}
    spot = {"symbols": [{"symbol": p, "status": "TRADING", "quoteAsset": "USDT"} for p in ("BTCUSDT", "ETHUSDT")]}

    class Both(Net):
        def get(self, url, params=None, timeout=None, headers=None):
            return Resp(200, spot if "/api/v3/" in url else fut)
    msgs = []
    app_main.drop_unlisted_pairs(Both(), out=msgs.append)
    assert config.SPOT_CATALOG == ["BTCUSDT", "ETHUSDT"] and config.PAIR_CATALOG == ["BTCUSDT", "ETHUSDT", "NOSPOTUSDT"]
    assert any("NOSPOTUSDT" in m for m in msgs)


def test_a_spot_list_that_cannot_be_read_leaves_everything_as_it_was(monkeypatch):
    monkeypatch.setattr(config, "SPOT_CATALOG", ["BTCUSDT", "ETHUSDT", "NOSPOTUSDT"])
    fut = {"symbols": [{"symbol": p, "status": "TRADING", "contractType": "PERPETUAL", "quoteAsset": "USDT"} for p in config.PAIR_CATALOG]}

    class Half(Net):
        def get(self, url, params=None, timeout=None, headers=None):
            return Resp(500, {}) if "/api/v3/" in url else Resp(200, fut)
    app_main.drop_unlisted_pairs(Half(), out=lambda m: None)
    assert config.SPOT_CATALOG == ["BTCUSDT", "ETHUSDT", "NOSPOTUSDT"]


def test_each_market_is_scanned_and_told_on_its_own():
    a, b = person("max", "a@x.com"), person("max", "b@x.com")
    follow(a, ["BTCUSDT", "BTCUSDT.SPOT"])
    follow(b, ["BTCUSDT.SPOT"])
    assert {("BTCUSDT", "1h"), ("BTCUSDT.SPOT", "1h")} <= users.active_combos()
    assert [u["email"] for u in users.recipients("BTCUSDT", "1h")] == ["a@x.com"]
    assert sorted(u["email"] for u in users.recipients("BTCUSDT.SPOT", "1h")) == ["a@x.com", "b@x.com"]


def test_a_live_price_alert_works_on_spot_but_a_futures_number_does_not():
    from app import live
    u = person("max")
    follow(u, ["BTCUSDT", "BTCUSDT.SPOT"])
    live.create(users.get_user(u["id"]), {"symbol": "BTCUSDT.SPOT", "metric": "price", "op": "cross_up", "level": 100})
    with pytest.raises(ValueError, match="only for futures pairs"):
        live.create(users.get_user(u["id"]), {"symbol": "BTCUSDT.SPOT", "metric": "funding_rate", "op": "cross_up", "level": 1})
    with pytest.raises(ValueError, match="not on the list"):
        live.create(users.get_user(u["id"]), {"symbol": "NOSPOTUSDT.SPOT", "metric": "price", "op": "cross_up", "level": 1})


def test_a_mock_trade_on_spot_has_no_leverage_and_no_short(monkeypatch):
    seen = []

    def levels(o, side, entry, atr):
        seen.append(o["lev"])
        raise ValueError("stop here")
    monkeypatch.setattr(mock_trade, "levels", levels)
    opts = {"slip_pct": 0, "lev": 10, "margin": 100}
    assert mock_trade._open({"symbol": "BTCUSDT.SPOT", "opts": opts, "id": 1, "tf": "1h"}, -1, "x", 100, 1, 0, 0) is None and seen == []   # no short
    mock_trade._open({"symbol": "BTCUSDT.SPOT", "opts": opts, "id": 1, "tf": "1h"}, 1, "x", 100, 1, 0, 0)
    mock_trade._open({"symbol": "BTCUSDT", "opts": opts, "id": 1, "tf": "1h"}, 1, "x", 100, 1, 0, 0)
    mock_trade._open({"symbol": "BTCUSDT", "opts": opts, "id": 1, "tf": "1h"}, -1, "x", 100, 1, 0, 0)
    assert seen == [1, 10, 10]                                      # spot 1x; futures keep their 10x and may go short


def test_the_runner_adds_spot_prices_only_when_asked(monkeypatch):
    from app.runner import Runner
    net = Net(**{"/fapi/v1/ticker/price": [{"symbol": "BTCUSDT", "price": "101"}], "/api/v3/ticker/price": [{"symbol": "BTCUSDT", "price": "100"}]})
    r = Runner(session=net)
    assert r._prices(False) == {"BTCUSDT": 101.0}
    assert r._prices(True) == {"BTCUSDT": 101.0, "BTCUSDT.SPOT": 100.0}
    net2 = Net(**{"/fapi/v1/ticker/price": [{"symbol": "BTCUSDT", "price": "101"}]})              # the spot feed fails: futures prices stay
    assert Runner(session=net2)._prices(True) == {"BTCUSDT": 101.0}


def test_the_web_gives_the_spot_list_and_the_futures_view_skips_spot(monkeypatch):
    monkeypatch.setattr(config, "ADMIN_EMAILS", [])
    app = make_app()
    c = signup(app, "w@x.com")
    me = c.get("/api/me").get_json()
    assert me["config"]["spot"] == ["BTCUSDT", "ETHUSDT"] and "NOSPOTUSDT" in me["config"]["catalog"]
    r = c.post("/api/prefs", json={"pairs": ["BTCUSDT", "BTCUSDT.SPOT"], "tfs": ["1h"]})
    assert r.status_code == 200
    assert c.get("/api/me").get_json()["pairs"] == ["BTCUSDT", "BTCUSDT.SPOT"]
    fut = c.get("/api/futures").get_json()
    assert list(fut["pairs"]) == ["BTCUSDT"]
    assert c.post("/api/prefs", json={"pairs": ["NOSPOTUSDT.SPOT"], "tfs": ["1h"]}).status_code == 400


def test_alert_texts_say_which_market():
    from app import notify
    pats = [{"name": "Hammer", "bias": "bull", "detail": "d"}]
    assert notify.build({"symbol": "BTCUSDT.SPOT", "tf": "1h", "close_t": 1, "close_label": "x", "patterns": pats})["title"].startswith("BTCUSDT (Spot) 1h")
    assert notify.build({"symbol": "BTCUSDT", "tf": "1h", "close_t": 1, "close_label": "x", "patterns": pats})["title"].startswith("BTCUSDT 1h")
