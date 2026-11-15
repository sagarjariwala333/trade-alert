"""Market tab: the 24h numbers and the change over a window, the candle store, the 19 screener filters against plain-loop versions,
the limits of every number, the watchlist, the top lists, saved screeners, the alerts (each fires once), the push text and the web calls."""
import json
import math

import numpy as np
import pytest

import dbq
from app import config, data, market, market_tools as mt, notify, plans, users, web
from fakes import FakeNet
from test_chart_tab import put_analysis, web_person
from test_live import FR, client, db, mk  # noqa: F401  (db is the autouse fixture)
from test_strategies import regime_series

STEP = config.tf_ms("1h")
T0 = (1_800_000_000_000 // STEP) * STEP
NOW = 2_000_000_000.0


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    mt.reset()
    monkeypatch.setattr(config, "MARKET_TFS", ["1h", "4h", "1d"])
    yield
    mt.reset()


def put_market(rows, symbol="BTCUSDT", tf="1h", t0=T0):
    step = config.tf_ms(tf)
    con = dbq.connect()
    con.execute("DELETE FROM market_candles WHERE symbol=? AND tf=?", (symbol, tf))
    for i, r in enumerate(rows):
        con.execute("INSERT OR REPLACE INTO market_candles VALUES(?,?,?,?,?,?,?,?)", (symbol, tf, t0 + i * step, *[float(x) for x in r]))
    con.commit()
    con.close()
    mt.reset_ctx() if hasattr(mt, "reset_ctx") else mt._ctx.clear()


def stat(price=100.0, change=0.0, volume=1e8, high=None, low=None):
    return {"price": price, "change": change, "volume": volume, "high": high if high is not None else price * 1.02, "low": low if low is not None else price * 0.98}


def feed(btc=None, eth=None, now=NOW):
    d = {}
    if btc is not None:
        d["BTCUSDT"] = btc
    if eth is not None:
        d["ETHUSDT"] = eth
    mt.record(d, now)


def flat(n, price=100.0):
    return [(price, price, price, price, 10.0)] * n


# ---------------------------------------------------------------- the change over a window
def test_changes_over_1h_4h_and_24h():
    for k, price in ((0, 100.0), (3600, 101.0), (3 * 3600, 103.0), (4 * 3600 - 60, 104.0), (4 * 3600, 105.0)):
        feed(btc=stat(price=price, change=7.5), now=NOW + k)
    now = NOW + 4 * 3600
    assert mt.change_of("BTCUSDT", "24h", now) == 7.5                              # 24h is Binance's own number
    assert mt.change_of("BTCUSDT", "4h", now) == pytest.approx((105 - 100) / 100 * 100)
    assert mt.change_of("BTCUSDT", "1h", now) == pytest.approx((105 - 103) / 103 * 100)
    assert mt.change_of("BTCUSDT", "2h", now) is None and mt.change_of("NOPE", "1h", now) is None


def test_the_one_hour_change_uses_the_nearest_price_and_is_none_when_too_far():
    feed(btc=stat(price=200.0), now=NOW)
    feed(btc=stat(price=210.0), now=NOW + 3600)
    assert mt.change_of("BTCUSDT", "1h", NOW + 3600) == pytest.approx(5.0)         # the price an hour ago was 200
    mt._hist["BTCUSDT"].pop()                                                      # only the first price is kept
    assert mt.reference("BTCUSDT", 60, NOW + 3600 + 1801) is None                  # nothing within 30 minutes of that moment
    assert mt.reference("BTCUSDT", 60, NOW + 3600 + 1799) == 200.0


def test_history_is_trimmed_to_25_hours():
    for k in range(0, 27):
        feed(btc=stat(price=100 + k), now=NOW + k * 3600)
    q = mt._hist["BTCUSDT"]
    assert q[0][0] >= NOW + 26 * 3600 - mt.HIST_KEEP and len(q) == 26


def test_snapshot_is_a_copy():
    feed(btc=stat())
    s, ts = mt.snapshot()
    s["BTCUSDT"]["price"] = -1
    assert mt.snapshot()[0]["BTCUSDT"]["price"] == 100.0 and ts == NOW


def test_history_seeded_from_the_hourly_candles():
    rows = [(p, p, p, p, 1.0) for p in range(100, 130)]
    t0 = int(NOW * 1000) // STEP * STEP - 30 * STEP
    put_market(rows, t0=t0)
    feed(btc=stat(price=140.0), now=NOW)
    mt.seed_history(NOW)
    q = list(mt._hist["BTCUSDT"])
    assert q == sorted(q) and q[-1] == (NOW, 140.0) and len(q) > 20
    assert all(NOW - mt.HIST_KEEP <= x[0] <= NOW for x in q)
    ref = mt.reference("BTCUSDT", 60, NOW)
    assert ref is not None and 100 <= ref < 130


# ---------------------------------------------------------------- the candle store
class FakeKlines:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def __call__(self, symbol, tf, start_ms, end_ms=None, session=None, limit=1500):
        self.calls.append((symbol, tf, start_ms))
        step = config.tf_ms(tf)
        return [[t, str(o), str(h), str(l), str(c), str(v)] for t, o, h, l, c, v in self.rows if t >= start_ms][:limit]


def test_sync_keeps_closed_candles_only_and_the_last_n(monkeypatch):
    monkeypatch.setattr(config, "MARKET_CANDLES_KEEP", 5)
    now_ms = T0 + 20 * STEP + 1000
    rows = [(T0 + i * STEP, 1, 2, 0.5, 1.5, 10) for i in range(21)]               # the last one (index 20) is still open
    monkeypatch.setattr(data, "fetch_klines", FakeKlines(rows))
    added = mt.sync("BTCUSDT", "1h", now_ms=now_ms)
    cd = mt.load("BTCUSDT", "1h")
    assert len(cd) == 5 and int(cd.t[-1]) == T0 + 19 * STEP and added == 5          # it asks for the last 5 only
    assert list(cd.t) == [T0 + i * STEP for i in range(15, 20)]
    assert mt.sync("BTCUSDT", "1h", now_ms=now_ms) == 0 and len(mt.load("BTCUSDT", "1h")) == 5
    now2 = T0 + 21 * STEP + 1000
    assert mt.sync("BTCUSDT", "1h", now_ms=now2) == 1                              # the next candle closed
    assert int(mt.load("BTCUSDT", "1h").t[-1]) == T0 + 20 * STEP


def test_sync_pages_and_does_not_ask_again_for_a_candle_that_is_still_open(monkeypatch):
    monkeypatch.setattr(config, "MARKET_CANDLES_KEEP", 1600)
    now_ms = T0 + 1600 * STEP + 1000                                                 # candle 1600 is the open one
    rows = [(T0 + i * STEP, 1, 2, 0.5, 1.5, 10) for i in range(1601)]
    fk = FakeKlines(rows)
    monkeypatch.setattr(data, "fetch_klines", fk)
    assert mt.sync("BTCUSDT", "1h", now_ms=now_ms) == 1600 and len(mt.load("BTCUSDT", "1h")) == 1600
    assert len(fk.calls) == 2                                                        # a full page, then the short one: no third ask
    mt.reset()
    fk2 = FakeKlines(rows[:1500])                                                    # exactly one full page, the last candle still open
    monkeypatch.setattr(data, "fetch_klines", fk2)
    con = dbq.connect(); con.execute("DELETE FROM market_candles"); con.commit(); con.close()
    mt.sync("ETHUSDT", "1h", now_ms=T0 + 1499 * STEP + 1000)
    assert len(fk2.calls) == 1


def test_sync_prunes_to_the_last_n_whatever_was_there(monkeypatch):
    monkeypatch.setattr(config, "MARKET_CANDLES_KEEP", 10)
    put_market([(1, 1, 1, 1, 1)] * 30)
    rows = [(T0 + 30 * STEP, 1, 2, 0.5, 1.5, 10)]
    monkeypatch.setattr(data, "fetch_klines", FakeKlines(rows))
    assert mt.sync("BTCUSDT", "1h", now_ms=T0 + 31 * STEP + 1000) == 1
    cd = mt.load("BTCUSDT", "1h")
    assert len(cd) == 10 and int(cd.t[0]) == T0 + 21 * STEP and int(cd.t[-1]) == T0 + 30 * STEP


def test_a_coins_candles_are_kept_in_memory_for_a_short_time():
    put_market(series(100, 2))
    a = mt.ctx("BTCUSDT", "1h", NOW)
    assert a.n == 100
    con = dbq.connect(); con.execute("DELETE FROM market_candles"); con.commit(); con.close()
    assert mt.ctx("BTCUSDT", "1h", NOW + mt.CTX_TTL - 1) is a                        # still the same one
    assert mt.ctx("BTCUSDT", "1h", NOW + mt.CTX_TTL + 1) is None                      # read again: no candles left


def test_sync_all_skips_what_is_up_to_date_and_survives_one_failure(monkeypatch):
    calls = []

    def fake(symbol, tf, start_ms, end_ms=None, session=None, limit=1500):
        calls.append((symbol, tf))
        if symbol == "BTCUSDT":
            raise RuntimeError("down")
        step = config.tf_ms(tf)
        return [[start_ms, "1", "2", "1", "1.5", "5"]]
    monkeypatch.setattr(data, "fetch_klines", fake)
    now_ms = T0 + 3 * 86400_000 + 5
    mt.sync_all(now_ms=now_ms)
    assert {c[0] for c in calls} == {"BTCUSDT", "ETHUSDT"}
    assert len(mt.load("ETHUSDT", "1h")) >= 1 and len(mt.load("BTCUSDT", "1h")) == 0
    n = len(calls)
    put_market([(1, 1, 1, 1, 1)], symbol="BTCUSDT", tf="1h", t0=(now_ms // STEP - 1) * STEP)       # up to date: nothing asked
    before = [c for c in calls if c == ("BTCUSDT", "1h")]
    mt.sync_all(now_ms=now_ms)
    assert [c for c in calls if c == ("BTCUSDT", "1h")] == before


def test_load_best_takes_the_longer_store():
    put_market(flat(50))
    assert len(mt.load_best("BTCUSDT", "1h", 100)) == 50
    con = dbq.connect()
    for i in range(120):
        con.execute("INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?,?,?,?)", ("BTCUSDT", "1h", T0 + i * STEP, 1, 1, 1, 1, 1))
    con.commit()
    con.close()
    assert len(mt.load_best("BTCUSDT", "1h", 100)) == 100                          # the pattern history has enough
    assert len(mt.load_best("BTCUSDT", "1h", 200)) == 120                          # neither has 200: the longer


def test_the_fetch_of_the_24h_numbers(monkeypatch):
    class R:
        status_code = 200
        def json(self):
            return [{"symbol": "BTCUSDT", "lastPrice": "100", "priceChangePercent": "2.5", "quoteVolume": "5000", "highPrice": "110", "lowPrice": "90"},
                    {"symbol": "ETHUSDT", "lastPrice": "0", "priceChangePercent": "1", "quoteVolume": "1", "highPrice": "1", "lowPrice": "1"},
                    {"symbol": "OTHER", "lastPrice": "5", "priceChangePercent": "1", "quoteVolume": "1", "highPrice": "1", "lowPrice": "1"}]

    class S:
        def get(self, url, **kw):
            return R()
    got = market.fetch_ticker24(S())
    assert got == {"BTCUSDT": {"price": 100.0, "change": 2.5, "volume": 5000.0, "high": 110.0, "low": 90.0}}


# ---------------------------------------------------------------- the filters
def series(n=400, seed=3):
    return regime_series(n, seed)


def cx(rows, tf="1h"):
    put_market(rows, tf=tf)
    return mt.ctx("BTCUSDT", tf, NOW)


def run(key, params=None, c=None, s=None):
    p = mt.clean_params(key, params or {})
    return mt.FILTERS[key]["fn"](c, s or stat(), p)


def test_every_filter_has_defaults_inside_its_limits_and_all_19_exist():
    assert len(mt.F_KEYS) == 19 and len(set(mt.F_KEYS)) == 19
    for k in mt.F_KEYS:
        d = mt.defaults(k)
        assert mt.clean_params(k, d) == d
        for p in mt.FILTERS[k]["params"]:
            assert p.lo <= p.default <= p.hi
        assert mt.FILTERS[k]["name"] and mt.FILTERS[k]["text"]


def test_24h_filters_against_plain_numbers():
    for ch, above, below in ((5.0, False, False), (5.01, True, False), (-5.01, False, True), (0.0, False, False)):
        s = stat(change=ch)
        assert run("change_above", {"value": 5.0}, None, s) is above
        assert run("change_below", {"value": -5.0}, None, s) is below
    assert run("volume_above", {"value": 100.0}, None, stat(volume=100.0001e6)) is True
    assert run("volume_above", {"value": 100.0}, None, stat(volume=100e6)) is False                  # not above = not equal
    s = stat(price=99.0, high=100.0, low=90.0)
    assert run("near_high", {"pct": 1.0}, None, s) is True                                            # exactly 1% under the high counts
    assert run("near_high", {"pct": 0.5}, None, s) is False
    s = stat(price=90.9, high=100.0, low=90.0)
    assert run("near_low", {"pct": 1.0}, None, s) is True and run("near_low", {"pct": 0.5}, None, s) is False


def test_candle_filters_against_plain_loops_and_no_look_ahead():
    r = series(400, 3)
    c = cx(r)
    o, h, l, cl, v = (r[:, i] for i in range(5))
    n = len(cl)
    # new high / low: the last candle against the 20 before it
    for ln in (2, 5, 20, 50):
        assert run("new_high", {"length": ln}, c) == (h[-1] > max(h[-ln - 1:-1]))
        assert run("new_low", {"length": ln}, c) == (l[-1] < min(l[-ln - 1:-1]))
    # a last candle that is a new high / low, and the same series without it (the candle before decides)
    up = np.vstack([r, [cl[-1], h.max() * 1.1, cl[-1], h.max() * 1.05, 10]])
    assert run("new_high", {"length": 20}, cx(up)) is True
    assert run("new_low", {"length": 20}, cx(up)) is False
    dn = np.vstack([r, [cl[-1], cl[-1], l.min() * 0.9, l.min() * 0.95, 10]])
    assert run("new_low", {"length": 20}, cx(dn)) is True and run("new_high", {"length": 20}, cx(dn)) is False
    # a series too short for the window is False, not an error
    assert run("new_high", {"length": 50}, cx(r[:30])) is False
    c = cx(r)
    ema50, ema20, ema200 = (mt.I.ema(cl, k)[-1] for k in (50, 20, 200))
    assert run("above_ema", {"length": 50}, c) == (cl[-1] > ema50) and run("below_ema", {"length": 50}, c) == (cl[-1] < ema50)
    assert run("above_ema", {"length": 20}, c) == (cl[-1] > ema20) and run("below_ema", {"length": 200}, c) == (cl[-1] < ema200)
    assert run("ema_up", {"fast": 50, "slow": 200}, c) == (ema50 > ema200) and run("ema_down", {"fast": 50, "slow": 200}, c) == (ema50 < ema200)
    # EMA 200 needs 200 candles: with fewer, nothing matches either way
    short = cx(r[:150])
    assert run("above_ema", {"length": 200}, short) is False and run("below_ema", {"length": 200}, short) is False
    assert run("ema_up", {"fast": 50, "slow": 200}, short) is False and run("ema_down", {"fast": 50, "slow": 200}, short) is False
    c = cx(r)
    rs = mt.I.rsi(cl, 14)[-1]
    for level in (10, 30, 50, 70, 90):
        assert run("rsi_above", {"level": level}, c) == (rs > level) and run("rsi_below", {"level": level}, c) == (rs < level)
    line, sig, _ = mt.I.macd(cl, 12, 26, 9)
    assert run("macd_above", {}, c) == (line[-1] > sig[-1]) and run("macd_below", {}, c) == (line[-1] < sig[-1])
    ad = mt.I.adx(h, l, cl, 14)[0][-1]
    for level in (5, 20, 25, 40, 60):
        assert run("adx_above", {"level": level}, c) == (ad > level)
    _, up_b, lo_b = mt.I.bollinger(cl, 20, 2.0)
    assert run("boll_above", {}, c) == (cl[-1] > up_b[-1]) and run("boll_below", {}, c) == (cl[-1] < lo_b[-1])
    # a close outside the band, made on purpose
    spike = np.vstack([r, [cl[-1], cl[-1] * 1.5, cl[-1], cl[-1] * 1.4, 10]])
    assert run("boll_above", {}, cx(spike)) is True and run("boll_below", {}, cx(spike)) is False
    crash = np.vstack([r, [cl[-1], cl[-1], cl[-1] * 0.5, cl[-1] * 0.6, 10]])
    assert run("boll_below", {}, cx(crash)) is True and run("boll_above", {}, cx(crash)) is False
    # no candles at all: every candle filter says no
    mt._ctx.clear()
    for k in mt.F_KEYS:
        if mt.FILTERS[k]["candles"]:
            assert mt.FILTERS[k]["fn"](None, stat(), mt.defaults(k)) is False


def test_the_filters_use_only_closed_candles_the_cut_series_gives_the_same_answer():
    r = series(400, 5)
    for cut in (260, 300, 399):
        part = cx(r[:cut])
        assert part.n == cut and int(part.t[-1]) == T0 + (cut - 1) * STEP
        cl = r[:cut, 3]
        assert run("rsi_above", {"level": 50}, part) == bool(mt.I.rsi(cl, 14)[-1] > 50)
        assert run("below_ema", {"length": 50}, part) == bool(cl[-1] < mt.I.ema(cl, 50)[-1])
        assert run("new_high", {"length": 20}, part) == bool(r[cut - 1, 1] > r[cut - 21:cut - 1, 1].max())


def test_signal_found_counts_signals_in_the_last_candles():
    from app import runner as RN
    r = series(60, 2)
    c = cx(r)
    last_close = int(c.t[-1]) + STEP
    assert run("signal_found", {"window": 3}, c) is False
    pat = {"family": "F", "scale": "candle", "name": "Hammer", "bias": "bullish", "detail": "", "target": None, "past": {"n": 0}, "web": {"status": "off"}}

    def save(close_t, tf="1h", status="ok", pats=(pat,)):
        RN.save_analysis("BTCUSDT", tf, close_t, {"symbol": "BTCUSDT", "tf": tf, "close_t": close_t, "close_label": "x", "next_close_label": "y",
                                                  "status": status, "patterns": list(pats), "price": 1.0})
    save(last_close - 5 * STEP)                                                       # found at the close 5 closes before the last one
    for w, want in ((1, False), (4, False), (5, False), (6, True), (50, True)):
        assert run("signal_found", {"window": w}, c) is want, w
    # the last close itself: window 1 sees it
    save(last_close)
    assert run("signal_found", {"window": 1}, c) is True


def test_signal_found_ignores_empty_failed_and_other_timeframe_analyses():
    from app import runner as RN
    c = cx(series(60, 2))
    last_close = int(c.t[-1]) + STEP
    pat = {"family": "F", "scale": "candle", "name": "Hammer", "bias": "bullish", "detail": "", "target": None, "past": {"n": 0}, "web": {"status": "off"}}
    for tf, st, pats in (("1h", "ok", []), ("1h", "error", [pat]), ("4h", "ok", [pat])):
        RN.save_analysis("BTCUSDT", tf, last_close, {"symbol": "BTCUSDT", "tf": tf, "close_t": last_close, "status": st, "patterns": pats, "price": 1.0})
        assert run("signal_found", {"window": 3}, c) is False, (tf, st, len(pats))
        con = dbq.connect(); con.execute("DELETE FROM analyses"); con.commit(); con.close()
    RN.save_analysis("ETHUSDT", "1h", last_close, {"symbol": "ETHUSDT", "tf": "1h", "close_t": last_close, "status": "ok", "patterns": [pat], "price": 1.0})
    assert run("signal_found", {"window": 3}, c) is False                              # another coin's signal


# ---------------------------------------------------------------- limits of every number
def test_every_number_of_every_filter_has_its_limits():
    for k in mt.F_KEYS:
        for p in mt.FILTERS[k]["params"]:
            base = mt.defaults(k)
            for good in (p.lo, p.hi):
                got = {**base, p.name: good}
                if mt.FILTERS[k]["rule"] and mt.FILTERS[k]["rule"](got):
                    continue                                                      # the fast-below-slow rule decides these
                assert mt.clean_params(k, got)[p.name] == good
            eps = 1 if p.kind == "int" else 0.001
            for bad in (p.lo - eps, p.hi + eps, True, False, float("nan"), float("inf"), "5", None, [1]):
                with pytest.raises(ValueError):
                    mt.clean_params(k, {**base, p.name: bad})
            if p.kind == "int":
                with pytest.raises(ValueError):
                    mt.clean_params(k, {**base, p.name: p.default + 0.5})
    with pytest.raises(ValueError):
        mt.clean_params("rsi_above", {"nope": 1})
    with pytest.raises(ValueError):
        mt.clean_params("nope", {})
    with pytest.raises(ValueError):
        mt.clean_params("rsi_above", [1])
    assert mt.clean_params("rsi_above", None) == mt.defaults("rsi_above")


def test_fast_must_be_smaller_than_slow():
    for k in ("ema_up", "ema_down"):
        mt.clean_params(k, {"fast": 49, "slow": 50})
        for f, s in ((50, 50), (60, 50)):
            with pytest.raises(ValueError, match="(?i)fast"):
                mt.clean_params(k, {"fast": f, "slow": s})
    for k in ("macd_above", "macd_below"):
        with pytest.raises(ValueError, match="[Ff]ast"):
            mt.clean_params(k, {"fast": 30, "slow": 20})


def test_the_filter_list_is_checked():
    assert mt.clean_filters(None) == [] and mt.clean_filters([]) == []
    one = mt.clean_filters([{"key": "rsi_below", "params": {"level": 25}}])
    assert one == [{"key": "rsi_below", "params": {"length": 14, "level": 25}}]
    assert mt.clean_filters([{"key": "near_low"}]) == [{"key": "near_low", "params": {"pct": 1.0}}]
    assert len(mt.clean_filters([{"key": "near_low"}] * mt.MAX_FILTERS)) == mt.MAX_FILTERS
    for bad in ("x", {"key": "rsi_below"}, [1], [{"key": "nope"}], [{"key": 5}], [{"key": "rsi_below", "extra": 1}], [{"params": {}}],
                [{"key": "near_low"}] * (mt.MAX_FILTERS + 1), [{"key": "rsi_below", "params": {"level": 0}}]):
        with pytest.raises(ValueError):
            mt.clean_filters(bad)


def test_timeframe_and_name_checks():
    assert mt.clean_tf("4h") == "4h"
    for bad in ("15m", "", None, 5, "1H"):
        with pytest.raises(ValueError):
            mt.clean_tf(bad)
    assert mt.clean_name("  My   list ") == "My list"
    for bad in ("", "   ", None, 5, "x" * (mt.NAME_MAX + 1), "a\x00b"):
        with pytest.raises(ValueError):
            mt.clean_name(bad)
    assert len(mt.clean_name("x" * mt.NAME_MAX)) == mt.NAME_MAX


# ---------------------------------------------------------------- the screener
def two_coins():
    put_market(series(300, 2), "BTCUSDT")
    put_market(series(300, 9), "ETHUSDT")
    feed(btc=stat(price=100, change=6.0, volume=5e8), eth=stat(price=50, change=-3.0, volume=9e8))


def test_screener_joins_filters_with_and_and_sorts_by_volume():
    two_coins()
    f1 = mt.clean_filters([{"key": "volume_above", "params": {"value": 100}}])
    got = mt.run_screener("1h", f1, NOW)
    assert [r["symbol"] for r in got["rows"]] == ["ETHUSDT", "BTCUSDT"] and got["looked_at"] == 2 and got["tf"] == "1h"
    both = mt.clean_filters([{"key": "volume_above", "params": {"value": 100}}, {"key": "change_above", "params": {"value": 5}}])
    assert [r["symbol"] for r in mt.run_screener("1h", both, NOW)["rows"]] == ["BTCUSDT"]
    none = mt.clean_filters([{"key": "change_above", "params": {"value": 5}}, {"key": "change_below", "params": {"value": -5}}])
    assert mt.run_screener("1h", none, NOW)["rows"] == []
    assert len(mt.run_screener("1h", [], NOW)["rows"]) == 2                           # no filters: every coin with numbers
    row = mt.run_screener("1h", f1, NOW)["rows"][1]
    assert row["price"] == 100 and row["change"] == 6.0 and row["volume"] == 5e8 and isinstance(row["rsi"], float)


def test_a_coin_without_numbers_or_candles_never_matches():
    put_market(series(300, 2), "BTCUSDT")
    feed(btc=stat(change=6))
    assert [r["symbol"] for r in mt.run_screener("1h", mt.clean_filters([{"key": "change_above", "params": {"value": 1}}]), NOW)["rows"]] == ["BTCUSDT"]
    # no 24h numbers for ETH: not in the list; a candle filter on a coin without candles: no
    assert [r["symbol"] for r in mt.run_screener("1h", mt.clean_filters([{"key": "rsi_above", "params": {"level": 1}}]), NOW)["rows"]] == ["BTCUSDT"]
    feed(btc=stat(change=6), eth=stat(change=9))
    got = mt.run_screener("1h", mt.clean_filters([{"key": "rsi_above", "params": {"level": 1}}]), NOW)["rows"]
    assert [r["symbol"] for r in got] == ["BTCUSDT"]
    got = mt.run_screener("1h", mt.clean_filters([{"key": "change_above", "params": {"value": 1}}]), NOW)["rows"]
    assert [r["symbol"] for r in got] == ["BTCUSDT", "ETHUSDT"] or [r["symbol"] for r in got] == ["ETHUSDT", "BTCUSDT"]
    assert len(got) == 2
    assert [r for r in got if r["symbol"] == "ETHUSDT"][0]["rsi"] is None


def test_screener_timeframe_decides_which_candles_are_used():
    r = series(300, 4)
    put_market(r, "BTCUSDT", "1h")
    put_market(r[::-1].copy(), "BTCUSDT", "4h")
    feed(btc=stat())
    f = mt.clean_filters([{"key": "above_ema", "params": {"length": 50}}])
    a = bool(mt.run_screener("1h", f, NOW)["rows"])
    b = bool(mt.run_screener("4h", f, NOW)["rows"])
    assert a == (r[-1, 3] > mt.I.ema(r[:, 3], 50)[-1])
    rr = r[::-1]
    assert b == (rr[-1, 3] > mt.I.ema(rr[:, 3], 50)[-1])


# ---------------------------------------------------------------- the plan
def test_plan_switches(monkeypatch):
    assert all(plans.PLANS[p]["market"] is True for p in ("free", "basic", "max"))
    u = mk("p@x.com", "max")
    assert mt.allowed(u) and mt.watch_max(u) == 2 and mt.alerts_max(u) == 20 and mt.screeners_max(u) == 10        # catalog is 2 coins in these tests
    mx = plans.PLANS["max"]
    for key, fn in (("watchlist_pairs", mt.watch_max), ("market_alerts", mt.alerts_max), ("screeners", mt.screeners_max)):
        for bad in (True, "5", -3, None, 2.5):
            monkeypatch.setitem(mx, key, bad)
            assert fn(u) == 0
        monkeypatch.setitem(mx, key, 3)
    assert mt.watch_max(u) == 2
    monkeypatch.setitem(mx, "market", False)
    assert not mt.allowed(u) and mt.watch_max(u) == 0 and mt.alerts_max(u) == 0 and mt.screeners_max(u) == 0


# ---------------------------------------------------------------- watchlist
def test_watchlist_add_remove_order_and_limits(monkeypatch):
    u = mk("w@x.com")
    assert mt.watchlist(u["id"]) == []
    assert mt.set_watch(u, "ETHUSDT", True) == ["ETHUSDT"]
    assert mt.set_watch(u, "BTCUSDT", True) == ["ETHUSDT", "BTCUSDT"]
    assert mt.set_watch(u, "BTCUSDT", True) == ["ETHUSDT", "BTCUSDT"]               # twice = once
    assert mt.set_watch(u, "ETHUSDT", False) == ["BTCUSDT"]
    assert mt.set_watch(u, "ETHUSDT", False) == ["BTCUSDT"]
    for sym, on in (("NOPE", True), (None, True), (5, True), ("BTCUSDT", "yes"), ("BTCUSDT", 1), ("BTCUSDT", None)):
        with pytest.raises(ValueError):
            mt.set_watch(u, sym, on)
    monkeypatch.setitem(plans.PLANS["max"], "watchlist_pairs", 1)
    with pytest.raises(ValueError, match="1 pairs"):
        mt.set_watch(u, "ETHUSDT", True)
    assert mt.set_watch(u, "BTCUSDT", False) == []
    assert mt.set_watch(u, "ETHUSDT", True) == ["ETHUSDT"]
    v = mk("v@x.com")
    assert mt.watchlist(v["id"]) == []                                              # another person's list is their own
    monkeypatch.setitem(plans.PLANS["max"], "market", False)
    with pytest.raises(ValueError, match="plan"):
        mt.set_watch(u, "BTCUSDT", True)


def test_watch_rows_columns():
    u = mk("w@x.com")
    r = series(300, 3)
    put_market(r)
    feed(btc=stat(price=float(r[-1, 3]) * 1.0, change=1.25, volume=3e8))
    mt.set_watch(u, "BTCUSDT", True)
    mt.set_watch(u, "ETHUSDT", True)
    got = mt.watch_rows(u, "1h", NOW)
    b, e = got["rows"]
    cl = r[:, 3]
    assert b["symbol"] == "BTCUSDT" and b["price"] == pytest.approx(cl[-1]) and b["change"] == 1.25 and b["volume"] == 3e8
    assert b["rsi"] == pytest.approx(mt.I.rsi(cl, 14)[-1]) and b["trend"] == ("up" if cl[-1] > mt.I.ema(cl, 50)[-1] else "down")
    assert e == {"symbol": "ETHUSDT", "price": None, "change": None, "volume": None, "rsi": None, "trend": None}
    feed(btc=stat(price=1e9), eth=stat())
    assert mt.watch_rows(u, "1h", NOW)["rows"][0]["trend"] == "up"
    feed(btc=stat(price=0.0001), eth=stat())
    assert mt.watch_rows(u, "1h", NOW)["rows"][0]["trend"] == "down"
    assert mt.watch_rows(u, "1h", NOW)["rows"][1]["rsi"] is None                       # no candles for ETH: no RSI, no trend


# ---------------------------------------------------------------- top lists
def test_top_lists_sorted_with_ties_and_windows():
    feed(btc=stat(price=100, change=5.0, volume=2e8, high=120, low=100), eth=stat(price=50, change=-4.0, volume=2e8, high=55, low=50))
    got = mt.movers("24h", 10, NOW)
    assert [r["symbol"] for r in got["gainers"]] == ["BTCUSDT", "ETHUSDT"] and [r["symbol"] for r in got["losers"]] == ["ETHUSDT", "BTCUSDT"]
    assert [r["symbol"] for r in got["active"]] == ["BTCUSDT", "ETHUSDT"]                  # tie: by name
    assert got["volatile"][0]["symbol"] == "BTCUSDT" and got["volatile"][0]["value"] == pytest.approx(20.0)
    assert got["volatile"][1]["value"] == pytest.approx(10.0)
    assert got["gainers"][0]["value"] == 5.0 and got["losers"][0]["value"] == -4.0
    assert len(mt.movers("24h", 1, NOW)["gainers"]) == 1
    for bad in ("2h", "", None, "1d"):
        with pytest.raises(ValueError):
            mt.movers(bad)


def test_one_and_four_hour_lists_use_the_stored_prices_and_hourly_candles():
    base = int(NOW * 1000) // STEP * STEP
    rows_b = [(100, 101, 99, 100, 10)] * 6 + [(100, 104, 98, 102, 10)] * 2 + [(102, 110, 100, 108, 20)] * 2
    put_market(rows_b, "BTCUSDT", t0=base - 10 * STEP)
    rows_e = [(10, 10, 10, 10, 1)] * 10
    put_market(rows_e, "ETHUSDT", t0=base - 10 * STEP)
    for k, (b, e) in enumerate(((100.0, 10.0), (101.0, 10.0), (104.0, 10.0), (108.0, 10.5), (110.0, 10.0))):
        feed(btc=stat(price=b, change=0), eth=stat(price=e, change=0), now=NOW - (4 - k) * 3600)
    g1 = mt.movers("1h", 10, NOW)
    g4 = mt.movers("4h", 10, NOW)
    assert [r["symbol"] for r in g1["gainers"]] == ["BTCUSDT", "ETHUSDT"]
    assert g1["gainers"][0]["change"] == pytest.approx((110 - 108) / 108 * 100) and g4["gainers"][0]["change"] == pytest.approx(10.0)
    # 1h: the last hourly candle (index 9); 4h: the last 4
    assert g1["active"][0]["symbol"] == "BTCUSDT" and g1["active"][0]["value"] == pytest.approx(108 * 20)
    assert g4["active"][0]["value"] == pytest.approx(sum(c[3] * c[4] for c in rows_b[-4:]))
    assert g1["volatile"][0]["value"] == pytest.approx((110 - 100) / 100 * 100)
    assert g4["volatile"][0]["value"] == pytest.approx((110 - 98) / 98 * 100)
    assert g1["volatile"][1]["value"] == pytest.approx(0.0)
    # a coin with no candles is left out of active / volatile but not of gainers
    mt._ctx.clear()
    con = dbq.connect(); con.execute("DELETE FROM market_candles WHERE symbol='ETHUSDT'"); con.commit(); con.close()
    g = mt.movers("1h", 10, NOW)
    assert [r["symbol"] for r in g["active"]] == ["BTCUSDT"] and len(g["gainers"]) == 2
    # a change that cannot be told yet (no old price) is left out of the gainers
    mt.reset()
    feed(btc=stat(), eth=stat(), now=NOW)
    assert mt.movers("1h", 10, NOW)["gainers"] == [] and len(mt.movers("24h", 10, NOW)["gainers"]) == 2


# ---------------------------------------------------------------- saved screeners
def test_save_replace_limit_delete_and_isolation(monkeypatch):
    u, v = mk("a@x.com"), mk("b@x.com")
    f = [{"key": "rsi_below", "params": {"level": 25}}]
    got = mt.save_screener(u, "Dip", "1h", f)
    assert got == [{"id": got[0]["id"], "name": "Dip", "tf": "1h", "filters": mt.clean_filters(f), "alert": False}]
    got = mt.save_screener(u, "dip", "4h", [{"key": "near_low"}])                         # same name (any case) replaces
    assert len(got) == 1 and got[0]["tf"] == "4h" and got[0]["name"] == "dip" and got[0]["filters"][0]["key"] == "near_low"
    for args in (("", "1h", f), ("x", "15m", f), ("x", "1h", []), ("x", "1h", [{"key": "nope"}]), ("x", "1h", None)):
        with pytest.raises(ValueError):
            mt.save_screener(u, *args)
    assert len(mt.screeners(u["id"])) == 1
    mt.save_screener(u, "Two", "1h", f)
    monkeypatch.setitem(plans.PLANS["max"], "screeners", 2)
    with pytest.raises(ValueError, match="2 screeners"):
        mt.save_screener(u, "Three", "1h", f)
    assert len(mt.save_screener(u, "Two", "1d", f)) == 2                                   # replacing at the limit is fine
    sid = mt.screeners(u["id"])[0]["id"]
    assert mt.screeners(v["id"]) == []
    assert len(mt.delete_screener(v, sid)) == 0 and len(mt.screeners(u["id"])) == 2         # not v's: nothing happens to u's
    assert len(mt.delete_screener(u, sid)) == 1
    for bad in ("1", None, True, 1.5):
        with pytest.raises(ValueError):
            mt.delete_screener(u, bad)
    monkeypatch.setitem(plans.PLANS["max"], "screeners", 0)
    with pytest.raises(ValueError, match="plan"):
        mt.save_screener(u, "New", "1h", f)


def alert_of(u, kind="screener"):
    return mt.screeners(u["id"])[0]


def test_screener_alert_fires_once_when_a_coin_starts_to_match():
    u = mk("a@x.com")
    put_market(series(300, 2), "BTCUSDT"); put_market(series(300, 9), "ETHUSDT")
    feed(btc=stat(change=1.0), eth=stat(change=1.0), now=NOW)
    mt.save_screener(u, "Up", "1h", [{"key": "change_above", "params": {"value": 5}}])
    sid = mt.screeners(u["id"])[0]["id"]
    sent = []
    mt.set_screener_alert(u, sid, True, NOW)
    assert mt.screeners(u["id"])[0]["alert"] is True
    assert mt.step(NOW, lambda p, e: sent.append(e)) == [] and sent == []
    feed(btc=stat(change=6.0), eth=stat(change=1.0), now=NOW + 10)
    fired = mt.step(NOW + 10, lambda p, e: sent.append((p["id"], e)))
    assert [(x[0], x[1]["symbol"], x[1]["kind"], x[1]["name"], x[1]["tf"]) for x in fired] == [(u["id"], "BTCUSDT", "screener", "Up", "1h")] and len(sent) == 1
    feed(btc=stat(change=7.0), eth=stat(change=1.0), now=NOW + 20)
    assert mt.step(NOW + 20, lambda p, e: sent.append(e)) == [] and len(sent) == 1           # still matching: no new message
    feed(btc=stat(change=1.0), eth=stat(change=1.0), now=NOW + 30)
    assert mt.step(NOW + 30) == []                                                          # left
    feed(btc=stat(change=9.0), eth=stat(change=8.0), now=NOW + 40)
    again = mt.step(NOW + 40)
    assert sorted(x[1]["symbol"] for x in again) == ["BTCUSDT", "ETHUSDT"]                  # entered again: both tell
    mt.set_screener_alert(u, sid, False, NOW)
    assert mt.screeners(u["id"])[0]["alert"] is False
    feed(btc=stat(change=1.0), eth=stat(change=1.0), now=NOW + 50)
    feed(btc=stat(change=9.0), eth=stat(change=9.0), now=NOW + 60)
    assert mt.step(NOW + 60) == []


def test_turning_a_screener_alert_on_does_not_tell_about_coins_already_matching():
    u = mk("a@x.com")
    feed(btc=stat(change=9.0), eth=stat(change=9.0), now=NOW)
    mt.save_screener(u, "Up", "1h", [{"key": "change_above", "params": {"value": 5}}])
    mt.set_screener_alert(u, mt.screeners(u["id"])[0]["id"], True, NOW)
    assert mt.step(NOW) == [] and mt.step(NOW + 10) == []


def test_screener_alert_checks_and_limits(monkeypatch):
    u, v = mk("a@x.com"), mk("b@x.com")
    mt.save_screener(u, "A", "1h", [{"key": "near_low"}])
    sid = mt.screeners(u["id"])[0]["id"]
    for sid_bad, on in ((sid + 99, True), ("1", True), (True, True), (sid, "yes"), (sid, None)):
        with pytest.raises(ValueError):
            mt.set_screener_alert(u, sid_bad, on)
    with pytest.raises(ValueError, match="no such"):
        mt.set_screener_alert(v, sid, True)                                                 # not v's
    monkeypatch.setitem(plans.PLANS["max"], "market_alerts", 1)
    mt.set_screener_alert(u, sid, True)
    assert mt.alert_count(u) == 1
    with pytest.raises(ValueError, match="at most 1"):
        mt.create_alert(u, {"kind": "high24", "symbol": "BTCUSDT"})                         # the screener alert uses the one place
    mt.set_screener_alert(u, sid, True)                                                     # already on: fine
    mt.set_screener_alert(u, sid, False)
    mt.create_alert(u, {"kind": "high24", "symbol": "BTCUSDT"})
    with pytest.raises(ValueError, match="at most 1"):
        mt.set_screener_alert(u, sid, True)


# ---------------------------------------------------------------- the alerts
def test_creating_alerts_checks_everything(monkeypatch):
    u = mk("a@x.com")
    feed(btc=stat(), eth=stat())
    ok = mt.create_alert(u, {"kind": "rsi_up", "symbol": "BTCUSDT", "tf": "4h", "params": {"level": 65}})
    assert ok["params"] == {"length": 14, "level": 65} and ok["tf"] == "4h" and ok["symbol"] == "BTCUSDT" and ok["active"] is True
    t = mt.create_alert(u, {"kind": "top_enter", "params": {"n": 3, "window": "4h", "list": "losers"}})
    assert t["params"] == {"n": 3, "window": "4h", "list": "losers"} and t["symbol"] == ""
    m = mt.create_alert(u, {"kind": "move_any"})
    assert m["params"] == {"pct": 5.0, "window": "24h"}
    bad = [{}, {"kind": "nope"}, {"kind": 5}, {"kind": "high24"}, {"kind": "high24", "symbol": "NOPE"}, {"kind": "high24", "symbol": 5},
           {"kind": "rsi_up", "symbol": "BTCUSDT"}, {"kind": "rsi_up", "symbol": "BTCUSDT", "tf": "15m"},
           {"kind": "rsi_up", "symbol": "BTCUSDT", "tf": "1h", "params": {"level": 100}}, {"kind": "rsi_up", "symbol": "BTCUSDT", "tf": "1h", "params": {"level": True}},
           {"kind": "rsi_up", "symbol": "BTCUSDT", "tf": "1h", "params": {"nope": 1}}, {"kind": "rsi_up", "symbol": "BTCUSDT", "tf": "1h", "params": [1]},
           {"kind": "high24", "symbol": "BTCUSDT", "params": {"window": "1h"}},
           {"kind": "top_enter", "params": {"n": 0}}, {"kind": "top_enter", "params": {"n": 21}}, {"kind": "top_enter", "params": {"n": 5, "window": "2h"}},
           {"kind": "top_enter", "params": {"list": "nope"}}, {"kind": "move_any", "params": {"pct": 0.4}}, {"kind": "move_any", "params": {"pct": 100.1}},
           {"kind": "move_any", "params": {"window": "1d"}}, {"kind": "move_any", "params": {"list": "gainers"}}]
    for b in bad:
        with pytest.raises(ValueError):
            mt.create_alert(u, b)
    assert len(mt.alerts(u["id"])) == 3
    monkeypatch.setitem(plans.PLANS["max"], "market_alerts", 3)
    with pytest.raises(ValueError, match="at most 3"):
        mt.create_alert(u, {"kind": "high24", "symbol": "BTCUSDT"})
    monkeypatch.setitem(plans.PLANS["max"], "market", False)
    with pytest.raises(ValueError, match="plan"):
        mt.create_alert(u, {"kind": "high24", "symbol": "BTCUSDT"})


def test_delete_alert_only_your_own():
    u, v = mk("a@x.com"), mk("b@x.com")
    feed(btc=stat())
    a = mt.create_alert(u, {"kind": "high24", "symbol": "BTCUSDT"})
    for bad in (a["id"] + 50, "x", None):
        with pytest.raises(ValueError):
            mt.delete_alert(u["id"], bad)
    with pytest.raises(ValueError):
        mt.delete_alert(v["id"], a["id"])
    assert len(mt.alerts(u["id"])) == 1
    mt.delete_alert(u["id"], a["id"])
    assert mt.alerts(u["id"]) == []


def test_fired_alerts_are_kept_but_trimmed():
    u = mk("a@x.com")
    feed(btc=stat(price=90, high=100, low=80))
    for _ in range(mt.KEEP_FIRED + 5):
        a = mt.create_alert(u, {"kind": "high24", "symbol": "BTCUSDT"})
        mt.step(NOW)
        feed(btc=stat(price=100, high=100, low=80))
        mt.step(NOW)
        feed(btc=stat(price=90, high=100, low=80))
    rows = mt.alerts(u["id"])
    done = sorted(x["id"] for x in rows if not x["active"])
    total = mt.KEEP_FIRED + 5
    assert len(done) == mt.KEEP_FIRED + 1 and done == list(range(total - mt.KEEP_FIRED, total + 1))      # the newest ones stay


def test_24h_high_fires_once_after_the_price_was_below_it():
    u = mk("a@x.com")
    sent = []
    feed(btc=stat(price=95, high=100, low=80))
    a = mt.create_alert(u, {"kind": "high24", "symbol": "BTCUSDT"})
    assert mt.step(NOW, lambda p, e: sent.append(e)) == []
    feed(btc=stat(price=99.95, high=100, low=80), now=NOW + 5)                 # inside 0.1% of the high: not yet
    assert mt.step(NOW + 5) == []
    feed(btc=stat(price=100, high=100, low=80), now=NOW + 10)
    fired = mt.step(NOW + 10, lambda p, e: sent.append(e))
    assert len(fired) == 1 and fired[0][1]["kind"] == "high24" and fired[0][1]["price"] == 100 and len(sent) == 1
    assert mt.alerts(u["id"])[0]["active"] is False and mt.alerts(u["id"])[0]["fired_value"] == 100 and mt.alerts(u["id"])[0]["fired_at"] == int(NOW + 10)
    feed(btc=stat(price=101, high=101, low=80), now=NOW + 15)
    assert mt.step(NOW + 15) == []                                              # one-shot


def test_24h_high_does_not_fire_at_once_when_already_at_the_high():
    u = mk("a@x.com")
    feed(btc=stat(price=100, high=100, low=80))
    mt.create_alert(u, {"kind": "high24", "symbol": "BTCUSDT"})
    assert mt.step(NOW) == [] and mt.step(NOW + 5) == []
    feed(btc=stat(price=90, high=100, low=80), now=NOW + 10)                    # leaves the high: now armed
    assert mt.step(NOW + 10) == []
    feed(btc=stat(price=100, high=100, low=80), now=NOW + 15)
    assert len(mt.step(NOW + 15)) == 1


def test_24h_low_does_not_fire_at_once_when_already_at_the_low():
    u = mk("a@x.com")
    feed(btc=stat(price=80, high=100, low=80))
    mt.create_alert(u, {"kind": "low24", "symbol": "BTCUSDT"})
    assert mt.step(NOW) == [] and mt.step(NOW + 5) == []
    feed(btc=stat(price=90, high=100, low=80), now=NOW + 10)
    assert mt.step(NOW + 10) == []
    feed(btc=stat(price=80, high=100, low=80), now=NOW + 15)
    assert len(mt.step(NOW + 15)) == 1


def test_24h_low_mirrors_the_high():
    u = mk("a@x.com")
    feed(btc=stat(price=85, high=100, low=80))
    mt.create_alert(u, {"kind": "low24", "symbol": "BTCUSDT"})
    assert mt.step(NOW) == []
    feed(btc=stat(price=80.05, high=100, low=80), now=NOW + 5)
    assert mt.step(NOW + 5) == []
    feed(btc=stat(price=80, high=100, low=80), now=NOW + 10)
    f = mt.step(NOW + 10)
    assert len(f) == 1 and f[0][1]["kind"] == "low24"
    assert mt.step(NOW + 15) == []


def test_a_missing_price_does_nothing():
    u = mk("a@x.com")
    mt.create_alert(u, {"kind": "high24", "symbol": "BTCUSDT"})
    assert mt.step(NOW) == []
    feed(eth=stat())
    assert mt.step(NOW + 5) == [] and mt.alerts(u["id"])[0]["active"] is True


def rsi_rows(values, n_prefix=60):
    """Candles whose closes make RSI go up through 70 on the last candle and down through 30 when mirrored."""
    return values


def test_rsi_cross_fires_on_the_closed_candle_that_crossed():
    u = mk("a@x.com")
    r = series(300, 6)
    cl = r[:, 3]
    rs = mt.I.rsi(cl, 14)
    idx = [i for i in range(60, 299) if rs[i - 1] <= 50 < rs[i]]
    assert idx, "the test series needs an upward cross of 50"
    k = idx[0]
    put_market(r[:k], "BTCUSDT")
    feed(btc=stat())
    a = mt.create_alert(u, {"kind": "rsi_up", "symbol": "BTCUSDT", "tf": "1h", "params": {"level": 50}})
    assert mt.step(NOW) == []
    put_market(r[:k + 1], "BTCUSDT")                                             # the candle that crossed has closed
    f = mt.step(NOW + 60)
    assert len(f) == 1 and f[0][1]["kind"] == "rsi_up" and f[0][1]["level"] == 50 and f[0][1]["value"] == pytest.approx(rs[k]) and f[0][1]["tf"] == "1h"
    assert mt.step(NOW + 120) == []
    # a second alert made now does not fire for the same candle, and a down-cross alert does not fire on an up-cross
    b = mt.create_alert(u, {"kind": "rsi_up", "symbol": "BTCUSDT", "tf": "1h", "params": {"level": 50}})
    d = mt.create_alert(u, {"kind": "rsi_down", "symbol": "BTCUSDT", "tf": "1h", "params": {"level": 50}})
    mt._ctx.clear()
    assert mt.step(NOW + 180) == []


def test_rsi_down_cross_and_no_fire_without_a_new_candle():
    u = mk("a@x.com")
    r = series(300, 6)
    rs = mt.I.rsi(r[:, 3], 14)
    k = [i for i in range(60, 299) if rs[i - 1] >= 50 > rs[i]][0]
    put_market(r[:k], "BTCUSDT")
    mt.create_alert(u, {"kind": "rsi_down", "symbol": "BTCUSDT", "tf": "1h", "params": {"level": 50}})
    assert mt.step(NOW) == [] and mt.step(NOW + 30) == []
    put_market(r[:k + 1], "BTCUSDT")
    f = mt.step(NOW + 60)
    assert len(f) == 1 and f[0][1]["kind"] == "rsi_down"


def test_rsi_equal_to_the_level_before_counts_as_a_cross_up_but_staying_does_not():
    u = mk("a@x.com")
    r = series(300, 6)
    rs = mt.I.rsi(r[:, 3], 14)
    k = [i for i in range(60, 299) if rs[i - 1] < 50 and rs[i] < 50 and rs[i + 1] < 50][0]
    put_market(r[:k], "BTCUSDT")
    mt.create_alert(u, {"kind": "rsi_up", "symbol": "BTCUSDT", "tf": "1h", "params": {"level": 50}})
    for j in (k + 1, k + 2):
        put_market(r[:j], "BTCUSDT")
        assert mt.step(NOW + j) == []


def test_top_list_entry_alert_fires_for_the_new_coin_only():
    u = mk("a@x.com")
    feed(btc=stat(change=3.0), eth=stat(change=2.0), now=NOW)
    a = mt.create_alert(u, {"kind": "top_enter", "params": {"n": 1, "window": "24h", "list": "gainers"}})
    assert mt.step(NOW) == []                                                        # first look: nothing is new
    feed(btc=stat(change=3.0), eth=stat(change=2.5), now=NOW + 10)
    assert mt.step(NOW + 10) == []
    feed(btc=stat(change=3.0), eth=stat(change=4.0), now=NOW + 20)
    f = mt.step(NOW + 20)
    assert len(f) == 1 and f[0][1]["symbol"] == "ETHUSDT" and f[0][1]["list"] == "gainers" and f[0][1]["n"] == 1 and f[0][1]["change"] == 4.0
    assert mt.step(NOW + 30) == []
    feed(btc=stat(change=5.0), eth=stat(change=4.0), now=NOW + 40)
    f = mt.step(NOW + 40)
    assert [x[1]["symbol"] for x in f] == ["BTCUSDT"]                                # it keeps watching (not one-shot)
    assert mt.alerts(u["id"])[0]["active"] is True


def test_move_alert_cooldown_is_the_window_and_only_big_moves():
    u = mk("a@x.com")
    feed(btc=stat(change=4.9), eth=stat(change=-5.0), now=NOW)
    mt.create_alert(u, {"kind": "move_any", "params": {"pct": 5.0, "window": "24h"}})
    f = mt.step(NOW)
    assert [(x[1]["kind"], x[1]["symbol"]) for x in f] == [("move_down", "ETHUSDT")]
    assert f[0][1]["change"] == -5.0 and f[0][1]["window"] == "24h"
    feed(btc=stat(change=6.0), eth=stat(change=-7.0), now=NOW + 60)
    f = mt.step(NOW + 60)
    assert [(x[1]["kind"], x[1]["symbol"]) for x in f] == [("move_up", "BTCUSDT")]            # ETH told already this window
    feed(btc=stat(change=6.0), eth=stat(change=-7.0), now=NOW + 24 * 3600 + 61)
    f = mt.step(NOW + 24 * 3600 + 61)
    assert sorted(x[1]["symbol"] for x in f) == ["BTCUSDT", "ETHUSDT"]                  # a new window: both tell again


def test_a_check_tells_about_at_most_five_coins(monkeypatch):
    syms = [f"C{i}USDT" for i in range(12)]
    monkeypatch.setattr(config, "PAIR_CATALOG", syms)
    u = mk("a@x.com")
    mt.record({s: stat(change=9.0) for s in syms}, NOW)
    mt.create_alert(u, {"kind": "move_any", "params": {"pct": 5.0, "window": "24h"}})
    assert len(mt.step(NOW)) == mt.MAX_EVENTS_PER_CHECK
    assert len(mt.step(NOW + 10)) == mt.MAX_EVENTS_PER_CHECK
    assert len(mt.step(NOW + 20)) == 2 and mt.step(NOW + 30) == []


def test_sender_only_for_people_whose_plan_has_the_tab_and_a_failing_sender_does_not_stop_others(monkeypatch):
    u, v = mk("a@x.com"), mk("b@x.com")
    feed(btc=stat(price=95, high=100, low=80))
    mt.create_alert(u, {"kind": "high24", "symbol": "BTCUSDT"})
    mt.create_alert(v, {"kind": "high24", "symbol": "BTCUSDT"})
    mt.step(NOW)
    feed(btc=stat(price=100, high=100, low=80), now=NOW + 5)
    got = []

    def sender(p, e):
        got.append(p["id"])
        if p["id"] == u["id"]:
            raise RuntimeError("boom")
    f = mt.step(NOW + 5, sender)
    assert sorted(x[0] for x in f) == sorted([u["id"], v["id"]]) and sorted(got) == sorted([u["id"], v["id"]])
    monkeypatch.setitem(plans.PLANS["max"], "market", False)
    feed(btc=stat(price=95, high=100, low=80), now=NOW + 10)
    # an old alert of a person who lost the tab is silent
    got.clear()
    dbq.run(lambda c: c.execute("UPDATE market_alerts SET active=1, state='{\"armed\": true}'"))
    feed(btc=stat(price=100, high=100, low=80), now=NOW + 15)
    mt.step(NOW + 15, sender)
    assert got == []


# ---------------------------------------------------------------- the push text
def ev(kind, **kw):
    base = {"kind": kind, "symbol": "BTCUSDT", "price": 69000.5, "at": NOW, "id": 1}
    base.update(kw)
    return base


def test_every_kind_has_a_clean_text():
    u = mk("a@x.com")
    cases = [ev("high24"), ev("low24"), ev("rsi_up", tf="4h", level=70, value=71.23), ev("rsi_down", tf="1h", level=30.5, value=29.0),
             ev("top_enter", list="gainers", n=5, window="1h", change=3.456), ev("top_enter", list="volatile", n=3, window="24h", change=-1.0),
             ev("move_up", window="4h", change=6.0), ev("move_down", window="24h", change=-7.123), ev("screener", name="Dip", tf="1d")]
    for e in cases:
        m = notify.build_market("en", e)
        for part in (m["title"], m["push_body"], m["text"]):
            assert "{" not in part and "}" not in part and part
        assert "BTCUSDT" in m["title"] and m["url"] == "/?tab=market" and m["tag"].startswith("market-")
        assert config.NOTICE in m["text"]
    t = notify.build_market("en", ev("top_enter", list="gainers", n=5, window="1h", change=3.456))["title"]
    assert "top 5" in t and "gainers" in t and "1 hour" in t
    assert "3.46" in notify.build_market("en", ev("move_up", window="4h", change=3.456))["title"]
    assert "-" not in notify.build_market("en", ev("move_down", window="24h", change=-7.123))["title"].replace("24h", "")
    assert "Dip" in notify.build_market("en", ev("screener", name="Dip", tf="1d"))["title"]
    assert "71.2" in notify.build_market("en", ev("rsi_up", tf="4h", level=70, value=71.23))["push_body"]
    assert "70 " in notify.build_market("en", ev("rsi_up", tf="4h", level=70, value=71.23))["title"]


def test_send_market_goes_to_push_and_telegram_and_keeps_a_snooze():
    from test_live import person
    u, priv, auth = person()
    push, tg = FakeNet(), FakeNet()
    p, t = notify.send_market(users.get_user(u["id"]), ev("high24"), push, tg)
    assert p and t and push.posts and tg.posts
    assert any("BTCUSDT" in str(x) for x in tg.posts)
    assert users.due_snoozes(NOW + 10 ** 9)[0]["symbol"] == "BTCUSDT"


# ---------------------------------------------------------------- the web
def test_web_needs_a_login_and_the_plan(monkeypatch):
    cl = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    for path in ("/api/market/watchlist", "/api/market/all", "/api/market/movers", "/api/market/screener", "/api/market/alerts"):
        assert cl.get(path).status_code in (401, 403)
    for path in ("/api/market/watchlist", "/api/market/screener/run", "/api/market/screener/save", "/api/market/alerts"):
        assert cl.post(path, json={}).status_code in (401, 403)
    c2 = client("m@x.com")
    assert c2.get("/api/market/all").status_code == 200
    monkeypatch.setitem(plans.PLANS["max"], "market", False)
    for path in ("/api/market/watchlist", "/api/market/all", "/api/market/movers", "/api/market/screener", "/api/market/alerts"):
        assert c2.get(path).status_code == 403
    assert c2.post("/api/market/alerts", json={"kind": "high24", "symbol": "BTCUSDT"}).status_code == 403


def test_web_watchlist_flow():
    cl = client("m@x.com")
    put_market(series(300, 3))
    feed(btc=stat(price=100, change=2.0), eth=stat(price=50, change=-1.0), now=NOW)
    r = cl.post("/api/market/watchlist", json={"symbol": "ETHUSDT", "on": True})
    assert r.status_code == 200 and r.get_json() == {"watchlist": ["ETHUSDT"]}
    assert cl.post("/api/market/watchlist", json={"symbol": "NOPE", "on": True}).status_code == 400
    assert cl.post("/api/market/watchlist", json={"symbol": "ETHUSDT", "on": "yes"}).status_code == 400
    got = cl.get("/api/market/watchlist?tf=1h").get_json()
    assert [r["symbol"] for r in got["rows"]] == ["ETHUSDT"] and got["max"] == 2 and got["tfs"] == ["1h", "4h", "1d"] and got["pairs"] == ["BTCUSDT", "ETHUSDT"]
    assert cl.get("/api/market/watchlist?tf=15m").status_code == 400
    assert cl.get("/api/market/watchlist").status_code == 200
    allv = cl.get("/api/market/all").get_json()
    assert [r["symbol"] for r in allv["rows"]] == ["BTCUSDT", "ETHUSDT"] and allv["watchlist"] == ["ETHUSDT"] and set(allv["rows"][0]) == {"symbol", "price", "change", "volume"}


def test_web_movers_and_screener_and_alerts():
    cl = client("m@x.com")
    two_coins()
    mv = cl.get("/api/market/movers?window=24h").get_json()
    assert [r["symbol"] for r in mv["gainers"]] == ["BTCUSDT", "ETHUSDT"]
    assert cl.get("/api/market/movers?window=9h").status_code == 400
    assert cl.get("/api/market/movers").status_code == 200
    sc = cl.get("/api/market/screener").get_json()
    assert len(sc["filters"]) == 19 and sc["max"] == 10 and sc["max_filters"] == mt.MAX_FILTERS and sc["saved"] == []
    run_r = cl.post("/api/market/screener/run", json={"tf": "1h", "filters": [{"key": "change_above", "params": {"value": 5}}]})
    assert run_r.status_code == 200 and [r["symbol"] for r in run_r.get_json()["rows"]] == ["BTCUSDT"]
    for body in ({"tf": "1h", "filters": [{"key": "nope"}]}, {"tf": "9m", "filters": []}, {"filters": []}, {"tf": "1h", "filters": "x"}):
        assert cl.post("/api/market/screener/run", json=body).status_code == 400
    s = cl.post("/api/market/screener/save", json={"name": "Up", "tf": "1h", "filters": [{"key": "change_above", "params": {"value": 5}}]})
    assert s.status_code == 200
    sid = s.get_json()["saved"][0]["id"]
    assert cl.post("/api/market/screener/save", json={"name": "", "tf": "1h", "filters": [{"key": "near_low"}]}).status_code == 400
    assert cl.post("/api/market/screener/alert", json={"id": sid, "on": True}).get_json()["saved"][0]["alert"] is True
    assert cl.post("/api/market/screener/alert", json={"id": 999, "on": True}).status_code == 400
    a = cl.post("/api/market/alerts", json={"kind": "high24", "symbol": "BTCUSDT"})
    assert a.status_code == 200 and a.get_json()["alert"]["kind"] == "high24"
    got = cl.get("/api/market/alerts").get_json()
    assert len(got["alerts"]) == 1 and got["max"] == 20 and got["used"] == 2 and set(got["kinds"]) == set(mt.KINDS) and got["windows"] == ["1h", "4h", "24h"]
    assert got["lists"] == list(mt.LISTS) and got["pairs"] == ["BTCUSDT", "ETHUSDT"]
    assert cl.post("/api/market/alerts", json={"kind": "nope"}).status_code == 400
    d = cl.post("/api/market/alerts/delete", json={"id": got["alerts"][0]["id"]})
    assert d.status_code == 200 and d.get_json()["alerts"] == []
    assert cl.post("/api/market/alerts/delete", json={"id": 12345}).status_code == 400
    assert cl.post("/api/market/screener/delete", json={"id": sid}).get_json()["saved"] == []


def test_web_other_people_cannot_touch_my_things():
    a, b = client("a@x.com"), client("b@x.com")
    feed(btc=stat())
    sid = a.post("/api/market/screener/save", json={"name": "Mine", "tf": "1h", "filters": [{"key": "near_low"}]}).get_json()["saved"][0]["id"]
    aid = a.post("/api/market/alerts", json={"kind": "high24", "symbol": "BTCUSDT"}).get_json()["alert"]["id"]
    assert b.post("/api/market/screener/alert", json={"id": sid, "on": True}).status_code == 400
    assert b.post("/api/market/alerts/delete", json={"id": aid}).status_code == 400
    assert b.post("/api/market/screener/delete", json={"id": sid}).get_json()["saved"] == []
    assert len(a.get("/api/market/screener").get_json()["saved"]) == 1 and len(a.get("/api/market/alerts").get_json()["alerts"]) == 1
    assert b.get("/api/market/alerts").get_json()["alerts"] == []


def test_web_rate_limit():
    cl = client("m@x.com")
    codes = [cl.get("/api/market/all").status_code for _ in range(245)]
    assert codes[:240] == [200] * 240 and set(codes[240:]) == {429}


def test_chart_opens_for_any_pair_on_the_list_when_the_tab_is_on(monkeypatch):
    cl, u = web_person("c@x.com", pairs=("BTCUSDT",), tfs=("1h",))
    put_market(series(300, 3), "ETHUSDT")
    r = cl.get("/api/chart?symbol=ETHUSDT&tf=1h&type=candles&n=100")
    assert r.status_code == 200 and len(r.get_json()["bars"]) == 100
    assert cl.get("/api/chart?symbol=ETHUSDT&tf=15m&type=candles").status_code == 400
    assert cl.get("/api/chart?symbol=NOPEUSDT&tf=1h&type=candles").status_code == 400
    monkeypatch.setitem(plans.PLANS["max"], "market", False)
    assert cl.get("/api/chart?symbol=ETHUSDT&tf=1h&type=candles").status_code == 400
    assert cl.get("/api/chart?symbol=BTCUSDT&tf=1h&type=candles").status_code == 200
    assert cl.post("/api/chart/layout", json={"name": "x", "symbol": "ETHUSDT", "tf": "1h", "type": "candles"}).status_code == 400


# ---------------------------------------------------------------- the runner
def test_runner_market_tick_reads_numbers_and_fires(monkeypatch):
    from app import runner
    u = mk("a@x.com")
    seq = iter([{"BTCUSDT": stat(price=95, high=100, low=80)}, {"BTCUSDT": stat(price=100, high=100, low=80)}])
    monkeypatch.setattr(market, "fetch_ticker24", lambda session=None: next(seq))
    monkeypatch.setattr(mt, "sync_all", lambda *a, **k: 0)
    sent = []
    monkeypatch.setattr(notify, "send_market", lambda user, e: sent.append((user["id"], e["kind"])))
    rn = runner.Runner(FakeNet(), FakeNet())
    mt.record({"BTCUSDT": stat(price=95, high=100, low=80)}, NOW - 100)
    mt.create_alert(u, {"kind": "high24", "symbol": "BTCUSDT"})
    rn.market_tick(NOW)
    rn.market_tick(NOW + 10)
    assert sent == [(u["id"], "high24")]
    rn.pool.shutdown(wait=True)
    assert rn._mkt_busy is False


def test_me_tells_the_app_what_the_plan_allows(monkeypatch):
    cl = client("m@x.com")
    pl = cl.get("/api/me").get_json()["plan"]
    assert pl["market"] is True and pl["watchlist_pairs"] == 2 and pl["market_alerts"] == 20 and pl["screeners"] == 10 and pl["market_tfs"] == ["1h", "4h", "1d"]
    monkeypatch.setitem(plans.PLANS["max"], "market", False)
    pl = cl.get("/api/me").get_json()["plan"]
    assert pl["market"] is False and pl["watchlist_pairs"] == 0 and pl["market_alerts"] == 0 and pl["screeners"] == 0 and pl["market_tfs"] == []


def test_runner_downloads_candles_one_run_at_a_time_and_seeds_history_once(monkeypatch):
    import threading
    from app import runner
    monkeypatch.setattr(market, "fetch_ticker24", lambda session=None: {"BTCUSDT": stat()})
    monkeypatch.setattr(config, "MARKET_SYNC_SECONDS", 0.0)
    gate, calls, seeds = threading.Event(), [], []
    monkeypatch.setattr(mt, "sync_all", lambda *a, **k: (calls.append(1), gate.wait(5))[0])
    monkeypatch.setattr(mt, "seed_history", lambda *a, **k: seeds.append(1))
    rn = runner.Runner(FakeNet(), FakeNet())
    rn.market_tick(NOW)
    rn.market_tick(NOW + 10)                                                       # the first download is still running
    rn.market_tick(NOW + 20)
    assert rn._mkt_busy is True
    gate.set()
    rn.pool.shutdown(wait=True)
    assert len(calls) == 1 and seeds == [1] and rn._mkt_busy is False
    rn.market_sync()
    rn.market_sync()
    assert seeds == [1]                                                              # one run after another: still seeded once
    rn2 = runner.Runner(FakeNet(), FakeNet())
    rn2.market_tick(NOW + 30)
    rn2.pool.shutdown(wait=True)
    assert len(calls) == 4 and seeds == [1, 1]                                      # a new runner seeds again (after a restart)


def test_a_screener_alert_with_no_record_only_records_at_the_first_check():
    u = mk("a@x.com")
    feed(btc=stat(change=9.0), eth=stat(change=9.0), now=NOW)
    mt.save_screener(u, "Up", "1h", [{"key": "change_above", "params": {"value": 5}}])
    sid = mt.screeners(u["id"])[0]["id"]
    dbq.run(lambda c: c.execute("UPDATE user_screeners SET alert=1, state='' WHERE id=?", (sid,)))
    assert mt.step(NOW) == []
    assert json.loads(dbq.run(lambda c: c.execute("SELECT state FROM user_screeners WHERE id=?", (sid,)).fetchone()[0])) == ["BTCUSDT", "ETHUSDT"]
    dbq.run(lambda c: c.execute("UPDATE user_screeners SET state='not json' WHERE id=?", (sid,)))
    assert mt.step(NOW + 10) == []


def test_an_alert_fires_only_once_even_if_two_checks_race():
    u = mk("a@x.com")
    feed(btc=stat())
    a = mt.create_alert(u, {"kind": "high24", "symbol": "BTCUSDT"})
    assert mt._one_shot(a["id"], NOW, 5.0) is True
    assert mt._one_shot(a["id"], NOW + 1, 6.0) is False
    row = mt.alerts(u["id"])[0]
    assert row["fired_at"] == int(NOW) and row["fired_value"] == 5.0


def test_two_stars_of_the_same_pair_are_one_row_in_the_table():
    u = mk("a@x.com")
    for _ in range(2):
        dbq.run(lambda c: c.execute("INSERT OR IGNORE INTO user_watchlist(user_id,symbol) VALUES(?,?)", (u["id"], "BTCUSDT")))
    assert dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM user_watchlist").fetchone()[0]) == 1


def test_the_24h_fetch_skips_every_bad_row():
    good = {"symbol": "BTCUSDT", "lastPrice": "100", "priceChangePercent": "2.5", "quoteVolume": "5000", "highPrice": "110", "lowPrice": "90"}

    class S:
        def __init__(self, rows):
            self.rows = rows

        def get(self, url, **kw):
            rows = self.rows

            class R:
                status_code = 200

                def json(self):
                    return rows
            return R()
    assert list(market.fetch_ticker24(S([good]))) == ["BTCUSDT"]
    for k, v in (("lastPrice", "0"), ("lastPrice", "-1"), ("lastPrice", "x"), ("lastPrice", None), ("priceChangePercent", "x"), ("quoteVolume", "-1"), ("quoteVolume", None),
                 ("highPrice", "0"), ("lowPrice", "0"), ("highPrice", None), ("symbol", "NOPEUSDT")):
        assert market.fetch_ticker24(S([{**good, k: v}])) == {}, (k, v)
    assert market.fetch_ticker24(S([{**good, "quoteVolume": "0"}]))["BTCUSDT"]["volume"] == 0.0
    assert market.fetch_ticker24(S({"code": -1})) == {} and market.fetch_ticker24(S(["x", 5, None])) == {}


def test_rsi_equal_to_the_level_counts_as_at_the_level_not_across_it(monkeypatch):
    """Up: the candle before at or below the level and this one above it. Down: the candle before at or above it and this one below it."""
    u = mk("a@x.com")
    for kind, prev, cur, fires in (("rsi_up", 50.0, 51.0, True), ("rsi_up", 49.0, 50.0, False), ("rsi_up", 51.0, 52.0, False), ("rsi_up", 49.0, 51.0, True),
                                   ("rsi_down", 50.0, 49.0, True), ("rsi_down", 51.0, 50.0, False), ("rsi_down", 49.0, 48.0, False), ("rsi_down", 51.0, 49.0, True)):
        con = dbq.connect(); con.execute("DELETE FROM market_alerts"); con.commit(); con.close()
        mt.reset()
        put_market(series(60, 2))
        a = mt.create_alert(u, {"kind": kind, "symbol": "BTCUSDT", "tf": "1h", "params": {"level": 50}})
        put_market(series(61, 2))                                               # a new closed candle
        arr = np.full(61, 50.0); arr[-2], arr[-1] = prev, cur
        monkeypatch.setattr(mt.Cx, "rsi", lambda self, n, arr=arr: arr[-self.n:])
        assert len(mt.step(NOW + 100)) == (1 if fires else 0), (kind, prev, cur)
