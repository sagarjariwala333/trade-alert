"""Requests from paid people (an indicator they want, a strategy idea, a question), with an optional picture.

What is sent is data, never code: the text is stored as plain text and never shown as HTML, and a picture is opened with an
image library, re-drawn from its pixels and saved as a fresh PNG under a name made here (so anything hidden in the file,
a second file glued on, its metadata, a wrong extension, is gone). Pictures are never served to other people; the team
reads them with tools/requests_tool.py. A link in the text is flagged so the team knows to be careful. Whether a picture
or a text is a scam cannot be judged by a program: a person on the team looks at it.
"""
import base64
import binascii
import hashlib
import io
import os
import re
import time

import sqlalchemy as sa

from . import config, plans, users
from .models import Request as RequestRow, User

ALLOWED_FORMATS = ("PNG", "JPEG", "WEBP", "GIF")
MAX_PIXELS = 25_000_000          # a bigger picture is refused (a "decompression bomb" is a small file that opens huge)
MAX_SIDE = 2000                  # a bigger picture is made smaller
MIN_TEXT, MAX_TEXT = 5, 2000
MAX_IMAGE_BYTES = 3 * 1024 * 1024
LINK_RE = re.compile(r"(https?://|www\.|\b[a-z0-9-]+\.(com|net|org|io|xyz|co|me|info|ru|cn|top|click)\b)", re.I)


def _dir():
    d = os.path.join(config.DATA_DIR, "requests")
    os.makedirs(d, exist_ok=True)
    return d


def can_send(u):
    return bool(plans.of(u).get("requests"))


def clean_text(raw):
    if not isinstance(raw, str):
        raise ValueError("please write your request")
    t = "".join(ch for ch in raw.replace("\r\n", "\n").replace("\r", "\n") if ch == "\n" or ch == "\t" or ord(ch) >= 32).strip()
    if len(t) < MIN_TEXT:
        raise ValueError(f"please write at least {MIN_TEXT} characters")
    if len(t) > MAX_TEXT:
        raise ValueError(f"at most {MAX_TEXT} characters")
    return t


def make_image(raw):
    """Bytes of a picture someone sent -> bytes of a clean PNG. Raises ValueError if it is not a normal picture."""
    from PIL import Image, UnidentifiedImageError
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        im = Image.open(io.BytesIO(raw))
        if im.format not in ALLOWED_FORMATS:
            raise ValueError("send a PNG, JPG, WEBP or GIF picture")
        w, h = im.size
        if w < 1 or h < 1 or w * h > MAX_PIXELS:
            raise ValueError("that picture is too big")
        im.verify()
        im = Image.open(io.BytesIO(raw))
        im.load()                                   # first frame only; a damaged picture fails here
    except ValueError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError, EOFError, Warning):
        raise ValueError("that picture could not be read")
    has_alpha = im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info
    im = im.convert("RGBA" if has_alpha else "RGB")
    im.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    im.save(out, "PNG")                              # a fresh file: no metadata, nothing appended
    return out.getvalue()


def save_image(b64):
    if not isinstance(b64, str) or len(b64) > (MAX_IMAGE_BYTES * 4) // 3 + 8:
        raise ValueError("that picture is too big (3 MB at most)")
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("that picture could not be read")
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("that picture is too big (3 MB at most)")
    png = make_image(raw)
    sha = hashlib.sha256(png).hexdigest()
    path = os.path.join(_dir(), sha + ".png")
    if not os.path.exists(path):
        with open(path, "wb") as f:
            f.write(png)
    return sha


def create(u, text, image_b64, terms):
    if not can_send(u):
        raise ValueError("your plan cannot send requests")
    if terms is not True:
        raise ValueError("please accept the Terms and Conditions")
    t = clean_text(text)
    sha = save_image(image_b64) if image_b64 else None
    link = int(bool(LINK_RE.search(t)))
    def go(s):
        row = RequestRow(user_id=u["id"], created=int(time.time()), text=t, image=sha, link=link,
                         terms_version=config.TERMS_VERSION, status="new")
        s.add(row)
        s.flush()
        return row.id
    return users._run(go)


def image_path(sha):
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
        return None
    p = os.path.join(_dir(), sha + ".png")
    return p if os.path.exists(p) else None


def _cols():
    r = RequestRow
    return (r.id, r.user_id, User.email, r.created, r.text, r.image, r.link, r.terms_version, r.status)


def _row(r):
    return {"id": r[0], "user_id": r[1], "email": r[2], "created": r[3], "text": r[4], "image": r[5], "link": bool(r[6]),
            "terms_version": r[7], "status": r[8]}


def rows(status=None):
    q = sa.select(*_cols()).join(User, User.id == RequestRow.user_id).order_by(RequestRow.id)
    if status:
        q = q.where(RequestRow.status == status)
    got = users._run(lambda s: s.execute(q).all())
    return [_row(r) for r in got]


def get(rid):
    q = sa.select(*_cols()).join(User, User.id == RequestRow.user_id).where(RequestRow.id == rid)
    got = users._run(lambda s: s.execute(q).first())
    return _row(got) if got else None


def mark(rid, status):
    if status not in ("new", "done"):
        raise ValueError("status must be new or done")
    q = sa.update(RequestRow).where(RequestRow.id == rid).values(status=status)
    return users._run(lambda s: s.execute(q).rowcount) == 1


def count_for(uid):
    q = sa.select(sa.func.count()).select_from(RequestRow).where(RequestRow.user_id == uid)
    return users._run(lambda s: s.scalar(q))


def images_of(uid):
    q = sa.select(RequestRow.image).where(RequestRow.user_id == uid, RequestRow.image.is_not(None)).distinct()
    got = users._run(lambda s: s.execute(q).all())
    return [r[0] for r in got]


def drop_files(shas):
    """After an account was deleted (its requests went with it): remove the pictures nobody else's request uses."""
    for sha in shas:
        q = sa.select(sa.func.count()).select_from(RequestRow).where(RequestRow.image == sha)
        left = users._run(lambda s: s.scalar(q))
        p = image_path(sha)
        if p and left == 0:
            try:
                os.remove(p)
            except OSError:
                pass
