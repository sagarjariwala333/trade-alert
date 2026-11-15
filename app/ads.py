"""Ads. On a plan with ads, a result stays hidden ("Signal Identified") until an ad has run for that result.

Flow: start (the server notes the time) -> the app shows the ad -> complete (the server opens the result only if at least
config.AD_SECONDS have passed since start, and only once per start).

Two kinds of ad:
  - the browser app: a placeholder countdown (config.AD_SECONDS). No real ad network can show an ad in a browser app.
  - a store app (config.AD_PROVIDER = "admob"): the app shows an AdMob rewarded ad and the app says "native" when it starts.
    Google then calls /api/ad/ssv ("server-side verification", signed with Google's key). `complete` opens the result only
    after that call arrived. This was written from Google's public documentation and tested with fakes, never against Google.
"""
import base64
import secrets
import time
from urllib.parse import parse_qs

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

import sqlalchemy as sa

from . import config, db, users
from .models import AdConfirmed, AdNative, AdSession, Reveal

MAX_OPEN = 20          # ads started but not finished, per person


def revealed(uid, symbol):
    """{(tf, close_t)} this person already opened for a pair."""
    q = sa.select(Reveal.tf, Reveal.close_t).where(Reveal.user_id == uid, Reveal.symbol == symbol)
    rows = users._run(lambda s: s.execute(q).all())
    return {(tf, ct) for tf, ct in rows}


def is_revealed(uid, symbol, tf, close_t):
    return (tf, int(close_t)) in revealed(uid, symbol)


def start(uid, symbol, tf, close_t, now=None, native=False):
    now = now if now is not None else time.time()
    if native and config.AD_PROVIDER != "admob":
        raise ValueError("ads in the phone app are not switched on")
    if not native and config.AD_PROVIDER == "admob" and not config.AD_WEB_COUNTDOWN:
        raise ValueError("watch the ad in the phone app")
    token = secrets.token_urlsafe(16)

    def go(s):
        s.execute(sa.delete(AdSession).where(AdSession.user_id == uid,
                                             sa.or_(AdSession.used == 1, AdSession.started < now - config.AD_SESSION_MINUTES * 60)))
        n = db.count(s, AdSession, AdSession.user_id == uid)
        if n >= MAX_OPEN:
            raise ValueError("too many ads started, finish one first")
        s.execute(sa.delete(AdNative).where(AdNative.token.not_in(sa.select(AdSession.token))))
        s.execute(sa.delete(AdConfirmed).where(AdConfirmed.token.not_in(sa.select(AdSession.token))))
        s.add(AdSession(token=token, user_id=uid, symbol=symbol, tf=tf, close_t=int(close_t), started=now))
        if native:
            s.flush()
            s.add(AdNative(token=token))
    users._run(go)
    out = {"token": token, "seconds": config.AD_SECONDS, "provider": config.AD_PROVIDER if native else "placeholder", "native": bool(native)}
    if native:                       # the phone app hands these two to AdMob; Google sends them back in its confirmation
        out["user_id"], out["custom_data"] = str(uid), token
    return out


def complete(uid, token, now=None):
    """Opens the result if the ad ran long enough. Returns (symbol, tf, close_t)."""
    now = now if now is not None else time.time()
    token = str(token or "")

    def go(s):
        r = s.execute(sa.select(AdSession.user_id, AdSession.symbol, AdSession.tf, AdSession.close_t, AdSession.started,
                                AdSession.used).where(AdSession.token == token)).first()
        if not r or r[0] != uid:
            raise ValueError("that ad was not started")
        _, symbol, tf, close_t, started, used = r
        if used:
            raise ValueError("that ad was already used")
        if now - started > config.AD_SESSION_MINUTES * 60:
            raise ValueError("that ad took too long, start again")
        if s.get(AdNative, token) is not None:
            if s.get(AdConfirmed, token) is None:
                raise ValueError("the ad is not finished yet")
        elif now - started < config.AD_SECONDS:
            raise ValueError("the ad is not finished yet")
        if s.execute(sa.update(AdSession).where(AdSession.token == token, AdSession.used == 0).values(used=1)).rowcount != 1:
            raise ValueError("that ad was already used")
        db.insert_ignore(s, Reveal, {"user_id": uid, "symbol": symbol, "tf": tf, "close_t": close_t, "at": int(now)})
        return symbol, tf, close_t
    return users._run(go)


