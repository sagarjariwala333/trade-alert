"""Mock Trade: the maths of a pretend trade, the stop / target / liquidation rules against the Backtest, the entries against the Backtest,
the life of a slot (open, follow on live prices, close), the checks, sharing and copying, the admin view, the alerts, the web routes."""
import random
import time

import numpy as np
import pytest

import dbq
from app import backtest as B, config, data, mock_trade as M, notify, plans, rules, runner as RN, strategies, users
from app.engine import Ctx
from test_live import db, mk, FR, client      # noqa: F401  (db is the autouse fixture)
from test_chart_tab import person as _person, put_candles, web_person as _web_person, T0
from test_strategies import regime_series

def person(email="c@x.com", plan="max", accept=True, **kw):
    u = _person(email, plan, **kw)
    if accept and M.allowed(u):
        M.accept(u)
    return u


def web_person(email="c@x.com", plan="max", accept=True, **kw):
    cl, u = _web_person(email, plan, **kw)
    if accept and M.allowed(u):
        M.accept(u)
    return cl, u


STEP = config.tf_ms("1h")
SIG = {"kind": "signal", "family": "Any", "bias": "any", "word": ""}


@pytest.fixture(autouse=True)
def _clean_prices():
    M.reset_prices()
    yield
    M.reset_prices()


def flat(n, price=100.0):
    return [[price, price + 0.5, price - 0.5, price, 1000.0] for _ in range(n)]


def cds(rows):
    a = np.array(rows, dtype=float)
    t = np.array([T0 + i * STEP for i in range(len(a))], dtype=np.int64)
    return data.Candles(t, a[:, 0], a[:, 1], a[:, 2], a[:, 3], a[:, 4])


def upto(rows, k):
    return cds(rows[:k])


def close_t(k):
    return T0 + k * STEP


class Rec:
    def __init__(self):
        self.got = []

    def __call__(self, u, ev):
        self.got.append(ev)


def slot_for(u, n=1, opts=None, balance=1000.0, source=SIG, name="s", symbol="BTCUSDT", tf="1h"):
    o = {"lev": 10, "margin": 100.0, "fee_pct": 0.0}
    o.update(opts or {})
    return M.create(u, n, name, symbol, tf, source, o, balance)


def one(u, n=1):
    return M.state(u)["slots"][n - 1]


# ---------------------------------------------------------------- the numbers of one trade
def test_levels_percent_atr_r_and_the_liquidation():
    o = M.clean_opts({"sl_mode": "pct", "sl": 2, "tp_mode": "r", "tp": 3, "trail_mode": "pct", "trail": 1, "lev": 10})
    stop, tp, d_tr, trail, liq = M.levels(o, 1, 100.0, 1.0)
    assert (stop, tp, d_tr, trail) == (98.0, 106.0, 1.0, 99.0)
    assert liq == pytest.approx(100 * (1 - (0.1 - 0.005)))
    stop, tp, d_tr, trail, liq = M.levels(o, -1, 100.0, 1.0)                      # a short is the mirror image
    assert (stop, tp, d_tr, trail) == (102.0, 94.0, 1.0, 101.0) and liq == pytest.approx(100 * (1 + (0.1 - 0.005)))
    o = M.clean_opts({"sl_mode": "atr", "sl": 1.5, "tp_mode": "atr", "tp": 2, "trail_mode": "atr", "trail": 0.5, "lev": 5})
    stop, tp, d_tr, trail, liq = M.levels(o, 1, 200.0, 4.0)
    assert (stop, tp, d_tr, trail) == (194.0, 208.0, 2.0, 198.0) and liq == pytest.approx(200 * (1 - (0.2 - 0.005)))
    none = M.levels(M.clean_opts({}), 1, 100.0, 1.0)
    assert none[0] is None and none[1] is None and none[2] is None and none[3] is None
    for bad_atr in (None, float("nan"), 0.0, -1.0):
        with pytest.raises(ValueError):
            M.levels(o, 1, 100.0, bad_atr)
    assert M.levels(M.clean_opts({"sl_mode": "pct", "sl": 2}), 1, 100.0, None)[0] == 98.0          # no ATR needed for a percent


def trade(side=1, entry=100.0, margin=100.0, lev=10, fee=0.0, **kw):
    t = {"side": side, "entry": entry, "margin": margin, "lev": lev, "qty": margin * lev / entry, "fee_pct": fee, "slip": 0.0, "stop": None, "tp": None,
         "trail_dist": None, "trail": None, "best": entry, "liq": entry * (1 - side * (1 / lev - 0.005))}
    t.update(kw)
    return t


def test_profit_loss_fees_and_the_loss_stops_at_the_margin():
    t = trade(1, 100.0, 100.0, 10)                                              # 10 units
    assert M.calc_pnl(t, 110.0) == (pytest.approx(100.0), 0.0)
    assert M.calc_pnl(trade(-1), 90.0)[0] == pytest.approx(100.0)
    assert M.calc_pnl(trade(-1), 110.0)[0] == pytest.approx(-100.0)
    p, fees = M.calc_pnl(trade(1, fee=0.05), 110.0)                                # 0.05% of 1000 in + 0.05% of 1100 out
    assert fees == pytest.approx(0.5 + 0.55) and p == pytest.approx(100.0 - 1.05)
    assert M.calc_pnl(t, 50.0)[0] == -100.0 and M.calc_pnl(t, 0.01)[0] == -100.0         # never more than the margin
    assert M.calc_pnl(t, 100.0)[0] == 0.0


def test_check_stop_target_both_trail_and_liquidation():
    t = trade(1, stop=98.0, tp=104.0)
    assert M.check(t, 103.9, 98.1) is None
    assert M.check(t, 103.0, 98.0) == ("stop", 98.0)                               # touching is a hit
    assert M.check(t, 104.0, 100.0) == ("target", 104.0)
    assert M.check(t, 105.0, 97.0) == ("stop", 98.0)                               # both in one candle: the stop
    s = trade(-1, stop=102.0, tp=96.0)
    assert M.check(s, 101.9, 96.1) is None and M.check(s, 102.0, 99.0) == ("stop", 102.0) and M.check(s, 99.0, 96.0) == ("target", 96.0)
    assert M.check(s, 103.0, 95.0) == ("stop", 102.0)
    # liquidation: the nearer of liquidation and stop is the one reached first
    near = trade(1, lev=10, stop=80.0)                                                # stop far below the liquidation (90.5)
    assert M.check(near, 100.0, 90.5) == ("liquidated", near["liq"])
    ok = trade(1, lev=10, stop=95.0)
    assert M.check(ok, 100.0, 90.0) == ("stop", 95.0)                                # the stop comes first
    assert M.check(trade(1, lev=10, tp=120.0), 130.0, 80.0) == ("liquidated", pytest.approx(90.5))   # liquidation and target in one candle
    assert M.check(trade(-1, lev=10), 109.6, 100.0) == ("liquidated", pytest.approx(109.5))
    assert M.check(trade(1, lev=1), 100.0, 1.0) is None                              # 1x: nothing near
    # the trail moves up with the best price and never down
    t = trade(1, trail_dist=2.0, trail=98.0)
    assert M.check(t, 103.0, 99.0) is None and t["best"] == 103.0 and t["trail"] == 101.0
    assert M.check(t, 102.0, 101.5) is None and t["trail"] == 101.0 and t["best"] == 103.0
    assert M.check(t, 102.0, 100.9) == ("trail", 101.0)
    t = trade(-1, trail_dist=2.0, trail=102.0)
    assert M.check(t, 101.0, 97.0) is None and t["best"] == 97.0 and t["trail"] == 99.0
    # a stop and a trail together: the nearer to the price is used
    t = trade(1, stop=95.0, trail_dist=2.0, trail=98.0)
    assert M.check(t, 100.0, 97.9) == ("trail", 98.0)
    t = trade(1, stop=99.0, trail_dist=2.0, trail=98.0)
    assert M.check(t, 100.0, 98.9) == ("stop", 99.0)


def test_exit_prices_stop_is_market_target_is_a_limit():
    t = trade(1, stop=98.0, tp=104.0, slip=0.0)
    assert M.exit_price(t, "target", 104.0, seen=110.0) == 104.0
    assert M.exit_price(t, "stop", 98.0) == 98.0                                      # a whole candle: the level
    assert M.exit_price(t, "stop", 98.0, seen=97.5) == 97.5                            # a price reading beyond the level: that price
    assert M.exit_price(t, "stop", 98.0, seen=98.0) == 98.0
    assert M.exit_price(t, "liquidated", 90.5, seen=80.0) == 90.5
    s = trade(-1, slip=0.0)
    assert M.exit_price(s, "stop", 102.0, seen=103.0) == 103.0 and M.exit_price(s, "trail", 102.0, seen=101.5) == 102.0
    sl = trade(1, slip=0.1)                                                           # 0.1% against the person on every market exit
    assert M.exit_price(sl, "stop", 98.0) == pytest.approx(98.0 * 0.999)
    assert M.exit_price(sl, "time", 100.0) == pytest.approx(99.9)
    assert M.exit_price(trade(-1, slip=0.1), "time", 100.0) == pytest.approx(100.1)
    assert M.exit_price(sl, "target", 104.0) == 104.0                                  # a limit order: no slippage


