"""Which exact text a person accepted.

Every acceptance (the notice at sign-up and every 4 hours, and the Mock Trade terms) is saved with a fingerprint (SHA-256)
of the texts in force at that moment. The texts themselves are kept once per fingerprint in the table `terms_text`, so later
you can show what a person accepted on a given day. The fingerprint changes when terms.html, the accept sentences, the Mock
Trade terms or the operator details change. Call `archive()` at start-up.
"""
import hashlib
import json
import os
import time

from . import config, i18n

STATIC = os.path.join(os.path.dirname(__file__), "static")
KEYS = ("auth.accept", "ack.title", "ack.text", "ack.button", "mock.terms_title", "mock.terms_1", "mock.terms_2", "mock.terms_3", "mock.terms_4",
        "mock.shared_note")
_cache = {}


def bundle():
    """The texts in force, as one piece of text (stable order)."""
    try:
        with open(os.path.join(STATIC, "terms.html"), encoding="utf-8") as f:
            page = f.read()
    except OSError:
        page = ""
    words = {k: i18n.t("en", k) for k in KEYS}
    return json.dumps({"terms_html": page, "words": words, "operator": [config.OPERATOR_NAME, config.OPERATOR_ADDRESS, config.TERMS_LAW],
                       "ack_version": config.ACK_VERSION, "mock_version": config.MOCK_TERMS_VERSION}, sort_keys=True, ensure_ascii=False)


def current_hash():
    text = bundle()
    h = _cache.get(text)
    if h is None:
        h = _cache[text] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return h


def archive(now=None):
    """Keep the text that is in force (once per fingerprint). Never raises."""
    from . import db, users
    from .models import TermsText
    try:
        text = bundle()
        h = current_hash()
        row = {"hash": h, "version": f"{config.ACK_VERSION}/{config.MOCK_TERMS_VERSION}",
               "at": int(now if now is not None else time.time()), "text": text}
        users._run(lambda s: db.insert_ignore(s, TermsText, row))
        return h
    except Exception:       # noqa: BLE001 - an archive problem must never stop the app
        return ""
