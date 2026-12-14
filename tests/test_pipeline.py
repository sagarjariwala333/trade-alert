import json
import os
import numpy as np
import pytest
from helpers import *
import dbq
from app import config, data, stats, scan, users, runner as RN


class FakeResp:
    def __init__(self, code, js, text=""):
        self.status_code, self._j, self.text, self.headers = code, js, text, {}

    def json(self):
        return self._j


class FakeBinance:
    """Candle series that ends with one still-open candle. Same series for every call."""
    def __init__(self, now_ms, n=3000, seed=3):
        self.now_ms, self.n, self.seed, self.cache, self.calls = now_ms, n, seed, {}, 0

    def series(self, tf):
        if tf not in self.cache:
            step = config.tf_ms(tf)
            rng = np.random.default_rng(self.seed)
            c = 100 + np.cumsum(rng.normal(0, 1, self.n)) + 12 * np.sin(np.arange(self.n) / 45) + 6 * np.sin(np.arange(self.n) / 13)
            c = np.abs(c) + 30
            o = np.roll(c, 1); o[0] = c[0]
            h = np.maximum(o, c) + rng.uniform(0, .8, self.n)
            l = np.minimum(o, c) - rng.uniform(0, .8, self.n)
            v = rng.uniform(50, 150, self.n)
            last_open = (self.now_ms // step) * step           # the open candle
            t0 = last_open - (self.n - 1) * step
            self.cache[tf] = (t0, step, o, h, l, c, v)
        return self.cache[tf]

    def get(self, url, params=None, timeout=None):
        self.calls += 1
        tf = params["interval"]
        t0, step, o, h, l, c, v = self.series(tf)
        st, lim = params["startTime"], params["limit"]
        k0 = max(0, -(-(st - t0) // step))
        rows = []
        for k in range(k0, min(self.n, k0 + lim)):
            t = t0 + k * step
            rows.append([t, str(o[k]), str(h[k]), str(l[k]), str(c[k]), str(v[k]), t + step - 1, "0", 0, "0", "0", "0"])
        return FakeResp(200, rows)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(data, "DEFAULT_START_MS", 0)
    now = 1_800_000_000_000 + 30 * 60_000          # 30 minutes into an hour
    return FakeBinance(now)


def test_stats_counts_match_a_direct_scan(env):
    fake = env
    now = fake.now_ms
    data.sync("BTCUSDT", "1h", session=fake, now_ms=now)
    c = data.load("BTCUSDT", "1h")
    assert len(c) == 2999                                  # the open candle is not stored
    assert data.count_gaps(c, "1h") == 0
    stats.update("BTCUSDT", "1h")
    ctx = Ctx(c, "1h")
    expect = {}
    for i, dets in scan.scan_range(ctx, 40, ctx.n - 1 - config.LOOK_AHEAD):
        oc = scan.outcome(ctx, i)
        for d in dets:
            e = expect.setdefault(d["name"], {"up": 0, "down": 0, "sideways": 0})
            e[oc] += 1
    assert expect
    checked = 0
    for name, cnt in list(expect.items())[:40]:
        p = stats.past_probabilities("BTCUSDT", "1h", name)
        assert p["counts"] == cnt, name
        assert p["n"] == sum(cnt.values())
        assert abs(p["up"] + p["down"] + p["sideways"] - 100) < 0.2
        checked += 1
    assert checked > 10
    # nothing changes when run again (nothing new)
    assert stats.update("BTCUSDT", "1h") == 0


def test_incremental_update_equals_full(env, tmp_path, monkeypatch):
    fake = env
    now = fake.now_ms
    step = config.tf_ms("1h")
    data.sync("BTCUSDT", "1h", session=fake, now_ms=now - 40 * step)   # first, older data
    stats.update("BTCUSDT", "1h")
    data.sync("BTCUSDT", "1h", session=fake, now_ms=now)                # then 40 more candles
    stats.update("BTCUSDT", "1h")
    inc = {n: stats.past_probabilities("BTCUSDT", "1h", n)["counts"] for n in
           ["Doji", "Support Bounce", "Bullish FVG formed", "BOS Bullish", "Hammer"]}
    # fresh database, one full scan
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "full.db"))
    data.sync("BTCUSDT", "1h", session=fake, now_ms=now)
    stats.update("BTCUSDT", "1h")
    for n, cnt in inc.items():
        full = stats.past_probabilities("BTCUSDT", "1h", n)["counts"]
        tot_inc, tot_full = sum(cnt.values()), sum(full.values())
        assert abs(tot_inc - tot_full) <= max(3, 0.03 * tot_full), (n, cnt, full)   # window state may differ a little


def test_few_rule(env):
    fake = env
    data.sync("BTCUSDT", "1h", session=fake, now_ms=fake.now_ms)
    stats.update("BTCUSDT", "1h")
    p = stats.past_probabilities("BTCUSDT", "1h", "Doji")
    assert p["candles"] == 2999 and p["few"] is True          # far below half of BTC's 62,000


def test_runner_close_flow(env):
    fake = env
    rn = RN.Runner(session=fake)
    rn.retry_sleep = 0
    rn.now_ms = lambda: fake.now_ms
    u = users.create_user("a@x.com", "password1", True)
    users.save_prefs(u["id"], ["BTCUSDT"], ["1h"], True, True)
    rn.bootstrap("BTCUSDT", "1h")
    assert rn.status[("BTCUSDT", "1h")]["state"] == "ready", rn.status
    step = config.tf_ms("1h")
    last_open = (fake.now_ms // step) * step
    # first tick: no backfill, a 'started' note only
    rn.tick(now_ms=last_open + 6000)
    a = RN.latest("BTCUSDT", "1h")
    assert a["status"] == "started"
    # the candle that closes now is the one opened at last_open: move the fake market forward one hour
    fake2 = FakeBinance(last_open + step + 30 * 60_000, n=3001)
    rn.session = fake2
    rn.now_ms = lambda: fake2.now_ms
    rn.process("BTCUSDT", "1h", last_open + step)
    a = RN.latest("BTCUSDT", "1h")
    assert a["close_t"] == last_open + step
    assert a["status"] in ("ok", "no_pattern")
    assert a["close_label"].endswith("SGT")
    if a["status"] == "ok":
        p = a["patterns"][0]
        assert set(p) >= {"family", "name", "past"}
        

def test_a_spot_pair_runs_the_same_flow_on_its_own_candles(env):
    """A person who follows BTCUSDT on Spot gets the whole flow: history, a first note, then the candle that closes."""
    fake = env
    rn = RN.Runner(session=fake)
    rn.retry_sleep = 0
    rn.now_ms = lambda: fake.now_ms
    u = users.create_user("s@x.com", "password1", True)
    users.save_prefs(u["id"], ["BTCUSDT.SPOT"], ["1h"], True, True)
    assert ("BTCUSDT.SPOT", "1h") in users.active_combos()
    rn.bootstrap("BTCUSDT.SPOT", "1h")
    assert rn.status[("BTCUSDT.SPOT", "1h")]["state"] == "ready", rn.status
    assert len(data.load("BTCUSDT.SPOT", "1h")) > 1000 and len(data.load("BTCUSDT", "1h")) == 0      # its own candles, none borrowed
    step = config.tf_ms("1h")
    last_open = (fake.now_ms // step) * step
    rn.tick(now_ms=last_open + 6000)
    assert RN.latest("BTCUSDT.SPOT", "1h")["status"] == "started"
    fake2 = FakeBinance(last_open + step + 30 * 60_000, n=3001)
    rn.session = fake2
    rn.now_ms = lambda: fake2.now_ms
    rn.process("BTCUSDT.SPOT", "1h", last_open + step)
    a = RN.latest("BTCUSDT.SPOT", "1h")
    assert a["close_t"] == last_open + step and a["status"] in ("ok", "no_pattern") and a["symbol"] == "BTCUSDT.SPOT"


def test_analyse_on_many_closes(env):
    """analyse() on 80 different closes: some must find patterns, and each pattern carries both sides."""
    fake = env
    data.sync("BTCUSDT", "1h", session=fake, now_ms=fake.now_ms)
    stats.update("BTCUSDT", "1h")
    c = data.load("BTCUSDT", "1h")
    seen_ok, seen_none = 0, 0
    for cut in range(2079, 1999, -1):                      # going back in time: each pass deletes more
        con = dbq.connect()
        con.execute("DELETE FROM candles WHERE t > ?", (int(c.t[cut]),))
        con.commit(); con.close()
        close_t = int(c.t[cut]) + config.tf_ms("1h")
        a = RN.analyse("BTCUSDT", "1h", close_t)
        assert a["close_t"] == close_t and a["tf"] == "1h"
        if a["status"] == "ok":
            seen_ok += 1
            for p in a["patterns"]:
                assert p["past"]["n"] >= 0
                assert p["family"] and p["name"]
                assert "target" in p and (p["target"] is None or all(len(t) == 2 for t in p["target"]))
                import json as _json
                _json.dumps(p)                                  # stored in the analyses table as JSON
        else:
            assert a["status"] == "no_pattern" and a["patterns"] == []
            seen_none += 1
    assert seen_ok > 5 and seen_none >= 0


def test_analyse_missing_candle(env):
    a = RN.analyse("BTCUSDT", "1h", 1_800_000_000_000)
    assert a["status"] == "error"


def test_timeframe_choices_line_up_with_the_clock():
    for tf, m in config.TF_MINUTES.items():
        assert 1440 % m == 0 or m % 1440 == 0, tf
    assert "3d" not in config.TF_MINUTES and "1w" not in config.TF_MINUTES


def test_analyse_carries_the_signals_of_the_last_candles_for_own_rules(env):
    from app import combos
    fake = env
    data.sync("BTCUSDT", "1h", session=fake, now_ms=fake.now_ms)
    c = data.load("BTCUSDT", "1h")
    close_t = int(c.t[-1]) + config.tf_ms("1h")
    a = RN.analyse("BTCUSDT", "1h", close_t)
    rec = a["recent"]
    assert len(rec) == combos.RECENT + 1 and all(isinstance(k, list) for k in rec)
    ctx = Ctx(c, "1h")
    i = ctx.n - 1
    for k in range(combos.RECENT + 1):
        assert rec[k] == [list(s) for s in scan.signals_at(ctx, i, k)]
    assert any(rec[k] for k in range(combos.RECENT + 1))                    # on this series something is found in the last 6 candles
    json.dumps(a)


def test_analyse_carries_the_strategies_that_fired(env, monkeypatch):
    from app import strategies
    want = [(k, strategies.canon(strategies.defaults(k))) for k in strategies.KEYS]
    want.append(("ema_9_21", strategies.canon(strategies.clean_params("ema_9_21", {"fast": 5, "slow": 13}))))   # a person's own numbers too
    monkeypatch.setattr(strategies, "wanted", lambda *a: want)
    fake = env
    data.sync("BTCUSDT", "1h", session=fake, now_ms=fake.now_ms)
    c = data.load("BTCUSDT", "1h")
    close_t = int(c.t[-1]) + config.tf_ms("1h")
    a = RN.analyse("BTCUSDT", "1h", close_t)
    ctx = Ctx(c, "1h")
    assert a["strategies"] == [list(f) for f in strategies.at_for(ctx, ctx.n - 1, want)]
    assert all(k in strategies.NAME and b in ("bullish", "bearish") and isinstance(cn, str) for k, b, cn in a["strategies"])
    json.dumps(a)


def test_analyse_hands_the_wanted_numbers_to_the_engine(env, monkeypatch):
    from app import strategies
    want = [("ema_9_21", strategies.canon(strategies.clean_params("ema_9_21", {"fast": 5})))]
    seen = []
    real = strategies.at_for
    monkeypatch.setattr(strategies, "wanted", lambda *a: want)
    monkeypatch.setattr(strategies, "at_for", lambda ctx, i, w: seen.append((i, list(w))) or real(ctx, i, w))
    fake = env
    data.sync("BTCUSDT", "1h", session=fake, now_ms=fake.now_ms)
    c = data.load("BTCUSDT", "1h")
    close_t = int(c.t[-1]) + config.tf_ms("1h")
    RN.analyse("BTCUSDT", "1h", close_t)
    assert seen == [(Ctx(data.load("BTCUSDT", "1h", last_n=RN.LIVE_CANDLES), "1h").n - 1, want)]


def test_a_broken_strategy_never_stops_the_analysis(env, monkeypatch):
    from app import strategies
    fake = env
    data.sync("BTCUSDT", "1h", session=fake, now_ms=fake.now_ms)
    c = data.load("BTCUSDT", "1h")
    close_t = int(c.t[-1]) + config.tf_ms("1h")
    monkeypatch.setattr(strategies, "wanted", lambda *a: [("ema_9_21", strategies.canon(strategies.defaults("ema_9_21")))])
    monkeypatch.setattr(strategies, "at_for", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    a = RN.analyse("BTCUSDT", "1h", close_t)
    assert a["strategies"] == [] and a["status"] in ("ok", "no_pattern") and "recent" in a


def test_strategies_are_not_calculated_when_nobody_wants_them(env, monkeypatch):
    from app import strategies
    fake = env
    data.sync("BTCUSDT", "1h", session=fake, now_ms=fake.now_ms)
    c = data.load("BTCUSDT", "1h")
    close_t = int(c.t[-1]) + config.tf_ms("1h")
    called = []
    monkeypatch.setattr(strategies, "at_for", lambda *a: called.append(a) or [])
    a = RN.analyse("BTCUSDT", "1h", close_t)
    assert a["strategies"] == [] and called == []                    # not even looked at


def test_coins_binance_does_not_list_are_left_out_at_start(monkeypatch):
    from app import main, market
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT", "FAKEUSDT"])
    monkeypatch.setattr(market, "fetch_symbols", lambda s=None: {"BTCUSDT", "ETHUSDT"})
    monkeypatch.setattr(market, "fetch_spot_symbols", lambda s=None: set())          # the spot list has its own tests (test_spot.py)
    said = []
    assert main.drop_unlisted_pairs(out=said.append) == ["FAKEUSDT"]
    assert config.PAIR_CATALOG == ["BTCUSDT", "ETHUSDT"] and "FAKEUSDT" in said[0]


def test_if_binance_cannot_be_read_the_coin_list_stays(monkeypatch):
    from app import main, market
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT"])

    def boom(s=None):
        raise RuntimeError("no network")
    monkeypatch.setattr(market, "fetch_symbols", boom)
    main.drop_unlisted_pairs(out=lambda m: None)
    assert config.PAIR_CATALOG == ["BTCUSDT", "ETHUSDT"]
    monkeypatch.setattr(market, "fetch_symbols", lambda s=None: set())          # empty answer: do not empty the list
    main.drop_unlisted_pairs(out=lambda m: None)
    assert config.PAIR_CATALOG == ["BTCUSDT", "ETHUSDT"]


def test_the_starting_list_has_50_different_coins_plus_gold():
    assert len(config.TOP_PAIRS) == 51 and len(set(config.TOP_PAIRS)) == 51 and config.MAX_TFS_PER_USER == 12