def test_check_matches_the_backtest_on_random_walks():
    """The same trade, candle by candle, in the live engine and in the Backtest: the same candle, level and reason."""
    rnd = random.Random(5)
    checked = 0
    for seed in range(60):
        rs = np.random.RandomState(seed)
        n = 120
        c = 100 * np.exp(np.cumsum(rs.randn(n) * 0.01))
        o_ = np.concatenate([[c[0]], c[:-1]])
        h = (np.maximum(o_, c) * (1 + np.abs(rs.randn(n)) * 0.004)).tolist()
        l = (np.minimum(o_, c) * (1 - np.abs(rs.randn(n)) * 0.004)).tolist()
        cl = c.tolist()
        atr = ((np.array(h) - np.array(l)) * 1.2 + 0.01).tolist()
        t_ = [1_700_000_000 + 3600 * k for k in range(n)]
        sl_mode = rnd.choice(["none", "pct", "atr"])
        o = dict(B.DEFAULTS)
        o.update(sl_mode=sl_mode, sl=rnd.choice([0.5, 1, 2]) if sl_mode != "none" else 2.0,
                 tp_mode=rnd.choice(["none", "pct", "atr", "r"] if sl_mode != "none" else ["none", "pct", "atr"]), tp=rnd.choice([0.5, 1, 2]),
                 trail_mode=rnd.choice(["none", "pct", "atr"]), trail=rnd.choice([0.5, 1, 2]), hold=100, opposite=False)
        mo = M.clean_opts({k: o[k] for k in ("sl_mode", "sl", "tp_mode", "tp", "trail_mode", "trail")} | {"lev": 1})
        i, side = rnd.randrange(45, 60), rnd.choice([1, -1])
        entry = cl[i]
        j, px, why = B._exit(i, side, entry, o, t_, h, l, cl, atr, None, n - 1)
        stop, tp, d_tr, trail, liq = M.levels(mo, side, entry, atr[i])
        tr = trade(side, entry, 100.0, 1, stop=stop, tp=tp, trail_dist=d_tr, trail=trail, liq=liq)
        got = None
        for k in range(i + 1, min(i + 100, n - 1) + 1):
            got = M.check(tr, h[k], l[k])
            if got:
                got = (k,) + got
                break
        if why in ("stop", "trail", "target"):
            assert got and got[0] == j and got[1] == why and got[2] == pytest.approx(px), (seed, got, j, why, px)
            checked += 1
        else:
            assert got is None, (seed, got, why)
    assert checked > 15


# ---------------------------------------------------------------- the entries: the same as the Backtest finds
def entries_by_candle(u, source, ctx):
    src = dict(source, _uid=u["id"]) if source["kind"] == "rule" else source
    ctx_dets = B.prepared("BTCUSDT", "1h", data.load("BTCUSDT", "1h"))[1]
    by = {}
    for i, d, label in B.entries_of(src, ctx, ctx_dets):
        by.setdefault(i, []).append((d, label))
    return by


def test_entries_now_equal_the_backtests_entries():
    B._prep_cache.clear()
    put_candles(regime_series(700, 11))
    u = person()
    cd = data.load("BTCUSDT", "1h")
    ctx = Ctx(cd, "1h")
    r = rules.create(u, {"name": "mine", "window": 2, "parts": [{"family": "Candlestick", "bias": "bullish", "word": ""}, {"family": "Indicators", "bias": "any", "word": ""}]})
    mix = strategies.MIX_KEYS[0]
    sources = [SIG, {"kind": "signal", "family": "Candlestick", "bias": "bullish", "word": ""},
               {"kind": "signal", "family": "Any", "bias": "bearish", "word": "Divergence"},
               {"kind": "strategy", "key": strategies.SINGLE_KEYS[0], "params": strategies.defaults(strategies.SINGLE_KEYS[0])},
               {"kind": "strategy", "key": strategies.SINGLE_KEYS[3], "params": strategies.defaults(strategies.SINGLE_KEYS[3])},
               {"kind": "strategy", "key": mix, "params": strategies.defaults(mix)}, {"kind": "rule", "id": r["id"]}]
    total = 0
    for src in sources:
        want = entries_by_candle(u, src, ctx)
        for i in range(60, ctx.n):
            got = sorted(M.entry_now(u["id"], src, ctx, i))
            assert got == sorted(want.get(i, [])), (src, i, got, want.get(i))
            total += len(got)
    assert total > 40


def test_entries_nothing_without_history_a_missing_rule_or_a_not_ready_candle():
    put_candles(regime_series(300, 2))
    u = person()
    ctx = Ctx(data.load("BTCUSDT", "1h"), "1h")
    assert M.entry_now(u["id"], SIG, ctx, 5) == [] and M.entry_now(u["id"], {"kind": "rule", "id": 999}, ctx, 200) == []
    assert M.entry_now(u["id"], {"kind": "strategy", "key": strategies.SINGLE_KEYS[0], "params": strategies.defaults(strategies.SINGLE_KEYS[0])}, ctx, 5) == []


# ---------------------------------------------------------------- the choices, checked
def test_option_defaults_and_each_bad_value():
    assert M.clean_opts(None) == M.DEFAULTS and M.clean_opts({}) == M.DEFAULTS
    o = M.clean_opts({"margin": 250.5, "lev": 25, "side": "reverse", "sl_mode": "atr", "sl": 1.5, "tp_mode": "r", "tp": 2, "hold": 12, "opposite": False,
                      "fee_pct": 0.1, "slip_pct": 0.05, "alert_open": False, "alert_close": False})
    assert o["margin"] == 250.5 and o["lev"] == 25 and o["hold"] == 12 and o["opposite"] is False and o["alert_open"] is False and o["tp"] == 2.0
    assert M.clean_opts({"hold": 0})["hold"] == 0                                    # 0 = no longest time
    bad = [[], "x", {"nope": 1}, {"margin": 0.5}, {"margin": 10_000_001}, {"margin": True}, {"margin": "5"}, {"margin": float("nan")}, {"lev": 0}, {"lev": 126},
           {"lev": 2.5}, {"lev": True}, {"hold": -1}, {"hold": 501}, {"hold": 1.5}, {"side": "up"}, {"sl_mode": "x"}, {"tp_mode": "r"},
           {"tp_mode": "r", "sl_mode": "none"}, {"sl_mode": "atr", "sl": 21}, {"sl_mode": "pct", "sl": 51}, {"sl_mode": "pct", "sl": 0.05}, {"tp_mode": "atr", "tp": 21},
           {"trail_mode": "atr", "trail": 21}, {"fee_pct": -1}, {"fee_pct": 2.1}, {"slip_pct": 3}, {"opposite": 1}, {"alert_open": "yes"}, {"alert_close": None}]
    for b in bad:
        with pytest.raises(ValueError):
            M.clean_opts(b)
    for n in ("", None, "  ", "My trade", "a" * 40, "Test (BTC) #1 +x/y 5%"):
        assert isinstance(M.clean_name(n), str)
    assert M.clean_name("  a   b ") == "a b" and M.clean_name(None) == ""
    for n in ("a" * 41, "<b>", "a\x00b", 5, "a;b", "a`b", ["a"], {"a": 1}):
        with pytest.raises(ValueError):
            M.clean_name(n)


