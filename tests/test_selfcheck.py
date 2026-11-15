"""The self-check tool: asks each outside service one real question. Here every service is a fake."""
import json
import time

import pytest
from fakes import Resp
from app import config, econ, selfcheck, webpush
from test_fcm import ACCOUNT, TOKEN_URI

NOW = time.time()


def rss(n=2):
    from email.utils import formatdate
    items = "".join(f"<item><title>T{i}</title><link>https://a.example/{i}</link><pubDate>{formatdate(NOW, usegmt=True)}</pubDate></item>" for i in range(n))
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{items}</channel></rss>'.encode()


def cal(n=3):
    from datetime import datetime, timezone
    iso = datetime.fromtimestamp(NOW + 3600, timezone.utc).isoformat()
    return json.dumps([{"title": f"E{i}", "country": "USD", "date": iso, "impact": "High" if i == 0 else "Low", "forecast": "1", "previous": "2"} for i in range(n)]).encode()


class Net:
    """One fake for everything: answers by address. `override[substring] = (status, json or bytes)` changes one answer."""
    def __init__(self, **override):
        self.override, self.calls = override, []

    def _ans(self, url, default):
        for k, v in self.override.items():
            if k.replace("__", "/") in url:
                if isinstance(v, Exception):
                    raise v
                return v
        return default

    def get(self, url, params=None, timeout=None, headers=None, auth=None):
        self.calls.append(url)
        pairs = config.PAIR_CATALOG
        if "/fapi/v1/klines" in url:
            code, body = self._ans(url, (200, [[int(NOW * 1000) - (5 - i) * 3600_000, "1", "2", "0.5", "1.5", "10", 0, 0, 0] for i in range(6)]))
        elif "/ticker/price" in url:
            code, body = self._ans(url, (200, [{"symbol": p, "price": "100.5"} for p in pairs]))
        elif "/exchangeInfo" in url:
            code, body = self._ans(url, (200, {"symbols": [{"symbol": p, "status": "TRADING", "contractType": "PERPETUAL", "quoteAsset": "USDT"} for p in pairs]}))
        elif "/premiumIndex" in url:
            code, body = self._ans(url, (200, {"markPrice": "100", "lastFundingRate": "0.0001", "nextFundingTime": 5}))
        elif "/openInterest" in url:
            code, body = self._ans(url, (200, {"openInterest": "10"}))
        elif "ongShortAccountRatio" in url or "ongShortPositionRatio" in url:
            code, body = self._ans(url, (200, [{"longShortRatio": "1.2"}]))
        elif "takerlongshortRatio" in url:
            code, body = self._ans(url, (200, [{"buySellRatio": "1.1", "buyVol": "5", "sellVol": "4"}]))
        elif "api.telegram.org" in url or "/bot" in url:
            code, body = self._ans(url, (200, {"ok": True, "result": {"username": "trade_alert_bot"}}))
        elif "api.stripe.com/v1/prices/" in url:
            code, body = self._ans(url, (200, {"id": "x"}))
        elif url == "https://cal.example/week.json":
            code, body = self._ans(url, (200, cal()))
        elif url.startswith("https://feed"):
            code, body = self._ans(url, (200, rss()))
        else:
            code, body = 404, {}
        r = Resp(code, body if isinstance(body, (dict, list)) else {})
        r.content = body if isinstance(body, bytes) else b""
        return r

    def post(self, url, data=None, json=None, headers=None, timeout=None, auth=None):
        self.calls.append(url)
        if url == TOKEN_URI:
            code, body = self._ans(url, (200, {"access_token": "at", "expires_in": 3600}))
            return Resp(code, body)
        return Resp(404, {})


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    from app import fcm
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT"])
    monkeypatch.setattr(config, "NEWS_FEEDS", [["Alpha", "https://feed-a.example/rss"], ["Beta", "https://feed-b.example/rss"]])
    monkeypatch.setattr(config, "CALENDAR_URL", "https://cal.example/week.json")
    monkeypatch.setattr(config, "VAPID_SUBJECT", "mailto:owner@example.com")
    for k, v in (("VAPID_PRIVATE_KEY", ""), ("TELEGRAM_BOT_TOKEN", ""), ("STRIPE_SECRET_KEY", ""), ("STRIPE_WEBHOOK_SECRET", ""), ("FCM_PROJECT_ID", ""),
                 ("FCM_SERVICE_ACCOUNT", ""), ("ANTHROPIC_API_KEY", ""), ("WHALE_ALERT_KEY", ""), ("PUBLIC_URL", "")):
        monkeypatch.setattr(config, k, v)
    fcm.reset()


