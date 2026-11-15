"""Run every detector on a candle, apply the "count once" rule, and measure outcomes."""
from . import combos, config
from .patterns import load_all


def base_raw(ctx, i):
    """The detections of the detectors on candle i (no combos), worked out once per candle."""
    cache = ctx.cache.setdefault("raw_base", {})
    r = cache.get(i)
    if r is None:
        r = []
        for family, scale, fn in load_all():
            for row in fn(ctx, i):
                name, bias, detail = row[0], row[1], row[2]
                target = [list(t) for t in row[3]] if len(row) > 3 and row[3] else None
                r.append({"family": family, "scale": scale, "name": name, "bias": bias,
                          "detail": detail, "target": target})
        cache[i] = r
    return r


def signals_at(ctx, i, k):
    """[(family, name, bias)] of the candle k steps before i (empty before the warm-up)."""
    j = i - k
    if j < 0 or not ctx.ok(j):
        return []
    return [(d["family"], d["name"], d["bias"]) for d in base_raw(ctx, j)]


def detect_raw(ctx, i):
    """All detections on candle i: list of dict(family, scale, name, bias, detail, target). Combos come last."""
    out = [dict(d) for d in base_raw(ctx, i)]
    for name, bias, detail in combos.at(lambda k: signals_at(ctx, i, k)):
        out.append({"family": combos.FAMILY, "scale": "chart", "name": name, "bias": bias, "detail": detail, "target": None})
    return out


def scan_range(ctx, start, end):
    """Yield (i, detections) for candles start..end (inclusive).

    Count-once rule: a pattern name is reported only if the same name was not
    detected in the previous COOLDOWN_CANDLES candles. This rule reads only the
    candles before i, so history and live give the same answer.
    """
    cd = config.COOLDOWN_CANDLES
    last_raw = {}
    lo = max(0, start - cd)
    for i in range(lo, end + 1):
        raw = detect_raw(ctx, i) if ctx.ok(i) else []
        keep = []
        for d in raw:
            prev = last_raw.get(d["name"])
            if i >= start and (prev is None or prev < i - cd):
                keep.append(d)
            last_raw[d["name"]] = i
        if i >= start:
            yield i, keep


def outcome(ctx, i):
    """'up' / 'down' / 'sideways' for the pattern candle i, or None if candle i+10 is not here yet."""
    j = i + config.LOOK_AHEAD
    if j >= ctx.n:
        return None
    a = ctx.atr[i]
    if a != a:
        return None
    move = ctx.c[j] - ctx.c[i]
    thr = config.MOVE_ATR * a
    if move > thr:
        return "up"
    if move < -thr:
        return "down"
    return "sideways"
