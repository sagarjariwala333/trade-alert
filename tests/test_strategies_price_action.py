"""Common Strategy: CRT, Silver Bullet, Power of 3 and the Liquidity Sweep + FVG mix."""
import numpy as np
import pytest

from app import scan, strategies as S
from app.data import Candles
from app.engine import Ctx

DAY = 86_400_000
SUMMER = 1_782_864_000_000        # 2026-07-01 00:00 UTC (New York is UTC-4)
WINTER = 1_796_083_200_000        # 2026-12-01 00:00 UTC (New York is UTC-5)


def build(rows, tf_ms, t0=SUMMER, tf="1h"):
    a = np.array(rows, float)
    t = (np.arange(len(a)) * tf_ms + t0).astype(np.int64)
    return Ctx(Candles(t, a[:, 0], a[:, 1], a[:, 2], a[:, 3], np.full(len(a), 100.0)), tf)


def base(n, p=100.0):
    return [(p, p + 0.5, p - 0.5, p)] * n


def hits(ctx, key, p=None):
    return [i for i in range(ctx.n) if S.ev(ctx, key, i, p)]


# ---------------------------------------------------------------- CRT
def crt_rows(up=True, extra=None):
    r = base(50)
    r.append((100, 104, 99, 103) if up else (103, 104, 99, 100))          # the range candle (5 tall)
    if extra:
        r += extra
    return r


def test_crt_sweeps_low_and_closes_back_inside_is_bullish():
    c = build(crt_rows(True, [(103, 104, 98, 101)]), 3_600_000)
    assert hits(c, "crt") == [51] and S.ev(c, "crt", 51) == 1


def test_crt_sweeps_high_and_closes_back_inside_is_bearish():
    c = build(crt_rows(False, [(100, 105, 99.2, 102)]), 3_600_000)
    assert hits(c, "crt") == [51] and S.ev(c, "crt", 51) == -1


def test_crt_closing_outside_the_range_is_no_signal():
    assert hits(build(crt_rows(True, [(103, 104, 98, 98.5)]), 3_600_000), "crt") == []


def test_crt_small_range_candle_is_ignored_when_the_minimum_is_high():
    c = build(crt_rows(True, [(103, 104, 98, 101)]), 3_600_000)
    assert hits(c, "crt", S.clean_params("crt", {"min_range": 5.0})) == []
    assert hits(c, "crt", S.clean_params("crt", {"min_range": 0.0})) == [51]


def test_crt_within_two_candles():
    c = build(crt_rows(True, [(103, 103.5, 101, 102), (102, 103, 98, 101)]), 3_600_000)
    assert hits(c, "crt") == []
    assert hits(c, "crt", S.clean_params("crt", {"within": 2})) == [52]


def test_crt_a_candle_that_takes_both_sides_says_nothing():
    c = build(crt_rows(True, [(101, 105, 98, 101)]), 3_600_000)
    assert hits(c, "crt") == []


# ---------------------------------------------------------------- Silver Bullet
def silver_rows(w):
    """Flat 5-minute day; a bullish gap forms on candle w+2 and price comes back into it on w+4."""
    r = base(288)
    r[w + 2] = (101, 102, 100.6, 101.8)
    r[w + 3] = (101.8, 102, 101, 101.5)
    r[w + 4] = (101.5, 101.6, 100.5, 101)
    for k in range(w + 5, 288):
        r[k] = (101, 101.5, 100.5, 101)                              # the day goes on around the new level: no more gaps
    return r


def test_silver_bullet_first_return_into_a_gap_in_the_new_york_window():
    c = build(silver_rows(168), 300_000, SUMMER, "5m")             # 14:00 UTC = 10:00 New York (summer time)
    assert hits(c, "silver_bullet") == [172] and S.ev(c, "silver_bullet", 172) == 1


