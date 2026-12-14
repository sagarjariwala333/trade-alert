"""Pictures for the tips of the week: small drawings made by code, never copied from anywhere.

Candlestick pictures are drawn from CANDLES below. tests/test_edu_art.py feeds every drawing to the app's own
detector (patterns/candles.py) and fails unless that detector names the same pattern, so a picture cannot
teach something the alerts do not do.

Chart-pattern and indicator pictures are drawn from the point lists in SHAPES / INDICATORS; only the names
listed there have a picture, every other tip shows its text only.

The drawings use classes (see app.css, ".eimg") and no style attributes, because the page does not allow them.
"""
from html import escape

# ------------------------------------------------------------------------------------------------ candlesticks
# name: (trend before it, [(open, high, low, close), ...]) - numbers are relative to the close before the pattern,
# one unit is about one ATR. trend -1 = a fall before it, +1 = a rise, 0 = does not matter.
CANDLES = {
    "Doji": (0, [(0.0, 0.73, -0.25, 0.02)]),
    "Dragonfly Doji": (0, [(0.0, 0.05, -1.0, 0.02)]),
    "Gravestone Doji": (0, [(0.0, 1.0, -0.03, 0.02)]),
    "Long-Legged Doji": (0, [(0.0, 0.7, -0.7, 0.02)]),
    "Hammer": (-1, [(0.1, 0.47, -1.4, 0.45)]),
    "Hanging Man": (1, [(0.1, 0.47, -1.4, 0.45)]),
    "Inverted Hammer": (-1, [(0.0, 1.8, -0.02, 0.35)]),
    "Shooting Star": (1, [(0.0, 1.8, -0.02, 0.35)]),
    "Bullish Marubozu": (0, [(0.0, 1.6, 0.0, 1.6)]),
    "Bearish Marubozu": (0, [(0.0, 0.0, -1.6, -1.6)]),
    "Spinning Top": (0, [(0.0, 1.0, -0.9, 0.3)]),
    "Bullish Belt Hold": (-1, [(0.0, 2.3, -0.02, 1.9)]),
    "Bearish Belt Hold": (1, [(0.0, 0.02, -2.3, -1.9)]),
    "Bullish Engulfing": (-1, [(0.2, 0.3, -0.8, -0.7), (-0.8, 0.6, -0.9, 0.5)]),
    "Bearish Engulfing": (1, [(-0.2, 0.8, -0.3, 0.7), (0.8, 0.9, -0.6, -0.5)]),
    "Bullish Harami": (-1, [(0.5, 0.6, -1.1, -1.0), (-0.8, 0.0, -0.9, -0.1)]),
    "Bearish Harami": (1, [(-0.5, 1.1, -0.6, 1.0), (0.8, 0.9, 0.0, 0.1)]),
    "Bullish Harami Cross": (-1, [(0.5, 0.6, -1.1, -1.0), (-0.5, -0.2, -0.8, -0.47)]),
    "Bearish Harami Cross": (1, [(-0.5, 1.1, -0.6, 1.0), (0.5, 0.8, 0.2, 0.47)]),
    "Piercing Line": (-1, [(0.6, 0.7, -1.0, -0.9), (-1.0, 0.3, -1.1, 0.2)]),
    "Dark Cloud Cover": (1, [(-0.6, 1.0, -0.7, 0.9), (1.0, 1.1, -0.3, -0.2)]),
    "Tweezer Bottom": (-1, [(0.3, 0.4, -0.9, -0.6), (-0.6, 0.3, -0.9, 0.2)]),
    "Tweezer Top": (1, [(-0.3, 0.9, -0.4, 0.6), (0.6, 0.9, -0.3, -0.2)]),
    "Morning Star": (-1, [(0.5, 0.6, -1.1, -1.0), (-1.2, -0.7, -1.4, -0.9), (-0.9, 0.4, -1.0, 0.3)]),
    "Morning Doji Star": (-1, [(0.5, 0.6, -1.1, -1.0), (-1.1, -0.8, -1.4, -1.07), (-0.9, 0.4, -1.0, 0.3)]),
    "Evening Star": (1, [(-0.5, 1.1, -0.6, 1.0), (1.2, 1.4, 0.7, 0.9), (0.9, 1.0, -0.4, -0.3)]),
    "Evening Doji Star": (1, [(-0.5, 1.1, -0.6, 1.0), (1.1, 1.4, 0.8, 1.07), (0.9, 1.0, -0.4, -0.3)]),
    "Three White Soldiers": (-1, [(0.0, 1.3, -0.1, 1.2), (0.5, 2.0, 0.4, 1.9), (1.2, 2.7, 1.1, 2.6)]),
    "Three Black Crows": (1, [(0.0, 0.1, -1.3, -1.2), (-0.5, -0.4, -2.0, -1.9), (-1.2, -1.1, -2.7, -2.6)]),
    "Three Inside Up": (-1, [(0.5, 0.6, -1.1, -1.0), (-0.8, 0.0, -0.9, -0.1), (-0.1, 0.9, -0.2, 0.8)]),
    "Three Inside Down": (1, [(-0.5, 1.1, -0.6, 1.0), (0.8, 0.9, 0.0, 0.1), (0.1, 0.2, -0.9, -0.8)]),
    "Three Outside Up": (-1, [(0.2, 0.3, -0.7, -0.6), (-0.7, 0.7, -0.8, 0.6), (0.5, 1.5, 0.4, 1.4)]),
    "Three Outside Down": (1, [(-0.2, 0.7, -0.3, 0.6), (0.7, 0.8, -0.7, -0.6), (-0.5, -0.4, -1.5, -1.4)]),
    "Rising Three Methods": (1, [(0.0, 1.7, -0.1, 1.6), (1.3, 1.4, 0.8, 0.9), (1.0, 1.1, 0.4, 0.5),
                                 (0.6, 0.9, 0.5, 0.8), (0.8, 2.2, 0.7, 2.1)]),
    "Falling Three Methods": (-1, [(0.0, 0.1, -1.7, -1.6), (-1.3, -0.8, -1.4, -0.9), (-1.0, -0.4, -1.1, -0.5),
                                   (-0.6, -0.5, -0.9, -0.8), (-0.8, -0.7, -2.2, -2.1)]),
    "Bearish Three Line Strike": (-1, [(0.0, 0.1, -1.1, -1.0), (-0.9, -0.8, -2.0, -1.9), (-1.8, -1.7, -2.9, -2.8),
                                       (-2.9, 0.3, -3.0, 0.2)]),
    "Bullish Three Line Strike": (1, [(0.0, 1.1, -0.1, 1.0), (0.9, 2.0, 0.8, 1.9), (1.8, 2.9, 1.7, 2.8),
                                      (2.9, 3.0, -0.3, -0.2)]),
    "Advance Block": (1, [(0.0, 1.6, -0.1, 1.5), (0.8, 2.4, 0.7, 1.9), (1.4, 3.2, 1.3, 2.2)]),
    "Bullish Stick Sandwich": (-1, [(0.4, 0.5, -0.7, -0.6), (-0.6, 0.9, -0.7, 0.8), (0.6, 0.7, -0.7, -0.6)]),
    "Bearish Stick Sandwich": (1, [(-0.4, 0.7, -0.5, 0.6), (0.6, 0.7, -0.9, -0.8), (-0.6, 0.7, -0.7, 0.6)]),
    "Bearish Hikkake": (0, [(-0.5, 1.5, -1.0, 1.2), (0.2, 1.0, -0.4, 0.5), (0.5, 1.4, -0.3, 0.9), (0.9, 1.0, -0.9, -0.8)]),
    "Bullish Hikkake": (0, [(0.5, 1.0, -1.5, -1.2), (-0.2, 0.4, -1.0, -0.5), (-0.5, 0.3, -1.4, -0.9), (-0.9, 0.8, -1.0, 0.8)]),
}

SHOW_LEAD = 3          # how many of the candles before the pattern are drawn


def lead_in(trend, n=12, start=100.0, step=1.0):
    """Candles that lead into the pattern: a fall (-1), a rise (+1) or a sideways drift (0). Returns rows and the last close."""
    rows, p = [], start
    for k in range(n):
        d = trend if trend else (1 if k % 2 == 0 else -1) * 0.25
        o, c = p, p + d * step
        rows.append((o, max(o, c) + 0.25, min(o, c) - 0.25, c))
        p = c
    return rows, p


def warm_up(n=60, start=100.0):
    """Quiet sideways candles so the detector has history (the same shape every time)."""
    rows, p = [], start
    for k in range(n):
        d = (1 if k % 2 == 0 else -1) * 0.4
        o, c = p, p + d
        rows.append((o, max(o, c) + 0.5, min(o, c) - 0.5, c))
        p = c
    return rows, p


def candle_rows(name):
    """(all rows for the detector, index of the pattern's last candle, the rows to draw) or None."""
    spec = CANDLES.get(name)
    if not spec:
        return None
    trend, pat = spec
    rows, p = warm_up()
    lead, p = lead_in(trend, start=p)
    rows += lead
    base = p
    pr = [(base + o, base + h, base + l, base + c) for o, h, l, c in pat]
    rows += pr
    draw = lead[-SHOW_LEAD:] + pr
    return rows, len(rows) - 1, draw


# ------------------------------------------------------------------------------------------------ drawing
W, H = 220, 130


def _svg(label, body):
    return (f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{escape(label)}" xmlns="http://www.w3.org/2000/svg">'
            f'<title>{escape(label)}</title>{body}</svg>')


def draw_candles(rows, label, hi_from=None):
    lo = min(r[2] for r in rows)
    hi = max(r[1] for r in rows)
    pad = (hi - lo) * 0.12 or 1.0
    lo, hi = lo - pad, hi + pad

    def y(v):
        return round(8 + (hi - v) / (hi - lo) * (H - 16), 1)
    n = len(rows)
    slot = (W - 20) / n
    bw = min(26.0, slot * 0.5)
    out = []
    for k, (o, h, l, c) in enumerate(rows):
        x = round(10 + slot * (k + 0.5), 1)
        cls = "up" if c >= o else "down"
        top, bot = y(max(o, c)), y(min(o, c))
        out.append(f'<line class="{cls}" x1="{x}" y1="{y(h)}" x2="{x}" y2="{y(l)}" stroke-width="2"/>')
        out.append(f'<rect class="{cls}" x="{round(x - bw / 2, 1)}" y="{top}" width="{round(bw, 1)}" height="{max(1.5, round(bot - top, 1))}"/>')
    return _svg(label, "".join(out))


def candle_image(name):
    r = candle_rows(name)
    if not r:
        return ""
    return draw_candles(r[2], name)


# ------------------------------------------------------------------------------------------------ chart shapes and indicators
def _scale(pts, pad=14):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    dx, dy = (x1 - x0) or 1, (y1 - y0) or 1
    return [(round(pad + (x - x0) / dx * (W - 2 * pad), 1), round(pad + (y1 - y) / dy * (H - 2 * pad), 1)) for x, y in pts]


def _poly(pts, cls="line"):
    return f'<polyline class="{cls}" fill="none" stroke-width="2.5" stroke-linejoin="round" points="' + " ".join(f"{x},{y}" for x, y in pts) + '"/>'


def _seg(a, b, cls="mute", dash=True):
    return f'<line class="{cls}" x1="{a[0]}" y1="{a[1]}" x2="{b[0]}" y2="{b[1]}" stroke-width="1.5"' + (' stroke-dasharray="4 4"' if dash else '') + '/>'


def _txt(p, s, anchor="middle"):
    return f'<text class="txt" x="{p[0]}" y="{p[1]}" font-size="11" text-anchor="{anchor}">{escape(s)}</text>'


def _map(box, xr, yr):
    """A function from data (x, y) to picture coordinates inside box = (left, top, right, bottom)."""
    l, t, r, b = box

    def f(x, y):
        return (round(l + (x - xr[0]) / (xr[1] - xr[0]) * (r - l), 1), round(b - (y - yr[0]) / (yr[1] - yr[0]) * (b - t), 1))
    return f