def test_create_and_its_checks():
    u = person()
    got = slot_for(u, 1, {"margin": 50.0, "lev": 5, "sl_mode": "pct", "sl": 2}, 500, name="First")
    s = got["slots"][0]
    assert got["max"] == 3 and s["slot"] == 1 and s["name"] == "First" and s["balance"] == 500.0 and s["start_balance"] == 500.0 and s["active"] is True
    assert s["opts"]["margin"] == 50.0 and s["opts"]["lev"] == 5 and s["open"] is None and s["trades"] == [] and s["stats"]["trades"] == 0
    assert s["on_list"] is True and s["share"] is False and s["show_results"] is False and s["tailored"] is False and s["source_text"] == "Any"
    bad = [dict(slot=1), dict(slot=0), dict(slot=4), dict(slot=True), dict(slot="1"), dict(slot=2, symbol="ETHUSDT"), dict(slot=2, tf="4h"), dict(slot=2, symbol=5),
           dict(slot=2, source={"kind": "x"}), dict(slot=2, source={"kind": "rule", "id": 99}), dict(slot=2, source="x"), dict(slot=2, opts={"lev": 0}),
           dict(slot=2, balance=5), dict(slot=2, balance=100_000_001), dict(slot=2, balance="x"), dict(slot=2, balance=50, opts={"margin": 100}), dict(slot=2, name="<x>")]
    for kw in bad:
        args = dict(slot=2, name="n", symbol="BTCUSDT", tf="1h", source=SIG, opts={}, balance=1000)
        args.update(kw)
        with pytest.raises(ValueError):
            M.create(u, args["slot"], args["name"], args["symbol"], args["tf"], args["source"], args["opts"], args["balance"])
    assert [x["slot"] for x in M.state(u)["slots"]] == [1]
    # a default balance when none is given
    assert M.create(u, 2, "", "BTCUSDT", "1h", SIG, {}, None)["slots"][1]["balance"] == M.DEFAULT_BALANCE
    assert M.create(u, 3, "", "BTCUSDT", "1h", SIG, {}, 1000)["slots"][2]["slot"] == 3


def test_plans_decide_who_may_use_it():
    for plan in ("free", "basic"):
        v = person(f"{plan}@x.com", plan)
        assert M.slots_max(v) == 0 and M.allowed(v) is False
        with pytest.raises(ValueError):
            M.create(v, 1, "", "BTCUSDT", "1h", SIG, {}, 1000)
        with pytest.raises(ValueError):
            M.shared_list(v)
    assert M.slots_max(person("m@x.com", "max")) == 3
    assert plans.PLANS["max"]["mock_slots"] == 3 and plans.PLANS["free"]["mock_slots"] == 0 and plans.PLANS["basic"]["mock_slots"] == 0


def test_update_checks_and_the_open_trade_rule(monkeypatch):
    u = person(pairs=("BTCUSDT", "ETHUSDT"), tfs=("1h", "4h"))
    slot_for(u, 1)
    got = M.update(u, 1, {"name": "New", "opts": {"lev": 20, "sl_mode": "pct", "sl": 3}, "active": False})["slots"][0]
    assert got["name"] == "New" and got["opts"]["lev"] == 20 and got["opts"]["sl"] == 3.0 and got["opts"]["margin"] == 100.0 and got["active"] is False
    assert M.update(u, 1, {"symbol": "ETHUSDT", "tf": "4h"})["slots"][0]["symbol"] == "ETHUSDT"
    for f in ({"nope": 1}, {"symbol": "XYZ"}, {"tf": "1m"}, {"opts": {"lev": 999}}, {"opts": "x"}, {"active": 1}, {"share": "y"}, {"name": 5}, {"source": {"kind": "q"}},
              {"opts": {"margin": 5000}}, {"show_results": True}, []):
        with pytest.raises(ValueError):
            M.update(u, 1, f)
    with pytest.raises(ValueError):
        M.update(u, 2, {"name": "x"})
    # sharing: not a rule, results only when shared, un-sharing hides the results
    r = rules.create(u, {"name": "m", "window": 2, "parts": [{"family": "Candlestick", "bias": "bullish", "word": ""}, {"family": "Indicators", "bias": "any", "word": ""}]})
    M.update(u, 1, {"share": True})
    assert M.update(u, 1, {"show_results": True})["slots"][0]["show_results"] is True
    assert M.update(u, 1, {"share": False})["slots"][0]["show_results"] is False
    with pytest.raises(ValueError):
        M.update(u, 1, {"source": {"kind": "rule", "id": r["id"]}, "share": True})
    M.update(u, 1, {"source": {"kind": "rule", "id": r["id"]}})
    with pytest.raises(ValueError):
        M.update(u, 1, {"share": True})
    M.update(u, 1, {"source": SIG, "symbol": "BTCUSDT", "tf": "1h"})
    # an open trade: the pair, timeframe and source stay until it is closed; the money settings may change
    M.update(u, 1, {"active": True})
    rows = flat(80)
    monkeypatch.setattr(M, "entry_now", lambda uid, src, ctx, i, dets=None: [(1, "X")] if ctx.n == 60 else [])
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(rows, 60), sender=Rec())
    assert one(u)["open"]
    for f in ({"symbol": "ETHUSDT"}, {"tf": "4h"}, {"source": SIG}):
        with pytest.raises(ValueError):
            M.update(u, 1, f)
    assert M.update(u, 1, {"opts": {"lev": 3}})["slots"][0]["opts"]["lev"] == 3
    assert one(u)["open"]["lev"] == 20                                                  # the open trade keeps its own numbers


def test_reset_and_delete(monkeypatch):
    u = person()
    slot_for(u, 1)
    monkeypatch.setattr(M, "entry_now", lambda uid, src, ctx, i, dets=None: [(1, "X")] if ctx.n == 60 else [])
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(flat(80), 60), sender=Rec())
    assert one(u)["open"]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    M.close_now(u, 1, now=1001.0, sender=Rec())
    assert len(one(u)["trades"]) == 1 and one(u)["balance"] == pytest.approx(1000.0)
    got = M.reset(u, 1, 2000)["slots"][0]
    assert got["balance"] == 2000.0 and got["start_balance"] == 2000.0 and got["trades"] == [] and got["open"] is None and got["active"] is True
    for b in (5, "x", 100_000_001):
        with pytest.raises(ValueError):
            M.reset(u, 1, b)
    with pytest.raises(ValueError):
        M.reset(u, 1, 50)                                                              # the margin (100) is more than 50
    with pytest.raises(ValueError):
        M.reset(u, 3)
    assert M.reset(u, 1)["slots"][0]["balance"] == 2000.0
    assert M.delete(u, 1)["slots"] == []
    with pytest.raises(ValueError):
        M.delete(u, 1)
    left = dbq.run(lambda c: c.execute("SELECT (SELECT COUNT(*) FROM mock_slots), (SELECT COUNT(*) FROM mock_trades)").fetchone())
    assert tuple(left) == (0, 0)


# ---------------------------------------------------------------- the life of a trade
@pytest.fixture()
def entries(monkeypatch):
    plan = {}
    monkeypatch.setattr(M, "entry_now", lambda uid, src, ctx, i, dets=None: plan.get(ctx.n, []))
    return plan


def test_opens_at_the_live_price_and_at_the_candle_close_without_one(entries):
    u = person()
    slot_for(u, 1, {"lev": 10, "margin": 100.0})
    rows = flat(100)
    entries[60] = [(1, "Hammer")]
    rec = Rec()
    M.set_prices({"BTCUSDT": 101.0}, 1000.0)
    ev = M.on_close("BTCUSDT", "1h", close_t(60), now=1005.0, candles=upto(rows, 60), sender=rec)
    assert [e["kind"] for e in ev] == ["open"] and rec.got == ev
    t = one(u)["open"]
    assert t["entry"] == 101.0 and t["side"] == 1 and t["label"] == "Hammer" and t["lev"] == 10 and t["margin"] == 100.0
    assert t["liq"] == pytest.approx(101 * (1 - (0.1 - 0.005)), abs=1e-4) and t["stop"] is None and t["tp"] is None and t["bars"] == 0
    M.delete(u, 1)
    slot_for(u, 1)
    M.reset_prices()
    entries[61] = [(-1, "Star")]
    M.on_close("BTCUSDT", "1h", close_t(61), now=2000.0, candles=upto(rows, 61), sender=Rec())
    t = one(u)["open"]
    assert t["entry"] == 100.0 and t["side"] == -1                                       # no live price: the candle close
    M.set_prices({"BTCUSDT": 101.0}, 1000.0)                                              # an old price is not used
    M.delete(u, 1)
    slot_for(u, 1)
    entries[62] = [(1, "Old")]
    M.on_close("BTCUSDT", "1h", close_t(62), now=1000.0 + config.MOCK_PRICE_MAX_AGE + 1, candles=upto(rows, 62), sender=Rec())
    assert one(u)["open"]["entry"] == 100.0


