"""Fake network pieces for the alert and web tests."""
import struct

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


class Resp:
    def __init__(self, code=200, js=None):
        self.status_code, self._js, self.headers, self.text = code, js if js is not None else {}, {}, ""

    def json(self):
        return self._js


class FakeNet:
    """Records every post / get. `code_for(url)` decides the answer (default 201 for push, 200 for Telegram)."""
    def __init__(self, code=None, updates=None):
        self.posts, self.gets, self.code, self.updates = [], [], code, updates or []
        self.fail = False

    def _code(self, url, default):
        if callable(self.code):
            return self.code(url)
        return self.code if self.code is not None else default

    def post(self, url, data=None, json=None, headers=None, timeout=None):
        if self.fail:
            raise OSError("down")
        self.posts.append({"url": url, "data": data, "json": json, "headers": headers or {}})
        return Resp(self._code(url, 200 if "telegram" in url or "/bot" in url else 201))

    def delete(self, url, auth=None, timeout=None):
        if self.fail:
            raise OSError("down")
        self.deletes = getattr(self, "deletes", []) + [{"url": url, "auth": auth}]
        return Resp(self._code(url, 200))

    def get(self, url, params=None, timeout=None):
        self.gets.append({"url": url, "params": params})
        ups, self.updates = self.updates, []
        return Resp(200, {"ok": True, "result": ups})


def new_device():
    """A pretend phone: its keys as the browser would send them, and the private half to read what arrives."""
    from app import webpush as W
    priv = ec.generate_private_key(ec.SECP256R1())
    import os
    auth = os.urandom(16)
    pub = priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return priv, {"p256dh": W.b64u(pub), "auth": W.b64u(auth)}, auth


def decrypt_push(body, ua_priv, auth):
    """The receiving side of RFC 8291, written separately from the sender."""
    salt, rs, idlen = body[:16], struct.unpack(">I", body[16:20])[0], body[20]
    as_pub, sealed = body[21:21 + idlen], body[21 + idlen:]
    assert rs == 4096
    ua_pub = ua_priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    shared = ua_priv.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_pub))

    def h(n, s, i, k):
        return HKDF(algorithm=hashes.SHA256(), length=n, salt=s, info=i).derive(k)
    ikm = h(32, auth, b"WebPush: info\x00" + ua_pub + as_pub, shared)
    cek, nonce = h(16, salt, b"Content-Encoding: aes128gcm\x00", ikm), h(12, salt, b"Content-Encoding: nonce\x00", ikm)
    plain = AESGCM(cek).decrypt(nonce, sealed, None)
    assert plain[-1] == 2                      # last-record marker
    return plain[:-1]