FULL = (8, 8, W - 8, H - 8)


def _line_pts(f, pts, cls="line"):
    return _poly([f(x, y) for x, y in pts], cls)


def _labels(f, named, dy=-7):
    return "".join(_txt((f(x, y)[0], f(x, y)[1] + (dy if up else 14)), n) for n, x, y, up in named)


# ----- chart shapes ----------------------------------------------------------------------------------------------
def _asc_tri(name):
    down = name.endswith("(down)")
    f = _map(FULL, (0, 10), (0, 13))
    lo = lambda x: 2 + 0.7 * x                                   # the rising lower line
    pts = [(0, 2), (1, 10), (2.5, lo(2.5)), (4, 10), (5.5, lo(5.5)), (7, 10), (8.2, lo(8.2))]
    pts.append((9.6, 4.3) if down else (9.6, 12.4))
    body = _seg(f(0, 10), f(10, 10)) + _seg(f(0, lo(0)), f(10, lo(10))) + _line_pts(f, pts)
    body += _txt(f(9.4, 3.2 if down else 13.0), "close below" if down else "close above", "end")
    return _svg(name, body)


def _flag(name):
    f = _map(FULL, (0, 10), (0, 13))
    pts = [(0, 12), (3, 3.5), (4.2, 6.0), (4.9, 4.6), (6.2, 7.2), (6.9, 5.9), (7.8, 8.0), (9.6, 2.5)]
    body = _seg(f(3.6, 4.6), f(8.2, 8.6)) + _seg(f(3.0, 3.5), f(7.6, 7.5)) + _line_pts(f, pts)
    body += _txt(f(1.2, 12.6), "sharp fall") + _txt(f(6.0, 10.2), "tilted box")
    return _svg(name, body)


def _pennant(name):
    f = _map(FULL, (0, 10), (0, 13))
    pts = [(0, 12), (3, 3.5), (4, 8.0), (5, 4.8), (5.9, 7.2), (6.6, 5.6), (7.2, 6.7), (9.6, 2.5)]
    body = _seg(f(4, 8.0), f(7.6, 6.2)) + _seg(f(3, 3.5), f(7.6, 6.0)) + _line_pts(f, pts)
    body += _txt(f(1.2, 12.6), "sharp fall") + _txt(f(5.8, 10.0), "small triangle")
    return _svg(name, body)


def _harmonic(name, pts, extra="", note=""):
    f = _map((22, 10, W - 14, H - 22), (0, 10), (-3.5, 17.5))
    labs = [(n, x, y, y >= 6) for n, x, y in pts]
    body = _line_pts(f, [(x, y) for _, x, y in pts]) + extra_lines(f, pts, extra) + _labels(f, labs)
    return body


def extra_lines(f, pts, kind):
    d = {n: (x, y) for n, x, y in pts}
    out = ""
    if kind == "xd":                       # a dashed line from X across to where D lands
        out += _seg(f(*d["X"]), f(d["D"][0] + 0.4, d["X"][1]))
    if kind == "xa":
        out += _seg(f(*d["A"]), f(d["D"][0] + 0.4, d["A"][1]))
    return out


def _bat(name):
    pts = [("X", 0, 10), ("A", 2, 0), ("B", 4, 5), ("C", 6, 1.91), ("D", 8, 8.86)]
    return _svg(name, _harmonic(name, pts, "xd"))


def _butterfly(name):
    pts = [("X", 0, 10), ("A", 2, 0), ("B", 4, 7.86), ("C", 6, 3.0), ("D", 8.5, 12.7)]
    return _svg(name, _harmonic(name, pts, "xd"))


def _crab(name):
    pts = [("X", 0, 10), ("A", 2, 0), ("B", 4, 5), ("C", 6, 1.91), ("D", 8.5, 16.18)]
    return _svg(name, _harmonic(name, pts, "xd"))


def _cypher(name):
    pts = [("X", 0, 10), ("A", 2, 0), ("B", 4, 5), ("C", 6, -2.72), ("D", 8.5, 7.28)]
    return _svg(name, _harmonic(name, pts, "xa"))


def _abcd(name):
    f = _map((22, 10, W - 14, H - 22), (0, 10), (0, 12))
    pts = [("A", 0.5, 1.0), ("B", 3.5, 7.0), ("C", 5.5, 3.3), ("D", 8.5, 9.3)]
    body = _line_pts(f, [(x, y) for _, x, y in pts]) + _labels(f, [(n, x, y, y > 5) for n, x, y in pts])
    body += _txt(f(8.2, 2.2), "leg 1 = leg 2", "middle")
    return _svg(name, body)


def _five_zero(name):
    f = _map((22, 10, W - 14, H - 22), (0, 10), (-3, 14))
    pts = [("0", 0, 4), ("X", 1, 10), ("A", 2.5, 5), ("B", 4, 12), ("C", 6, -0.6), ("D", 7.7, 5.7)]
    body = _seg(f(1, 10), f(5, 10)) + _line_pts(f, [(x, y) for _, x, y in pts]) + _labels(f, [(n, x, y, y > 5) for n, x, y in pts])
    body += _txt(f(8.6, 1.5), "then down", "middle")
    return _svg(name, body)


def _scene(label, rows, zones=(), notes=(), lines=(), dots=()):
    """Candles with shaded zones. zones: (first candle, last candle, low, high, class). notes: (candle, price, text).
    lines: (first candle, last candle, price) drawn dashed."""
    lo = min(r[2] for r in rows)
    hi = max(r[1] for r in rows)
    pad = (hi - lo) * 0.14 or 1.0
    lo, hi = lo - pad, hi + pad + ((hi - lo) * 0.22 if notes else 0)      # room above for the words

    def y(v):
        return round(8 + (hi - v) / (hi - lo) * (H - 16), 1)
    n = len(rows)
    slot = (W - 20) / n
    bw = min(24.0, slot * 0.5)

    def xs(k):
        return round(10 + slot * (k + 0.5), 1)
    out = []
    for k0, k1, a_, b_, cls in zones:
        x0, x1 = round(10 + slot * k0, 1), round(10 + slot * (k1 + 1), 1)
        out.append(f'<rect class="{cls}" x="{x0}" y="{y(b_)}" width="{round(x1 - x0, 1)}" height="{round(y(a_) - y(b_), 1)}"/>')
    for k0, k1, v in lines:
        out.append(f'<line class="mute" x1="{round(10 + slot * k0, 1)}" y1="{y(v)}" x2="{round(10 + slot * (k1 + 1), 1)}" y2="{y(v)}" stroke-width="1.5" stroke-dasharray="4 4"/>')
    for k, (o, h, l, c) in enumerate(rows):
        x = xs(k)
        cls = "up" if c >= o else "down"
        top, bot = y(max(o, c)), y(min(o, c))
        out.append(f'<line class="{cls}" x1="{x}" y1="{y(h)}" x2="{x}" y2="{y(l)}" stroke-width="2"/>')
        out.append(f'<rect class="{cls}" x="{round(x - bw / 2, 1)}" y="{top}" width="{round(bw, 1)}" height="{max(1.5, round(bot - top, 1))}"/>')
    for k, v in dots:
        out.append(f'<circle class="dot" cx="{xs(k)}" cy="{y(v)}" r="2.8"/>')
    for k, v, t in notes:
        half = len(t) * 3.3                                              # keep the words inside the picture
        out.append(_txt((min(max(xs(k), 10 + half), W - 10 - half), min(max(y(v), 16), H - 6)), t))
    return _svg(label, "".join(out))


ZA, ZB = "zone", "zoneb"          # the two shading colours (see app.css)


def _fvg(name):
    rows = [(12.0, 12.2, 10.5, 10.8), (10.6, 10.7, 7.0, 7.2), (7.3, 8.4, 6.6, 6.9)]
    notes = [(2, 9.45, "gap")]
    if "retest" in name:
        rows += [(7.0, 9.4, 6.9, 9.0)]
        notes = [(2, 11.9, "price back in the gap")]
    return _scene(name, rows, zones=[(0, len(rows) - 1, 8.4, 10.5, ZA)], notes=notes)


def _bpr(name):
    rows = [(6.5, 8.0, 6.3, 7.9), (7.9, 11.0, 7.8, 10.8), (10.7, 11.6, 10.0, 11.3),
            (11.2, 11.4, 10.8, 11.0), (10.7, 10.8, 8.2, 8.4), (8.5, 9.0, 8.0, 8.2)]
    zones = [(0, 5, 8.0, 10.0, ZA), (3, 5, 9.0, 10.8, ZB)]
    return _scene(name, rows, zones=zones, notes=[(2, 12.6, "two gaps overlap")])


def _breaker(name):
    rows = [(10.0, 10.2, 9.0, 9.2), (9.3, 12.0, 9.2, 11.8), (11.8, 12.6, 11.0, 11.2), (11.2, 11.3, 8.2, 8.4),
            (8.4, 8.8, 7.4, 7.6), (7.7, 9.1, 7.6, 8.9), (8.9, 9.3, 8.2, 8.5)]
    return _scene(name, rows, zones=[(0, 6, 9.0, 10.2, ZA)], notes=[(4, 6.4, "tests it from below")])


def _orderblock(name):
    rows = [(8.0, 8.6, 7.8, 8.4), (8.4, 9.4, 8.3, 9.2), (9.1, 9.2, 6.0, 6.2), (6.2, 6.8, 5.6, 6.4),
            (6.4, 8.0, 6.3, 7.9), (7.9, 8.7, 7.8, 8.5), (8.4, 8.5, 7.5, 7.7)]
    return _scene(name, rows, zones=[(1, 6, 8.3, 9.4, ZA)], notes=[(3, 10.2, "last up candle")])


def _rejblock(name):
    rows = [(8.0, 9.0, 7.8, 8.8), (9.0, 12.0, 8.8, 9.4), (9.3, 9.5, 7.8, 8.0), (8.0, 8.4, 6.8, 7.0),
            (7.1, 9.8, 7.0, 9.6), (9.6, 10.6, 8.7, 9.0)]
    return _scene(name, rows, zones=[(1, 5, 9.4, 12.0, ZA)], notes=[(2, 12.8, "long upper wick")])


def _gartley(name):
    pts = [("X", 0, 10), ("A", 2, 0), ("B", 4, 6.18), ("C", 6, 2.36), ("D", 8, 7.86)]
    return _svg(name, _harmonic(name, pts, "xd"))


def _drives(name):
    f = _map((22, 10, W - 14, H - 22), (0, 10), (-1, 15))
    pts = [(0, 0), (2, 10), (3.5, 3.8), (5, 11.7), (6.5, 6.8), (8, 13.0)]
    body = _line_pts(f, pts)
    for n, x, y in (("1", 2, 10), ("2", 5, 11.7), ("3", 8, 13.0)):
        body += _txt((f(x, y)[0], f(x, y)[1] - 7), n)
    return _svg(name, body)


def _bos(name):
    up = "Bullish" in name
    f = _map(FULL, (0, 10), (0, 12))
    pts = [(0, 1), (1.5, 5), (3, 2.5), (4.5, 7), (6, 4.5), (8.2, 8.6)] if up else [(0, 11), (1.5, 7), (3, 9.5), (4.5, 5), (6, 7.5), (8.2, 3.4)]
    lvl = 7 if up else 5
    body = _seg(f(4.5, lvl), f(9, lvl)) + _line_pts(f, pts)
    body += _txt(f(9.4, lvl + (0.9 if up else -1.6)), "break", "end")
    return _svg(name, body)


def _retest(name):
    up = name.endswith("(up)")
    f = _map(FULL, (0, 10), (0, 12))
    pts = [(0, 3), (2, 5), (3.5, 8.5), (5.5, 6.3), (8, 10.0)] if up else [(0, 9), (2, 7), (3.5, 3.5), (5.5, 5.7), (8, 2.0)]
    body = _seg(f(0, 6), f(9, 6)) + _line_pts(f, pts)
    body += _txt(f(5.5, 4.6 if up else 7.4), "retest")
    return _svg(name, body)