def test_trade_money_is_right_and_fees_and_slippage_count(entries):
    u = person()
    slot_for(u, 1, {"lev": 10, "margin": 100.0, "fee_pct": 0.05, "slip_pct": 0.1})
    entries[60] = [(1, "X")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(flat(70), 60), sender=Rec())
    t = one(u)["open"]
    assert t["entry"] == pytest.approx(100.1)                                              # 0.1% against a buyer
    M.set_prices({"BTCUSDT": 110.0}, time.time())                                          # the screen uses the real clock for "is this price fresh"
    assert one(u)["open"]["pnl"] == pytest.approx(1000 / 100.1 * (110 - 100.1) - 0.0005 * (1000 + 1000 / 100.1 * 110), abs=1e-3)   # shown while open
    rec = Rec()
    got = M.close_now(u, 1, now=1002.0, sender=rec)["slots"][0]
    c = got["trades"][0]
    qty = 1000 / 100.1
    px = 110 * 0.999
    assert c["exit"] == pytest.approx(px, abs=1e-5) and c["reason"] == "manual"
    want = qty * (px - 100.1) - 0.0005 * (qty * 100.1 + qty * px)
    assert c["pnl"] == pytest.approx(want, abs=1e-3) and c["fee"] == pytest.approx(0.0005 * (qty * 100.1 + qty * px), abs=1e-3)
    assert got["balance"] == pytest.approx(1000 + want, abs=1e-3) and c["balance_after"] == got["balance"] and got["open"] is None
    assert c["pnl_pct"] == pytest.approx(want, abs=1e-2)                                   # margin is 100, so % of margin = the amount
    assert rec.got[0]["kind"] == "close" and rec.got[0]["reason"] == "manual" and rec.got[0]["pnl"] == pytest.approx(want, abs=1e-3)


def test_live_price_closes_on_stop_target_trail_and_liquidation(entries):
    u = person()
    rows = flat(120)

    def fresh(opts):
        M.delete(u, 1) if M.state(u)["slots"] else None
        slot_for(u, 1, opts)
        M.set_prices({"BTCUSDT": 100.0}, 1000.0)
        entries.clear()
        entries[60] = [(1, "L")]
        M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(rows, 60), sender=Rec())
        return one(u)["open"]

    # stop: the price seen when it is crossed
    t = fresh({"sl_mode": "pct", "sl": 2, "lev": 10})
    assert t["stop"] == 98.0
    assert M.tick({"BTCUSDT": 99.0}, 1010.0, sender=Rec()) == [] and one(u)["open"]
    ev = M.tick({"BTCUSDT": 97.5}, 1020.0, sender=Rec())
    assert [e["reason"] for e in ev] == ["stop"] and ev[0]["exit"] == 97.5 and one(u)["open"] is None
    assert one(u)["trades"][0]["pnl"] == pytest.approx(10 * (97.5 - 100.0))
    # target: the target itself, even if the price went far beyond
    fresh({"tp_mode": "pct", "tp": 3})
    ev = M.tick({"BTCUSDT": 110.0}, 1030.0, sender=Rec())
    assert ev[0]["reason"] == "target" and ev[0]["exit"] == 103.0 and ev[0]["pnl"] == pytest.approx(30.0)
    # liquidation: the whole margin is lost, at the liquidation price
    fresh({"lev": 10})
    ev = M.tick({"BTCUSDT": 80.0}, 1040.0, sender=Rec())
    assert ev[0]["reason"] == "liquidated" and ev[0]["exit"] == pytest.approx(90.5) and ev[0]["pnl"] == -100.0
    assert one(u)["balance"] == pytest.approx(900.0)
    # a short is the mirror image
    M.delete(u, 1)
    slot_for(u, 1, {"sl_mode": "pct", "sl": 2, "lev": 10})
    entries.clear()
    entries[61] = [(-1, "S")]
    M.set_prices({"BTCUSDT": 100.0}, 1049.0)
    M.on_close("BTCUSDT", "1h", close_t(61), now=1050.0, candles=upto(rows, 61), sender=Rec())
    assert one(u)["open"]["side"] == -1 and one(u)["open"]["stop"] == 102.0
    ev = M.tick({"BTCUSDT": 103.0}, 1060.0, sender=Rec())
    assert ev[0]["reason"] == "stop" and ev[0]["pnl"] == pytest.approx(-30.0)
    # a trailing stop follows the best price and survives across readings
    fresh({"trail_mode": "pct", "trail": 2})
    assert M.tick({"BTCUSDT": 110.0}, 1070.0, sender=Rec()) == []
    assert one(u)["open"]["trail"] == pytest.approx(110.0 - 2.0)                             # a fixed distance of 2 (2% of the entry)
    assert M.tick({"BTCUSDT": 109.0}, 1080.0, sender=Rec()) == []
    ev = M.tick({"BTCUSDT": 107.9}, 1090.0, sender=Rec())
    assert ev[0]["reason"] == "trail" and ev[0]["exit"] == 107.9


def test_tick_ignores_bad_prices_other_pairs_and_works_after_a_restart(entries):
    u = person()
    slot_for(u, 1, {"sl_mode": "pct", "sl": 2})
    entries[60] = [(1, "L")]
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(flat(70), 60), sender=Rec())
    for p in ({"BTCUSDT": None}, {"BTCUSDT": float("nan")}, {"BTCUSDT": 0}, {"BTCUSDT": -5}, {"BTCUSDT": True}, {"BTCUSDT": "90"}, {"ETHUSDT": 1.0}, {}, None):
        assert M.tick(p, 1010.0, sender=Rec()) == [], p
    assert one(u)["open"]
    M.reset_prices()                                                                       # a restart: nothing in memory, the trade is in the database
    assert M.tick({"BTCUSDT": 90.0}, 1020.0, sender=Rec())[0]["reason"] == "stop"


def test_candle_wick_between_two_readings_is_not_missed(entries):
    u = person()
    slot_for(u, 1, {"sl_mode": "pct", "sl": 2, "tp_mode": "pct", "tp": 3})
    rows = flat(100)
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(rows, 60), sender=Rec())
    rows[60] = [100, 100.5, 97.0, 99.0, 1000]                                                # candle 60 (the next one) dipped through the stop (98)
    rec = Rec()
    ev = M.on_close("BTCUSDT", "1h", close_t(61), now=1100.0, candles=upto(rows, 61), sender=rec)
    assert [e["reason"] for e in ev] == ["stop"] and ev[0]["exit"] == 98.0 and one(u)["open"] is None             # the level, not the low


def test_stop_and_target_in_one_candle_is_the_stop(entries):
    u = person()
    slot_for(u, 1, {"sl_mode": "pct", "sl": 2, "tp_mode": "pct", "tp": 3})
    rows = flat(100)
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(rows, 60), sender=Rec())
    rows[60] = [100, 105, 95, 100, 1000]
    ev = M.on_close("BTCUSDT", "1h", close_t(61), now=1100.0, candles=upto(rows, 61), sender=Rec())
    assert ev[0]["reason"] == "stop"


def test_the_entry_candle_itself_is_not_used_to_close_the_trade(entries):
    u = person()
    slot_for(u, 1, {"sl_mode": "pct", "sl": 2})
    rows = flat(100)
    rows[59] = [100, 101, 90, 100, 1000]                                                      # the entry candle had a deep wick before the entry
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    ev = M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(rows, 60), sender=Rec())
    assert [e["kind"] for e in ev] == ["open"] and one(u)["open"]


def test_longest_time_in_candles_and_the_bars_count(entries):
    u = person()
    slot_for(u, 1, {"hold": 3})
    rows = flat(100)
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(rows, 60), sender=Rec())
    assert M.on_close("BTCUSDT", "1h", close_t(61), now=1100.0, candles=upto(rows, 61), sender=Rec()) == [] and one(u)["open"]["bars"] == 1
    assert M.on_close("BTCUSDT", "1h", close_t(62), now=1200.0, candles=upto(rows, 62), sender=Rec()) == [] and one(u)["open"]["bars"] == 2
    ev = M.on_close("BTCUSDT", "1h", close_t(63), now=1300.0, candles=upto(rows, 63), sender=Rec())
    assert [e["reason"] for e in ev] == ["time"] and one(u)["open"] is None


def test_opposite_entry_closes_and_turns_round_and_off_it_does_not(entries):
    u = person()
    slot_for(u, 1, {"opposite": True})
    rows = flat(100)
    entries[60] = [(1, "L")]
    entries[62] = [(-1, "S")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(rows, 60), sender=Rec())
    M.on_close("BTCUSDT", "1h", close_t(61), now=1100.0, candles=upto(rows, 61), sender=Rec())
    ev = M.on_close("BTCUSDT", "1h", close_t(62), now=1200.0, candles=upto(rows, 62), sender=Rec())
    assert [e["kind"] for e in ev] == ["close", "open"] and ev[0]["reason"] == "opposite" and one(u)["open"]["side"] == -1
    # same direction again: nothing new while a trade is open
    entries[63] = [(-1, "S2")]
    assert M.on_close("BTCUSDT", "1h", close_t(63), now=1300.0, candles=upto(rows, 63), sender=Rec()) == []
    # opposite off: the opposite entry is ignored
    M.delete(u, 1)
    slot_for(u, 1, {"opposite": False})
    entries.clear()
    entries[70] = [(1, "L")]
    entries[71] = [(-1, "S")]
    M.on_close("BTCUSDT", "1h", close_t(70), now=2000.0, candles=upto(rows, 70), sender=Rec())
    assert M.on_close("BTCUSDT", "1h", close_t(71), now=2100.0, candles=upto(rows, 71), sender=Rec()) == [] and one(u)["open"]["side"] == 1


