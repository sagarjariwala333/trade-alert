"""Mock Trade: the edges (a value exactly on the line), found by breaking the code on purpose and seeing what the tests did not catch."""
import time

import pytest

from app import combos, config, mock_trade as M, rules, scan, strategies, users
from test_live import db   # noqa: F401  (the autouse fixture)
from test_mock_trade import (person, slot_for, one, flat, upto, close_t, Rec, entries, trade, SIG, _clean_prices)   # noqa: F401


def test_the_percent_of_margin_uses_the_margin_of_the_trade(entries):
    u = person()
    slot_for(u, 1, {"lev": 10, "margin": 50.0})
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, time.time())
    M.on_close("BTCUSDT", "1h", close_t(60), now=time.time(), candles=upto(flat(70), 60), sender=Rec())
    M.set_prices({"BTCUSDT": 110.0}, time.time())
    rec = Rec()
    M.close_now(u, 1, now=time.time(), sender=rec)
    assert rec.got[0]["pnl"] == pytest.approx(50.0, abs=1e-6) and rec.got[0]["pnl_pct"] == pytest.approx(100.0, abs=1e-6)
    assert one(u)["trades"][0]["pnl_pct"] == pytest.approx(100.0, abs=1e-6)


def test_a_margin_equal_to_the_start_balance_is_allowed():
    u = person()
    slot_for(u, 1, {"margin": 500.0}, balance=500.0)
    assert one(u)["opts"]["margin"] == 500.0
    with pytest.raises(ValueError):
        slot_for(u, 2, {"margin": 500.01}, balance=500.0)
    M.update(u, 1, {"opts": {"margin": 500.0}})
    with pytest.raises(ValueError):
        M.update(u, 1, {"opts": {"margin": 500.01}})


def test_a_balance_equal_to_the_margin_still_opens_a_trade(entries):
    u = person()
    slot_for(u, 1, {"margin": 100.0}, balance=100.0)
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    ev = M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(flat(70), 60), sender=Rec())
    assert [e["kind"] for e in ev] == ["open"] and one(u)["active"] is True


def test_a_price_exactly_at_the_age_limit_is_still_used():
    M.set_prices({"BTCUSDT": 101.0}, 1000.0)
    assert M.price_of("BTCUSDT", 1000.0 + config.MOCK_PRICE_MAX_AGE) == 101.0
    assert M.price_of("BTCUSDT", 1000.0 + config.MOCK_PRICE_MAX_AGE + 0.01) is None


def test_the_same_close_does_not_open_a_second_trade_after_the_first_is_closed(entries):
    u = person()
    slot_for(u, 1)
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, time.time())
    assert len(M.on_close("BTCUSDT", "1h", close_t(60), now=time.time(), candles=upto(flat(70), 60), sender=Rec())) == 1
    M.close_now(u, 1, now=time.time(), sender=Rec())
    assert M.on_close("BTCUSDT", "1h", close_t(60), now=time.time(), candles=upto(flat(70), 60), sender=Rec()) == []
    assert one(u)["open"] is None and len(one(u)["trades"]) == 1


def test_liquidation_wins_a_tie_with_the_stop():
    t = trade(1, lev=10)
    t["stop"] = t["liq"]
    assert M.check(t, 100.0, t["liq"] - 1)[0] == "liquidated"
    s = trade(-1, lev=10)
    s["stop"] = s["liq"]
    assert M.check(s, s["liq"] + 1, 100.0)[0] == "liquidated"


def test_the_first_candles_with_too_little_history_give_no_entry_and_the_next_one_does(monkeypatch):
    det = [{"bias": "bullish", "name": "Hammer", "family": "Candlestick"}]
    assert M.entry_now(1, SIG, None, M.WARMUP - 1, det) == []
    assert M.entry_now(1, SIG, None, M.WARMUP, det) == [(1, "Hammer")]
    rule = {"id": 7, "name": "R", "parts": [], "window": 1}
    monkeypatch.setattr(M.rules, "mine", lambda uid: [rule])
    monkeypatch.setattr(M.rules, "to_legs", lambda parts: [])
    monkeypatch.setattr(M.bt, "rule_side", lambda parts: 1)
    monkeypatch.setattr(M.combos, "fires", lambda *a, **k: True)
    src = {"kind": "rule", "id": 7}
    assert M.entry_now(1, src, None, M.WARMUP - 1) == []
    assert M.entry_now(1, src, None, M.WARMUP) == [(1, "R")]


def test_the_patterns_are_searched_once_for_all_signal_slots(entries, monkeypatch):
    a, b = person("a@x.com"), person("b@x.com")
    slot_for(a, 1)
    slot_for(b, 1)
    slot_for(a, 2)
    calls = []
    real = scan.scan_range
    monkeypatch.setattr(M.scan, "scan_range", lambda *x, **k: (calls.append(1), real(*x, **k))[1])
    M.on_close("BTCUSDT", "1h", close_t(100), now=time.time(), candles=upto(flat(110), 100), sender=Rec())
    assert len(calls) == 1


def test_an_empty_name_shows_as_slot_number(entries):
    u = person()
    slot_for(u, 2, name="")
    entries[60] = [(1, "L")]
    M.set_prices({"BTCUSDT": 100.0}, 1000.0)
    ev = M.on_close("BTCUSDT", "1h", close_t(60), now=1000.0, candles=upto(flat(70), 60), sender=Rec())
    assert ev[0]["name"] == "Slot 2"


def test_copy_needs_both_the_pair_and_the_timeframe_on_the_list():
    a = person("a@x.com", tfs=("1h", "4h"))
    slot_for(a, 1, tf="4h")
    sid = one(a)["id"]
    M.update(a, 1, {"share": True})
    only_pair = person("p@x.com", pairs=("BTCUSDT",), tfs=("1h",))
    only_tf = person("t@x.com", pairs=("ETHUSDT",), tfs=("1h", "4h"))
    for who in (only_pair, only_tf):
        with pytest.raises(ValueError):
            M.copy_shared(who, sid, 1)
    both = person("b@x.com", pairs=("BTCUSDT",), tfs=("1h", "4h"))
    assert M.copy_shared(both, sid, 1)["slots"][0]["tf"] == "4h"


def test_switching_share_on_keeps_the_choice_to_show_results():
    u = person()
    slot_for(u, 1)
    M.update(u, 1, {"share": True, "show_results": True})
    M.update(u, 1, {"share": True})
    assert one(u)["show_results"] is True
    M.update(u, 1, {"share": False})
    assert one(u)["show_results"] is False


def test_a_lost_plan_cannot_turn_a_slot_on_but_can_turn_it_off():
    u = person()
    slot_for(u, 1)
    users.set_plan(u["id"], "free")
    u = users.get_user(u["id"])
    with pytest.raises(ValueError):
        M.update(u, 1, {"active": True})
    M.update(u, 1, {"active": False})
    assert one(u)["active"] is False


def test_the_strategy_text_shows_the_numbers_given():
    u = person()
    k = strategies.SINGLE_KEYS[0]
    spec = strategies.SPECS[k]
    p = strategies.defaults(k)
    p[spec["params"][0].name] = spec["params"][0].hi
    with_p = M.source_text(u["id"], {"kind": "strategy", "key": k, "params": p})
    without = M.source_text(u["id"], {"kind": "strategy", "key": k, "params": strategies.defaults(k)})
    assert with_p == f"{strategies.NAME[k]} {strategies.describe(k, p)}".strip() and with_p != without