def _broadening(name):
    f = _map(FULL, (0, 10), (3, 11.5))
    pts = [(0, 8), (1, 6), (2, 8), (3, 5), (4, 9), (5, 4), (6.5, 7), (7.8, 10.2)]
    body = _seg(f(1.5, 7.5), f(5, 9.5)) + _seg(f(1, 6), f(5, 4)) + _line_pts(f, pts)
    body += _txt(f(8.0, 10.9), "close above", "middle")
    return _svg(name, body)


def _mir(rows, c=14.0):
    """The same candles upside down (a bullish picture from a bearish one)."""
    return [(c - o, c - l, c - h, c - cl) for o, h, l, cl in rows]


def _mitigation(name):
    bull = name.startswith("Bullish")
    rows = [(6.0, 7.0, 5.8, 6.8), (6.8, 8.2, 6.7, 8.0), (8.0, 9.4, 7.9, 9.2), (9.2, 9.3, 7.4, 7.6),
            (7.6, 8.8, 7.5, 8.5), (8.5, 8.6, 5.6, 5.8), (5.8, 6.4, 5.3, 6.2), (6.2, 8.2, 6.1, 8.0), (8.0, 8.4, 6.9, 7.1)]
    zone = (4, 8, 7.5, 8.8, ZA)
    if bull:
        rows = _mir(rows)
        zone = (4, 8, 14 - 8.8, 14 - 7.5, ZA)
        return _scene(name, rows, zones=[zone], notes=[(5, 9.6, "last higher low")])
    return _scene(name, rows, zones=[zone], notes=[(5, 10.4, "last lower high")])


def _broadening_top(name):
    f = _map(FULL, (0, 10), (-1.5, 10.5))
    pts = [(0, 3), (1, 6), (2, 4.5), (3, 7.5), (4, 3), (5, 9), (6.2, 1.5), (7.8, 0.2)]
    body = _seg(f(1, 6), f(5, 9)) + _seg(f(2, 4.5), f(6.2, 1.5)) + _line_pts(f, pts)
    body += _txt(f(9.9, 3.2), "close below", "end")
    return _svg(name, body)


def _bull_flag(name):
    f = _map(FULL, (0, 10), (0, 13))
    pts = [(0, 1), (3, 9.5), (4.2, 7.0), (4.9, 8.4), (6.2, 5.8), (6.9, 7.1), (7.8, 5.0), (9.6, 10.5)]
    body = _seg(f(3.6, 8.4), f(8.2, 4.4)) + _seg(f(3.0, 9.5), f(7.6, 5.5)) + _line_pts(f, pts)
    body += _txt(f(1.4, 1.2), "sharp rise", "start") + _txt(f(6.0, 2.6), "tilted box")
    return _svg(name, body)


def _bull_pennant(name):
    f = _map(FULL, (0, 10), (0, 13))
    pts = [(0, 1), (3, 9.5), (4, 5.0), (5, 8.2), (5.9, 5.8), (6.6, 7.4), (7.2, 6.3), (9.6, 10.5)]
    body = _seg(f(4, 5.0), f(7.6, 6.8)) + _seg(f(3, 9.5), f(7.6, 7.0)) + _line_pts(f, pts)
    body += _txt(f(1.4, 1.2), "sharp rise", "start") + _txt(f(5.8, 2.6), "small triangle")
    return _svg(name, body)


def _bull_abcd(name):
    f = _map((22, 10, W - 14, H - 22), (0, 10), (0, 12))
    pts = [("A", 0.5, 11.0, True), ("B", 3.5, 5.0, False), ("C", 5.5, 8.7, True), ("D", 8.5, 2.7, False)]
    body = _line_pts(f, [(x, y) for _, x, y, _u in pts]) + _labels(f, [(n, x, y, u) for n, x, y, u in pts])
    body += _txt(f(8.2, 10.4), "leg 1 = leg 2", "middle")
    return _svg(name, body)


def _bull_five_zero(name):
    f = _map((22, 10, W - 14, H - 22), (0, 10), (-3, 14))
    pts = [("0", 0, 7, True), ("X", 1, 1, False), ("A", 2.5, 6, True), ("B", 4, -1, False), ("C", 6, 11.6, True), ("D", 7.7, 5.3, False)]
    body = _seg(f(1, 1), f(5, 1)) + _line_pts(f, [(x, y) for _, x, y, _u in pts]) + _labels(f, [(n, x, y, u) for n, x, y, u in pts])
    body += _txt(f(8.6, 9.5), "then up", "middle")
    return _svg(name, body)


def _harm_up(name, pts, extra):
    f = _map((22, 10, W - 14, H - 22), (0, 10), (-7.5, 16.5))
    ys = [p[2] for p in pts]
    labs = []
    for i, (n, x, y) in enumerate(pts):
        nb = [ys[j] for j in (i - 1, i + 1) if 0 <= j < len(ys)]
        labs.append((n, x, y, all(y >= v for v in nb)))
    return _svg(name, _line_pts(f, [(x, y) for _, x, y in pts]) + extra_lines(f, pts, extra) + _labels(f, labs))


def _bull_bat(name):
    return _harm_up(name, [("X", 0, 0), ("A", 2, 10), ("B", 4, 5), ("C", 6, 8.09), ("D", 8, 1.14)], "xd")


def _bull_butterfly(name):
    return _harm_up(name, [("X", 0, 0), ("A", 2, 10), ("B", 4, 2.14), ("C", 6, 7.0), ("D", 8.5, -2.7)], "xd")


def _bull_crab(name):
    return _harm_up(name, [("X", 0, 0), ("A", 2, 10), ("B", 4, 5), ("C", 6, 8.09), ("D", 8.5, -6.18)], "xd")


def _bull_cypher(name):
    return _harm_up(name, [("X", 0, 0), ("A", 2, 10), ("B", 4, 5), ("C", 6, 12.72), ("D", 8.5, 2.72)], "xa")


def _bull_gartley(name):
    return _harm_up(name, [("X", 0, 0), ("A", 2, 10), ("B", 4, 3.82), ("C", 6, 7.64), ("D", 8, 2.14)], "xd")


def _bull_bpr(name):
    rows = _mir([(6.5, 8.0, 6.3, 7.9), (7.9, 11.0, 7.8, 10.8), (10.7, 11.6, 10.0, 11.3),
                 (11.2, 11.4, 10.8, 11.0), (10.7, 10.8, 8.2, 8.4), (8.5, 9.0, 8.0, 8.2)])
    zones = [(0, 5, 4.0, 6.0, ZA), (3, 5, 3.2, 5.0, ZB)]
    return _scene(name, rows, zones=zones, notes=[(2, 9.6, "two gaps overlap")])


def _bull_breaker(name):
    rows = _mir([(10.0, 10.2, 9.0, 9.2), (9.3, 12.0, 9.2, 11.8), (11.8, 12.6, 11.0, 11.2), (11.2, 11.3, 8.2, 8.4),
                 (8.4, 8.8, 7.4, 7.6), (7.7, 9.1, 7.6, 8.9), (8.9, 9.3, 8.2, 8.5)])
    return _scene(name, rows, zones=[(0, 6, 14 - 10.2, 14 - 9.0, ZA)], notes=[(4, 9.2, "tests it from above")])


def _bull_fvg(name):
    rows = _mir([(12.0, 12.2, 10.5, 10.8), (10.6, 10.7, 7.0, 7.2), (7.3, 8.4, 6.6, 6.9)])
    notes = [(2, 4.55, "gap")]
    if "retest" in name:
        rows += _mir([(7.0, 9.4, 6.9, 9.0)])
        notes = [(2, 8.4, "price back in the gap")]
    return _scene(name, rows, zones=[(0, len(rows) - 1, 3.5, 5.6, ZA)], notes=notes)


SHAPES = {
    "Ascending Triangle Breakout (down)": _asc_tri,
    "Ascending Triangle Breakout (up)": _asc_tri,
    "Bear Flag Breakout": _flag,
    "Bear Pennant Breakout": _pennant,
    "Bearish 5-0": _five_zero,
    "Bearish ABCD": _abcd,
    "Bearish Bat": _bat,
    "Bearish Butterfly": _butterfly,
    "Bearish Crab": _crab,
    "Bearish Cypher": _cypher,
    "Bearish BPR formed": _bpr,
    "Bearish Breaker Block retest": _breaker,
    "Bearish FVG formed": _fvg,
    "Bearish FVG retest": _fvg,
    "Bearish Gartley": _gartley,
    "Bearish Order Block retest": _orderblock,
    "Bearish Rejection Block retest": _rejblock,
    "Bearish Three Drives": _drives,
    "BOS Bearish": _bos,
    "BOS Bullish": _bos,
    "Break & Retest (down)": _retest,
    "Break & Retest (up)": _retest,
    "Broadening Bottom Breakout (up)": _broadening,
    "Bearish Mitigation Block retest": _mitigation,
    "Bullish Mitigation Block retest": _mitigation,
    "Broadening Top Breakout (down)": _broadening_top,
    "Bull Flag Breakout": _bull_flag,
    "Bull Pennant Breakout": _bull_pennant,
    "Bullish 5-0": _bull_five_zero,
    "Bullish ABCD": _bull_abcd,
    "Bullish Bat": _bull_bat,
    "Bullish BPR formed": _bull_bpr,
    "Bullish Breaker Block retest": _bull_breaker,
    "Bullish Butterfly": _bull_butterfly,
    "Bullish Crab": _bull_crab,
    "Bullish Cypher": _bull_cypher,
    "Bullish FVG formed": _bull_fvg,
    "Bullish FVG retest": _bull_fvg,
    "Bullish Gartley": _bull_gartley,
}


# ----- indicator pictures: price on top, the indicator under it ----------------------------------------------------
TOP = (8, 6, W - 8, 56)
BOT = (8, 68, W - 8, H - 6)


def _adx(name):
    fp, fi = _map(TOP, (0, 10), (0, 10)), _map(BOT, (0, 10), (0, 42))
    price = [(0, 5), (1.5, 5.4), (3, 5.0), (4.5, 5.6), (5.5, 6.3), (7, 7.6), (8.5, 8.6), (10, 9.6)]
    adx = [(0, 12), (1.5, 14), (3, 16), (4.5, 20), (5.5, 27), (7, 33), (8.5, 37), (10, 40)]
    body = _line_pts(fp, price) + _seg(fi(0, 25), fi(10, 25)) + _line_pts(fi, adx)
    body += _txt((10, 14), "price", "start") + _txt((W - 10, H - 10), "ADX", "end") + _txt(fi(0.1, 28.0), "25", "start")
    body += _txt(fi(3.3, 37.0), "crosses above 25", "start")
    return _svg(name, body)


def _vwap(name):
    kind = name
    fp = _map((8, 6, W - 8, H - 20), (0, 10), (0, 10))
    if "Bounce" in kind:        # from the swing low: price dips onto the rising VWAP and closes back above
        price = [(0, 1.0), (1.5, 3.2), (3, 2.6), (4.5, 5.0), (6, 4.0), (6.8, 4.2), (8.5, 7.0)]
        vw = [(0, 1.0), (2, 2.1), (4, 3.2), (6, 4.0), (8.5, 5.3)]
        note, nx, ny = "bounce", 6.4, 2.0
    elif "Break (down)" in kind:    # price closes below the VWAP counted from the swing low
        price = [(0, 1.0), (1.5, 3.4), (3, 3.0), (4.5, 5.0), (6, 3.8), (7.5, 2.4), (8.7, 1.9)]
        vw = [(0, 1.0), (2, 2.2), (4, 3.3), (6, 4.3), (8.7, 5.2)]
        note, nx, ny = "closes below", 7.6, 0.6
    elif "Break (up)" in kind:      # price closes above the VWAP counted from the swing high
        price = [(0, 9.0), (1.5, 6.6), (3, 7.2), (4.5, 5.0), (6, 6.2), (7.5, 7.8), (8.7, 8.4)]
        vw = [(0, 9.0), (2, 7.9), (4, 6.8), (6, 5.9), (8.7, 5.2)]
        note, nx, ny = "closes above", 6.4, 9.6
    else:                           # rejection: price rises to the falling VWAP and is pushed back
        price = [(0, 9.0), (1.5, 6.6), (3, 7.2), (4.5, 5.0), (6, 6.4), (7.2, 6.5), (8.7, 4.4)]
        vw = [(0, 9.0), (2, 7.9), (4, 6.8), (6, 6.0), (8.7, 5.2)]
        note, nx, ny = "pushed back", 5.6, 8.2
    body = _line_pts(fp, vw, "mute") + _line_pts(fp, price) + _txt(fp(nx, ny), note)
    body += _txt((W / 2, H - 4), "grey line = VWAP")
    return _svg(name, body)