def test_the_side_choice_decides_what_is_taken(entries):
    u = person()
    rows = flat(100)
    cases = [("follow", 1, 1), ("follow", -1, -1), ("long_only", -1, None), ("long_only", 1, 1), ("short_only", 1, None), ("short_only", -1, -1),
             ("reverse", 1, -1), ("reverse", -1, 1), ("all_long", -1, 1), ("all_short", 1, -1), ("follow", 0, None), ("all_long", 0, 1)]
    for k, (side, d, want) in enumerate(cases):
        slot_for(u, 1, {"side": side}) if not M.state(u)["slots"] else M.update(u, 1, {"opts": {"side": side}})
        entries.clear()
        n = 60 + k
        entries[n] = [(d, "E")]
        M.set_prices({"BTCUSDT": 100.0}, 1000.0)
        M.on_close("BTCUSDT", "1h", close_t(n), now=1000.0 + k, candles=upto(rows, n), sender=Rec())
        t = one(u)["open"]
        assert (t["side"] if t else None) == want, (side, d, want)
        if t:
            M.close_now(u, 1, now=1000.5 + k, sender=Rec())


def test_one_close_counts_once(entries):
    u = person()
    slot_for(u, 1)
    rows = flat(100)
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    assert len(M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(rows, 60), sender=Rec())) == 1
    assert M.on_close("BTCUSDT", "1h", close_t(60), now=1001.0, candles=upto(rows, 60), sender=Rec()) == []           # the same close again
    assert one(u)["open"]["bars"] == 0
    assert M.on_close("BTCUSDT", "1h", close_t(59), now=1002.0, candles=upto(rows, 59), sender=Rec()) == []           # an older close
    assert len(M.state(u)["slots"][0]["trades"]) == 0


def test_a_candle_that_is_not_the_one_asked_for_is_ignored(entries):
    u = person()
    slot_for(u, 1)
    rows = flat(100)
    entries[60] = [(1, "L")]
    assert M.on_close("BTCUSDT", "1h", close_t(61), now=1000.0, candles=upto(rows, 60), sender=Rec()) == []           # the data is one candle behind
    assert M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=data.load("BTCUSDT", "1h"), sender=Rec()) == []
    assert M.on_close("ETHUSDT", "1h", close_t(60), now=1000.0, candles=upto(rows, 60), sender=Rec()) == []
    assert M.on_close("BTCUSDT", "4h", close_t(60), now=1000.0, candles=upto(rows, 60), sender=Rec()) == []
    assert one(u)["open"] is None


def test_a_paused_slot_a_slot_off_the_list_and_a_lost_plan_open_nothing(entries):
    u = person(pairs=("BTCUSDT", "ETHUSDT"))
    slot_for(u, 1)
    rows = flat(100)
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    M.update(u, 1, {"active": False})
    entries[60] = [(1, "L")]
    assert M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(rows, 60), sender=Rec()) == []
    M.update(u, 1, {"active": True})
    users.save_prefs(u["id"], ["ETHUSDT"], ["1h"], False, False)                                  # the pair left the person's list
    entries[61] = [(1, "L")]
    assert M.on_close("BTCUSDT", "1h", close_t(61), now=1001.0, candles=upto(rows, 61), sender=Rec()) == [] and one(users.get_user(u["id"]), 1)["on_list"] is False
    users.save_prefs(u["id"], ["BTCUSDT"], ["1h"], False, False)
    entries[62] = [(1, "L")]
    M.on_close("BTCUSDT", "1h", close_t(62), now=1002.0, candles=upto(rows, 62), sender=Rec())
    assert one(u)["open"]
    users.set_plan(u["id"], "free")                                                                 # the plan is lost: the trade still runs to its end, no new one
    ev = M.tick({"BTCUSDT": 50.0}, 1003.0, sender=Rec())
    assert ev and ev[0]["reason"] == "liquidated"
    entries[63] = [(1, "L")]
    assert M.on_close("BTCUSDT", "1h", close_t(63), now=1004.0, candles=upto(rows, 63), sender=Rec()) == []


def test_the_slot_pauses_itself_when_the_balance_is_below_the_margin(entries):
    u = person()
    slot_for(u, 1, {"margin": 100.0, "lev": 10}, balance=150.0)
    rows = flat(100)
    entries[60] = [(1, "L")]
    entries[61] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(rows, 60), sender=Rec())
    M.tick({"BTCUSDT": 85.0}, 1010.0, sender=Rec())                                               # liquidated: balance 50
    assert one(u)["balance"] == 50.0 and one(u)["active"] is True
    rec = Rec()
    ev = M.on_close("BTCUSDT", "1h", close_t(61), now=1100.0, candles=upto(rows, 61), sender=rec)
    assert [e["kind"] for e in ev] == ["paused"] and ev[0]["why"] == "money" and one(u)["active"] is False and one(u)["open"] is None
    assert rec.got[0]["kind"] == "paused"


def test_alert_choices_are_kept(entries):
    u = person()
    slot_for(u, 1, {"alert_open": False, "alert_close": True, "sl_mode": "pct", "sl": 2})
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    rec = Rec()
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(flat(70), 60), sender=rec)
    assert rec.got == []                                                                            # opening is switched off
    M.tick({"BTCUSDT": 90.0}, 1010.0, sender=rec)
    assert [e["kind"] for e in rec.got] == ["close"]
    M.update(u, 1, {"opts": {"alert_open": True, "alert_close": False}})
    entries[61] = [(1, "L")]
    rec2 = Rec()
    M.on_close("BTCUSDT", "1h", close_t(61), now=1100.0, candles=upto(flat(70), 61), sender=rec2)
    M.tick({"BTCUSDT": 80.0}, 1110.0, sender=rec2)
    assert [e["kind"] for e in rec2.got] == ["open"]


def test_a_failing_alert_never_stops_the_trades(entries):
    u = person()
    slot_for(u, 1, {"sl_mode": "pct", "sl": 2})
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)

    def boom(u, ev):
        raise OSError("down")
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(flat(70), 60), sender=boom)
    assert one(u)["open"]
    ev = M.tick({"BTCUSDT": 90.0}, 1010.0, sender=boom)
    assert ev and one(u)["open"] is None


def test_manual_close_needs_a_trade_and_a_price(entries):
    u = person()
    slot_for(u, 1)
    with pytest.raises(ValueError):
        M.close_now(u, 1)
    with pytest.raises(ValueError):
        M.close_now(u, 3)
    with pytest.raises(ValueError):
        M.close_now(u, "1")
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(flat(70), 60), sender=Rec())
    M.reset_prices()
    with pytest.raises(ValueError):
        M.close_now(u, 1, now=1001.0)                                                               # no live price yet
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    with pytest.raises(ValueError):
        M.close_now(u, 1, now=1000.0 + config.MOCK_PRICE_MAX_AGE + 5)                                # an old price
    assert M.close_now(u, 1, now=1002.0, sender=Rec())["slots"][0]["open"] is None


def test_atr_missing_means_no_trade_not_a_crash(entries):
    u = person()
    slot_for(u, 1, {"sl_mode": "atr", "sl": 2})
    entries[60] = [(1, "L")]
    rows = flat(70)
    for r in rows:
        r[1] = r[2] = r[3] = r[0]                                                                    # no range at all: the ATR is 0
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    assert M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(rows, 60), sender=Rec()) == [] and one(u)["open"] is None


def test_atr_stop_uses_the_atr_of_the_entry_candle(entries):
    u = person()
    slot_for(u, 1, {"sl_mode": "atr", "sl": 2, "tp_mode": "r", "tp": 2})
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(flat(70), 60), sender=Rec())
    t = one(u)["open"]
    assert t["stop"] == pytest.approx(98.0) and t["tp"] == pytest.approx(104.0)                       # ATR of the flat candles is 1


def test_closed_trades_kept_are_limited(entries, monkeypatch):
    monkeypatch.setattr(config, "MOCK_KEEP_TRADES", 3)
    u = person()
    slot_for(u, 1, {"opposite": False})
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    for k in range(6):
        entries.clear()
        entries[60 + k] = [(1, "L")]
        M.on_close("BTCUSDT", "1h", close_t(60 + k), now=1000.0 + k * 10, candles=upto(flat(100), 60 + k), sender=Rec())
        M.close_now(u, 1, now=1005.0 + k * 10, sender=Rec())
    assert [t["id"] for t in one(u)["trades"]] == [6, 5, 4]


