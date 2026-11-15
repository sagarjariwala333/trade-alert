"""Batch C: Wyckoff signals."""
from helpers import *
from app.patterns import wyckoff as W
from test_no_lookahead import synth

import math


def rng_rows(n=45, start=0):
    """A sideways wave: 100 +- 3, small candles (range about 3.4 ATR)."""
    rows, prev = [], 100 + 3 * math.sin(0.6 * (start - 1))
    for k in range(start, start + n):
        c = 100 + 3 * math.sin(0.6 * k)
        rows.append((prev, max(prev, c) + .4, min(prev, c) - .4, c, 100))
        prev = c
    return rows


def names(ctx, i):
    return [r[0] for r in W.wyckoff(ctx, i)]


def test_spring():
    rows = rng_rows() + [(97, 99, 95.3, 98.8, 100)]          # pokes 1.2 below 97.5, closes back inside, upper half
    ctx = ctx_from(rows)
    assert "Wyckoff Spring" in names(ctx, len(rows) - 1)
    weak_close = rng_rows() + [(97, 99, 95.3, 96.9, 100)]          # lower half close, still above? no: below range low
    assert "Wyckoff Spring" not in names(ctx_from(weak_close), len(weak_close) - 1)
    deep = rng_rows() + [(97, 99, 90, 98.8, 100)]                  # far too deep
    assert "Wyckoff Spring" not in names(ctx_from(deep), len(deep) - 1)
    inside = rng_rows() + [(97.5, 99, 97.0, 98.8, 100)]
    assert "Wyckoff Spring" not in names(ctx_from(inside), len(inside) - 1)


def test_upthrust():
    rows = rng_rows() + [(102.8, 104.8, 102.0, 102.3, 100)]
    assert "Wyckoff Upthrust" in names(ctx_from(rows), len(rows) - 1)
    up_close = rng_rows() + [(102.8, 104.8, 102.0, 104.5, 100)]
    assert "Wyckoff Upthrust" not in names(ctx_from(up_close), len(up_close) - 1)


def test_sign_of_strength_needs_volume_and_body():
    big = rng_rows() + [(102, 108, 101.8, 107.8, 400)]
    assert "Wyckoff Sign of Strength" in names(ctx_from(big), len(big) - 1)
    lowvol = rng_rows() + [(102, 108, 101.8, 107.8, 100)]
    assert "Wyckoff Sign of Strength" not in names(ctx_from(lowvol), len(lowvol) - 1)
    smallbody = rng_rows() + [(103.5, 104.2, 103.4, 104.0, 400)]
    assert "Wyckoff Sign of Strength" not in names(ctx_from(smallbody), len(smallbody) - 1)


def test_sign_of_weakness():
    rows = rng_rows() + [(97, 97.1, 92, 92.3, 400)]
    assert "Wyckoff Sign of Weakness" in names(ctx_from(rows), len(rows) - 1)


def test_accumulation_complete_needs_spring_before():
    spring = rng_rows() + [(97, 99, 95.3, 98.8, 100)] + rng_rows(8)
    sos = (102, 108, 101.8, 107.8, 400)
    rows = spring + [sos]
    assert "Wyckoff Accumulation Complete" in names(ctx_from(rows), len(rows) - 1)
    rows = rng_rows(54) + [sos]
    assert "Wyckoff Accumulation Complete" not in names(ctx_from(rows), len(rows) - 1)
    old = rng_rows() + [(97, 99, 95.3, 98.8, 100)] + rng_rows(40) + [sos]          # spring 41 candles earlier
    assert "Wyckoff Accumulation Complete" not in names(ctx_from(old), len(old) - 1)


def test_distribution_complete():
    ut = rng_rows() + [(102.8, 104.8, 102.0, 102.3, 100)] + rng_rows(8)
    sow = (97, 97.1, 92, 92.3, 400)
    rows = ut + [sow]
    assert "Wyckoff Distribution Complete" in names(ctx_from(rows), len(rows) - 1)


def test_range_size_rule():
    # a very wide swinging market (>8 ATR) is not a trading range
    wide = [(100 + 20 * (k % 2), 125 if k % 2 else 105, 95 if not k % 2 else 115, 120 if k % 2 else 100, 100) for k in range(45)]
    ctx = ctx_from(wide + [(110, 111, 80, 105, 400)])
    assert not names(ctx, ctx.n - 1)


def test_no_lookahead_and_fires():
    total = 0
    for seed in (31, 32, 33, 34):
        rows = synth(2200, seed)
        full = ctx_from(rows)
        ref = {i: names(full, i) for i in range(len(rows))}
        for m in (600, 1100, 1700, 2199):
            part = ctx_from(rows[:m])
            for i in range(max(0, m - 40), m):
                assert names(part, i) == ref[i], (seed, m, i)
        total += sum(len(v) for v in ref.values())
    assert total > 5


def test_speed():
    import time
    ctx = ctx_from(synth(6000, 4))
    t = time.time()
    for i in range(ctx.n):
        W.wyckoff(ctx, i)
    assert time.time() - t < 3


def test_range_looks_back_exactly_30_candles():
    base = rng_rows(45)
    base[len(base) - 26] = (101, 118, 100, 102, 100)           # a spike 26 candles back: inside 30, outside 20
    rows = base + [(97, 99, 95.3, 98.8, 100)]
    assert "Wyckoff Spring" not in names(ctx_from(rows), len(rows) - 1)       # range is too wide (> 8 ATR)
    ok = rng_rows(45) + [(97, 99, 95.3, 98.8, 100)]
    assert "Wyckoff Spring" in names(ctx_from(ok), len(ok) - 1)


def test_upthrust_needs_lower_half_close():
    rows = rng_rows() + [(102.8, 104.8, 101.0, 103.2, 100)]          # back inside but closes in the upper half
    assert "Wyckoff Upthrust" not in names(ctx_from(rows), len(rows) - 1)