def _ao(name):
    up = "above" in name
    f = _map(FULL, (0, 11), (-3, 3))
    vals = [-2.4, -2.0, -1.5, -1.0, -0.5, 0.4, 1.0, 1.7, 2.1, 2.3] if up else [2.4, 2.0, 1.5, 1.0, 0.5, -0.4, -1.0, -1.7, -2.1, -2.3]
    out = _seg(f(0, 0), f(11, 0), "mute", False)
    for k, v in enumerate(vals):
        x0, y0 = f(k + 0.15, max(v, 0))
        x1, y1 = f(k + 0.85, min(v, 0))
        cls = "up" if v >= 0 else "down"
        out += f'<rect class="{cls}" x="{x0}" y="{y0}" width="{round(x1 - x0, 1)}" height="{round(y1 - y0, 1)}"/>'
    out += _txt(f(5.5, 2.9 if not up else -2.9), "crosses zero")
    return _svg(name, out)


def _div(name):
    hidden = "Hidden" in name
    fp, fi = _map(TOP, (0, 10), (0, 10)), _map(BOT, (0, 10), (0, 10))
    if hidden:       # price: lower high; indicator: higher high
        price = [(0, 2), (2.5, 9), (5, 4), (7.5, 7), (10, 3)]
        ind = [(0, 2), (2.5, 6), (5, 3), (7.5, 8), (10, 3)]
        p_hi, i_hi = ((2.5, 9), (7.5, 7)), ((2.5, 6), (7.5, 8))
    else:            # price: higher high; indicator: lower high
        price = [(0, 2), (2.5, 6), (5, 3), (7.5, 9), (10, 5)]
        ind = [(0, 2), (2.5, 8), (5, 3), (7.5, 5), (10, 3)]
        p_hi, i_hi = ((2.5, 6), (7.5, 9)), ((2.5, 8), (7.5, 5))
    body = _line_pts(fp, price) + _seg(fp(*p_hi[0]), fp(*p_hi[1])) + _line_pts(fi, ind) + _seg(fi(*i_hi[0]), fi(*i_hi[1]))
    body += _txt((10, 12), "price", "start") + _txt((10, 86), "indicator", "start")
    return _svg(name, body)


def _bb(name):
    down = "(down)" in name
    fp = _map(FULL, (0, 8), (2.5, 7.5))
    price = [(0, 5.8), (1, 4.5), (2, 5.6), (3, 4.8), (4, 5.3), (5, 4.9), (6, 5.2), (7, 5.8), (8, 6.9)]
    upper = [(0, 7), (1, 6.7), (2, 6.3), (3, 5.9), (4, 5.6), (5, 5.5), (6, 5.5), (7, 5.8), (8, 6.2)]
    lower = [(x, 10 - y) for x, y in upper]
    if down:
        price = [(x, 10 - y) for x, y in price]
    body = _line_pts(fp, upper, "mute") + _line_pts(fp, lower, "mute") + _line_pts(fp, price)
    body += _txt(fp(2.4, 7.15 if not down else 2.85), "bands tight", "middle")
    body += _txt(fp(7.9, 7.3 if not down else 2.7), "closes outside", "end")
    return _svg(name, body)


def _bulldiv(name):
    hidden = "Hidden" in name
    fp, fi = _map(TOP, (0, 10), (0, 10)), _map(BOT, (0, 10), (0, 10))
    if hidden:       # price: higher low; indicator: lower low
        price = [(0, 8), (2.5, 2), (5, 7), (7.5, 4), (10, 9)]
        ind = [(0, 8), (2.5, 5), (5, 8), (7.5, 2), (10, 8)]
        p_lo, i_lo = ((2.5, 2), (7.5, 4)), ((2.5, 5), (7.5, 2))
    else:            # price: lower low; indicator: higher low
        price = [(0, 8), (2.5, 4), (5, 7), (7.5, 1), (10, 6)]
        ind = [(0, 8), (2.5, 2), (5, 7), (7.5, 5), (10, 8)]
        p_lo, i_lo = ((2.5, 4), (7.5, 1)), ((2.5, 2), (7.5, 5))
    body = _line_pts(fp, price) + _seg(fp(*p_lo[0]), fp(*p_lo[1])) + _line_pts(fi, ind) + _seg(fi(*i_lo[0]), fi(*i_lo[1]))
    body += _txt((10, 12), "price", "start") + _txt((W - 10, H - 10), "indicator", "end")
    return _svg(name, body)


def _cross(name):
    golden = name.startswith("Golden")
    f = _map(FULL, (0, 10), (1.5, 9))
    slow = [(0, 5.0), (3, 4.9), (6, 4.8), (10, 4.5)] if golden else [(0, 5.0), (3, 5.2), (6, 5.2), (10, 4.5)]
    fast = [(0, 2.5), (3, 3.2), (5.5, 4.6), (7, 6.0), (10, 7.8)] if golden else [(0, 7.5), (3, 7.0), (5.5, 5.4), (7, 4.2), (10, 2.6)]
    body = _line_pts(f, slow, "mute") + _line_pts(f, fast)
    body += _txt(f(10, slow[-1][1] + (-0.9 if golden else 0.9)), "200", "end") + _txt(f(10, fast[-1][1] + (0.8 if golden else -0.8)), "50", "end")
    body += _txt(f(5.2, 7.8 if golden else 2.2), "cross", "middle")
    return _svg(name, body)


def _donchian(name):
    down = "(down)" in name
    f = _map(FULL, (0, 10), (0, 12))
    price = [(0, 4.5), (1.2, 6.5), (2.4, 5.0), (3.6, 6.8), (4.8, 5.4), (6.0, 6.6), (7.2, 5.8), (8.6, 8.6)]
    lvl = 7.0
    if down:
        price = [(x, 12 - y) for x, y in price]
        lvl = 5.0
    body = _seg(f(0, lvl), f(9.4, lvl)) + _line_pts(f, price)
    body += _txt(f(0.2, lvl + (0.9 if not down else -1.6)), "20-candle low" if down else "20-candle high", "start")
    body += _txt(f(9.6, 9.6 if not down else 2.2), "closes beyond", "end")
    return _svg(name, body)


def _ha(name):
    note = "Heikin Ashi candles"
    if "Bearish Flip" in name:
        rows = [(4.0, 5.2, 4.0, 5.0), (4.5, 6.2, 4.5, 6.0), (5.2, 7.2, 5.2, 7.0), (6.1, 7.1, 5.0, 5.4)]
    elif "Bullish Flip" in name:
        rows = [(8.0, 8.0, 6.8, 7.0), (7.5, 7.5, 5.8, 6.0), (6.8, 6.8, 4.8, 5.0), (5.9, 7.0, 4.9, 6.6)]
    elif "Indecision after downtrend" in name:
        rows = [(8.0, 8.0, 6.8, 6.9), (7.4, 7.4, 6.0, 6.1), (6.8, 6.8, 5.2, 5.3), (5.6, 6.3, 4.8, 5.5), (5.55, 6.2, 4.9, 5.7), (5.6, 6.3, 4.8, 5.5)]
    elif "Indecision after uptrend" in name:
        rows = [(4.0, 5.2, 4.0, 5.1), (4.6, 6.0, 4.6, 5.9), (5.2, 6.8, 5.2, 6.7), (6.4, 7.2, 5.7, 6.5), (6.45, 7.1, 5.8, 6.3), (6.4, 7.2, 5.7, 6.5)]
    elif "Strong Downtrend" in name:
        rows = [(8.4, 8.6, 7.4, 7.6), (8.0, 8.0, 6.6, 6.8), (7.4, 7.4, 5.6, 5.8), (6.6, 6.6, 4.6, 4.8)]
    else:
        rows = [(4.0, 4.6, 3.8, 4.4), (4.2, 5.2, 4.2, 5.0), (4.6, 6.2, 4.6, 6.0), (5.4, 7.2, 5.4, 7.0)]
    return _scene(name, rows, notes=[(len(rows) / 2 - 0.5, max(r[1] for r in rows) + 0.9, note)])


def _at(line, x):
    for (x0, y0), (x1, y1) in zip(line, line[1:]):
        if x0 <= x <= x1:
            return y0 + (y1 - y0) * ((x - x0) / (x1 - x0) if x1 != x0 else 0)
    return line[-1][1]


def _meet(a, b):
    """Where two lines first cross (x, y), or None. They may have different x values."""
    lo, hi = max(a[0][0], b[0][0]), min(a[-1][0], b[-1][0])
    steps = [lo + (hi - lo) * i / 200 for i in range(201)]
    prev = None
    for x in steps:
        d = _at(a, x) - _at(b, x)
        if prev is not None and prev[1] * d < 0:
            t = prev[1] / (prev[1] - d)
            xm = prev[0] + (x - prev[0]) * t
            return xm, _at(a, xm)
        if d != 0:
            prev = (x, d)
    return None


def _ring(p):
    return f'<circle class="line" fill="none" stroke-width="2" cx="{p[0]}" cy="{p[1]}" r="5"/>'


def _area(f, upper, lower):
    pts = [f(x, y) for x, y in upper] + [f(x, y) for x, y in reversed(lower)]
    return '<polygon class="zone" points="' + " ".join(f"{x},{y}" for x, y in pts) + '"/>'


def _cloud(name):
    down = "(down)" in name
    f = _map(FULL, (0, 10), (0, 11))
    up_, lo_ = [(0, 6.0), (10, 5.6)], [(0, 4.4), (10, 4.0)]
    price = [(0, 8.0), (2, 7.5), (4, 6.5), (5.5, 5.4), (7, 4.4), (8.5, 3.0), (10, 2.2)] if down else [(0, 2.0), (2, 2.5), (4, 3.5), (5.5, 4.6), (7, 6.6), (8.5, 7.8), (10, 8.6)]
    body = _area(f, up_, lo_) + _line_pts(f, price)
    body += _txt(f(0.2, 5.0), "cloud", "start")
    body += _txt(f(9.9, 1.0 if down else 10.1), "closes below the cloud" if down else "closes above the cloud", "end")
    return _svg(name, body)


def _tk(name):
    bear = "bearish" in name
    f = _map((8, 8, W - 8, H - 8), (0, 10), (0, 10))
    slow = [(0, 5.0), (4, 5.2), (10, 4.2)]
    fast = [(0, 7.5), (3, 6.8), (5.5, 5.1), (7, 4.0), (10, 2.5)]
    if not bear:
        slow = [(x, 10 - y) for x, y in slow]
        fast = [(x, 10 - y) for x, y in fast]
    cp = _meet(fast, slow)
    body = _line_pts(f, slow, "mute") + _line_pts(f, fast)
    if cp:
        body += _ring(f(*cp))
    body += _txt((10, 14), "blue = fast (Tenkan)", "start") + _txt((W - 10, H - 6), "grey = slow (Kijun)", "end")
    return _svg(name, body)


def _lowband(name):
    f = _map(FULL, (0, 10), (0.5, 10))
    price = [(0, 6.5), (1.5, 7.2), (3, 5.8), (4.6, 4.2), (6, 2.6), (7, 3.8), (8.5, 5.0), (10, 5.8)]
    body = _seg(f(0, 3.0), f(10, 3.0)) + _seg(f(0, 8.6), f(10, 8.6)) + _line_pts(f, price)
    body += _txt(f(0.2, 2.1), "lower band", "start") + _txt(f(9.9, 1.2), "touch, then back inside", "end")
    return _svg(name, body)