def test_many_slots_run_side_by_side(entries):
    u = person()
    slot_for(u, 1, {"lev": 5}, name="a")
    slot_for(u, 2, {"lev": 20, "side": "reverse"}, name="b")
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(flat(70), 60), sender=Rec())
    s = M.state(u)["slots"]
    assert s[0]["open"]["side"] == 1 and s[0]["open"]["lev"] == 5 and s[1]["open"]["side"] == -1 and s[1]["open"]["lev"] == 20
    M.close_now(u, 2, now=1001.0, sender=Rec())
    s = M.state(u)["slots"]
    assert s[0]["open"] and s[1]["open"] is None and len(s[1]["trades"]) == 1 and s[0]["trades"] == []


# ---------------------------------------------------------------- the results
def test_stats_by_hand(entries):
    u = person()
    slot_for(u, 1, {"opposite": False, "margin": 100, "lev": 10}, balance=1000)
    # +30, -20, +10 as closed trades, worked by price moves on a 10-unit position (price 100)
    for k, px in enumerate([103.0, 98.0, 101.0]):
        entries.clear()
        entries[60 + k] = [(1, "L")]
        M.set_prices({"BTCUSDT": 100.0}, 1000.0 + k * 100)
        M.on_close("BTCUSDT", "1h", close_t(60 + k), now=1000.0 + k * 100, candles=upto(flat(100), 60 + k), sender=Rec())
        M.set_prices({"BTCUSDT": px}, 1050.0 + k * 100)
        M.close_now(u, 1, now=1060.0 + k * 100, sender=Rec())
    s = one(u)["stats"]
    assert s["trades"] == 3 and s["wins"] == 2 and s["losses"] == 1 and s["win_rate"] == pytest.approx(66.67, abs=0.01)
    assert s["pnl"] == pytest.approx(20.0) and s["return_pct"] == pytest.approx(2.0) and s["avg"] == pytest.approx(20 / 3, abs=1e-3)
    assert s["best"] == pytest.approx(30.0) and s["worst"] == pytest.approx(-20.0) and s["profit_factor"] == pytest.approx(2.0)
    assert s["max_dd_pct"] == pytest.approx(20 / 1030 * 100, abs=1e-3) and s["longs"] == 3 and s["shorts"] == 0 and s["reasons"] == {"manual": 3}
    assert one(u)["balance"] == pytest.approx(1020.0)
    assert [t["pnl"] for t in one(u)["trades"]] == [pytest.approx(10.0), pytest.approx(-20.0), pytest.approx(30.0)]            # newest first
    empty = M.stats({"start_balance": 1000.0, "balance": 1000.0}, [])
    assert empty["trades"] == 0 and empty["win_rate"] is None and empty["profit_factor"] is None and empty["max_dd_pct"] == 0.0 and empty["return_pct"] == 0.0


# ---------------------------------------------------------------- sharing, copying, the admin
def test_sharing_hides_results_unless_shown_and_never_shows_the_email(entries):
    a = person("a@x.com")
    b = person("b@x.com")
    slot_for(a, 1, {"sl_mode": "pct", "sl": 2, "alert_open": False}, name="Mine")
    assert M.shared_list(b) == []
    M.update(a, 1, {"share": True})
    got = M.shared_list(b)
    assert len(got) == 1 and got[0]["name"] == "Mine" and got[0]["results"] is None and got[0]["mine"] is False and got[0]["trader"].startswith("Trader ")
    assert "a@x.com" not in repr(got) and "alert_open" not in got[0]["opts"] and got[0]["opts"]["sl"] == 2.0 and got[0]["copies"] == 0
    assert M.shared_list(a)[0]["mine"] is True
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(flat(70), 60), sender=Rec())
    M.tick({"BTCUSDT": 90.0}, 1010.0, sender=Rec())
    assert M.shared_list(b)[0]["results"] is None
    M.update(a, 1, {"show_results": True})
    r = M.shared_list(b)[0]["results"]
    assert r["stats"]["trades"] == 1 and r["stats"]["losses"] == 1 and r["open"] is False and len(r["trades"]) == 1 and r["balance"] == pytest.approx(one(a)["balance"])
    M.update(a, 1, {"show_results": False})
    assert M.shared_list(b)[0]["results"] is None
    M.update(a, 1, {"share": False})
    assert M.shared_list(b) == []


def test_copy_a_shared_setup(entries):
    a = person("a@x.com")
    b = person("b@x.com")
    c = person("c@x.com", pairs=("ETHUSDT",))
    slot_for(a, 1, {"sl_mode": "pct", "sl": 2, "lev": 7, "margin": 55.0, "alert_open": False}, balance=900, name="Mine",
             source={"kind": "strategy", "key": strategies.SINGLE_KEYS[0], "params": strategies.defaults(strategies.SINGLE_KEYS[0])})
    sid = one(a)["id"]
    with pytest.raises(ValueError):
        M.copy_shared(b, sid, 1)                                                                      # not shared yet
    M.update(a, 1, {"share": True})
    got = M.copy_shared(b, sid, 2)["slots"][0]
    assert got["slot"] == 2 and got["name"] == "Mine" and got["opts"]["lev"] == 7 and got["opts"]["margin"] == 55.0 and got["opts"]["sl"] == 2.0
    assert got["start_balance"] == 900.0 and got["source"]["key"] == strategies.SINGLE_KEYS[0] and got["share"] is False and got["copied_from"] == sid
    assert got["opts"]["alert_open"] is False                                                        # everything is copied; the person may change it
    assert M.shared_list(a)[0]["copies"] == 1
    for kw in (dict(sid=sid, slot=2), dict(sid=sid, slot=9), dict(sid=999, slot=1), dict(sid="x", slot=1), dict(sid=True, slot=1)):
        with pytest.raises(ValueError):
            M.copy_shared(b, kw["sid"], kw["slot"])
    with pytest.raises(ValueError):
        M.copy_shared(c, sid, 1)                                                                      # BTCUSDT is not on c's list
    free = person("f@x.com", "free")
    with pytest.raises(ValueError):
        M.copy_shared(free, sid, 1)
    # a copy is independent: the owner changing theirs changes nothing here, and deleting the owner's keeps the copy
    M.update(a, 1, {"opts": {"lev": 2}})
    assert one(b, 1)["opts"]["lev"] == 7
    M.delete(a, 1)
    assert one(b, 1)["copied_from"] == sid and M.shared_list(b) == []


def test_a_strategy_copy_needs_the_copiers_plan_to_have_strategies(monkeypatch):
    a = person("a@x.com")
    b = person("b@x.com")
    slot_for(a, 1, source={"kind": "strategy", "key": strategies.SINGLE_KEYS[0], "params": strategies.defaults(strategies.SINGLE_KEYS[0])})
    M.update(a, 1, {"share": True})
    monkeypatch.setattr(strategies, "allowed", lambda u: u["id"] == a["id"])
    with pytest.raises(ValueError):
        M.copy_shared(b, one(a)["id"], 1)


def test_the_admin_sees_every_slot_and_its_results(entries, monkeypatch):
    a = person("a@x.com")
    b = person("b@x.com")
    slot_for(a, 1, name="private one")
    slot_for(b, 1, name="b slot", source={"kind": "signal", "family": "Candlestick", "bias": "bullish", "word": "Hammer"})
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(flat(70), 60), sender=Rec())
    M.tick({"BTCUSDT": 50.0}, 1010.0, sender=Rec())
    entries[61] = [(1, "L")]
    M.on_close("BTCUSDT", "1h", close_t(61), now=1100.0, candles=upto(flat(70), 61), sender=Rec())
    ov = M.admin_overview()
    assert ov["people"] == 2 and ov["active"] == 2 and ov["open_trades"] == 2 and ov["shared"] == 0
    mine = {x["email"]: x for x in ov["slots"]}
    assert mine["a@x.com"]["name"] == "private one" and mine["a@x.com"]["share"] is False and mine["a@x.com"]["stats"]["trades"] == 1
    assert mine["a@x.com"]["recent"][0]["reason"] == "liquidated" and mine["b@x.com"]["source_text"] == 'Candlestick bullish "Hammer"'
    assert mine["a@x.com"]["plan"] == "max" and mine["a@x.com"]["open"] and mine["a@x.com"]["trader"].startswith("Trader ")
    monkeypatch.setattr(config, "ADMIN_EMAILS", ["a@x.com"])
    assert M.is_admin(a) is True and M.is_admin(b) is False and M.is_admin(None) is False
    monkeypatch.setattr(config, "ADMIN_EMAILS", [])
    assert M.is_admin(a) is False


def test_watching_and_the_account_going_away(entries):
    u = person()
    assert M.watching() is False
    slot_for(u, 1)
    assert M.watching() is True
    M.update(u, 1, {"active": False})
    assert M.watching() is False
    M.update(u, 1, {"active": True})
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(flat(70), 60), sender=Rec())
    M.update(u, 1, {"active": False})
    assert M.watching() is True                                                                       # an open trade still needs the prices
    users.delete_user(u["id"], "password1")
    assert tuple(dbq.run(lambda c: c.execute("SELECT (SELECT COUNT(*) FROM mock_slots), (SELECT COUNT(*) FROM mock_trades)").fetchone())) == (0, 0)
    assert M.watching() is False


