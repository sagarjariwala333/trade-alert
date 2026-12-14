"""The rule engine (a person's own rules): two or three different signals close together. There are no ready-made combos."""
import pytest
from helpers import *
from app import combos, config, plans, scan
from app.combos import leg, leg_ok, fires
from test_no_lookahead import synth


def lists_of(*per_candle):
    """per_candle[0] = signals of the newest candle, [1] = one before ... Each signal is (family, name, bias)."""
    def f(k):
        return list(per_candle[k]) if k < len(per_candle) else []
    return f


def S(fam, name, bias):
    return (fam, name, bias)


# ---------------------------------------------------------------- one leg
@pytest.mark.parametrize("lg,sig,yes", [
    (leg(), S("A", "x", "bullish"), True),
    (leg("A"), S("A", "x", "bullish"), True), (leg("A"), S("B", "x", "bullish"), False),
    (leg(bias="bullish"), S("A", "x", "bullish"), True), (leg(bias="bullish"), S("A", "x", "bearish"), False),
    (leg(any_=("rsi",)), S("A", "Bullish RSI Divergence", "bullish"), True), (leg(any_=("rsi",)), S("A", "Hammer", "bullish"), False),
    (leg(any_=("hammer", "doji")), S("A", "Doji", "neutral"), True),
    (leg(any_=("divergence",), none=("hidden",)), S("A", "Bullish Hidden RSI Divergence", "bullish"), False),
    (leg(any_=("divergence",), none=("hidden",)), S("A", "Bullish RSI Divergence", "bullish"), True),
    (leg("A", "bullish", ("x",), ("y",)), S("A", "x", "bullish"), True),
    (leg("A", "bullish", ("x",), ("y",)), S("A", "xy", "bullish"), False),
])
def test_one_leg(lg, sig, yes):
    assert leg_ok(lg, sig) is yes


# ---------------------------------------------------------------- a rule
A, B = leg("F1", "bullish"), leg("F2", "bullish")


def test_fires_when_the_last_part_arrives():
    # F1 came 2 candles ago, F2 arrives now
    lists = lists_of([S("F2", "two", "bullish")], [], [S("F1", "one", "bullish")], [])
    assert fires([A, B], lists, 3) == ["one", "two"]


def test_does_not_fire_when_the_parts_are_too_far_apart():
    lists = lists_of([S("F2", "two", "bullish")], [], [], [S("F1", "one", "bullish")])
    assert fires([A, B], lists, 3) is None and fires([A, B], lists, 4) == ["one", "two"]


def test_window_of_one_means_the_same_candle():
    assert fires([A, B], lists_of([S("F1", "one", "bullish"), S("F2", "two", "bullish")]), 1) == ["one", "two"]
    assert fires([A, B], lists_of([S("F2", "two", "bullish")], [S("F1", "one", "bullish")]), 1) is None


def test_fires_once_not_on_every_candle_it_stays_true():
    # both parts happened on candle -1; on the candle after (now) the rule is still "true" but it already was
    now_lists = lists_of([], [S("F2", "two", "bullish")], [S("F1", "one", "bullish")])
    assert fires([A, B], now_lists, 3) is None
    # on the candle where it first became true it fired
    then_lists = lists_of([S("F2", "two", "bullish")], [S("F1", "one", "bullish")])
    assert fires([A, B], then_lists, 3) == ["one", "two"]


def test_it_can_fire_again_after_it_stopped_being_true():
    # the old pair is 4 candles back: out of the 3-candle window now and one candle ago. A new F1 and F2 arrive: fires.
    lists = lists_of([S("F2", "two2", "bullish")], [S("F1", "one2", "bullish")], [], [], [S("F1", "one", "bullish"), S("F2", "two", "bullish")])
    assert fires([A, B], lists, 3) == ["one2", "two2"]
    # the old pair 3 candles back is still inside the window one candle ago, so the rule already held: no second alert
    held = lists_of([S("F2", "two2", "bullish")], [S("F1", "one2", "bullish")], [], [S("F1", "one", "bullish"), S("F2", "two", "bullish")])
    assert fires([A, B], held, 3) is None


def test_a_new_signal_completing_it_while_an_older_pair_is_still_in_the_window_does_not_fire_again():
    # an older complete pair is still inside the window one candle earlier, so the rule already held
    lists = lists_of([S("F1", "new", "bullish")], [], [S("F1", "one", "bullish"), S("F2", "two", "bullish")])
    assert fires([A, B], lists, 3) is None


def test_two_parts_need_two_different_signals():
    one = S("F1", "only", "bullish")
    assert fires([leg("F1"), leg("F1")], lists_of([one]), 3) is None
    assert fires([leg("F1"), leg("F1")], lists_of([one, S("F1", "other", "bullish")]), 3) == ["only", "other"]
    # the same signal fits both parts, but another exists for the second part: found by trying the other way round
    lists = lists_of([S("F1", "a", "bullish"), S("F1", "b", "bullish")])
    assert fires([leg("F1", any_=("a", "b")), leg("F1", any_=("a",))], lists, 1) == ["b", "a"]


def test_three_parts():
    legs = [leg("F1"), leg("F2"), leg("F3")]
    lists = lists_of([S("F3", "c", "x")], [S("F2", "b", "x")], [S("F1", "a", "x")])
    assert fires(legs, lists, 3) == ["a", "b", "c"]
    assert fires(legs, lists_of([S("F3", "c", "x")], [S("F2", "b", "x")]), 3) is None


# ---------------------------------------------------------------- no ready-made combos
def test_there_are_no_ready_made_combos_anywhere():
    import json, os
    assert not hasattr(combos, "READY") and not hasattr(combos, "FAMILY") and not hasattr(combos, "at")
    assert "Combos" not in plans.catalog()
    assert not any("combo" in n.lower() for n in json.load(open(os.path.join(os.path.dirname(__file__), "..", "app", "writeups.json"))))
