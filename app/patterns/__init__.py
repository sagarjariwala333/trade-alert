"""Detector registry. A detector is fn(ctx, i) -> [(name, bias, detail), ...]
or, when the pattern has a textbook target, (name, bias, detail, target) with
target = [(label, price), ...]. The target is information only.

scale decides how far back the detector may look:
  'candle' = LOOKBACK_CANDLES (20), 'chart' = LOOKBACK_CHART (100), 'big' = LOOKBACK_BIG (300)
"""
from .. import config

REGISTRY = []   # (family, scale, fn)


def detector(family, scale):
    def deco(fn):
        REGISTRY.append((family, scale, fn))
        return fn
    return deco


def tgt(base, height, up):
    """Textbook target: the pattern height projected from the breakout level. None if no usable height."""
    if height != height or height <= 0:
        return None
    return [("target", base + height if up else base - height)]


def lookback(scale):
    return {"candle": config.LOOKBACK_CANDLES,
            "chart": config.LOOKBACK_CHART,
            "big": config.LOOKBACK_BIG}[scale]


def load_all():
    from . import candles, structure, chartpatterns, bigpatterns, levels, indicator_events, trend_tools, smc_extra, wyckoff, more_shapes  # noqa: F401
    return REGISTRY