MACD_DATA = {
    "above": ([1.0, 2.0, 2.6, 2.2, 1.4, 0.7], [0.5, 1.4, 2.2, 2.4, 1.9, 1.4]),
    "below": ([-2.8, -2.0, -1.2, -1.4, -2.2, -2.8], [-3.0, -2.5, -1.8, -1.5, -1.6, -2.0]),
}


def _macd_cross(name):
    bull = "Bullish" in name
    zone = "above" if "above" in name else "below"
    # bearish above zero / bullish below zero are the same picture upside down, and so are the other two
    key = ("below" if zone == "above" else "above") if bull else zone
    m, s = MACD_DATA[key]
    if bull:
        m, s = [-v for v in m], [-v for v in s]
    xs = [0, 2, 4, 6, 8, 10]
    f = _map((22, 8, W - 8, H - 18), (0, 10), (-4.2, 4.2))
    ml, sl = list(zip(xs, m)), list(zip(xs, s))
    cp = _meet(ml, sl)
    body = _seg(f(0, 0), f(10, 0), "mute", False) + _line_pts(f, sl, "mute") + _line_pts(f, ml)
    if cp:
        body += _ring(f(*cp))
    body += _txt((14, f(0, 0)[1] + 4), "0") + _txt((W / 2, H - 4), "blue = MACD, grey = signal")
    return _svg(name, body)


def _macd_zero(name):
    up = "above" in name
    vals = [-2.2, -1.8, -1.2, -0.5, 0.4, 1.1, 1.7, 2.0, 2.2]
    if not up:
        vals = [-v for v in vals]
    pts = [(i, v) for i, v in enumerate(vals)]
    f = _map((22, 8, W - 8, H - 18), (0, 8), (-3.0, 3.0))
    zero = [(0, 0), (8, 0)]
    cp = _meet(pts, zero)
    body = _seg(f(0, 0), f(8, 0), "mute", False) + _line_pts(f, pts)
    if cp:
        body += _ring(f(*cp))
    body += _txt((14, f(0, 0)[1] + 4), "0") + _txt((W / 2, H - 4), "blue line = MACD")
    return _svg(name, body)


def _sar(name):
    down = "Down" in name
    rows = [(5.0, 5.8, 4.9, 5.6), (5.6, 6.6, 5.5, 6.4), (6.4, 7.4, 6.3, 7.2), (7.2, 8.2, 7.1, 8.0),
            (8.0, 8.1, 6.8, 7.0), (7.0, 7.1, 5.8, 6.0), (6.0, 6.1, 4.9, 5.0)]
    dots = [(0, 4.3), (1, 4.5), (2, 5.0), (3, 5.8), (4, 8.5), (5, 8.3), (6, 7.9)]
    if down:
        return _scene(name, rows, dots=dots, notes=[(4.5, 9.4, "dots move above")])
    rows = _mir(rows, 13.0)
    dots = [(k, 13.0 - v) for k, v in dots]
    return _scene(name, rows, dots=dots, notes=[(4.5, 9.5, "dots move below")])


def _poc(name):
    down = "(down)" in name
    f = _map(FULL, (0, 10), (0, 10))
    body = ""
    widths = [0.5, 0.9, 1.4, 2.1, 3.0, 2.1, 1.4, 0.9, 0.5]
    for i, wd in enumerate(widths):
        x0, y0 = f(0, 0.8 + i * 0.95 + 0.85)
        x1, y1 = f(wd * 0.8, 0.8 + i * 0.95)
        body += f'<rect class="zone" x="{x0}" y="{y0}" width="{round(x1 - x0, 1)}" height="{round(y1 - y0, 1)}"/>'
    poc = 0.8 + 4 * 0.95 + 0.42
    price = [(3, 7.5), (4.2, 6.6), (5.4, 5.7), (6.6, 4.4), (8.2, 3.2), (10, 2.6)]
    if not down:
        price = [(x, 2 * poc - y) for x, y in price]
    body += _seg(f(0, poc), f(10, poc)) + _line_pts(f, price)
    body += _txt(f(9.9, poc + (0.7 if down else -1.2)), "POC", "end")
    body += _txt(f(0.1, 9.6), "volume by price", "start")
    body += _txt(f(9.9, 1.0 if down else 9.2), "closes below POC" if down else "closes above POC", "end")
    return _svg(name, body)


def _rsi(name):
    fp, fi = _map(TOP, (0, 10), (0, 10)), _map(BOT, (0, 10), (30, 90))
    price = [(0, 3), (2, 5), (4, 7.5), (5.5, 8.6), (7, 7.7), (8.5, 6.8), (10, 6.2)]
    rsi = [(0, 48), (2, 58), (4, 68), (5.5, 78), (7, 72), (8.5, 62), (10, 57)]
    body = _line_pts(fp, price) + _seg(fi(0, 70), fi(10, 70)) + _line_pts(fi, rsi)
    body += _txt((10, 14), "price", "start") + _txt((W - 10, H - 10), "RSI", "end") + _txt(fi(0.1, 73), "70", "start")
    body += _txt(fi(9.9, 83), "falls back below 70", "end")
    return _svg(name, body)


INDICATORS = {
    "ADX crosses above 25 (trend starts)": _adx,
    "Anchored VWAP Bounce (from swing low)": _vwap,
    "Anchored VWAP Break (down)": _vwap,
    "Anchored VWAP Break (up)": _vwap,
    "Anchored VWAP Rejection (from swing high)": _vwap,
    "Awesome Oscillator crosses above zero": _ao,
    "Awesome Oscillator crosses below zero": _ao,
    "Bearish Divergence": _div,
    "Bearish Hidden Divergence": _div,
    "Bollinger Squeeze Breakout (down)": _bb,
    "Bollinger Squeeze Breakout (up)": _bb,
    "Bullish Divergence": _bulldiv,
    "Bullish Hidden Divergence": _bulldiv,
    "Death Cross (EMA 50/200)": _cross,
    "Donchian Breakout (down)": _donchian,
    "Donchian Breakout (up)": _donchian,
    "Golden Cross (EMA 50/200)": _cross,
    "HA Bearish Flip (3 green then red)": _ha,
    "HA Bullish Flip (3 red then green)": _ha,
    "HA Indecision after downtrend": _ha,
    "HA Indecision after uptrend": _ha,
    "HA Strong Downtrend (3 candles, no upper wick)": _ha,
    "HA Strong Uptrend (3 candles, no lower wick)": _ha,
    "Ichimoku Cloud Break (down)": _cloud,
    "Ichimoku Cloud Break (up)": _cloud,
    "Ichimoku TK Cross (bearish)": _tk,
    "Ichimoku TK Cross (bullish)": _tk,
    "Lower Bollinger Band Rejection": _lowband,
    "MACD Bearish Cross (above zero)": _macd_cross,
    "MACD Bearish Cross (below zero)": _macd_cross,
    "MACD Bullish Cross (above zero)": _macd_cross,
    "MACD Bullish Cross (below zero)": _macd_cross,
    "MACD crosses above zero": _macd_zero,
    "MACD crosses below zero": _macd_zero,
    "Parabolic SAR Flip Down": _sar,
    "Parabolic SAR Flip Up": _sar,
    "POC Cross (down)": _poc,
    "POC Cross (up)": _poc,
    "RSI leaves overbought (70)": _rsi,
}


def image(kind, name):
    """The picture for one tip as svg text, or "" when there is none yet."""
    if kind == "candle":
        return candle_image(name)
    fn = (SHAPES if kind == "pattern" else INDICATORS if kind == "indicator" else {}).get(name)
    return fn(name) if fn else ""


# ------------------------------------------------------------------------------------------------ batch 4 (weeks 40 to 59)
def _flip(pts, c):
    return [(x, c - y) for x, y in pts]


def _pic(name, pts, segs=(), notes=(), dots=(), zones=(), labels=(), c=None, yr=None, xr=(0, 10)):
    """A line picture. pts: price path. segs: dashed lines ((x1,y1),(x2,y2)). notes: (x, y, text, anchor).
    labels: (index of a point, text) put above a high point or below a low one. c: turn the whole picture upside down."""
    def fl(v):
        return [(x, c - y) for x, y in v] if c is not None else list(v)
    pts = fl(pts)
    segs = [tuple(fl(list(s))) for s in segs]
    dots = fl(dots)
    zones = [(x0, x1, c - y1, c - y0, cls) if c is not None else (x0, x1, y0, y1, cls) for x0, x1, y0, y1, cls in zones]
    notes = [(x, (c - y) if c is not None else y, t, a) for x, y, t, a in notes]
    ally = [p[1] for p in pts] + [p[1] for s in segs for p in s] + [z[2] for z in zones] + [z[3] for z in zones] + [n_[1] for n_ in notes]
    lo, hi = (min(ally) - 1.0, max(ally) + 2.0) if yr is None else yr
    f = _map(FULL, xr, (lo, hi))
    body = ""
    for x0, x1, a_, b_, cls in zones:
        p0, p1 = f(x0, b_), f(x1, a_)
        body += f'<rect class="{cls}" x="{p0[0]}" y="{p0[1]}" width="{round(p1[0] - p0[0], 1)}" height="{round(p1[1] - p0[1], 1)}"/>'
    for a_, b_ in segs:
        body += _seg(f(*a_), f(*b_))
    body += _line_pts(f, pts)
    for x, y in dots:
        p = f(x, y)
        body += f'<circle class="dot" cx="{p[0]}" cy="{p[1]}" r="3"/>'
    for i, t in labels:
        nb = [pts[j][1] for j in (i - 1, i + 1) if 0 <= j < len(pts)]
        up = all(pts[i][1] >= v for v in nb)
        p = f(*pts[i])
        body += _txt((p[0], p[1] - 7 if up else p[1] + 14), t)
    for x, y, t, a in notes:
        p = f(x, y)
        half = len(t) * 3.3
        px = min(max(p[0], 10 + half), W - 10 - half) if a == "middle" else p[0]
        body += _txt((px, min(max(p[1], 14), H - 5)), t, a)
    return _svg(name, body)


def _choch(name):
    bear = "Bearish" in name
    mss = name.startswith("MSS")
    pts = [(0, 1), (1.5, 5), (3, 3), (4.5, 7.5), (6, 5), (7.5, 9), (8.6, 3.8 if not mss else 2.0)]
    segs = [((6, 5), (9.6, 5))]
    txt = "big candle closes below" if mss else "close below"
    n = [(9.8, 3.2, txt, "end")] if not mss else [(0.2, 10.4, txt, "start")]
    if not bear:
        txt = "big candle closes above" if mss else "close above"
        n = [(9.8, 3.2, txt, "end")] if not mss else [(0.2, 10.4, txt, "start")]
    return _pic(name, pts, segs, n, c=None if bear else 10)


def _cup(name):
    inv = name.startswith("Inverted")
    import math
    cup = [(x, 9 - 5 * math.sin(math.pi * x / 6)) for x in [i * 0.5 for i in range(13)]]
    pts = cup + [(6.8, 7.6), (7.6, 8.4), (9.4, 11.0)]
    segs = [((0, 9), (8.4, 9))]
    notes = [(3, 2.0, "rounded top" if inv else "cup", "middle"), (7.2, 6.3, "handle", "middle"), (9.8, 12.4, "close below rim" if inv else "close above rim", "end")]
    if inv:
        return _pic(name, pts, segs, notes, c=14, yr=(0, 15))
    return _pic(name, pts, segs, notes, yr=(1, 14))