def test_silver_bullet_follows_new_york_daylight_saving_time():
    assert hits(build(silver_rows(180), 300_000, WINTER, "5m"), "silver_bullet") == [184]       # 15:00 UTC in winter
    assert hits(build(silver_rows(168), 300_000, WINTER, "5m"), "silver_bullet") == []          # 14:00 UTC is 09:00 then


def test_silver_bullet_bearish():
    r = base(288)
    w = 168
    r[w + 2] = (99, 99.4, 98, 98.2)
    r[w + 3] = (98.2, 99, 98, 98.5)
    r[w + 4] = (98.5, 99.6, 98.4, 99)
    for k in range(w + 5, 288):
        r[k] = (99, 99.5, 98.5, 99)
    c = build(r, 300_000, SUMMER, "5m")
    assert hits(c, "silver_bullet") == [172] and S.ev(c, "silver_bullet", 172) == -1


def test_silver_bullet_window_is_a_setting():
    c = build(silver_rows(168), 300_000, SUMMER, "5m")
    assert hits(c, "silver_bullet", S.clean_params("silver_bullet", {"start": 11})) == []
    assert hits(c, "silver_bullet", S.clean_params("silver_bullet", {"start": 9, "length": 2})) == [172]
    with pytest.raises(ValueError):
        S.clean_params("silver_bullet", {"start": 23, "length": 2})        # the window must end by midnight


def test_silver_bullet_gap_closed_through_is_dropped_and_a_late_return_is_outside():
    r = silver_rows(168)
    r[171] = (101.5, 101.6, 99.5, 100.0)                             # closes below the gap bottom (100.3): the gap is dead
    assert hits(build(r, 300_000, SUMMER, "5m"), "silver_bullet") == []
    late = base(288)                                                  # gap near the end of the window, return after it
    late[168 + 10] = (101, 102, 100.6, 101.8)
    late[168 + 11] = (101.8, 102, 101.5, 101.7)                       # the gap stays alive
    late[168 + 13] = (101.8, 102, 100.5, 101)                         # 12:00 or later: outside the window
    assert hits(build(late, 300_000, SUMMER, "5m"), "silver_bullet") == []


def test_silver_bullet_is_not_for_candles_of_an_hour_or_more():
    c = build(silver_rows(10), 3_600_000, SUMMER, "1h")
    assert hits(c, "silver_bullet") == []


# ---------------------------------------------------------------- Power of 3
def po3_rows(n_after=60):
    r = [(100, 101, 99, 100)] * 32                                    # 00:00 to 08:00 UTC on 15-minute candles: range 99 to 101
    r += [(100, 100.4, 99.6, 100)] * 12                               # drifting inside the range
    return r + [(100, 100.4, 99.6, 100)] * n_after


def test_power_of_3_sweep_of_the_low_then_close_past_the_middle_is_bullish():
    r = po3_rows()
    r[50] = (100, 100.2, 98.5, 99.6)                                  # sweeps the low, closes back inside
    r[51] = (99.6, 100.6, 99.5, 100.4)                                # closes above the middle (100)
    c = build(r, 900_000, SUMMER, "15m")
    assert hits(c, "power_of_3") == [51] and S.ev(c, "power_of_3", 51) == 1


def test_power_of_3_sweep_of_the_high_is_bearish_and_once_a_day():
    r = po3_rows()
    r[50] = (100, 101.5, 99.8, 100.4)
    r[51] = (100.4, 100.5, 99.4, 99.6)
    r[60] = (100, 101.5, 99.8, 100.4)                                 # a second sweep later the same day: nothing more
    r[61] = (100.4, 100.5, 99.4, 99.6)
    c = build(r, 900_000, SUMMER, "15m")
    assert hits(c, "power_of_3") == [51] and S.ev(c, "power_of_3", 51) == -1


