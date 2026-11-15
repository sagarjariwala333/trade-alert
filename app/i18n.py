"""Languages. One file per language in app/static/i18n/<code>.json, flat keys, {name} placeholders.
The app (browser) and the server (alert texts) read the same file. English is the fallback for any missing key.
To add a language: copy en.json, translate the values, save as <code>.json. Nothing else changes.
"""
import json
import os
import re

from . import config

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "i18n")
CODE_RE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$")
_cache = {}


def _dir():
    return DIR


def available():
    """Language codes that have a file, 'en' first."""
    try:
        names = [f[:-5] for f in os.listdir(_dir()) if f.endswith(".json") and CODE_RE.match(f[:-5])]
    except OSError:
        names = []
    return sorted(names, key=lambda c: (c != "en", c))


def load(code):
    """The dictionary for a language ({} if there is none)."""
    code = str(code or "")
    if not CODE_RE.match(code):
        return {}
    path = os.path.join(_dir(), code + ".json")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {}
    hit = _cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        d = {str(k): str(v) for k, v in d.items()} if isinstance(d, dict) else {}
    except (OSError, ValueError):
        d = {}
    _cache[path] = (mtime, d)
    return d


def t(code, key, **vars):
    """Text for `key` in language `code`, falling back to English, then to the key itself."""
    text = load(code).get(key)
    if text is None:
        text = load("en").get(key, key)
    for k, v in vars.items():
        text = text.replace("{" + k + "}", str(v))
    return text


def named():
    """[{code, name}] for the language picker; the name is written in that language."""
    return [{"code": c, "name": load(c).get("lang.name", c)} for c in available()]


def valid(code):
    return str(code or "") in available()


def lang_of(u):
    c = (u or {}).get("lang") or config.DEFAULT_LANG
    return c if valid(c) else "en"