def by(rows):
    return {r["name"]: r for r in rows}


def test_everything_fine_or_skipped_when_every_service_answers():
    rows = by(selfcheck.run(Net()))
    assert [r["status"] for n, r in rows.items() if n.startswith(("binance", "news", "calendar"))] == ["OK"] * 6
    assert rows["binance-candles"]["text"].startswith("6 candles")
    assert rows["binance-prices"]["text"] == "2 prices; BTCUSDT 100.50"
    assert rows["binance-pairs"]["text"] == "all 2 pairs on our list are listed"
    assert rows["binance-futures"]["text"] == "all 6 numbers read"
    assert rows["news"]["text"] == "Alpha 2, Beta 2"
    assert rows["calendar"]["text"] == "3 events, 1 high impact"
    assert {rows[n]["status"] for n in ("web-push", "firebase", "telegram", "stripe", "ai-forecast", "whale-alert")} == {"SKIP"}


def test_the_order_and_names():
    assert [r["name"] for r in selfcheck.run(Net())] == ["binance-candles", "binance-prices", "binance-pairs", "binance-futures", "news", "calendar",
                                                         "web-push", "firebase", "telegram", "stripe", "ai-forecast", "whale-alert"]


@pytest.mark.parametrize("key,answer,name,word", [
    ("fapi__v1__klines", (200, []), "binance-candles", "only 0"),
    ("fapi__v1__klines", (200, [["x"]]), "binance-candles", "only 0"),
    ("fapi__v1__klines", (200, [[1, "a", "b", "c", "d", "e"]] * 5), "binance-candles", "ValueError"),
    ("ticker__price", (200, []), "binance-prices", "no BTCUSDT"),
    ("ticker__price", (200, [{"symbol": "BTCUSDT", "price": "0"}]), "binance-prices", "no BTCUSDT"),
    ("ticker__price", (500, {}), "binance-prices", "Binance error 500"),
    ("exchangeInfo", (200, {"symbols": []}), "binance-pairs", "no list"),
    ("exchangeInfo", (200, {"symbols": [{"symbol": "BTCUSDT", "status": "TRADING", "contractType": "PERPETUAL", "quoteAsset": "USDT"}]}), "binance-pairs", "ETHUSDT"),
    ("exchangeInfo", (200, {"symbols": [{"symbol": "BTCUSDT", "status": "BREAK", "contractType": "PERPETUAL", "quoteAsset": "USDT"},
                                        {"symbol": "ETHUSDT", "status": "TRADING", "contractType": "PERPETUAL", "quoteAsset": "USDT"}]}), "binance-pairs", "BTCUSDT"),
    ("premiumIndex", (500, {}), "binance-futures", "funding_rate"),
    ("takerlongshortRatio", (500, {}), "binance-futures", "cvd_1h"),
    ("globalLongShortAccountRatio", (500, {}), "binance-futures", "long_short_ratio"),
    ("https://feed-a.example/rss", (500, {}), "news", "Alpha"),
    ("https://feed-b.example/rss", (200, b"not xml"), "news", "Beta (0 headlines)"),
    ("https://cal.example/week.json", (200, b"[]"), "calendar", "no events"),
    ("https://cal.example/week.json", (500, {}), "calendar", "calendar: error 500"),
    ("https://cal.example/week.json", (200, b"<html>"), "calendar", "no events"),
])
def test_each_problem_is_named(key, answer, name, word):
    r = by(selfcheck.run(Net(**{key: answer})))[name]
    assert r["status"] == "FAIL" and word in r["text"], r


def test_a_broken_service_does_not_stop_the_other_checks(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)                         # the candle reader waits between its tries
    rows = by(selfcheck.run(Net(**{"fapi__v1__klines": OSError("no network")})))
    assert rows["binance-candles"]["status"] == "FAIL" and rows["binance-candles"]["text"] == "RuntimeError: Binance not reachable: no network"
    assert rows["news"]["status"] == "OK" and rows["calendar"]["status"] == "OK"


