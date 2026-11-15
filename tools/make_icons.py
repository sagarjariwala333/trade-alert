"""Draws the app icons (original artwork: three candles). Run: python tools/make_icons.py"""
import os
from PIL import Image, ImageDraw

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "static", "icons")
BG, UP, DOWN, ACC = (15, 18, 22, 255), (62, 201, 124, 255), (240, 106, 106, 255), (107, 155, 255, 255)
SS = 4                                   # draw 4x bigger, then shrink: smooth edges


def candles(d, box, colors, mono=False):
    """Three candles inside box=(x0,y0,x1,y1)."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    cw = w * 0.20
    gap = (w - 3 * cw) / 2
    spec = [  # (body top, body bottom, wick top, wick bottom) as fractions of the height
        (0.42, 0.78, 0.30, 0.90),
        (0.22, 0.58, 0.10, 0.72),
        (0.30, 0.62, 0.14, 0.80),
    ]
    for k, (bt, bb, wt, wb) in enumerate(spec):
        cx = x0 + k * (cw + gap) + cw / 2
        col = (255, 255, 255, 255) if mono else colors[k]
        d.rectangle([cx - cw * 0.06, y0 + wt * h, cx + cw * 0.06, y0 + wb * h], fill=col)
        d.rounded_rectangle([cx - cw / 2, y0 + bt * h, cx + cw / 2, y0 + bb * h], radius=cw * 0.14, fill=col)


def make(name, size, kind):
    S = size * SS
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if kind == "badge":
        candles(d, (S * 0.14, S * 0.14, S * 0.86, S * 0.86), None, mono=True)
    else:
        if kind == "round":
            d.rounded_rectangle([0, 0, S - 1, S - 1], radius=S * 0.22, fill=BG)
        else:                              # maskable / apple: full-bleed, the OS cuts the shape
            d.rectangle([0, 0, S, S], fill=BG)
        pad = S * (0.24 if kind in ("maskable", "apple") else 0.17)
        candles(d, (pad, pad, S - pad, S - pad), (UP, DOWN, UP))
        r = S * 0.035
        d.rounded_rectangle([pad, S - pad * 0.62 - r, S - pad, S - pad * 0.62 + r], radius=r, fill=ACC)
    img = img.resize((size, size), Image.LANCZOS)
    img.save(os.path.join(OUT, name), optimize=True)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    make("icon-192.png", 192, "round")
    make("icon-512.png", 512, "round")
    make("icon-maskable-512.png", 512, "maskable")
    make("apple-touch-icon.png", 180, "apple")
    make("badge-96.png", 96, "badge")
    print(sorted(os.listdir(OUT)))