def _zone_retest(name):
    rows = [(6.2, 6.6, 5.6, 6.0), (6.0, 8.0, 5.9, 7.8), (7.8, 9.6, 7.7, 9.4), (9.4, 9.8, 8.2, 8.4), (8.4, 8.6, 6.6, 6.8), (6.8, 7.0, 5.8, 6.6)]
    z = (0, 5, 5.6, 6.6, ZA)
    notes = [(4, 11.0, "price comes back")]
    if name.startswith("Supply"):
        rows, z = _mir(rows), (0, 5, 14 - 6.6, 14 - 5.6, ZA)
    return _scene(name, rows, zones=[z], notes=notes)


def _tri_down(name):
    up = name.endswith("(up)")
    hi = lambda x: 11 - 0.7 * x
    pts = [(0, hi(0)), (1, 3), (2.5, hi(2.5)), (4, 3), (5.5, hi(5.5)), (7, 3), (8.2, hi(8.2)), (9.6, 7.0 if up else 1.4)]
    segs = [((0, 3), (10, 3)), ((0, hi(0)), (10, hi(10)))]
    n = [(9.9, 8.6 if up else 0.2, "close above" if up else "close below", "end")]
    return _pic(name, pts, segs, n, yr=(-0.5, 12.5))


def _diamond(name):
    bot = "Bottom" in name
    pts = [(0, 11), (1.2, 6.5), (2.2, 8.5), (3.2, 4.0), (4.4, 9.5), (5.4, 5.0), (6.4, 8.0), (7.2, 6.2), (8.0, 7.4), (9.4, 9.6)]
    segs = [((4.4, 9.5), (8.4, 6.5)), ((3.2, 4.0), (7.2, 6.2))]
    if bot:
        return _pic(name, pts, segs, [(9.9, 11.8, "close above", "end"), (4.8, 1.8, "wide, then narrow", "middle")], yr=(2, 13))
    return _pic(name, _flip(pts, 13)[:-1] + [(9.4, 3.4)], [tuple(_flip(list(s), 13)) for s in segs],
                [(9.9, 1.4, "close below", "end"), (4.8, 11.2, "wide, then narrow", "middle")], yr=(0, 11))


def _range_pic(name):
    disc = name == "Discount Bounce"
    rows = [(11.0, 11.5, 9.5, 10.0), (10.0, 10.2, 8.0, 8.4), (8.4, 8.6, 6.8, 7.0), (7.0, 7.1, 6.0, 6.2), (6.2, 7.9, 6.0, 7.7)]
    z = (0, 4, 6.0, 7.5, ZA)
    notes = [(2, 12.9, "cheap zone")]
    if not disc:
        rows, z, notes = _mir(rows), (0, 4, 14 - 7.5, 14 - 6.0, ZA), [(2, 10.0, "expensive zone")]
    return _scene(name, rows, zones=[z], notes=notes)


def _displace(name):
    rows = [(8.0, 8.4, 7.7, 8.2), (8.2, 8.6, 7.9, 8.0), (8.0, 8.3, 7.6, 7.8), (7.8, 8.2, 7.5, 8.0), (8.0, 12.4, 7.9, 12.2)]
    if "Down" in name:
        rows = _mir(rows, 20.0)
    return _scene(name, rows, notes=[(2, 13.4 if "Up" in name else 14.2, "one very big candle")])


def _dbl(name):
    top = name.startswith("Double Top")
    pts = [(0, 9), (1.5, 2), (3.5, 7.5), (5.5, 2.1), (7, 6), (8.5, 9.6)]
    segs = [((3.5, 7.5), (9.6, 7.5))]
    n = [(1.5, 0.2, "same low", "middle"), (5.5, 0.2, "same low", "middle"), (9.8, 10.9, "above middle high", "end")]
    if top:
        n = [(1.5, 0.2, "same high", "middle"), (5.5, 0.2, "same high", "middle"), (9.8, 11.2, "below middle low", "end")]
        return _pic(name, pts, segs, n, c=11.6, yr=(-1, 12))
    return _pic(name, pts, segs, n, yr=(-1.2, 12))


def _elliott5(name):
    up = "(up)" in name
    pts = [(0, 1), (1.5, 4.5), (2.5, 2.8), (5, 8.8), (6.2, 6.2), (8.2, 10.6)]
    labs = [(1, "1"), (2, "2"), (3, "3"), (4, "4"), (5, "5")]
    return _pic(name, pts, labels=labs, c=None if up else 11.6, yr=(-0.5, 13))


def _abc(name):
    up = "(up)" in name
    pts = [(0, 1), (2.4, 9), (3.6, 5), (4.8, 7.4), (6.2, 3.4), (8.6, 10.2)]
    labs = [(2, "A"), (3, "B"), (4, "C")]
    n = [(9.8, 11.8, "trend resumes", "end")]
    if up:
        pts = _flip(pts, 11.2)
        labs = labs
        return _pic(name, pts, labels=labs, notes=[(9.8, -0.6, "trend resumes", "end")], yr=(-1.5, 11))
    return _pic(name, pts, labels=labs, notes=n, yr=(0, 13))


def _equal(name):
    high = "Highs" in name
    sweep = "Sweep" in name
    pts = [(0, 3), (1.2, 8), (2.4, 5), (3.6, 8)]
    segs = [((1.2, 8), (9.2, 8))]
    if sweep:
        pts += [(4.8, 5.5), (6.0, 9.3), (7.4, 4.8), (8.8, 3.5)]
        dots, notes = [(6.0, 9.3)], [(7.4, 10.2, "stops taken, falls back", "middle")]
    else:
        pts += [(4.8, 5.2), (6.2, 6.4)]
        dots, notes = [], [(7.2, 9.6, "stops gather %s" % ("above" if high else "below"), "middle"), (2.4, 9.6, "equal %s" % ("highs" if high else "lows"), "middle")]
    return _pic(name, pts, segs, notes, dots=dots, c=None if high else 11.0, yr=(1, 11.6))


def _equil(name):
    up = "(up)" in name
    pts = [(0, 10), (2, 2), (4, 4.2), (5.2, 3.4), (6.6, 4.8), (8.4, 7.4)]
    segs = [((0, 10), (9.6, 10)), ((2, 2), (9.6, 2)), ((0, 6), (9.6, 6))]
    n = [(9.8, 8.6, "closes above middle", "end")]
    if not up:
        return _pic(name, pts, segs, [(9.8, 8.6, "closes below middle", "end")], c=12, yr=(0.5, 11.5))
    return _pic(name, pts, segs, n, yr=(0.5, 11.5))


def _channel(name):
    up_slope = name.startswith("Rising")
    out_up = name.endswith("(up)")
    s = 0.7 if up_slope else -0.7
    u = lambda x: (3.0 if up_slope else 11.0) + s * x
    lo = lambda x: u(x) - 4
    xs = [0, 1.5, 3, 4.5, 6, 7.3]
    pts = [(x, u(x) - 0.3 if i % 2 == 0 else lo(x) + 0.3) for i, x in enumerate(xs)]
    pts.append((8.8, u(8.8) + 1.4 if out_up else lo(8.8) - 1.6))
    segs = [((0, u(0)), (10, u(10))), ((0, lo(0)), (10, lo(10)))]
    return _pic(name, pts, segs, [(9.9, pts[-1][1] + (1.2 if out_up else -1.5), "close above" if out_up else "close below", "end")])


def _wedge(name):
    rising = name.startswith("Rising")
    out_up = name.endswith("(up)")
    if rising:
        u, lo = (lambda x: 4 + 0.6 * x), (lambda x: 1 + 0.9 * x)
    else:
        u, lo = (lambda x: 11 - 0.8 * x), (lambda x: 7 - 0.35 * x)
    xs = [0.2, 1.6, 3.0, 4.4, 5.8, 7.0]
    pts = [(x, (u(x) - 0.12) if i % 2 == 0 else (lo(x) + 0.12)) for i, x in enumerate(xs)]
    pts.append((8.4, u(8.4) + 1.5 if out_up else lo(8.4) - 1.7))
    segs = [((0, u(0)), (8.8, u(8.8))), ((0, lo(0)), (8.8, lo(8.8)))]
    return _pic(name, pts, segs, [(9.9, pts[-1][1] + (1.1 if out_up else -1.5), "close above" if out_up else "close below", "end")])


def _trendline(name):
    t = lambda x: 10 - 0.8 * x
    hs = [0, 3, 5.4]
    brk = name == "Falling Trendline Break" or name == "Rising Trendline Break"
    pts = [(0, t(0)), (1.6, t(1.6) - 3), (3, t(3)), (4.2, t(4.2) - 2.8), (5.4, t(5.4))]
    if brk:
        pts += [(6.6, t(6.6) - 2.4), (8.2, t(8.2) + 2.2)]
        notes = [(9.9, t(8.2) + 3.4, "closes above the line", "end")]
        dots = []
    else:
        pts += [(6.6, t(6.6) - 2.4), (7.6, t(7.6)), (8.8, t(8.8) - 2.6)]
        notes = [(9.9, 8.2, "pushed back", "end")]
        dots = [(7.6, t(7.6))]
    segs = [((0, t(0)), (9.2, t(9.2)))]
    if name.startswith("Rising"):
        return _pic(name, pts, segs, [(9.9, 1.0 if brk else 9.4, "closes below the line" if brk else "bounces", "end")], dots=dots, c=11.6)
    return _pic(name, pts, segs, notes, dots=dots)


def _hs(name):
    inv = name.startswith("Inverse")
    pts = [(0, 2.5), (1.5, 6), (2.7, 4.1), (4.2, 9), (5.7, 4.0), (7, 6), (8.8, 2.5)]
    segs = [((2.7, 4.1), (9.6, 3.9))]
    n = [(4.2, 10.8, "head", "middle"), (9.8, 1.0, "below neckline", "end")]
    if inv:
        n = [(4.2, 10.8, "head", "middle"), (9.8, 1.0, "above neckline", "end")]
        return _pic(name, pts, segs, [(4.2, 10.6, "head", "middle"), (9.8, 10.4, "above neckline", "end")], c=11.5, yr=(0, 12))
    return _pic(name, pts, segs, n, yr=(0, 12))


def _structure(name):
    up = "HH" in name
    pts = [(0, 2), (1.5, 5), (3, 3.5), (4.5, 7.5), (6, 5.5), (7.8, 9.5)]
    labs = [(2, "HL"), (3, "HH"), (4, "HL"), (5, "HH")]
    if not up:
        return _pic(name, pts, labels=[(2, "LH"), (3, "LL"), (4, "LH"), (5, "LL")], c=11.5)
    return _pic(name, pts, labels=labs)


def _induce(name):
    bear = "bearish" in name
    pts = [(0, 10.5), (1.4, 6.0), (2.8, 8.4), (4.2, 3.8), (5.6, 9.0), (7.0, 5.0), (8.6, 2.5)]
    segs = [((2.8, 8.4), (9.4, 8.4))]
    dots = [(5.6, 9.0)]
    n = [(8.0, 11.0, "a trap", "middle")]
    return _pic(name, pts, segs, n, dots=dots, c=None if bear else 13.0, yr=(1, 12.5))


def _ifvg(name):
    bear = "bearish" in name
    rows = [(6.0, 6.5, 5.8, 6.4), (6.4, 9.0, 6.3, 8.8), (8.8, 9.6, 7.8, 9.4), (9.2, 9.3, 7.0, 7.2), (7.2, 7.3, 5.4, 5.6), (5.6, 6.7, 5.5, 6.4), (6.4, 7.0, 6.2, 6.4)]
    z = (0, 6, 6.5, 7.8, ZA)
    if not bear:
        rows, z = _mir(rows), (0, 6, 14 - 7.8, 14 - 6.5, ZA)
    return _scene(name, rows, zones=[z], notes=[(3, 11.0, "closed through the gap")] if bear else [(3, 11.2, "closed through the gap")])


def _ote(name):
    long = "long" in name
    pts = [(0, 2), (3, 10), (4.5, 6.5), (5.8, 4.4), (7.0, 6.0), (8.8, 9.0)]
    zone = [(3, 9.6, 3.68, 5.04, ZA)]
    n = [(9.8, 1.0, "62% to 79% zone", "end")]
    if not long:
        return _pic(name, pts, notes=n[:0] + [(9.8, 10.6, "62% to 79% zone", "end")], zones=zone, c=12, yr=(0, 12))
    return _pic(name, pts, notes=n, zones=zone, yr=(0, 12))