def test_news_fine_for_one_feed_and_a_failure_for_the_other_names_both():
    r = by(selfcheck.run(Net(**{"https://feed-a.example/rss": (500, {})})))["news"]
    assert r["status"] == "FAIL" and "Alpha" in r["text"] and "fine: Beta 2" in r["text"]


def test_web_push_checks(monkeypatch):
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", "k")
    assert by(selfcheck.run(Net()))["web-push"]["status"] == "OK"
    monkeypatch.setattr(config, "VAPID_SUBJECT", "")
    assert by(selfcheck.run(Net()))["web-push"]["status"] == "SKIP"


def test_firebase_asks_google_for_a_token(monkeypatch):
    monkeypatch.setattr(config, "FCM_PROJECT_ID", "p")
    monkeypatch.setattr(config, "FCM_SERVICE_ACCOUNT", json.dumps(ACCOUNT))
    n = Net()
    assert by(selfcheck.run(n))["firebase"]["status"] == "OK" and TOKEN_URI in n.calls
    r = by(selfcheck.run(Net(**{TOKEN_URI: (401, {})})))["firebase"]
    assert r["status"] == "FAIL" and "no access token" in r["text"]


def test_telegram_checks(monkeypatch):
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "123:abc")
    assert by(selfcheck.run(Net()))["telegram"] == {"name": "telegram", "status": "OK", "text": "bot @trade_alert_bot"}
    r = by(selfcheck.run(Net(**{"/bot": (401, {})})))["telegram"]
    assert r["status"] == "FAIL" and "401" in r["text"]


def test_stripe_checks(monkeypatch):
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk")
    monkeypatch.setattr(config, "STRIPE_PRICES", {"basic": "price_B", "max": "price_M"})
    r = by(selfcheck.run(Net()))["stripe"]
    assert r["status"] == "FAIL" and "STRIPE_WEBHOOK_SECRET not set" in r["text"] and "PUBLIC_URL not set" in r["text"]
    monkeypatch.setattr(config, "STRIPE_WEBHOOK_SECRET", "w")
    monkeypatch.setattr(config, "PUBLIC_URL", "https://app.example")
    assert by(selfcheck.run(Net()))["stripe"]["status"] == "OK"
    r = by(selfcheck.run(Net(**{"prices/price_M": (404, {})})))["stripe"]
    assert r["status"] == "FAIL" and "max price price_M (404)" in r["text"] and "basic" not in r["text"]


def test_keys_that_are_only_checked_for_being_set(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(config, "WHALE_ALERT_KEY", "k")
    rows = by(selfcheck.run(Net()))
    assert rows["ai-forecast"]["status"] == "OK" and rows["whale-alert"]["status"] == "OK"


def test_only_runs_the_asked_checks():
    n = Net()
    got = [r["name"] for r in selfcheck.run(n, only=["news", "binance"])]
    assert got == ["binance-candles", "binance-prices", "binance-pairs", "binance-futures", "news"]
    assert [r["name"] for r in selfcheck.run(Net(), only=["calendar"])] == ["calendar"]
    assert selfcheck.run(Net(), only=["nothing"]) == []


def test_main_prints_a_line_each_and_the_exit_code(monkeypatch, capsys):
    monkeypatch.setattr(selfcheck, "run", lambda session=None, only=None: [{"name": "a", "status": "OK", "text": "fine"}, {"name": "b", "status": "SKIP", "text": "not set"}])
    assert selfcheck.main([]) == 0
    out = capsys.readouterr().out
    assert "OK   a" in out and "SKIP b" in out and "2 fine or skipped, 0 failed." in out
    monkeypatch.setattr(selfcheck, "run", lambda session=None, only=None: [{"name": "a", "status": "FAIL", "text": "bad"}])
    assert selfcheck.main([]) == 1
    assert "0 fine or skipped, 1 failed." in capsys.readouterr().out


def test_main_passes_only_through(monkeypatch):
    seen = []
    monkeypatch.setattr(selfcheck, "run", lambda session=None, only=None: seen.append(only) or [])
    selfcheck.main(["--only", "news, calendar"])
    selfcheck.main([])
    selfcheck.main(["--only"])
    assert seen == [["news", "calendar"], None, []]
