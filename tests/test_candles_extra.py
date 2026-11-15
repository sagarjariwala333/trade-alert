"""Batch D: Three Line Strike, Belt Hold, Advance Block, Stick Sandwich, Hikkake."""
from helpers import *
from app.patterns import candles as C
from test_no_lookahead import synth

FLAT = (100, 101, 99, 100)
DOWN = trend_prefix(-1, 60, 200, 1.0)      # ends at 140
UP = trend_prefix(1, 60, 100, 1.0)         # ends at 160


def fired(rows, name):
    ctx = ctx_from(rows)
    return name in [r[0] for r in C.extra(ctx, len(rows) - 1)]


def test_bullish_belt_hold():
    assert fired(DOWN + [(140, 143.5, 140, 143.0)], "Bullish Belt Hold")
    assert not fired(DOWN + [(140, 143, 140, 143)], "Bullish Belt Hold")               # marubozu is its own pattern
    assert not fired(DOWN + [(140, 143.5, 139.5, 143.0)], "Bullish Belt Hold")        # wick on the open side
    assert not fired(UP + [(160, 163.5, 160, 163.0)], "Bullish Belt Hold")            # needs a down trend before
    assert not fired(DOWN + [(140, 141.2, 140, 141.0)], "Bullish Belt Hold")          # too small
    assert not fired(DOWN + [(140, 143.5, 140, 141.0)], "Bullish Belt Hold")          # body under 60% of range


def test_bearish_belt_hold():
    assert fired(UP + [(160, 160, 156.5, 157.0)], "Bearish Belt Hold")
    assert not fired(DOWN + [(140, 140, 136.5, 137.0)], "Bearish Belt Hold")


def test_three_line_strike():
    three = [(160, 162.3, 159.9, 162), (162, 164.3, 161.9, 164), (164, 166.3, 163.9, 166)]
    assert fired(UP + three + [(166, 166.2, 157, 158)], "Bullish Three Line Strike")
    assert not fired(UP + three + [(166, 166.2, 160.5, 161)], "Bullish Three Line Strike")        # does not erase the first candle
    assert not fired(UP + three + [(166, 170, 165.9, 169)], "Bullish Three Line Strike")           # 4th candle is up
    weak = [(160, 160.3, 159.9, 160.2), (160.2, 160.5, 160.1, 160.4), (160.4, 160.7, 160.3, 160.6)]
    assert not fired(UP + weak + [(160.6, 160.7, 158, 158.5)], "Bullish Three Line Strike")       # tiny bodies
    mixed = [(160, 162.3, 159.9, 162), (162, 164.3, 161.9, 164), (164, 164.2, 162.5, 163)]
    assert not fired(UP + mixed + [(163, 163.2, 157, 158)], "Bullish Three Line Strike")
    down3 = [(140, 140.1, 137.7, 138), (138, 138.1, 135.7, 136), (136, 136.1, 133.7, 134)]
    assert fired(DOWN + down3 + [(134, 143, 133.9, 142)], "Bearish Three Line Strike")


def test_advance_block():
    a = [(160, 164.5, 159.8, 164), (162.5, 167.5, 162.4, 166), (164.5, 169.5, 164.4, 167)]
    assert fired(UP + a, "Advance Block")
    flat_wicks = a[:2] + [(164.5, 167.2, 164.4, 167)]
    assert not fired(UP + flat_wicks, "Advance Block")                    # last upper wick does not grow
    assert not fired(DOWN + a, "Advance Block")                           # needs an up trend before
    big_last = a[:2] + [(164.5, 172, 164.4, 171)]
    assert not fired(UP + big_last, "Advance Block")                      # bodies must shrink


def test_stick_sandwich():
    s = [(141, 141.2, 139, 139.5), (139.5, 142.2, 139.4, 142), (142, 142.1, 139.4, 139.55)]
    assert fired(DOWN + s, "Bullish Stick Sandwich")
    assert not fired(DOWN + s[:2] + [(142, 142.1, 137.9, 138)], "Bullish Stick Sandwich")          # closes differ
    assert not fired(UP + s, "Bullish Stick Sandwich")
    u = [(159, 161, 158.8, 160.5), (160.5, 160.6, 157.8, 158), (158, 160.6, 157.9, 160.55)]
    assert fired(UP + u, "Bearish Stick Sandwich")