def test_source_text_and_tailored():
    u = person()
    k = strategies.SINGLE_KEYS[0]
    d = strategies.defaults(k)
    assert M.tailored({"kind": "strategy", "key": k, "params": d}) is False and M.tailored(SIG) is False
    spec = strategies.SPECS[k]
    p = dict(d)
    first = spec["params"][0].name
    p[first] = spec["params"][0].hi
    if p != d:
        assert M.tailored({"kind": "strategy", "key": k, "params": p}) is True
    assert M.source_text(u["id"], {"kind": "strategy", "key": k, "params": d}).startswith(strategies.NAME[k])
    assert M.source_text(u["id"], {"kind": "signal", "family": "Any", "bias": "any", "word": ""}) == "Any"
    assert M.source_text(u["id"], {"kind": "rule", "id": 5}) == "(rule removed)"
    r = rules.create(u, {"name": "R1", "window": 2, "parts": [{"family": "Candlestick", "bias": "bullish", "word": ""}, {"family": "Indicators", "bias": "any", "word": ""}]})
    assert M.source_text(u["id"], {"kind": "rule", "id": r["id"]}) == "R1" and M.source_text(u["id"], {"kind": "x"}) == ""


def test_catalog():
    u = person()
    c = M.catalog(u)
    assert c["max"] == 3 and c["own_pairs"] == ["BTCUSDT"] and c["own_tfs"] == ["1h"] and c["defaults"] == M.DEFAULTS and c["mmr_pct"] == config.MOCK_MMR_PCT
    assert c["sides"] == list(B.SIDES) and c["bounds"]["lev"] == [1, 125] and c["bounds"]["hold"] == [0, 500] and c["bounds"]["margin"] == [1.0, 10_000_000.0]
    assert len(c["strategies"]) > 20 and "Candlestick" in c["families"] and c["name_max"] == 40
    assert M.catalog(person("f@x.com", "free"))["strategies"] == []


# ---------------------------------------------------------------- the alerts
def test_alert_text(monkeypatch):
    base = {"uid": 1, "slot_id": 4, "slot": 1, "name": "Alpha", "symbol": "BTCUSDT", "tf": "1h", "balance": 1234.5, "margin": 100.0, "lev": 10, "trade_id": 9,
            "side": 1, "label": "X", "entry": 65000.0, "liq": 58825.0, "stop": 63700.0, "tp": None, "trail": None}
    m = notify.build_mock("en", dict(base, kind="open"))
    assert m["title"] == "Mock trade opened: Long BTCUSDT" and "Alpha (1h): Long at 65,000.00, 10x, margin 100.00 USDT." in m["push_body"]
    assert "Stop 63,700.00. Target none. Liquidation 58,825.00." in m["push_body"] and m["tag"] == "mock-9-open" and m["url"] == "/?tab=mock"
    assert "Pretend trade: no real money and no real order." in m["text"] and config.NOTICE in m["text"]
    m = notify.build_mock("en", dict(base, kind="close", side=-1, exit=60000.0, pnl=-12.345, pnl_pct=-12.3, reason="liquidated"))
    assert m["title"] == "Mock trade closed: BTCUSDT -12.35 USDT" and "Short closed by liquidation at 60,000.00. Result -12.35 USDT (-12.3% of margin). Balance 1,234.50 USDT." in m["push_body"]
    assert m["tag"] == "mock-9-close"
    for r, word in (("stop", "the stop"), ("trail", "the trailing stop"), ("target", "the target"), ("time", "the longest time"), ("opposite", "the opposite entry"), ("manual", "you")):
        assert word in notify.build_mock("en", dict(base, kind="close", exit=1.0, pnl=1.0, pnl_pct=1.0, reason=r))["push_body"]
    m = notify.build_mock("en", dict(base, kind="paused"))
    assert m["title"] == "Mock trade paused: Alpha" and "margin 100.00 USDT, balance 1,234.50 USDT" in m["push_body"] and m["tag"] == "mock-4-paused"
    big = notify.build_mock("en", dict(base, kind="close", exit=1.0, pnl=1234567.891, pnl_pct=1.0, reason="stop"))
    assert "+1,234,567.89 USDT" in big["title"]


def test_alerts_go_to_phone_telegram_and_the_email_kind_mock(monkeypatch):
    u = person()
    got = {}
    monkeypatch.setattr(notify, "_push_user", lambda u_, m, s: got.setdefault("push", m) and 1)
    monkeypatch.setattr(notify, "_tg_user", lambda u_, m, s: got.setdefault("tg", m) and 1)
    monkeypatch.setattr(notify, "_mail_user", lambda u_, m, kind, sym="", tf="": got.setdefault("mail", (kind, sym, tf)))
    ev = {"kind": "paused", "uid": u["id"], "slot_id": 1, "slot": 1, "name": "A", "symbol": "BTCUSDT", "tf": "1h", "balance": 1.0, "margin": 2.0, "lev": 3, "send": True}
    assert notify.send_mock(u, ev) == (1, 1)
    assert got["push"]["tag"] == "mock-1-paused" and got["tg"] is got["push"] and got["mail"] == ("mock", "BTCUSDT", "1h")
    from app import email_alerts
    assert "mock" in email_alerts.KINDS and "mock" not in email_alerts.FILTERED


def test_the_mock_kind_can_be_emailed_and_is_off_when_not_ticked(monkeypatch):
    from app import email_alerts as E
    from fakes import FakeNet
    net = FakeNet(code=lambda url: 200)
    for k, v in (("EMAIL_PROVIDER", "resend"), ("EMAIL_API_KEY", "key123"), ("EMAIL_FROM", "alerts@example.com"), ("PUBLIC_URL", "https://app.example")):
        monkeypatch.setattr(config, k, v)
    monkeypatch.setattr(E, "session", net)
    monkeypatch.setattr(notify, "_push_user", lambda *a: 0)
    monkeypatch.setattr(notify, "_tg_user", lambda *a: 0)
    u = person()
    E.set_address(u, "me@mail.example", now=1_800_000_000.0)
    assert E.confirm(E.get(u["id"])["token"], now=1_800_000_001.0)
    u = users.get_user(u["id"])
    ev = {"kind": "paused", "uid": u["id"], "slot_id": 1, "slot": 1, "name": "Alpha", "symbol": "BTCUSDT", "tf": "1h", "balance": 1.0, "margin": 2.0, "lev": 3, "send": True}
    posts = lambda: [p for p in net.posts if "resend" in p["url"] and "Mock trade paused" in str(p["json"])]
    E.save_settings(u, True, "now", 8, ["signal"], None, None)
    notify.send_mock(u, ev)
    assert posts() == []                                                                       # "Mock Trade" is not ticked
    E.save_settings(u, True, "now", 8, ["signal", "mock"], None, None)
    notify.send_mock(u, ev)
    assert len(posts()) == 1 and "Alpha" in posts()[0]["json"]["text"]
    assert "mock" in E.KINDS and "mock" not in E.FILTERED


# ---------------------------------------------------------------- the runner
def test_the_runner_reads_prices_only_when_needed_and_moves_the_trades(entries, monkeypatch):
    u = person()
    r = RN.Runner(session=object(), web_fn=lambda *a: {"status": "off"}, notifier=lambda p: None)
    calls = []
    monkeypatch.setattr(RN.market, "fetch_prices", lambda s=None: calls.append(1) or {"BTCUSDT": 90.0})
    assert r.mock_tick() == [] and calls == []                                                         # nothing to watch: no request
    slot_for(u, 1, {"sl_mode": "pct", "sl": 2})
    assert r.mock_tick() == [] and calls == [1]                                                        # an active slot: prices are read
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, __import__("time").time())
    M.on_close("BTCUSDT", "1h", close_t(60), now=__import__("time").time(), candles=upto(flat(70), 60), sender=Rec())
    ev = r.mock_tick()
    assert ev and ev[0]["reason"] == "stop" and len(calls) == 2


def test_the_runner_hands_every_close_to_mock_trade(monkeypatch):
    seen = []
    monkeypatch.setattr(RN.mock_trade, "on_close", lambda sym, tf, ct, **k: seen.append((sym, tf, ct)))
    put_candles(regime_series(120, 4))
    cd = data.load("BTCUSDT", "1h")
    ct = int(cd.t[-1]) + STEP
    r = RN.Runner(session=object(), web_fn=lambda *a: {"status": "off"}, notifier=lambda p: None)
    monkeypatch.setattr(RN.data, "sync", lambda *a, **k: 0)
    r.process("BTCUSDT", "1h", ct)
    assert seen == [("BTCUSDT", "1h", ct)]
    monkeypatch.setattr(RN.mock_trade, "on_close", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("bug")))
    assert r.process("BTCUSDT", "1h", ct)["symbol"] == "BTCUSDT"                                      # a bug in Mock Trade never loses the analysis


