"""Phone push (Web Push): VAPID signing (RFC 8292) and message encryption (RFC 8291, aes128gcm / RFC 8188).

Written with the 'cryptography' and 'PyJWT' packages only. Works on Android (Chrome) and on iPhone for an app
added to the Home Screen. Needs config.VAPID_SUBJECT (a mailto: address) or it stays off.
"""
import base64
import json
import os
import struct
import time
from urllib.parse import urlparse

import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import config, users

RECORD_SIZE = 4096
MAX_PAYLOAD = 3000          # bytes before encryption (push services accept about 4000)


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def b64u_dec(s):
    s = str(s)
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _pub_bytes(key):
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


# ---------------------------------------------------------------- VAPID keys
def new_vapid_keys():
    k = ec.generate_private_key(ec.SECP256R1())
    priv = k.private_numbers().private_value.to_bytes(32, "big")
    return {"private": b64u(priv), "public": b64u(_pub_bytes(k))}


def load_private(raw_b64u):
    return ec.derive_private_key(int.from_bytes(b64u_dec(raw_b64u), "big"), ec.SECP256R1())


def vapid_keys():
    """From the environment if set, else made once and kept in the database."""
    if config.VAPID_PRIVATE_KEY and config.VAPID_PUBLIC_KEY:
        return {"private": config.VAPID_PRIVATE_KEY, "public": config.VAPID_PUBLIC_KEY}
    return json.loads(users.kv_get_or_make("vapid_keys", lambda: json.dumps(new_vapid_keys())))


def ready():
    return bool(config.VAPID_SUBJECT) and (config.VAPID_SUBJECT.startswith("mailto:")
                                           or config.VAPID_SUBJECT.startswith("https://"))


def public_key():
    return vapid_keys()["public"]


def vapid_header(endpoint, keys=None, now=None, subject=None):
    keys = keys or vapid_keys()
    u = urlparse(endpoint)
    claims = {"aud": f"{u.scheme}://{u.netloc}", "exp": int((now or time.time()) + 12 * 3600),
              "sub": subject or config.VAPID_SUBJECT}
    tok = jwt.encode(claims, load_private(keys["private"]), algorithm="ES256")
    return f"vapid t={tok}, k={keys['public']}"


# ---------------------------------------------------------------- encryption
def _hkdf(length, salt, info, ikm):
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(payload, ua_public_b64u, auth_b64u, as_private=None, salt=None):
    """RFC 8291 message encryption. Returns the request body (header + one encrypted record)."""
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("message too long")
    ua_public, auth = b64u_dec(ua_public_b64u), b64u_dec(auth_b64u)
    if len(ua_public) != 65 or ua_public[0] != 4 or len(auth) != 16:
        raise ValueError("bad device keys")
    as_key = as_private or ec.generate_private_key(ec.SECP256R1())
    as_public = _pub_bytes(as_key)
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    shared = as_key.exchange(ec.ECDH(), ua_key)
    ikm = _hkdf(32, auth, b"WebPush: info\x00" + ua_public + as_public, shared)
    salt = salt or os.urandom(16)
    cek = _hkdf(16, salt, b"Content-Encoding: aes128gcm\x00", ikm)
    nonce = _hkdf(12, salt, b"Content-Encoding: nonce\x00", ikm)
    sealed = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)         # 0x02 = last (only) record
    return salt + struct.pack(">I", RECORD_SIZE) + bytes([len(as_public)]) + as_public + sealed


# ---------------------------------------------------------------- sending
def send(sub, message, session=None, ttl=3600, urgency="normal"):
    """Send one push. Returns 'ok', 'gone' (the device is no longer valid), 'retry' or 'error'."""
    import requests
    s = session or requests
    if isinstance(message, (dict, list)):
        message = json.dumps(message, separators=(",", ":"))
    try:
        body = encrypt(message.encode("utf-8"), sub["p256dh"], sub["auth"])
        headers = {"Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
                   "TTL": str(ttl), "Urgency": urgency, "Authorization": vapid_header(sub["endpoint"])}
        r = s.post(sub["endpoint"], data=body, headers=headers, timeout=15)
    except (OSError, ValueError):
        return "error"
    if r.status_code in (200, 201, 202):
        return "ok"
    if r.status_code in (404, 410):
        return "gone"
    if r.status_code == 429 or r.status_code >= 500:
        return "retry"
    return "error"
