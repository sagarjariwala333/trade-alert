"""Market Structure, SMC and ICT events.

One pass over the candles keeps the state (trend, order blocks, fair value
gaps). Every event at candle i uses candles 0..i only.

Market Structure : BOS, CHoCH, HH+HL / LH+LL structure
SMC              : Order Block retest, Breaker Block retest
ICT              : Fair Value Gap formed / retest, Liquidity Sweep (equal or swing highs/lows)
"""
from . import detector

OB_LIFE = 100          # candles an order block / breaker stays valid
FVG_LIFE = 50          # candles a fair value gap stays valid
FVG_DISPLACEMENT = 1.0  # middle candle body must be at least this many ATR
SWEEP_LOOKBACK = 50    # swing highs/lows older than this are not used for sweeps
EQUAL_TOL_ATR = 0.3    # highs/lows this close (ATR) count as "equal"


def _compute(ctx):
    n = ctx.n
    o, h, l, c, atr = ctx.o, ctx.h, ctx.l, ctx.c, ctx.atr
    sw = ctx.sw_minor
    events = {}

    def add(i, fam, name, bias, detail=""):
        events.setdefault(i, []).append((fam, name, bias, detail))

    ptr = 0
    nsw = len(sw.conf)
    last_sh = last_sl = None            # dict(idx, price, broken)
    prev_sh_price = prev_sl_price = None
    last_hi_label = last_lo_label = None
    state = 0                           # +1 HH+HL, -1 LH+LL
    trend = 0
    zones = []                          # order blocks / breakers
    gaps = []                           # fair value gaps
    sh_list, sl_list = [], []           # all confirmed minor swing highs / lows (idx, price)

    for i in range(n):
        # ---- swings that become known on this candle
        while ptr < nsw and sw.conf[ptr] <= i:
            kind, idx, price = sw.kind[ptr], sw.idx[ptr], sw.price[ptr]
            ptr += 1
            if kind == 'H':
                last_hi_label = None if prev_sh_price is None else ('HH' if price > prev_sh_price else 'LH')
                prev_sh_price = price
                last_sh = {"idx": idx, "price": price, "broken": False}
                sh_list.append((idx, price, i))
            else:
                last_lo_label = None if prev_sl_price is None else ('HL' if price > prev_sl_price else 'LL')
                prev_sl_price = price
                last_sl = {"idx": idx, "price": price, "broken": False}
                sl_list.append((idx, price, i))
            new_state = state
            if last_hi_label == 'HH' and last_lo_label == 'HL':
                new_state = 1
            elif last_hi_label == 'LH' and last_lo_label == 'LL':
                new_state = -1
            if new_state != state and new_state != 0 and ctx.ok(i):
                add(i, "Market Structure",
                    "HH + HL structure (uptrend)" if new_state == 1 else "LH + LL structure (downtrend)",
                    "bullish" if new_state == 1 else "bearish")
            state = new_state if new_state != 0 else state

        if not ctx.ok(i):
            continue
        a = atr[i]

        # ---- zones: order blocks, breakers (formed earlier than i)
        keep = []
        for z in zones:
            age = i - z["born"]
            if age > OB_LIFE:
                continue
            if z["kind"] == "ob":
                broken = (c[i] < z["lo"]) if z["bias"] == "bullish" else (c[i] > z["hi"])
                if broken:   # becomes a breaker of the opposite bias
                    z["kind"], z["born"], z["touched"] = "breaker", i, False
                    z["bias"] = "bearish" if z["bias"] == "bullish" else "bullish"
                    keep.append(z)
                    continue
                if not z["touched"]:
                    if z["bias"] == "bullish" and l[i] <= z["hi"] and c[i] >= z["lo"]:
                        z["touched"] = True
                        add(i, "SMC", "Bullish Order Block retest", "bullish", f"zone {z['lo']:.2f}-{z['hi']:.2f}")
                    elif z["bias"] == "bearish" and h[i] >= z["lo"] and c[i] <= z["hi"]:
                        z["touched"] = True
                        add(i, "SMC", "Bearish Order Block retest", "bearish", f"zone {z['lo']:.2f}-{z['hi']:.2f}")
                keep.append(z)
            else:   # breaker
                dead = (c[i] > z["hi"]) if z["bias"] == "bearish" else (c[i] < z["lo"])
                if dead:
                    continue
                if not z["touched"]:
                    if z["bias"] == "bearish" and h[i] >= z["lo"] and c[i] <= z["hi"]:
                        z["touched"] = True
                        add(i, "SMC", "Bearish Breaker Block retest", "bearish", f"zone {z['lo']:.2f}-{z['hi']:.2f}")
                    elif z["bias"] == "bullish" and l[i] <= z["hi"] and c[i] >= z["lo"]:
                        z["touched"] = True
                        add(i, "SMC", "Bullish Breaker Block retest", "bullish", f"zone {z['lo']:.2f}-{z['hi']:.2f}")
                keep.append(z)
        zones = keep[-12:]

        # ---- fair value gaps (formed earlier than i)
        keepg = []
        for g in gaps:
            if i - g["born"] > FVG_LIFE:
                continue
            if g["bias"] == "bullish":
                if c[i] < g["lo"]:
                    continue
                if not g["touched"] and l[i] <= g["hi"] and c[i] >= g["lo"]:
                    g["touched"] = True
                    add(i, "ICT", "Bullish FVG retest", "bullish", f"gap {g['lo']:.2f}-{g['hi']:.2f}")
            else:
                if c[i] > g["hi"]:
                    continue
                if not g["touched"] and h[i] >= g["lo"] and c[i] <= g["hi"]:
                    g["touched"] = True
                    add(i, "ICT", "Bearish FVG retest", "bearish", f"gap {g['lo']:.2f}-{g['hi']:.2f}")
            keepg.append(g)
        gaps = keepg[-12:]

        # ---- new fair value gap on candle i
        if i >= 2 and ctx.body(i - 1) >= FVG_DISPLACEMENT * a:
            if l[i] > h[i - 2]:
                add(i, "ICT", "Bullish FVG formed", "bullish", f"gap {h[i-2]:.2f}-{l[i]:.2f}")
                gaps.append({"bias": "bullish", "lo": h[i - 2], "hi": l[i], "born": i, "touched": False})
            elif h[i] < l[i - 2]:
                add(i, "ICT", "Bearish FVG formed", "bearish", f"gap {h[i]:.2f}-{l[i-2]:.2f}")
                gaps.append({"bias": "bearish", "lo": h[i], "hi": l[i - 2], "born": i, "touched": False})

        # ---- liquidity sweeps (levels known before this candle)
        for (lst, side) in ((sh_list, "high"), (sl_list, "low")):
            recent = []
            for k in range(len(lst) - 1, -1, -1):          # newest first, stop when too old
                idx, p, cf = lst[k]
                if idx < i - 2 * SWEEP_LOOKBACK:
                    break
                if cf <= i - 1:
                    recent.append((idx, p))
            cand = [(idx, p) for (idx, p) in recent if idx >= i - SWEEP_LOOKBACK][:8]   # newest first
            for (idx, p) in cand:
                if side == "high":
                    hit = h[i] > p and c[i] < p and (idx + 1 >= i or max(h[idx + 1:i]) < p)
                else:
                    hit = l[i] < p and c[i] > p and (idx + 1 >= i or min(l[idx + 1:i]) > p)
                if hit:
                    equal = any(abs(p2 - p) <= EQUAL_TOL_ATR * a and idx2 < idx for (idx2, p2) in recent)
                    if side == "high":
                        add(i, "ICT", "Equal Highs Liquidity Sweep" if equal else "Swing High Liquidity Sweep",
                            "bearish", f"level {p:.2f}")
                    else:
                        add(i, "ICT", "Equal Lows Liquidity Sweep" if equal else "Swing Low Liquidity Sweep",
                            "bullish", f"level {p:.2f}")
                    break

        # ---- structure breaks on the close of candle i
        if last_sh and not last_sh["broken"] and c[i] > last_sh["price"]:
            last_sh["broken"] = True
            if trend != 0:
                name = "CHoCH Bullish" if trend == -1 else "BOS Bullish"
                add(i, "Market Structure", name, "bullish", f"broke {last_sh['price']:.2f}")
                rng_lo = l[last_sh["idx"]:i]
                if len(rng_lo):
                    k = last_sh["idx"] + rng_lo.index(min(rng_lo))
                    zones.append({"kind": "ob", "bias": "bullish", "lo": l[k], "hi": h[k], "born": i, "touched": False})
            trend = 1
        elif last_sl and not last_sl["broken"] and c[i] < last_sl["price"]:
            last_sl["broken"] = True
            if trend != 0:
                name = "CHoCH Bearish" if trend == 1 else "BOS Bearish"
                add(i, "Market Structure", name, "bearish", f"broke {last_sl['price']:.2f}")
                rng_hi = h[last_sl["idx"]:i]
                if len(rng_hi):
                    k = last_sl["idx"] + rng_hi.index(max(rng_hi))
                    zones.append({"kind": "ob", "bias": "bearish", "lo": l[k], "hi": h[k], "born": i, "touched": False})
            trend = -1
    return events


def events(ctx):
    ev = ctx.cache.get("structure")
    if ev is None:
        ev = _compute(ctx)
        ctx.cache["structure"] = ev
    return ev


def _pick(ctx, i, family):
    return [(n, b, d) for (f, n, b, d) in events(ctx).get(i, []) if f == family]


@detector("Market Structure", "chart")
def market_structure(ctx, i):
    return _pick(ctx, i, "Market Structure")


@detector("SMC", "chart")
def smc(ctx, i):
    return _pick(ctx, i, "SMC")


@detector("ICT", "chart")
def ict(ctx, i):
    return _pick(ctx, i, "ICT")
