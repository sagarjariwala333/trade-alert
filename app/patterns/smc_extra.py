"""More Smart Money / ICT / Market Structure signals. Every event at candle i uses candles 0..i only.

Market Structure : MSS (CHoCH closed by a strong candle), Displacement
SMC              : Mitigation Block retest, Rejection Block retest
ICT              : Inverse FVG, Balanced Price Range, Premium / Discount, OTE, Inducement, Turtle Soup, Equal Highs / Lows
"""
from . import detector, structure

MSS_BODY_ATR = 1.5      # candle that breaks structure must have a body this big (ATR) to be an MSS
DISP_BODY_ATR = 2.0     # displacement candle body (ATR)
DISP_CLOSE_SHARE = 0.25  # displacement closes in the top / bottom share of its range
FVG_BODY_ATR = 1.0      # same size rule as the FVG signal
IFVG_LIFE = 50
BPR_GAP_CANDLES = 10    # opposite gaps must form within this many candles
ZONE_LIFE = 100
REJ_WICK_SHARE = 0.60   # rejection block: wick share of the candle range
REJ_MIN_ATR = 1.0
REJ_LIFE = 60
RANGE_MIN_ATR = 3.0     # dealing range for premium / discount / OTE
PREMIUM_AT = 0.75
DISCOUNT_AT = 0.25
OTE_LO, OTE_HI = 0.62, 0.79
TURTLE_LOOKBACK = 20
TURTLE_MIN_AGE = 4
EQUAL_TOL_ATR = 0.3
EQUAL_LOOKBACK = 50