def _rect(name):
    out_up = name.endswith("(up)")
    pts = [(0, 6), (1, 9), (2.2, 3), (3.4, 9), (4.6, 3), (5.8, 9), (7, 3.2), (8.0, 6), (9.4, 10.8 if out_up else 1.2)]
    segs = [((0, 9), (10, 9)), ((0, 3), (10, 3))]
    return _pic(name, pts, segs, [(9.9, 12.0 if out_up else 0.0, "close above" if out_up else "close below", "end")], yr=(-1, 13.5))


def _level(name):
    res = name.startswith("Resistance")
    brk = name.endswith("Break")
    pts = [(0, 3), (1.5, 7.8), (2.8, 5), (4.2, 8)]
    if brk:
        pts += [(5.6, 5.5), (7.0, 9.8)]
        n = [(9.8, 11.0, "close above", "end")]
        dots = []
    else:
        pts += [(5.4, 5.0), (7.0, 7.9), (8.5, 4.0)]
        n = [(9.8, 9.6, "pushed back", "end")]
        dots = [(7.0, 7.9)]
    segs = [((1.5, 8), (9.6, 8))]
    if not res:
        lab = "close below" if brk else "bounces"
        return _pic(name, pts, segs, [(9.8, 1.0 if brk else 2.4, lab, "end")], dots=dots, c=11.0, yr=(0, 12))
    return _pic(name, pts, segs, n, dots=dots, yr=(1, 13))


def _round(name):
    import math
    bottom = name.endswith("Bottom")
    pts = [(x, 9 - 6 * math.sin(math.pi * x / 10)) for x in [i * 0.5 for i in range(21)]]
    n = [(5, 1.0, "slow, round turn", "middle")] if bottom else [(5, 11.2, "slow, round turn", "middle")]
    if not bottom:
        return _pic(name, pts, notes=[(5, 11.4, "slow, round turn", "middle")], c=12, yr=(0, 13))
    return _pic(name, pts, notes=[(5, 0.4, "slow, round turn", "middle")], yr=(-1, 12))


def _sweep(name):
    high = "High" in name
    pts = [(0, 3), (1.2, 8), (2.4, 5), (3.6, 6.6), (4.8, 4.8), (6.0, 8.9), (7.4, 5), (8.8, 3.8)]
    segs = [((1.2, 8), (9.2, 8))]
    return _pic(name, pts, segs, [(6.0, 10.4, "trap", "middle")], dots=[(6.0, 8.9)], c=None if high else 11.0, yr=(1.5, 11.6))


def _sym_tri(name):
    out_up = name.endswith("(up)")
    u, lo = (lambda x: 11 - 0.6 * x), (lambda x: 1 + 0.6 * x)
    xs = [0.3, 1.6, 3.0, 4.3, 5.4, 6.4]
    pts = [(x, (u(x) - 0.15) if i % 2 == 0 else (lo(x) + 0.15)) for i, x in enumerate(xs)]
    pts.append((7.6, 8.4 if out_up else 3.6))
    segs = [((0, u(0)), (8.3, u(8.3))), ((0, lo(0)), (8.3, lo(8.3)))]
    return _pic(name, pts, segs, [(9.9, 9.8 if out_up else 2.0, "close above" if out_up else "close below", "end")], yr=(0, 12))


def _triple(name):
    top = name.startswith("Triple Top")
    pts = [(0, 9), (1.2, 2), (2.4, 6.5), (3.8, 2.1), (5.0, 6.6), (6.4, 2.0), (7.6, 6.8), (9.0, 9.5)]
    segs = [((2.4, 6.5), (9.6, 6.5))]
    if top:
        return _pic(name, pts, segs, [(9.8, 1.2, "closes below the lows", "end")], c=11.5, yr=(0, 12))
    return _pic(name, pts, segs, [(9.8, 11.0, "closes above the highs", "end")], yr=(0, 12.5))


def _turtle(name):
    buy = "(buy)" in name
    rows = [(8.6, 9.0, 7.6, 7.8), (7.8, 8.3, 7.0, 8.0), (8.0, 8.8, 6.5, 6.9), (7.2, 8.0, 6.6, 7.9), (7.9, 8.2, 7.2, 7.5), (7.5, 7.7, 5.6, 7.4), (7.4, 8.8, 7.3, 8.6)]
    lines = [(0, 5, 6.5)]
    if not buy:
        rows, lines = _mir(rows), [(0, 5, 14 - 6.5)]
    return _scene(name, rows, lines=lines, notes=[(5, 10.6 if buy else 10.6, "broke the line, closed back")])


def _wyckoff_done(name):
    acc = "Accumulation" in name
    pts = [(0, 7), (1, 3.2), (2, 6.8), (3.2, 3.4), (4.4, 6.8), (5.4, 2.4), (6.2, 5.2), (8.8, 9.2)]
    segs = [((0, 7), (7.2, 7)), ((0, 3.2), (7.2, 3.2))]
    if acc:
        n = [(5.4, 0.6, "spring", "middle"), (9.8, 10.8, "sign of strength", "end")]
        return _pic(name, pts, segs, n, yr=(-0.5, 12))
    n = [(5.4, 0.6, "upthrust", "middle"), (9.8, 10.8, "sign of weakness", "end")]
    return _pic(name, pts, segs, n, c=9.6, yr=(-0.5, 12))


def _sos(name):
    up = name.endswith("Strength")
    rows = [(7.0, 7.8, 6.2, 6.6), (6.6, 7.6, 6.0, 7.2), (7.2, 7.8, 6.3, 6.5), (6.5, 7.5, 6.1, 7.3), (7.3, 7.8, 6.4, 6.8), (6.8, 11.2, 6.7, 11.0)]
    lines = [(0, 5, 7.8)]
    if not up:
        rows, lines = _mir(rows, 15.0), [(0, 5, 15 - 7.8)]
    return _scene(name, rows, lines=lines, notes=[(4, 13.2 if up else 12.2, "big close out of the range")])


def _spring(name):
    spring = name.endswith("Spring")
    rows = [(8.4, 8.8, 7.2, 7.4), (7.4, 8.0, 6.2, 7.8), (7.8, 8.6, 6.6, 6.9), (6.9, 7.6, 6.2, 7.4), (6.8, 7.2, 5.4, 7.0)]
    lines = [(0, 3, 6.2)]
    if not spring:
        rows, lines = _mir(rows), [(0, 3, 14 - 6.2)]
    return _scene(name, rows, lines=lines, notes=[(4, 9.8, "dips out, closes back in")])


SHAPES.update({
    "Bullish Order Block retest": lambda n: _scene(n, _mir([(8.0, 8.6, 7.8, 8.4), (8.4, 9.4, 8.3, 9.2), (9.1, 9.2, 6.0, 6.2), (6.2, 6.8, 5.6, 6.4), (6.4, 8.0, 6.3, 7.9), (7.9, 8.7, 7.8, 8.5), (8.4, 8.5, 7.5, 7.7)]), zones=[(1, 6, 14 - 9.4, 14 - 8.3, ZA)], notes=[(3, 14 - 10.2, "last down candle")]),
    "Bullish Rejection Block retest": lambda n: _scene(n, _mir([(8.0, 9.0, 7.8, 8.8), (9.0, 12.0, 8.8, 9.4), (9.3, 9.5, 7.8, 8.0), (8.0, 8.4, 6.8, 7.0), (7.1, 9.8, 7.0, 9.6), (9.6, 10.6, 8.7, 9.0)]), zones=[(1, 5, 14 - 12.0, 14 - 9.4, ZA)], notes=[(2, 14 - 12.8, "long lower wick")]),
    "Bullish Three Drives": lambda n: _svg(n, "".join((lambda f, pts: _line_pts(f, pts) + "".join(_txt((f(x, y)[0], f(x, y)[1] + 14), t) for t, x, y in (("1", 2, 4), ("2", 5, 2.3), ("3", 8, 1.0))))(_map((22, 10, W - 14, H - 22), (0, 10), (-1, 15)), [(0, 14), (2, 4), (3.5, 10.2), (5, 2.3), (6.5, 7.2), (8, 1.0)]))),
    "CHoCH Bearish": _choch,
    "CHoCH Bullish": _choch,
    "MSS Bearish": _choch,
    "MSS Bullish": _choch,
    "Cup and Handle": _cup,
    "Inverted Cup and Handle": _cup,
    "Demand Zone retest": _zone_retest,
    "Supply Zone retest": _zone_retest,
    "Descending Triangle Breakout (down)": _tri_down,
    "Descending Triangle Breakout (up)": _tri_down,
    "Diamond Bottom Breakout (up)": _diamond,
    "Diamond Top Breakout (down)": _diamond,
    "Discount Bounce": _range_pic,
    "Premium Rejection": _range_pic,
    "Displacement Down": _displace,
    "Displacement Up": _displace,
    "Double Bottom": _dbl,
    "Double Top": _dbl,
    "Elliott 5-Wave Impulse Complete (down)": _elliott5,
    "Elliott 5-Wave Impulse Complete (up)": _elliott5,
    "Elliott ABC Correction Complete (down)": _abc,
    "Elliott ABC Correction Complete (up)": _abc,
    "Equal Highs formed": _equal,
    "Equal Lows formed": _equal,
    "Equal Highs Liquidity Sweep": _equal,
    "Equal Lows Liquidity Sweep": _equal,
    "Equilibrium Cross (down)": _equil,
    "Equilibrium Cross (up)": _equil,
    "Falling Channel Breakout (down)": _channel,
    "Falling Channel Breakout (up)": _channel,
    "Rising Channel Breakout (down)": _channel,
    "Rising Channel Breakout (up)": _channel,
    "Falling Wedge Breakout (down)": _wedge,
    "Falling Wedge Breakout (up)": _wedge,
    "Rising Wedge Breakout (down)": _wedge,
    "Rising Wedge Breakout (up)": _wedge,
    "Falling Trendline Break": _trendline,
    "Falling Trendline Rejection": _trendline,
    "Rising Trendline Break": _trendline,
    "Rising Trendline Bounce": _trendline,
    "Head and Shoulders": _hs,
    "Inverse Head and Shoulders": _hs,
    "HH + HL structure (uptrend)": _structure,
    "LH + LL structure (downtrend)": _structure,
    "Inducement (bearish)": _induce,
    "Inducement (bullish)": _induce,
    "Inverse FVG (bearish)": _ifvg,
    "Inverse FVG (bullish)": _ifvg,
    "OTE Bounce (long)": _ote,
    "OTE Rejection (short)": _ote,
    "Rectangle Breakout (down)": _rect,
    "Rectangle Breakout (up)": _rect,
    "Resistance Break": _level,
    "Resistance Rejection": _level,
    "Support Break": _level,
    "Support Bounce": _level,
    "Rounding Bottom": _round,
    "Rounding Top": _round,
    "Swing High Liquidity Sweep": _sweep,
    "Swing Low Liquidity Sweep": _sweep,
    "Symmetrical Triangle Breakout (down)": _sym_tri,
    "Symmetrical Triangle Breakout (up)": _sym_tri,
    "Triple Bottom": _triple,
    "Triple Top": _triple,
    "Turtle Soup (buy)": _turtle,
    "Turtle Soup (sell)": _turtle,
    "Wyckoff Accumulation Complete": _wyckoff_done,
    "Wyckoff Distribution Complete": _wyckoff_done,
    "Wyckoff Sign of Strength": _sos,
    "Wyckoff Sign of Weakness": _sos,
    "Wyckoff Spring": _spring,
    "Wyckoff Upthrust": _spring,
})