def test_hikkake():
    base = [FLAT] * 60 + [(100, 106, 94, 100), (100, 103, 97, 100), (99, 102.5, 95, 96)]
    assert fired(base + [(96, 104, 95.5, 103.5)], "Bullish Hikkake")
    assert not fired(base + [(96, 103.2, 95.5, 102.5)], "Bullish Hikkake")                # no close above the inside bar
    assert fired(base + [(96, 100, 95.5, 99), (99, 104, 98.5, 103.5)], "Bullish Hikkake")  # one candle later
    late = base + [(96, 100, 95.5, 99)] * 3 + [(99, 104, 98.5, 103.5)]
    assert not fired(late, "Bullish Hikkake")                                              # too late
    not_inside = [FLAT] * 60 + [(100, 106, 94, 100), (100, 107, 97, 100), (99, 102.5, 95, 96)]
    assert not fired(not_inside + [(96, 108, 95.5, 107.5)], "Bullish Hikkake")             # second bar is not inside
    gone = base + [(96, 104, 95.5, 103.5)]
    gone2 = base[:-1] + [(99, 102.5, 95, 96), (96, 105, 95.5, 104), (104, 104, 98, 100), (100, 105, 99, 104)]
    assert not fired(gone2, "Bullish Hikkake")                                             # already closed above once earlier
    bear = [FLAT] * 60 + [(100, 106, 94, 100), (100, 103, 97, 100), (101, 105, 98, 104)]
    assert fired(bear + [(104, 104.2, 95, 96)], "Bearish Hikkake")


def test_all_fire_on_random_data_without_lookahead():
    seen = set()
    for seed in (1, 2, 3, 4, 5, 6):
        rows = synth(3000, seed)
        full = ctx_from(rows)
        ref = {i: [r[0] for r in C.extra(full, i)] for i in range(len(rows))}
        for v in ref.values():
            seen.update(v)
        for m in (900, 2000, 2999):
            part = ctx_from(rows[:m])
            for i in range(m - 15, m):
                assert [r[0] for r in C.extra(part, i)] == ref[i], (seed, m, i)
    assert {"Bullish Belt Hold", "Bearish Belt Hold", "Bullish Hikkake", "Bearish Hikkake",
            "Bullish Stick Sandwich", "Bearish Stick Sandwich"} <= seen, seen


def test_three_line_strike_closes_must_rise():
    t = [(158, 162.3, 157.9, 162), (160.0, 162.2, 159.9, 161.8), (161.5, 164, 161.4, 163.5)]
    assert not fired(UP + t + [(163.5, 163.6, 156.5, 157)], "Bullish Three Line Strike")


def test_advance_block_details():
    crypto = [(160, 164.5, 159.8, 164), (164, 169.5, 163.9, 167.5), (167.5, 173.5, 167.4, 170)]      # each opens at the last close
    assert fired(UP + crypto, "Advance Block")
    bigger_last = [(160, 164.5, 159.8, 164), (162.5, 167.5, 162.4, 165), (163.5, 170, 163.4, 167)]
    assert not fired(UP + bigger_last, "Advance Block")                                                  # last body grows
    gap_up = [(160, 164.5, 159.8, 164), (165, 170, 164.9, 168), (168, 174, 167.9, 170)]
    assert not fired(UP + gap_up, "Advance Block")                                                       # 2nd opens above the 1st close
    low_open = [(160, 164.5, 159.8, 164), (159, 167.5, 158.9, 166), (164.5, 169.5, 164.4, 167)]
    assert not fired(UP + low_open, "Advance Block")                                                     # 2nd opens below the 1st open


def test_stick_sandwich_middle_candle_must_pass_first_open():
    s = [(141, 141.2, 139, 139.5), (139.5, 141, 139.4, 140.5), (140.5, 140.6, 139.4, 139.55)]
    assert not fired(DOWN + s, "Bullish Stick Sandwich")
    u = [(159, 161, 158.8, 160.5), (160.5, 160.6, 159.3, 159.5), (159.5, 160.6, 159.4, 160.55)]
    assert not fired(UP + u, "Bearish Stick Sandwich")


def test_hikkake_breaks_one_side_only_and_closes_only_once():
    base = [FLAT] * 60 + [(100, 106, 94, 100), (100, 103, 97, 100)]
    outside = base + [(99, 103.5, 95, 96)]
    assert not fired(outside + [(96, 104, 95.5, 103.8)], "Bullish Hikkake")       # breaks both sides: not a false break
    outside_up = base + [(101, 105, 96, 104)]
    assert not fired(outside_up + [(104, 104.2, 95, 96)], "Bearish Hikkake")
    bear = base + [(101, 105, 98, 104)]
    done_before = bear + [(104, 104, 96, 96.5), (96.5, 104, 95, 96)]
    assert not fired(done_before, "Bearish Hikkake")                              # it already closed through once
    assert fired(bear + [(104, 104.2, 95, 96)], "Bearish Hikkake")
