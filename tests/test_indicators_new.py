"""OBV, MFI, CCI: hand-worked examples plus an independent slow (loop) version."""
import numpy as np
from helpers import *
from app import indicators as I


def test_obv_hand():
    out = I.obv([10, 11, 10, 10], [5, 3, 2, 9])
    assert out.tolist() == [0, 3, 1, 1]


def test_mfi_hand():
    # h=l=c so typical price = close. flows = tp*vol = 10, 22, 31.5, 48; n=2
    c = np.array([10, 11, 10.5, 12.0])
    v = np.array([1, 2, 3, 4.0])
    m = I.mfi(c, c, c, v, 2)
    assert np.isnan(m[:2]).all()
    assert abs(m[2] - (100 - 100 / (1 + 22 / 31.5))) < 1e-9        # candles 1..2: +22 / -31.5
    assert abs(m[3] - (100 - 100 / (1 + 48 / 31.5))) < 1e-9        # candles 2..3: +48 / -31.5
    assert abs(m[2] - 41.1) < 0.1 and abs(m[3] - 60.4) < 0.1


def test_mfi_all_up_is_100():
    c = np.arange(10, 40, dtype=float)
    m = I.mfi(c, c, c, np.full(30, 5.0), 14)
    assert m[14] == 100.0 and m[-1] == 100.0


def test_cci_hand():
    tp = np.array([1.0, 2.0, 6.0])               # n=3: mean 3, mean abs deviation 2 -> (6-3)/(0.015*2) = 100
    out = I.cci(tp, tp, tp, 3)
    assert np.isnan(out[:2]).all() and abs(out[2] - 100.0) < 1e-9


def test_cci_flat_is_zero():
    c = np.full(30, 50.0)
    assert I.cci(c, c, c, 20)[-1] == 0.0


def _rows(n, seed):
    rng = np.random.default_rng(seed)
    c = 100 + np.cumsum(rng.normal(0, 1, n))
    h = c + rng.uniform(0, 1, n)
    l = c - rng.uniform(0, 1, n)
    v = rng.uniform(10, 100, n)
    return h, l, c, v


def test_mfi_matches_slow_version():
    h, l, c, v = _rows(400, 3)
    tp = (h + l + c) / 3
    fast = I.mfi(h, l, c, v, 14)
    for i in range(14, 400):
        pos = neg = 0.0
        for k in range(i - 13, i + 1):
            f = tp[k] * v[k]
            if tp[k] > tp[k - 1]:
                pos += f
            elif tp[k] < tp[k - 1]:
                neg += f
        ref = 100.0 if neg == 0 else 100 - 100 / (1 + pos / neg)
        assert abs(fast[i] - ref) < 1e-8, i


def test_cci_matches_slow_version():
    h, l, c, v = _rows(400, 4)
    tp = (h + l + c) / 3
    fast = I.cci(h, l, c, 20)
    for i in range(19, 400):
        w = tp[i - 19:i + 1]
        ma = sum(w) / 20
        md = sum(abs(x - ma) for x in w) / 20
        assert abs(fast[i] - (tp[i] - ma) / (0.015 * md)) < 1e-8, i


def test_obv_matches_slow_version():
    h, l, c, v = _rows(300, 5)
    fast = I.obv(c, v)
    run = 0.0
    for i in range(1, 300):
        run += v[i] * (1 if c[i] > c[i - 1] else -1 if c[i] < c[i - 1] else 0)
        assert abs(fast[i] - run) < 1e-6


def test_new_indicators_no_lookahead():
    h, l, c, v = _rows(300, 6)
    for m in (120, 200):
        for name, f in (("obv", lambda a, b, cc, vv: I.obv(cc, vv)),
                        ("mfi", lambda a, b, cc, vv: I.mfi(a, b, cc, vv, 14)),
                        ("cci", lambda a, b, cc, vv: I.cci(a, b, cc, 20))):
            full = f(h, l, c, v)
            part = f(h[:m], l[:m], c[:m], v[:m])
            assert np.allclose(full[:m], part, equal_nan=True), name