def test_power_of_3_both_sides_swept_or_a_fresh_close_below_the_low_is_nothing():
    r = po3_rows()
    r[48] = (100, 101.5, 98.5, 100)                                   # both sides in one candle
    r[50] = (100, 100.2, 98.5, 99.6)
    r[51] = (99.6, 100.6, 99.5, 100.4)
    assert hits(build(r, 900_000, SUMMER, "15m"), "power_of_3") == []
    r = po3_rows()
    r[50] = (100, 100.2, 98.5, 99.6)
    r[51] = (99.6, 99.7, 98.0, 98.2)                                  # falls out below the low again
    r[52] = (98.2, 99.5, 98.1, 99.3)                                  # back inside but still under the middle
    assert hits(build(r, 900_000, SUMMER, "15m"), "power_of_3") == []


def test_power_of_3_range_hours_setting_and_candle_size_limit():
    r = po3_rows()
    r[40] = (100, 100.2, 98.5, 99.6)                                  # 10:00 UTC
    r[41] = (99.6, 100.6, 99.5, 100.4)
    c = build(r, 900_000, SUMMER, "15m")
    assert hits(c, "power_of_3") == [41]
    assert hits(c, "power_of_3", S.clean_params("power_of_3", {"hours": 12})) == []     # with 12 range hours, 10:00 is still the range
    assert hits(build(r, 14_400_000, SUMMER, "4h"), "power_of_3") == []                  # not for 4h candles


# ---------------------------------------------------------------- Liquidity Sweep + FVG
def fake(monkeypatch, table):
    def raw(ctx, i):
        return [{"family": "ICT", "name": n, "bias": b, "scale": "x", "detail": "", "target": None} for n, b in table.get(i, [])]
    monkeypatch.setattr(scan, "base_raw", raw)


def test_sweep_fvg_mix(monkeypatch):
    c = build(base(80), 3_600_000)
    fake(monkeypatch, {60: [("Bullish FVG formed", "bullish")], 61: [("Equal Lows Liquidity Sweep", "bullish")]})
    assert S.mix_true(c, "mix_sweep_fvg", 61, 1) and not S.mix_true(c, "mix_sweep_fvg", 61, -1)
    assert not S.mix_true(c, "mix_sweep_fvg", 60, 1)                                     # the sweep has not come yet
    assert S.fires(c, "mix_sweep_fvg", 61, S.defaults("mix_sweep_fvg")) == ["bullish"]
    assert S.fires(c, "mix_sweep_fvg", 62, S.defaults("mix_sweep_fvg")) == []            # only on the candle where it first holds


def test_sweep_fvg_mix_needs_the_same_direction_and_the_window(monkeypatch):
    c = build(base(80), 3_600_000)
    fake(monkeypatch, {60: [("Bullish FVG formed", "bullish")], 61: [("Swing High Liquidity Sweep", "bearish")]})
    assert not S.mix_true(c, "mix_sweep_fvg", 61, 1) and not S.mix_true(c, "mix_sweep_fvg", 61, -1)
    fake(monkeypatch, {55: [("Bearish FVG formed", "bearish")], 61: [("Swing High Liquidity Sweep", "bearish")]})
    assert not S.mix_true(c, "mix_sweep_fvg", 61, -1)                                    # 6 candles apart, window is 3
    assert S.mix_true(c, "mix_sweep_fvg", 61, -1, S.clean_params("mix_sweep_fvg", {"window": 7}))
    fake(monkeypatch, {60: [("Bullish FVG retest", "bullish")], 61: [("Equal Lows Liquidity Sweep", "bullish")]})
    assert not S.mix_true(c, "mix_sweep_fvg", 61, 1)                                     # a retest is not a new gap


def test_the_new_ones_are_in_the_list_with_settings():
    for k in ("crt", "silver_bullet", "power_of_3"):
        assert S.SPECS[k]["group"] == "single" and S.SPECS[k]["params"]
    assert S.SPECS["mix_sweep_fvg"]["group"] == "mix"
    with pytest.raises(ValueError):
        S.clean_params("crt", {"within": 4})
    with pytest.raises(ValueError):
        S.clean_params("silver_bullet", {"start": 24})