# ---------------------------------------------------------------- Google's confirmation (store apps)
_keys = {"at": 0.0, "by_id": {}}


def fetch_ssv_keys(session=None, now=None, force=False):
    """Google's public keys for ad confirmations, {key id: PEM}. Kept for a day; fetched again once when an unknown key id shows up."""
    import requests
    now = now if now is not None else time.time()
    if _keys["by_id"] and not force and now - _keys["at"] < 86400:
        return _keys["by_id"]
    r = (session or requests).get(config.AD_SSV_KEYS_URL, timeout=10)
    if r.status_code != 200:
        raise ValueError("Google's keys could not be read")
    j = r.json()
    got = {str(k.get("keyId")): k.get("pem") for k in (j.get("keys") if isinstance(j, dict) else None) or []
           if isinstance(k, dict) and isinstance(k.get("pem"), str)}
    if not got:
        raise ValueError("Google's keys could not be read")
    _keys.update(at=now, by_id=got)
    return got


def reset_keys():
    _keys.update(at=0.0, by_id={})


def verify_ssv(query, session=None, now=None):
    """Check a confirmation call from Google. `query` is the raw query string. Returns {token, uid, transaction_id} or raises ValueError.
    The signed text is everything before '&signature='; the signature (ECDSA, SHA-256, DER, URL-safe base64) and key_id come last."""
    now = now if now is not None else time.time()
    if not isinstance(query, str) or not 20 <= len(query) <= 4000 or "&signature=" not in query:
        raise ValueError("not a confirmation")
    message = query[:query.index("&signature=")]
    q = {k: v[0] for k, v in parse_qs(query, keep_blank_values=False).items()}
    sig, key_id = q.get("signature"), q.get("key_id")
    if not sig or not key_id or query.index("&signature=") > query.rfind("&key_id="):
        raise ValueError("not a confirmation")
    keys = fetch_ssv_keys(session, now)
    if key_id not in keys:
        keys = fetch_ssv_keys(session, now, force=True)
    pem = keys.get(key_id)
    if not pem:
        raise ValueError("unknown key")
    try:
        pub = serialization.load_pem_public_key(pem.encode())
        pub.verify(base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4)), message.encode(), ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError, TypeError):
        raise ValueError("bad signature")
    try:
        ts = int(q.get("timestamp"))
    except (TypeError, ValueError):
        raise ValueError("no time")
    if abs(now * 1000 - ts) > config.AD_SSV_MAX_AGE * 1000:
        raise ValueError("too old")
    if config.AD_UNIT_ID and q.get("ad_unit") != config.AD_UNIT_ID:
        raise ValueError("not our ad")
    tx, token = q.get("transaction_id"), q.get("custom_data")
    try:
        uid = int(q.get("user_id"))
    except (TypeError, ValueError):
        raise ValueError("no user")
    if not tx or not token:
        raise ValueError("missing details")
    return {"token": token, "uid": uid, "transaction_id": tx}


def confirm_ssv(query, session=None, now=None):
    """A good confirmation from Google marks the started ad as watched. Each transaction counts once."""
    now = now if now is not None else time.time()
    info = verify_ssv(query, session, now)

    def go(s):
        r = s.execute(sa.select(AdSession.user_id, AdSession.used).where(AdSession.token == info["token"])).first()
        if not r or r[0] != info["uid"] or r[1]:
            raise ValueError("that ad was not started")
        if s.get(AdNative, info["token"]) is None:
            raise ValueError("that ad was not started by the phone app")
        if db.insert_ignore(s, AdConfirmed, {"token": info["token"], "transaction_id": info["transaction_id"], "created": now},
                            any_conflict=True) != 1:
            raise ValueError("already confirmed")
    users._run(go)
    return info