# ------------------------------------------------------------------------------------------------ batch 4b: indicators 40 to 59
def _panel(name, price, ind, levels=(), notes=(), c=None, cp=None, ilo=0, ihi=100, dots=()):
    """Price line on top, indicator below. c flips the indicator (around its own scale), cp flips the price."""
    if cp is not None:
        price = [(x, cp - y) for x, y in price]
    if c is not None:
        ind = [(x, c - y) for x, y in ind]
        levels = [c - v for v in levels]
        notes = [(x, c - y, t, a) for x, y, t, a in notes]
        dots = [(x, c - y) for x, y in dots]
    py = [p[1] for p in price]
    fp = _map(TOP, (0, 10), (min(py) - 0.5, max(py) + 0.5))
    fi = _map(BOT, (0, 10), (ilo, ihi))
    body = _line_pts(fp, price)
    for v in levels:
        body += _seg(fi(0, v), fi(10, v))
    body += _line_pts(fi, ind)
    for x, y in dots:
        p = fi(x, y)
        body += f'<circle class="dot" cx="{p[0]}" cy="{p[1]}" r="3"/>'
    for x, y, t, a in notes:
        p = fi(x, y)
        body += _txt((min(max(p[0], 10 + len(t) * 3.3), W - 10 - len(t) * 3.3) if a == "middle" else p[0], p[1]), t, a)
    y0, y1 = fp(0, price[0][1])[1], fp(10, price[-1][1])[1]
    if y0 >= 30:
        body += _txt((10, 14), "price", "start")
    elif y1 >= 30:
        body += _txt((W - 10, 14), "price", "end")
    else:
        body += _txt((W / 2, 52), "price", "middle")
    return body


def _rsi_out(name):
    inv = False
    price = [(0, 7), (2, 5), (4, 2.5), (5.5, 1.4), (7, 2.3), (8.5, 3.2), (10, 3.8)]
    rsi = [(0, 52), (2, 42), (4, 32), (5.5, 22), (7, 34), (8.5, 40), (10, 44)]
    body = _panel(name, price, rsi, levels=[30], notes=[(0.1, 33, "30", "start"), (9.9, 12, "back above 30", "end")], ilo=10, ihi=70)
    return _svg(name, body)


def _will(name):
    ob = "overbought" in name
    price = [(0, 3), (2, 5), (4, 7.5), (5.5, 8.6), (7, 7.7), (8.5, 6.8), (10, 6.2)]
    w = [(0, -45), (2, -35), (4, -15), (5.5, -5), (7, -30), (8.5, -50), (10, -60)]
    if ob:
        body = _panel(name, price, w, levels=[-20], notes=[(0.1, -17, "-20", "start"), (9.9, -88, "falls back below -20", "end")], ilo=-100, ihi=0)
    else:
        body = _panel(name, price, w, levels=[-20], notes=[(0.1, -17, "-20", "start"), (9.9, -88, "falls back below -20", "end")], ilo=-100, ihi=0, c=-100, cp=11.6)
        body = body.replace("falls back below -20", "back above -80").replace(">-20<", ">-80<")
    return _svg(name, body)


def _rsi_tl(name):
    down = name.endswith("(down)")
    rsi = [(0, 50), (1.5, 35), (3, 52), (4.5, 45), (6, 60), (7.5, 54), (9, 44)]
    segs = [((1.5, 35), (9.4, 35 + (10 / 3) * 7.9))]
    return _pic(name, rsi, segs, [(0.2, 68, "RSI", "start"), (9.9, 28, "breaks the line", "end")], yr=(25, 72), c=None) if down else \
        _pic(name, rsi, segs, [(0.2, 68, "RSI", "start"), (9.9, 28, "breaks the line", "end")], yr=(25, 72), c=100)


def _squeeze(name):
    up = name.endswith("(up)")
    f = _map(FULL, (0, 10), (0, 10))
    kel_u, kel_l = [(0, 7.2), (10, 7.2)], [(0, 2.8), (10, 2.8)]
    bb_u = [(0, 6.0), (3, 5.6), (5, 5.5), (6.5, 6.5), (8, 7.8), (10, 9.0)]
    bb_l = [(x, 10 - y) for x, y in bb_u]
    price = [(0, 5.2), (1.2, 4.6), (2.4, 5.4), (3.6, 4.7), (4.8, 5.2), (6.2, 5.9), (8, 7.8), (9.6, 9.3)] if up else [(0, 4.8), (1.2, 5.4), (2.4, 4.6), (3.6, 5.3), (4.8, 4.8), (6.2, 4.1), (8, 2.2), (9.6, 0.7)]
    body = _line_pts(f, kel_u, "mute") + _line_pts(f, kel_l, "mute") + _seg(f(*bb_u[0]), f(*bb_u[1])) + _line_pts(f, bb_u, "mute")
    body = _line_pts(f, kel_u, "mute") + _line_pts(f, kel_l, "mute")
    for b in (bb_u, bb_l):
        for a_, b_ in zip(b, b[1:]):
            body += _seg(f(*a_), f(*b_))
    body += _line_pts(f, price)
    body += _txt(f(0.1, 7.8), "Keltner", "start") + _txt(f(0.1, 0.6), "dashed Bollinger inside = quiet", "start")
    body += _txt(f(9.9, 5.0), "released", "end")
    return _svg(name, body)


def _stoch(name):
    bear = "Bearish" in name
    title = "Stochastic RSI" if "RSI" in name else "Stochastic"
    fast = [(0, 50), (2, 70), (4, 88), (5.5, 85), (7, 70), (9, 50)]
    slow = [(0, 45), (2, 60), (4, 80), (5.5, 86), (7, 80), (9, 65)]
    if not bear:
        fast = [(x, 100 - y) for x, y in fast]
        slow = [(x, 100 - y) for x, y in slow]
    f = _map(FULL, (0, 10), (0, 100))
    cp = _meet(fast, slow)
    body = _seg(f(0, 80), f(10, 80)) + _seg(f(0, 20), f(10, 20)) + _line_pts(f, slow, "mute") + _line_pts(f, fast)
    if cp:
        body += _ring(f(*cp))
    body += _txt(f(0.1, 83), "80", "start") + _txt(f(0.1, 11), "20", "start")
    body += _txt(f(9.9, 94 if bear else 52), "blue = fast, grey = slow", "end") + _txt(f(0.1, 95), title, "start") if False else \
        _txt((10, 14), title, "start") + _txt((W - 10, H - 6), "blue = fast, grey = slow", "end")
    return _svg(name, body)


def _supertrend(name):
    down = "Down" in name
    rows = [(5.0, 5.8, 4.9, 5.6), (5.6, 6.6, 5.5, 6.4), (6.4, 7.4, 6.3, 7.2), (7.2, 8.2, 7.1, 8.0), (8.0, 8.1, 6.4, 6.6), (6.6, 6.7, 5.4, 5.6), (5.6, 5.7, 4.6, 4.8)]
    dots = [(0, 4.2), (1, 4.8), (2, 5.7), (3, 6.6), (4, 8.9), (5, 8.9), (6, 8.3)]
    if down:
        return _scene(name, rows, dots=dots, notes=[(1.8, 10.6, "line moves above price")])
    rows = _mir(rows, 13.0)
    dots = [(k, 13.0 - v) for k, v in dots]
    return _scene(name, rows, dots=dots, notes=[(4.6, 10.8, "line moves below price")])


def _upband(name):
    price = [(0, 6.5), (1.5, 7.2), (3, 5.8), (4.6, 4.2), (6, 2.6), (7, 3.8), (8.5, 5.0), (10, 5.8)]
    segs = [((0, 3.0), (10, 3.0)), ((0, 8.6), (10, 8.6))]
    return _pic(name, price, segs, [(0.2, 2.1, "upper band", "start"), (9.9, 1.2, "touch, then back inside", "end")], dots=[(6, 2.6)], c=11.2, yr=(0.5, 11))


def _va(name):
    f = _map(FULL, (0, 10), (0, 10))
    body = ""
    widths = [0.5, 0.9, 1.4, 2.1, 3.0, 2.1, 1.4, 0.9, 0.5]
    for i, wd in enumerate(widths):
        x0, y0 = f(0, 0.8 + i * 0.95 + 0.85)
        x1, y1 = f(wd * 0.8, 0.8 + i * 0.95)
        body += f'<rect class="zone" x="{x0}" y="{y0}" width="{round(x1 - x0, 1)}" height="{round(y1 - y0, 1)}"/>'
    body += _seg(f(0, 6.7), f(10, 6.7)) + _seg(f(0, 3.3), f(10, 3.3))
    dots = []
    if "Breakout" in name:
        price = [(3, 4.5), (4.5, 5.4), (6, 4.8), (7.5, 6.0), (9, 8.2)]
        n = ("closes below the value area" if "(down)" in name else "closes above the value area", 9.9, 9.4, "end")
    elif "High Rejection" in name:
        price = [(3, 4.2), (5, 5.6), (7, 6.6), (8, 5.4), (9.5, 4.2)]
        n = ("touch, closes back below", 9.9, 8.6, "end")
        dots = [(7, 6.6)]
    else:
        price = [(3, 4.2), (5, 5.6), (7, 6.6), (8, 5.4), (9.5, 4.2)]
        n = ("touch, closes back above", 9.9, 8.6, "end")
        dots = [(7, 6.6)]
    down = "(down)" in name
    if down or "Low Bounce" in name:
        price = [(x, 10 - y) for x, y in price]
        dots = [(x, 10 - y) for x, y in dots]
        n = (n[0], n[1], 10 - n[2], n[3])
    body += _line_pts(f, price)
    for x, y in dots:
        p = f(x, y)
        body += f'<circle class="dot" cx="{p[0]}" cy="{p[1]}" r="3"/>'
    body += _txt(f(0.1, 7.2), "top of value area", "start") + _txt(f(0.1, 2.3), "bottom", "start")
    body += _txt(f(*n[1:3]), n[0], n[3])
    return _svg(name, body)


def _volbreak(name):
    up = name.endswith("(up)")
    price = [(0, 5), (1, 5.4), (2, 5.2), (3, 5.6), (4, 5.3), (5, 8.5)]
    if not up:
        price = [(x, 11 - y) for x, y in price]
    fp = _map(TOP, (0, 5.4), (min(p[1] for p in price) - 0.5, max(p[1] for p in price) + 0.5))
    fv = _map(BOT, (-0.5, 5.5), (0, 4))
    body = _line_pts(fp, price)
    py_ = fp(0, price[0][1])[1]
    for i, h in enumerate([1, 1.3, 0.9, 1.2, 1.0, 3.7]):
        x0, y0 = fv(i - 0.3, h)
        x1, y1 = fv(i + 0.3, 0)
        body += f'<rect class="zone" x="{x0}" y="{y0}" width="{round(x1 - x0, 1)}" height="{round(y1 - y0, 1)}"/>'
    body += _txt((10, 14 if py_ >= 30 else 52), "price", "start") + _txt((W - 10, 66), "volume: much higher", "end")
    return _svg(name, body)


INDICATORS.update({
    "RSI leaves oversold (30)": _rsi_out,
    "RSI Trendline Break (down)": _rsi_tl,
    "RSI Trendline Break (up)": _rsi_tl,
    "Squeeze Release (down)": _squeeze,
    "Squeeze Release (up)": _squeeze,
    "Stochastic Bearish Cross (overbought)": _stoch,
    "Stochastic Bullish Cross (oversold)": _stoch,
    "Stochastic RSI Bearish Cross (overbought)": _stoch,
    "Stochastic RSI Bullish Cross (oversold)": _stoch,
    "Supertrend Flip Down": _supertrend,
    "Supertrend Flip Up": _supertrend,
    "Upper Bollinger Band Rejection": _upband,
    "Value Area Breakout (down)": _va,
    "Value Area Breakout (up)": _va,
    "Value Area High Rejection": _va,
    "Value Area Low Bounce": _va,
    "Volume Breakout (down)": _volbreak,
    "Volume Breakout (up)": _volbreak,
    "Williams %R leaves overbought (-20)": _will,
    "Williams %R leaves oversold (-80)": _will,
})
