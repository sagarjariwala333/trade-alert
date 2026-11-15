"""Phone push for the store apps (Android and iPhone) through Firebase Cloud Messaging (HTTP v1).

This is the SERVER half only. The apps themselves (and the Firebase project, Apple and Google developer accounts) are not
here: the app gets a device token from Firebase and registers it with /api/push/device. Off until config.FCM_PROJECT_ID and
config.FCM_SERVICE_ACCOUNT (the service-account JSON, or the path to its file) are set.
Written from Google's public documentation; tested with fakes, never against the real service.
"""
import json
import threading
import time

import jwt

from . import config

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"
SEND_URL = "https://fcm.googleapis.com/v1/projects/{project}/messages:send"
_lock = threading.Lock()
_cached = {"token": None, "exp": 0.0}


def reset():
    with _lock:
        _cached.update(token=None, exp=0.0)


def account():
    """The service account as a dict (client_email, private_key, token_uri), or None if missing or broken."""
    raw = (config.FCM_SERVICE_ACCOUNT or "").strip()
    if not raw:
        return None
    try:
        j = json.loads(raw) if raw.startswith("{") else json.load(open(raw, encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(j, dict) or not isinstance(j.get("client_email"), str) or not isinstance(j.get("private_key"), str):
        return None
    uri = j.get("token_uri")
    return {"client_email": j["client_email"], "private_key": j["private_key"],
            "token_uri": uri if isinstance(uri, str) and uri.startswith("https://") else DEFAULT_TOKEN_URI}


def ready():
    return bool(config.FCM_PROJECT_ID and account())


def _access_token(session, now):
    with _lock:
        if _cached["token"] and now < _cached["exp"] - 60:
            return _cached["token"]
    acc = account()
    assertion = jwt.encode({"iss": acc["client_email"], "scope": SCOPE, "aud": acc["token_uri"], "iat": int(now), "exp": int(now) + 3600},
                           acc["private_key"], algorithm="RS256")
    r = session.post(acc["token_uri"], data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion}, timeout=15)
    j = r.json() if r.status_code == 200 else {}
    tok, life = j.get("access_token"), j.get("expires_in")
    if not isinstance(tok, str) or not tok:
        raise ValueError("no access token")
    with _lock:
        _cached.update(token=tok, exp=now + (life if isinstance(life, (int, float)) and not isinstance(life, bool) else 3000))
    return tok


def _body(token, m):
    tag = str(m.get("tag") or "")
    return {"message": {
        "token": token,
        "notification": {"title": str(m.get("title") or ""), "body": str(m.get("body") or "")},
        "data": {"url": str(m.get("url") or "/"), "tag": tag},
        "android": {"priority": "HIGH", "notification": dict({"tag": tag}, **({"default_sound": False, "notification_priority": "PRIORITY_LOW"} if m.get("silent") else {}))},
        "apns": {"headers": {"apns-priority": "10"}, "payload": {"aps": {"thread-id": tag}}}}}


def send(token, message, session=None, now=None):
    """Send one alert to one device. Returns 'ok', 'gone' (the token is no longer valid), 'retry' or 'error'."""
    import requests
    s = session or requests
    now = now if now is not None else time.time()
    try:
        tok = _access_token(s, now)
        r = s.post(SEND_URL.format(project=config.FCM_PROJECT_ID), json=_body(token, message),
                   headers={"Authorization": "Bearer " + tok}, timeout=15)
    except (OSError, ValueError, jwt.PyJWTError):
        return "error"
    code = r.status_code
    if code == 200:
        return "ok"
    if code == 404:
        return "gone"
    if code == 401:
        reset()                                          # our access token was refused: get a new one next time
        return "retry"
    if code == 429 or code >= 500:
        return "retry"
    if code == 400:
        try:
            details = r.json().get("error", {}).get("details", [])
        except (ValueError, AttributeError):
            details = []
        if isinstance(details, list) and any(isinstance(d, dict) and d.get("errorCode") == "UNREGISTERED" for d in details):
            return "gone"
    return "error"
