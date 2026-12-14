"""A small QR code maker (text of up to 213 bytes, error level M, versions 1 to 10), so the app needs no outside service.
svg(text) returns an SVG picture; matrix(text) returns the grid of dark (True) and light (False) squares."""

# version: (data codewords per block, error codewords per block, [blocks of the first size, blocks of the next size (one more word)])
_V = {1: (16, 10, 1, 0), 2: (28, 16, 1, 0), 3: (44, 26, 1, 0), 4: (32, 18, 2, 0), 5: (43, 24, 2, 0), 6: (27, 16, 4, 0), 7: (31, 18, 4, 0),
      8: (38, 22, 2, 2), 9: (36, 22, 3, 2), 10: (43, 26, 4, 1)}
_ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]}

_EXP, _LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i], _LOG[_x] = _x, _i
    _x <<= 1
    if _x & 256:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _mul(a, b):
    return 0 if not a or not b else _EXP[_LOG[a] + _LOG[b]]


def _rs(data, n):
    gen = [1]
    for i in range(n):
        nxt = [0] * (len(gen) + 1)
        for j, c in enumerate(gen):
            nxt[j] ^= c
            nxt[j + 1] ^= _mul(c, _EXP[i])
        gen = nxt
    rem = [0] * n
    for b in data:
        f = b ^ rem[0]
        rem = rem[1:] + [0]
        for j in range(n):
            rem[j] ^= _mul(gen[j + 1], f)
    return rem


def _capacity(v):
    d, _, a, b = _V[v]
    return d * a + (d + 1) * b


def _bch(val, poly, bits):
    n = val << bits
    top = poly.bit_length()
    while n.bit_length() >= top:
        n ^= poly << (n.bit_length() - top)
    return (val << bits) | n


def _codewords(data, v):
    cap = _capacity(v)
    bits = "0100" + format(len(data), "08b" if v < 10 else "016b") + "".join(format(b, "08b") for b in data)
    bits += "0" * min(4, cap * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    words = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    pad = (0xEC, 0x11)
    while len(words) < cap:
        words.append(pad[(len(words) - len(bits) // 8) % 2])
    d, e, a, b = _V[v]
    blocks, pos = [], 0
    for size in [d] * a + [d + 1] * b:
        blocks.append(words[pos:pos + size])
        pos += size
    ecs = [_rs(bl, e) for bl in blocks]
    out = []
    for i in range(max(len(bl) for bl in blocks)):
        out += [bl[i] for bl in blocks if i < len(bl)]
    for i in range(e):
        out += [ec[i] for ec in ecs]
    return out


def _mask_fn(m):
    return [lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0, lambda r, c: (r + c) % 3 == 0,
            lambda r, c: (r // 2 + c // 3) % 2 == 0, lambda r, c: (r * c) % 2 + (r * c) % 3 == 0,
            lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0, lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0][m]


def _build(words, v, mask):
    n = 17 + 4 * v
    g = [[False] * n for _ in range(n)]
    fn = [[False] * n for _ in range(n)]

    def put(r, c, dark, func=True):
        g[r][c] = dark
        if func:
            fn[r][c] = True

    for (r0, c0) in ((0, 0), (0, n - 7), (n - 7, 0)):                   # the three big corner squares
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if 0 <= r < n and 0 <= c < n:
                    dark = 0 <= dr <= 6 and 0 <= dc <= 6 and (dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4))
                    put(r, c, dark)
    pts = _ALIGN[v]
    for r in pts:
        for c in pts:
            if fn[r][c]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    put(r + dr, c + dc, max(abs(dr), abs(dc)) != 1)
    for i in range(8, n - 8):                                           # the two dotted lines
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)
    put(n - 8, 8, True)                                                 # the one fixed dark square
    fmt = _bch((0b00 << 3) | mask, 0x537, 10) ^ 0x5412                  # level M = 00
    for i in range(15):
        bit = bool((fmt >> i) & 1)
        if i < 6:
            r1, c1 = i, 8
        elif i < 8:
            r1, c1 = i + 1, 8
        elif i == 8:
            r1, c1 = 8, 7
        else:
            r1, c1 = 8, 14 - i
        put(r1, c1, bit)
        if i < 8:
            put(8, n - 1 - i, bit)
        else:
            put(n - 15 + i, 8, bit)
    if v >= 7:
        info = _bch(v, 0x1F25, 12)
        for i in range(18):
            bit = bool((info >> i) & 1)
            put(i // 3, n - 11 + i % 3, bit)
            put(n - 11 + i % 3, i // 3, bit)
    bits = "".join(format(w, "08b") for w in words)
    k, up, c = 0, True, n - 1
    f = _mask_fn(mask)
    while c > 0:
        if c == 6:
            c -= 1
        for step in range(n):
            r = n - 1 - step if up else step
            for cc in (c, c - 1):
                if not fn[r][cc]:
                    bit = k < len(bits) and bits[k] == "1"
                    k += 1
                    g[r][cc] = bit != f(r, cc)
        up = not up
        c -= 2
    return g


def _penalty(g):
    n = len(g)
    p = 0
    for rows in (g, [list(col) for col in zip(*g)]):
        for row in rows:
            run = 1
            for i in range(1, n):
                if row[i] == row[i - 1]:
                    run += 1
                else:
                    p += run - 2 if run >= 5 else 0
                    run = 1
            p += run - 2 if run >= 5 else 0
            s = "".join("1" if x else "0" for x in row)
            p += 40 * (s.count("10111010000") + s.count("00001011101"))
    for r in range(n - 1):
        for c in range(n - 1):
            if g[r][c] == g[r][c + 1] == g[r + 1][c] == g[r + 1][c + 1]:
                p += 3
    dark = sum(map(sum, g))
    p += 10 * (abs(dark * 100 // (n * n) - 50) // 5)
    return p


def matrix(text):
    data = text.encode("utf-8")
    for v in range(1, 11):
        if len(data) <= _capacity(v) - (2 if v < 10 else 3):
            break
    else:
        raise ValueError("text is too long for the code")
    words = _codewords(data, v)
    best = min((_build(words, v, m) for m in range(8)), key=_penalty)
    return best


def svg(text, dark="#000000", light="#ffffff", quiet=4):
    g = matrix(text)
    n = len(g) + 2 * quiet
    cells = "".join(f"M{c + quiet} {r + quiet}h1v1h-1z" for r, row in enumerate(g) for c, x in enumerate(row) if x)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" shape-rendering="crispEdges" role="img" aria-label="QR code">'
            f'<rect width="{n}" height="{n}" fill="{light}"/><path d="{cells}" fill="{dark}"/></svg>')