def _compute(ctx):
    n = ctx.n
    o, h, l, c, atr = ctx.o, ctx.h, ctx.l, ctx.c, ctx.atr
    st = structure.events(ctx)
    ev = {}

    def add(i, fam, name, bias, detail=""):
        ev.setdefault(i, []).append((fam, name, bias, detail))

    sm, sc = ctx.sw_minor, ctx.sw_chart
    pm = pc = 0
    sh, sl = [], []                 # minor swings known so far: (idx, price)
    fvgs = []                       # fair value gaps (all, newest last)
    ifvg = []                       # gaps still alive for inversion
    mit = []                        # mitigation blocks
    rej = []                        # rejection blocks
    last_h = last_l = None          # chart swings known: (idx, price)
    prev_chart = None

    for i in range(n):
        while pm < len(sm.conf) and sm.conf[pm] <= i:
            (sh if sm.kind[pm] == 'H' else sl).append((sm.idx[pm], sm.price[pm]))
            k = sm.idx[pm]
            pm_kind = sm.kind[pm]
            pm += 1
            rng = h[k] - l[k]
            if ctx.ok(i) and atr[i] == atr[i] and rng >= REJ_MIN_ATR * atr[i]:
                if pm_kind == 'H' and (h[k] - max(o[k], c[k])) >= REJ_WICK_SHARE * rng:
                    rej.append({"bias": "bearish", "lo": max(o[k], c[k]), "hi": h[k], "born": i, "done": False})
                elif pm_kind == 'L' and (min(o[k], c[k]) - l[k]) >= REJ_WICK_SHARE * rng:
                    rej.append({"bias": "bullish", "lo": l[k], "hi": min(o[k], c[k]), "born": i, "done": False})
            # equal highs / lows formed by this swing
            if ctx.ok(i):
                lst = sh if pm_kind == 'H' else sl
                if len(lst) >= 2:
                    idx, p = lst[-1]
                    for (idx2, p2) in reversed(lst[:-1]):
                        if idx2 < idx - EQUAL_LOOKBACK:
                            break
                        if abs(p2 - p) <= EQUAL_TOL_ATR * atr[i]:
                            between = h[idx2 + 1:idx] if pm_kind == 'H' else l[idx2 + 1:idx]
                            ok_between = (not between) or (max(between) < max(p, p2) if pm_kind == 'H' else min(between) > min(p, p2))
                            if ok_between:
                                add(i, "ICT", "Equal Highs formed" if pm_kind == 'H' else "Equal Lows formed", "neutral",
                                    f"level {p:.2f}")
                            break
        while pc < len(sc.conf) and sc.conf[pc] <= i:
            if sc.kind[pc] == 'H':
                last_h = (sc.idx[pc], sc.price[pc])
            else:
                last_l = (sc.idx[pc], sc.price[pc])
            prev_chart = (sc.kind[pc], sc.idx[pc], sc.price[pc])
            pc += 1

        if not ctx.ok(i):
            continue
        a = atr[i]

        # ---- MSS = CHoCH on a strong candle ; Mitigation block is made at a CHoCH
        for (fam, name, bias, d) in st.get(i, []):
            if fam != "Market Structure":
                continue
            if name == "CHoCH Bullish" and ctx.body(i) >= MSS_BODY_ATR * a:
                add(i, "Market Structure", "MSS Bullish", "bullish", d)
            elif name == "CHoCH Bearish" and ctx.body(i) >= MSS_BODY_ATR * a:
                add(i, "Market Structure", "MSS Bearish", "bearish", d)
            if name == "CHoCH Bearish" and len(sh) >= 2 and sh[-1][1] < sh[-2][1] and sh[-1][0] <= i:
                k = sh[-1][0]
                mit.append({"bias": "bearish", "lo": l[k], "hi": h[k], "born": i, "done": False})
            elif name == "CHoCH Bullish" and len(sl) >= 2 and sl[-1][1] > sl[-2][1] and sl[-1][0] <= i:
                k = sl[-1][0]
                mit.append({"bias": "bullish", "lo": l[k], "hi": h[k], "born": i, "done": False})

        # ---- displacement
        rg = ctx.rng(i)
        if rg > 0 and ctx.body(i) >= DISP_BODY_ATR * a:
            if ctx.bull(i) and (h[i] - c[i]) <= DISP_CLOSE_SHARE * rg:
                add(i, "Market Structure", "Displacement Up", "bullish", f"body {ctx.body(i) / a:.1f} ATR")
            elif ctx.bear(i) and (c[i] - l[i]) <= DISP_CLOSE_SHARE * rg:
                add(i, "Market Structure", "Displacement Down", "bearish", f"body {ctx.body(i) / a:.1f} ATR")

        # ---- mitigation / rejection blocks retest
        keep = []
        for z in mit:
            if i - z["born"] > ZONE_LIFE or z["done"]:
                continue
            if z["born"] == i:          # made by this candle's break: a retest can only come later
                keep.append(z)
                continue
            if z["bias"] == "bearish":
                if c[i] > z["hi"]:
                    continue
                if h[i] >= z["lo"] and c[i] <= z["hi"]:
                    z["done"] = True
                    add(i, "SMC", "Bearish Mitigation Block retest", "bearish", f"zone {z['lo']:.2f}-{z['hi']:.2f}")
            else:
                if c[i] < z["lo"]:
                    continue
                if l[i] <= z["hi"] and c[i] >= z["lo"]:
                    z["done"] = True
                    add(i, "SMC", "Bullish Mitigation Block retest", "bullish", f"zone {z['lo']:.2f}-{z['hi']:.2f}")
            keep.append(z)
        mit = keep[-8:]
        keep = []
        for z in rej:
            if i - z["born"] > REJ_LIFE or z["done"]:
                continue
            if z["bias"] == "bearish":
                if c[i] > z["hi"]:
                    continue
                if h[i] >= z["lo"] and c[i] <= z["hi"] and c[i] < o[i]:
                    z["done"] = True
                    add(i, "SMC", "Bearish Rejection Block retest", "bearish", f"zone {z['lo']:.2f}-{z['hi']:.2f}")
            else:
                if c[i] < z["lo"]:
                    continue
                if l[i] <= z["hi"] and c[i] >= z["lo"] and c[i] > o[i]:
                    z["done"] = True
                    add(i, "SMC", "Bullish Rejection Block retest", "bullish", f"zone {z['lo']:.2f}-{z['hi']:.2f}")
            keep.append(z)
        rej = keep[-8:]

        # ---- inverse FVG (a gap that price closes through the wrong way)
        keep = []
        for g in ifvg:
            if i - g["born"] > IFVG_LIFE:
                continue
            if g["bias"] == "bullish" and c[i] < g["lo"]:
                add(i, "ICT", "Inverse FVG (bearish)", "bearish", f"gap {g['lo']:.2f}-{g['hi']:.2f}")
                continue
            if g["bias"] == "bearish" and c[i] > g["hi"]:
                add(i, "ICT", "Inverse FVG (bullish)", "bullish", f"gap {g['lo']:.2f}-{g['hi']:.2f}")
                continue
            keep.append(g)
        ifvg = keep[-12:]

        # ---- new gap on candle i, and balanced price range
        if i >= 2 and ctx.body(i - 1) >= FVG_BODY_ATR * a:
            new = None
            if l[i] > h[i - 2]:
                new = {"bias": "bullish", "lo": h[i - 2], "hi": l[i], "born": i}
            elif h[i] < l[i - 2]:
                new = {"bias": "bearish", "lo": h[i], "hi": l[i - 2], "born": i}
            if new:
                for g in reversed(fvgs):
                    if i - g["born"] > BPR_GAP_CANDLES:
                        break
                    if g["bias"] != new["bias"]:
                        lo, hi = max(g["lo"], new["lo"]), min(g["hi"], new["hi"])
                        if hi > lo:
                            add(i, "ICT", f"{new['bias'].capitalize()} BPR formed", new["bias"], f"zone {lo:.2f}-{hi:.2f}")
                            break
                fvgs.append(new)
                fvgs = fvgs[-6:]
                ifvg.append(dict(new))

        # ---- dealing range: latest chart swing high and low
        if last_h and last_l and i >= 1:
            hi_p, lo_p = last_h[1], last_l[1]
            R = hi_p - lo_p
            if R >= RANGE_MIN_ATR * a and lo_p <= c[i] <= hi_p:
                eq = lo_p + R / 2
                if c[i - 1] <= eq < c[i]:
                    add(i, "ICT", "Equilibrium Cross (up)", "bullish", f"eq {eq:.2f}")
                elif c[i - 1] >= eq > c[i]:
                    add(i, "ICT", "Equilibrium Cross (down)", "bearish", f"eq {eq:.2f}")
                pr, dc = lo_p + PREMIUM_AT * R, lo_p + DISCOUNT_AT * R
                if h[i] >= pr and h[i - 1] < pr and c[i] < pr and c[i] < o[i]:
                    add(i, "ICT", "Premium Rejection", "bearish", f"above {pr:.2f}")
                elif l[i] <= dc and l[i - 1] > dc and c[i] > dc and c[i] > o[i]:
                    add(i, "ICT", "Discount Bounce", "bullish", f"below {dc:.2f}")
        # ---- OTE: 62%-79% retrace of the latest leg
        if prev_chart and last_h and last_l:
            kind, idx, price = prev_chart
            other = last_l if kind == 'H' else last_h
            R = abs(price - other[1])
            if R >= RANGE_MIN_ATR * a and i >= 1:
                if kind == 'H' and other[1] < price:        # leg up, now pulling back
                    z_hi, z_lo = price - OTE_LO * R, price - OTE_HI * R
                    if l[i] <= z_hi and l[i - 1] > z_hi and c[i] > z_lo and c[i] > o[i]:
                        add(i, "ICT", "OTE Bounce (long)", "bullish", f"zone {z_lo:.2f}-{z_hi:.2f}")
                elif kind == 'L' and other[1] > price:      # leg down, now pulling back up
                    z_lo, z_hi = price + OTE_LO * R, price + OTE_HI * R
                    if h[i] >= z_lo and h[i - 1] < z_lo and c[i] < z_hi and c[i] < o[i]:
                        add(i, "ICT", "OTE Rejection (short)", "bearish", f"zone {z_lo:.2f}-{z_hi:.2f}")

        # ---- inducement: trend-side minor low / high taken and closed back
        if i >= 1 and len(sl) >= 2 and len(sh) >= 2 and ctx.ema50[i] == ctx.ema50[i] and ctx.ema200[i] == ctx.ema200[i]:
            up = ctx.ema50[i] > ctx.ema200[i]
            dn = ctx.ema50[i] < ctx.ema200[i]
            (il, pl), (ih, ph) = sl[-1], sh[-1]
            if up and pl > sl[-2][1] and il < i and l[i] < pl and c[i] > pl and (il + 1 >= i or min(l[il + 1:i]) > pl):
                add(i, "ICT", "Inducement (bullish)", "bullish", f"level {pl:.2f}")
            elif dn and ph < sh[-2][1] and ih < i and h[i] > ph and c[i] < ph and (ih + 1 >= i or max(h[ih + 1:i]) < ph):
                add(i, "ICT", "Inducement (bearish)", "bearish", f"level {ph:.2f}")

        # ---- turtle soup: false break of the 20-candle high / low
        if i > TURTLE_LOOKBACK:
            wh, wl = h[i - TURTLE_LOOKBACK:i], l[i - TURTLE_LOOKBACK:i]
            mx, mn = max(wh), min(wl)
            age_h = TURTLE_LOOKBACK - wh.index(mx)
            age_l = TURTLE_LOOKBACK - wl.index(mn)
            if h[i] > mx and c[i] < mx and age_h >= TURTLE_MIN_AGE:
                add(i, "ICT", "Turtle Soup (sell)", "bearish", f"failed above {mx:.2f}")
            elif l[i] < mn and c[i] > mn and age_l >= TURTLE_MIN_AGE:
                add(i, "ICT", "Turtle Soup (buy)", "bullish", f"failed below {mn:.2f}")
    return ev


def _pick(ctx, i, family):
    ev = ctx.cache.get("smc_extra")
    if ev is None:
        ev = _compute(ctx)
        ctx.cache["smc_extra"] = ev
    return [(nm, b, d) for (f, nm, b, d) in ev.get(i, []) if f == family]


@detector("Market Structure", "chart")
def ms_extra(ctx, i):
    return _pick(ctx, i, "Market Structure")


@detector("SMC", "chart")
def smc_extra(ctx, i):
    return _pick(ctx, i, "SMC")


@detector("ICT", "chart")
def ict_extra(ctx, i):
    return _pick(ctx, i, "ICT")