# ---------------------------------------------------------------- the web
def test_web_everything(entries):
    cl, u = web_person()
    assert cl.get("/api/mock/state").get_json() == {"max": 3, "slots": [], "mmr_pct": config.MOCK_MMR_PCT, "accepted": True}
    cat = cl.get("/api/mock/catalog").get_json()
    assert cat["max"] == 3 and cat["defaults"]["lev"] == 10
    r = cl.post("/api/mock/create", json={"slot": 1, "name": "W", "symbol": "BTCUSDT", "tf": "1h", "source": SIG, "opts": {"lev": 5, "margin": 50}, "balance": 800})
    assert r.status_code == 200 and r.get_json()["slots"][0]["balance"] == 800.0
    assert cl.post("/api/mock/create", json={"slot": 1, "symbol": "BTCUSDT", "tf": "1h", "source": SIG}).status_code == 400
    assert cl.post("/api/mock/create", json={"slot": 2, "symbol": "BTCUSDT", "tf": "1h", "source": SIG, "opts": {"lev": 0}}).get_json()["error"]
    r = cl.post("/api/mock/update", json={"slot": 1, "fields": {"name": "W2", "opts": {"lev": 6}, "share": True, "show_results": True}})
    assert r.status_code == 200 and r.get_json()["slots"][0]["name"] == "W2" and r.get_json()["slots"][0]["show_results"] is True
    assert cl.post("/api/mock/update", json={"slot": 1, "fields": {"share": "x"}}).status_code == 400
    assert cl.post("/api/mock/update", json={"slot": 1}).status_code == 400
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, __import__("time").time())
    M.on_close("BTCUSDT", "1h", close_t(60), now=__import__("time").time(), candles=upto(flat(70), 60), sender=Rec())
    assert cl.get("/api/mock/state").get_json()["slots"][0]["open"]["lev"] == 6
    got = cl.post("/api/mock/close", json={"slot": 1}).get_json()
    assert got["slots"][0]["open"] is None and len(got["slots"][0]["trades"]) == 1
    assert cl.post("/api/mock/close", json={"slot": 1}).status_code == 400
    sh = cl.get("/api/mock/shared").get_json()["shared"]
    assert len(sh) == 1 and sh[0]["mine"] is True and sh[0]["results"]["stats"]["trades"] == 1
    other, _ = web_person("o@x.com")
    assert other.post("/api/mock/copy", json={"id": sh[0]["id"], "slot": 1}).get_json()["slots"][0]["copied_from"] == sh[0]["id"]
    assert other.post("/api/mock/copy", json={"id": sh[0]["id"], "slot": 1}).status_code == 400
    assert cl.post("/api/mock/reset", json={"slot": 1, "balance": 900}).get_json()["slots"][0]["balance"] == 900.0
    assert cl.post("/api/mock/reset", json={"slot": 2}).status_code == 400
    assert cl.post("/api/mock/delete", json={"slot": 1}).get_json()["slots"] == []
    assert cl.post("/api/mock/delete", json={"slot": 1}).status_code == 400
    me = cl.get("/api/me").get_json()
    assert me["plan"]["mock"] == 3 and me["admin"] is False


def test_web_refuses_the_free_plan_and_the_logged_out():
    cl, _ = web_person("f@x.com", "free")
    for method, path in (("get", "/api/mock/state"), ("get", "/api/mock/catalog"), ("get", "/api/mock/shared"), ("post", "/api/mock/create"), ("post", "/api/mock/update"),
                         ("post", "/api/mock/close"), ("post", "/api/mock/reset"), ("post", "/api/mock/delete"), ("post", "/api/mock/copy")):
        r = getattr(cl, method)(path, **({"json": {}} if method == "post" else {}))
        assert r.status_code == 403, path
    out = web_app_client()
    for method, path in (("get", "/api/mock/state"), ("get", "/api/admin/mock")):
        assert getattr(out, method)(path).status_code == 401, path
    assert out.post("/api/mock/create", json={}).status_code == 401


def web_app_client():
    from app import web
    return web.create_app(FR(), __import__("fakes").FakeNet(), __import__("fakes").FakeNet()).test_client()


def test_web_admin(monkeypatch, entries):
    cl, u = web_person("boss@x.com")
    other, _ = web_person("o@x.com")
    slot_for(users.user_by_email("o@x.com"), 1, name="theirs")
    assert cl.get("/api/admin/mock").status_code == 403
    monkeypatch.setattr(config, "ADMIN_EMAILS", ["boss@x.com"])
    assert other.get("/api/admin/mock").status_code == 403
    r = cl.get("/api/admin/mock")
    assert r.status_code == 200 and r.get_json()["slots"][0]["email"] == "o@x.com" and r.get_json()["slots"][0]["name"] == "theirs"
    assert cl.get("/api/me").get_json()["admin"] is True and other.get("/api/me").get_json()["admin"] is False


def test_web_rate_limit():
    cl, _ = web_person()
    codes = [cl.get("/api/mock/catalog").status_code for _ in range(70)]
    assert codes[:60] == [200] * 60 and 429 in codes[60:]


# ---------------------------------------------------------------- the terms a person accepts first
def test_the_terms_must_be_accepted_before_making_sharing_or_copying(entries):
    u = person("t@x.com", accept=False)
    assert M.accepted(u) is False and M.state(u)["accepted"] is False
    with pytest.raises(ValueError, match="terms"):
        slot_for(u, 1)
    with pytest.raises(ValueError, match="terms"):
        M.shared_list(u)
    with pytest.raises(ValueError, match="terms"):
        M.copy_shared(u, 1, 1)
    assert M.state(u)["slots"] == []
    got = M.accept(u)
    assert got["accepted"] is True and M.accepted(u) is True
    slot_for(u, 1)
    assert M.shared_list(u) == []
    row = dbq.run(lambda c: c.execute("SELECT version, at FROM mock_ack WHERE user_id=?", (u["id"],)).fetchone())
    assert row[0] == config.MOCK_TERMS_VERSION and row[1] > 0
    assert M.accept(u)["accepted"] is True                                                    # twice is fine


def test_new_terms_need_a_new_acceptance_but_running_slots_go_on(entries, monkeypatch):
    u = person()
    slot_for(u, 1, {"sl_mode": "pct", "sl": 2})
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(flat(70), 60), sender=Rec())
    monkeypatch.setattr(config, "MOCK_TERMS_VERSION", "2")
    assert M.accepted(u) is False and M.state(u)["accepted"] is False
    assert M.tick({"BTCUSDT": 90.0}, 1010.0, sender=Rec())[0]["reason"] == "stop"             # the pretend trades keep running
    entries[61] = [(1, "L")]
    assert M.on_close("BTCUSDT", "1h", close_t(61), now=1100.0, candles=upto(flat(70), 61), sender=Rec())[0]["kind"] == "open"
    with pytest.raises(ValueError, match="terms"):
        slot_for(u, 2)
    with pytest.raises(ValueError, match="terms"):
        M.update(u, 1, {"share": True})
    assert M.update(u, 1, {"name": "still allowed", "active": False})["slots"][0]["name"] == "still allowed"      # a private change needs nothing new
    M.accept(u)
    assert M.update(u, 1, {"share": True})["slots"][0]["share"] is True


def test_only_a_plan_with_mock_trade_can_accept():
    v = person("f@x.com", "free", accept=False)
    with pytest.raises(ValueError):
        M.accept(v)
    assert M.state(v)["accepted"] is False


def test_the_terms_in_the_web_and_in_the_notice_page():
    cl, u = web_person("w@x.com", accept=False)
    assert cl.get("/api/mock/state").get_json()["accepted"] is False
    r = cl.post("/api/mock/create", json={"slot": 1, "symbol": "BTCUSDT", "tf": "1h", "source": SIG})
    assert r.status_code == 400 and "terms" in r.get_json()["error"]
    assert cl.get("/api/mock/shared").status_code == 400
    assert cl.post("/api/mock/accept", json={}).get_json()["accepted"] is True
    assert cl.post("/api/mock/create", json={"slot": 1, "symbol": "BTCUSDT", "tf": "1h", "source": SIG}).status_code == 200
    free, _ = web_person("f@x.com", "free", accept=False)
    assert free.post("/api/mock/accept", json={}).status_code == 403
    page = cl.get("/terms").get_data(as_text=True)
    assert "<h3>Mock Trade</h3>" in page and "can see every slot you make" in page and "can be copied by other" in page
