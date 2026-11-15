"""Combos: two different signals close together (12 ready-made ones), and the rule engine they share with a person's own rules."""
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


# ---------------------------------------------------------------- the 12 ready-made combos
def sig_for(lg):
    """A signal that fits this leg (a made-up name that contains one of its words)."""
    word = lg["any"][0] if lg["any"] else "plain"
    if lg["none"]:
        word = "Bullish " + word if lg["bias"] == "bullish" else word
    return S(lg["family"], word, lg["bias"])


def test_there_are_twelve_with_the_right_names():
    assert len(combos.READY) == 6 and len(combos.all_names()) == 12 == len(set(combos.all_names()))
    assert all(n.startswith("Combo: ") for n in combos.all_names())


@pytest.mark.parametrize("up,down,ul,dl", combos.READY, ids=[r[0] for r in combos.READY])
def test_each_pair_fires_on_its_own_signals_and_only_its_own(up, down, ul, dl):
    for name, bias, legs, other in ((up, "bullish", ul, dl), (down, "bearish", dl, ul)):
        sigs = [sig_for(lg) for lg in legs]
        lists = lists_of(sigs[1:], sigs[:1])                       # first part one candle ago, the rest now
        got = combos.at(lists)
        assert [(n, b) for n, b, _ in got] == [(combos.PREFIX + name, bias)], name
        assert got[0][2] == " + ".join(s[1] for s in sigs)
        # only one of the two parts: nothing
        assert combos.at(lists_of(sigs[:1])) == [] and combos.at(lists_of(sigs[1:])) == []
        # the parts with the wrong direction: nothing
        flipped = [(s[0], s[1], "bearish" if s[2] == "bullish" else "bullish") for s in sigs]
        assert not [n for n, _, _ in combos.at(lists_of(flipped[1:], flipped[:1])) if n == combos.PREFIX + name]
        # parts too far apart (window + 1 candles)
        far = [[]] * (combos.window()) + [sigs[:1]]
        assert combos.at(lists_of(sigs[1:], *far)) == []


def test_divergence_reversal_ignores_hidden_divergence():
    hidden = S("Indicators", "Bullish Hidden RSI Divergence", "bullish")
    plain = S("Indicators", "Bullish RSI Divergence", "bullish")
    candle = S("Candlestick", "Hammer", "bullish")
    assert combos.at(lists_of([candle], [hidden])) == []
    assert [n for n, _, _ in combos.at(lists_of([candle], [plain]))] == ["Combo: Divergence Reversal Up"]


def test_oversold_bounce_takes_any_of_its_three_signs():
    candle = S("Candlestick", "Hammer", "bullish")
    for sign in ("RSI leaves oversold (30)", "Stochastic Bullish Cross (oversold)", "Lower Bollinger Band Rejection"):
        assert [n for n, _, _ in combos.at(lists_of([candle], [S("Indicators", sign, "bullish")]))] == ["Combo: Oversold Bounce"], sign
    assert combos.at(lists_of([candle], [S("Indicators", "RSI leaves overbought (70)", "bearish")])) == []


def test_window_is_read_from_the_setting_and_kept_between_1_and_5(monkeypatch):
    sigs = [sig_for(lg) for lg in combos.READY[0][2]]
    far = lists_of(sigs[1:], [], [], [], sigs[:1])                  # parts 4 candles apart
    for w, expect in ((3, False), (4, False), (5, True), (9, True), (0, False), (-2, False)):
        monkeypatch.setattr(config, "COMBO_WINDOW", w)
        assert bool(combos.at(far)) is expect, w
    monkeypatch.setattr(config, "COMBO_WINDOW", 1)
    assert combos.window() == 1
    monkeypatch.setattr(config, "COMBO_WINDOW", 9)
    assert combos.window() == combos.RECENT == 5


# ---------------------------------------------------------------- in the scanner
def test_signals_at_reads_the_past_only_and_skips_the_warm_up():
    ctx = ctx_from(synth(400, 3))
    i = 300
    assert scan.signals_at(ctx, i, 0) == [(d["family"], d["name"], d["bias"]) for d in scan.base_raw(ctx, i)]
    assert scan.signals_at(ctx, i, 2) == [(d["family"], d["name"], d["bias"]) for d in scan.base_raw(ctx, i - 2)]
    assert scan.signals_at(ctx, 3, 5) == [] and scan.signals_at(ctx, 1, 0) == []              # before the start / warm-up


def test_the_scanner_adds_combos_after_the_normal_signals_and_they_have_no_target(monkeypatch):
    ctx = ctx_from(synth(300, 1))
    base = {i: [dict(family="Candlestick", scale="candle", name="Hammer", bias="bullish", detail="", target=None)] if i == 200 else
            [dict(family="Indicators", scale="chart", name="RSI leaves oversold (30)", bias="bullish", detail="RSI 31.0", target=None)] if i == 199 else []
            for i in range(300)}
    monkeypatch.setattr(scan, "base_raw", lambda c, i: base[i])
    got = scan.detect_raw(ctx, 200)
    assert [d["name"] for d in got] == ["Hammer", "Combo: Oversold Bounce"]
    c = got[1]
    assert c == {"family": "Combos", "scale": "chart", "name": "Combo: Oversold Bounce", "bias": "bullish",
                 "detail": "RSI leaves oversold (30) + Hammer", "target": None}
    assert [d["name"] for d in scan.detect_raw(ctx, 199)] == ["RSI leaves oversold (30)"]       # the Hammer is not there yet
    assert [d["name"] for d in scan.detect_raw(ctx, 201)] == []                                  # and next candle it does not repeat


def test_raw_results_are_worked_out_once_and_callers_cannot_spoil_them():
    ctx = ctx_from(synth(300, 2))
    a = scan.detect_raw(ctx, 250)
    for d in a:
        d["name"] = "changed"
    assert all(d["name"] != "changed" for d in scan.detect_raw(ctx, 250))
    assert scan.base_raw(ctx, 250) is scan.base_raw(ctx, 250)


def test_combos_never_look_ahead():
    full = ctx_from(synth(900, 4))
    n = 600
    cut = ctx_from(synth(900, 4)[:n])
    hits = 0
    for i in range(300, n):
        a = [(d["name"], d["detail"]) for d in scan.detect_raw(full, i) if d["family"] == "Combos"]
        b = [(d["name"], d["detail"]) for d in scan.detect_raw(cut, i) if d["family"] == "Combos"]
        assert a == b, i
        hits += len(a)
    assert hits > 10                                           # the test is only worth something if combos do fire here


def test_combos_fire_on_real_looking_data_and_all_twelve_names_are_known_to_the_catalog():
    seen = set()
    for seed in range(1, 13):
        ctx = ctx_from(synth(6000, seed))
        for i, ds in scan.scan_range(ctx, 60, ctx.n - 1):
            seen.update(d["name"] for d in ds if d["family"] == "Combos")
    assert seen == set(combos.all_names())
    assert "Combos" in plans.catalog()
