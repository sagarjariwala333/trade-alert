"""Phone-app ads: Google's signed confirmation (server-side verification), written from the public documentation, tested with a made-up Google key."""
import os
import base64
import time
from urllib.parse import quote

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature, encode_dss_signature
from fakes import FakeNet, Resp
from helpers import *
import dbq
from app import ads, config, users, web
from test_gate_web import FakeRunner, signup, uid, save, DIV, HAM

KEY_ID = "3335741209"


class KeyNet:
    def __init__(self, keys, code=200):
        self.keys, self.code, self.gets = keys, code, 0

    def get(self, url, params=None, timeout=None):
        self.gets += 1
        return Resp(self.code, {"keys": self.keys})


@pytest.fixture
def g(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "g.db"))
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT"])
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    monkeypatch.setattr(config, "VAPID_SUBJECT", "mailto:owner@example.com")
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", "")
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", "")
    monkeypatch.setattr(config, "DEFAULT_PLAN", "free")
    monkeypatch.setattr(config, "AD_SECONDS", 15)
    monkeypatch.setattr(config, "AD_PROVIDER", "admob")
    monkeypatch.setattr(config, "AD_UNIT_ID", "")
    monkeypatch.setattr(users, "_DUMMY_HASH", None)
    ads.reset_keys()
    priv = ec.generate_private_key(ec.SECP256R1())
    pem = priv.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    net = KeyNet([{"keyId": int(KEY_ID), "pem": pem, "base64": "x"}])
    app = web.create_app(FakeRunner(), FakeNet(), FakeNet(), ads_session=net)
    yield type("G", (), {"app": app, "priv": priv, "net": net, "pem": pem})
    ads.reset_keys()


def sign(priv, params, key_id=KEY_ID, sig_over=None):
    """Build the query the way Google does: the values, then &signature=...&key_id=..."""
    message = "&".join(f"{k}={quote(str(v), safe='')}" for k, v in params)
    der = priv.sign((sig_over if sig_over is not None else message).encode(), ec.ECDSA(hashes.SHA256()))
    sig = base64.urlsafe_b64encode(der).decode().rstrip("=")
    return f"{message}&signature={sig}&key_id={key_id}"


def params(token, user, tx="tx1", ts=None, unit="u1"):
    ts = int((ts if ts is not None else time.time()) * 1000)
    return [("ad_network", "5450213213286189855"), ("ad_unit", unit), ("custom_data", token), ("reward_amount", 1),
            ("reward_item", "reveal"), ("timestamp", ts), ("transaction_id", tx), ("user_id", user)]


def start_native(user, close_t=1, now=None):
    return ads.start(user, "BTCUSDT", "1h", close_t, now=now, native=True)["token"]


def mkuser(email="a@x.com"):
    users.create_user(email, "password1", True)
    return users.user_by_email(email)["id"]


# ---------------------------------------------------------------- the check itself
def test_a_good_confirmation_is_accepted(g):
    u = mkuser()
    t = start_native(u)
    info = ads.verify_ssv(sign(g.priv, params(t, u)), g.net)
    assert info == {"token": t, "uid": u, "transaction_id": "tx1"}


def test_a_changed_value_is_refused(g):
    u = mkuser()
    t = start_native(u)
    q = sign(g.priv, params(t, u))
    for old, new in (("reward_amount=1", "reward_amount=9"), ("transaction_id=tx1", "transaction_id=tx2"), (f"user_id={u}", f"user_id={u + 1}")):
        assert old in q
        with pytest.raises(ValueError, match="bad signature"):
            ads.verify_ssv(q.replace(old, new), g.net)


def test_a_signature_from_another_key_is_refused(g):
    u = mkuser()
    t = start_native(u)
    other = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(ValueError, match="bad signature"):
        ads.verify_ssv(sign(other, params(t, u)), g.net)


def test_a_key_that_signs_a_different_text_is_refused(g):
    u = mkuser()
    t = start_native(u)
    with pytest.raises(ValueError, match="bad signature"):
        ads.verify_ssv(sign(g.priv, params(t, u), sig_over="something else"), g.net)


def test_unknown_key_id_is_refused_after_one_new_look(g):
    u = mkuser()
    t = start_native(u)
    q = sign(g.priv, params(t, u), key_id="999")
    with pytest.raises(ValueError, match="unknown key"):
        ads.verify_ssv(q, g.net)
    assert g.net.gets == 2                                      # first load, then one new look for the unknown id


def test_keys_are_kept_for_a_day(g):
    u = mkuser()
    t = start_native(u)
    now = time.time()
    ads.verify_ssv(sign(g.priv, params(t, u, ts=now)), g.net, now=now)
    ads.verify_ssv(sign(g.priv, params(t, u, ts=now + 3600)), g.net, now=now + 3600)
    assert g.net.gets == 1
    ads.verify_ssv(sign(g.priv, params(t, u, ts=now + 90000)), g.net, now=now + 90000)
    assert g.net.gets == 2


def test_a_new_key_from_google_is_picked_up(g):
    u = mkuser()
    t = start_native(u)
    ads.verify_ssv(sign(g.priv, params(t, u)), g.net)
    new = ec.generate_private_key(ec.SECP256R1())
    g.net.keys.append({"keyId": 777, "pem": new.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()})
    assert ads.verify_ssv(sign(new, params(t, u), key_id="777"), g.net)["uid"] == u


def test_google_keys_that_cannot_be_read_refuse(g):
    u = mkuser()
    t = start_native(u)
    q = sign(g.priv, params(t, u))
    for net in (KeyNet([], 200), KeyNet([{"keyId": 1}], 200), KeyNet([{"keyId": 1, "pem": "x"}], 500)):
        ads.reset_keys()
        with pytest.raises(ValueError):
            ads.verify_ssv(q, net)
    ads.reset_keys()
    bad = KeyNet([{"keyId": int(KEY_ID), "pem": "not a key"}])
    with pytest.raises(ValueError, match="bad signature"):
        ads.verify_ssv(q, bad)


def test_old_and_future_confirmations_are_refused(g, monkeypatch):
    u = mkuser()
    t = start_native(u)
    now = time.time()
    monkeypatch.setattr(config, "AD_SSV_MAX_AGE", 600)
    for ts in (now - 601, now + 601):
        with pytest.raises(ValueError, match="too old"):
            ads.verify_ssv(sign(g.priv, params(t, u, ts=ts)), g.net, now=now)
    for ts in (now - 590, now + 590):
        assert ads.verify_ssv(sign(g.priv, params(t, u, ts=ts)), g.net, now=now)


def test_no_time_is_refused(g):
    u = mkuser()
    t = start_native(u)
    p = [x for x in params(t, u) if x[0] != "timestamp"]
    with pytest.raises(ValueError, match="no time"):
        ads.verify_ssv(sign(g.priv, p), g.net)
    p = params(t, u)
    p = [(k, "soon" if k == "timestamp" else v) for k, v in p]
    with pytest.raises(ValueError, match="no time"):
        ads.verify_ssv(sign(g.priv, p), g.net)


def test_the_ad_unit_must_be_ours_when_set(g, monkeypatch):
    u = mkuser()
    t = start_native(u)
    assert ads.verify_ssv(sign(g.priv, params(t, u, unit="whatever")), g.net)       # empty setting = any unit
    monkeypatch.setattr(config, "AD_UNIT_ID", "ours")
    assert ads.verify_ssv(sign(g.priv, params(t, u, unit="ours")), g.net)
    with pytest.raises(ValueError, match="not our ad"):
        ads.verify_ssv(sign(g.priv, params(t, u, unit="theirs")), g.net)
    with pytest.raises(ValueError, match="not our ad"):
        ads.verify_ssv(sign(g.priv, [x for x in params(t, u) if x[0] != "ad_unit"]), g.net)


def test_missing_details_are_refused(g):
    u = mkuser()
    t = start_native(u)
    for drop, why in (("transaction_id", "missing"), ("custom_data", "missing"), ("user_id", "no user")):
        with pytest.raises(ValueError, match=why):
            ads.verify_ssv(sign(g.priv, [x for x in params(t, u) if x[0] != drop]), g.net)
    with pytest.raises(ValueError, match="no user"):
        ads.verify_ssv(sign(g.priv, [(k, "abc" if k == "user_id" else v) for k, v in params(t, u)]), g.net)


def test_rubbish_is_refused(g):
    for q in (None, 5, "", "a=b", "x" * 5000, "a=1&signature=abc", "a=1&key_id=1", "signature=abc&key_id=1&a=1&b=2&c=3&d=4",
              "a=1111111111111111&key_id=1&signature=abc", b"bytes"):
        with pytest.raises(ValueError):
            ads.verify_ssv(q, g.net)
    assert g.net.gets == 0                                     # nothing was fetched for rubbish


def test_the_signature_must_come_before_the_key_id(g):
    u = mkuser()
    t = start_native(u)
    q = sign(g.priv, params(t, u))
    sig = q[q.index("&signature="):q.index("&key_id=")]
    swapped = q[:q.index("&signature=")] + f"&key_id={KEY_ID}" + sig
    with pytest.raises(ValueError):
        ads.verify_ssv(swapped, g.net)


# ---------------------------------------------------------------- start / complete / confirm
def test_native_start_needs_admob(g, monkeypatch):
    u = mkuser()
    monkeypatch.setattr(config, "AD_PROVIDER", "placeholder")
    with pytest.raises(ValueError, match="not switched on"):
        ads.start(u, "BTCUSDT", "1h", 1, native=True)
    assert ads.start(u, "BTCUSDT", "1h", 1)["provider"] == "placeholder"


def test_browser_ads_can_be_switched_off_for_admob(g, monkeypatch):
    u = mkuser()
    assert ads.start(u, "BTCUSDT", "1h", 1)["native"] is False and ads.start(u, "BTCUSDT", "1h", 1)["provider"] == "placeholder"
    monkeypatch.setattr(config, "AD_WEB_COUNTDOWN", False)
    with pytest.raises(ValueError, match="phone app"):
        ads.start(u, "BTCUSDT", "1h", 1)
    r = ads.start(u, "BTCUSDT", "1h", 1, native=True)
    assert r["native"] is True and r["provider"] == "admob"


def test_a_phone_ad_does_not_open_by_waiting(g):
    u = mkuser()
    now = time.time()
    t = start_native(u, now=now - 100)
    with pytest.raises(ValueError, match="not finished"):
        ads.complete(u, t, now=now)


def test_a_phone_ad_opens_after_google_confirms(g):
    u = mkuser()
    t = start_native(u, close_t=42)
    ads.confirm_ssv(sign(g.priv, params(t, u)), g.net)
    assert ads.complete(u, t) == ("BTCUSDT", "1h", 42)
    assert ads.is_revealed(u, "BTCUSDT", "1h", 42)
    with pytest.raises(ValueError, match="already used"):
        ads.complete(u, t)


def test_a_browser_ad_still_works_by_waiting(g):
    u = mkuser()
    now = time.time()
    t = ads.start(u, "BTCUSDT", "1h", 7, now=now - 20)["token"]
    assert ads.complete(u, t, now=now) == ("BTCUSDT", "1h", 7)


def test_the_same_transaction_counts_once(g):
    u = mkuser()
    t = start_native(u)
    q = sign(g.priv, params(t, u, tx="same"))
    ads.confirm_ssv(q, g.net)
    with pytest.raises(ValueError, match="already confirmed"):
        ads.confirm_ssv(q, g.net)
    t2 = start_native(u, close_t=2)
    with pytest.raises(ValueError):                           # the same transaction cannot open a second ad
        ads.confirm_ssv(sign(g.priv, params(t2, u, tx="same")), g.net)
    with pytest.raises(ValueError, match="not finished"):
        ads.complete(u, t2)


def test_a_confirmation_for_someone_elses_ad_is_refused(g):
    a, b = mkuser("a@x.com"), mkuser("b@x.com")
    t = start_native(a)
    with pytest.raises(ValueError, match="not started"):
        ads.confirm_ssv(sign(g.priv, params(t, b)), g.net)
    with pytest.raises(ValueError):
        ads.complete(b, t)


def test_a_confirmation_for_an_unknown_or_used_ad_is_refused(g):
    u = mkuser()
    with pytest.raises(ValueError, match="not started"):
        ads.confirm_ssv(sign(g.priv, params("nope", u)), g.net)
    t = start_native(u)
    ads.confirm_ssv(sign(g.priv, params(t, u, tx="a")), g.net)
    ads.complete(u, t)
    with pytest.raises(ValueError, match="not started"):
        ads.confirm_ssv(sign(g.priv, params(t, u, tx="b")), g.net)


def test_a_confirmation_cannot_open_a_browser_ad(g):
    u = mkuser()
    t = ads.start(u, "BTCUSDT", "1h", 1)["token"]
    with pytest.raises(ValueError, match="phone app"):
        ads.confirm_ssv(sign(g.priv, params(t, u)), g.net)


def test_a_confirmation_that_comes_early_is_kept(g):
    """Google may call before the app asks: the order must not matter."""
    u = mkuser()
    t = start_native(u, close_t=5)
    ads.confirm_ssv(sign(g.priv, params(t, u)), g.net)
    assert ads.complete(u, t)[2] == 5


def test_old_confirmations_are_cleaned_with_their_ads(g):
    u = mkuser()
    t = start_native(u)
    ads.confirm_ssv(sign(g.priv, params(t, u)), g.net)
    ads.complete(u, t)
    start_native(u, close_t=9)                                  # starting another ad cleans the used one
    con = dbq.connect()
    assert con.execute("SELECT COUNT(*) FROM ad_confirmed").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM ad_native").fetchone()[0] == 1
    con.close()


# ---------------------------------------------------------------- over the web
def web_ad(g):
    cl = g.app.test_client()
    signup(cl)
    save(6000, [DIV, HAM])
    return cl


def test_web_flow_for_a_phone_app(g):
    cl = web_ad(g)
    r = cl.post("/api/ad/start", json={"symbol": "BTCUSDT", "tf": "1h", "close_t": 6000, "native": True})
    assert r.status_code == 200 and r.get_json()["native"] is True and r.get_json()["provider"] == "admob"
    t = r.get_json()["token"]
    assert cl.post("/api/ad/complete", json={"token": t}).status_code == 400
    q = sign(g.priv, params(t, uid()))
    anon = g.app.test_client()                                  # Google has no login
    assert anon.get("/api/ad/ssv?" + q).status_code == 200
    assert anon.get("/api/ad/ssv?" + q).status_code == 400      # the same transaction again
    assert cl.post("/api/ad/complete", json={"token": t}).status_code == 200
    assert cl.get("/api/latest").get_json()["items"]["BTCUSDT"]["1h"]["status"] == "ok"


def test_web_ssv_refuses_bad_calls(g):
    cl = web_ad(g)
    t = cl.post("/api/ad/start", json={"symbol": "BTCUSDT", "tf": "1h", "close_t": 6000, "native": True}).get_json()["token"]
    anon = g.app.test_client()
    other = ec.generate_private_key(ec.SECP256R1())
    for q in ("", "a=b", sign(other, params(t, uid())), sign(g.priv, params(t, uid() + 5)), sign(g.priv, params(t, uid(), ts=1))):
        r = anon.get("/api/ad/ssv?" + q)
        assert r.status_code == 400 and r.get_data(as_text=True) == "not accepted", q
    assert cl.post("/api/ad/complete", json={"token": t}).status_code == 400
    assert anon.post("/api/ad/ssv", json={}).status_code == 405


def test_web_native_flag_needs_admob_and_exactly_true(g, monkeypatch):
    cl = web_ad(g)
    body = {"symbol": "BTCUSDT", "tf": "1h", "close_t": 6000}
    for flag in ("true", 1, "yes", None):
        r = cl.post("/api/ad/start", json=dict(body, native=flag))
        assert r.status_code == 200 and r.get_json()["native"] is False, flag      # only the real true counts
    monkeypatch.setattr(config, "AD_PROVIDER", "placeholder")
    r = cl.post("/api/ad/start", json=dict(body, native=True))
    assert r.status_code == 400 and "not switched on" in r.get_json()["error"]


def test_web_native_flag_works_for_news_and_calendar_too(g):
    from app import news as N, econ as E
    cl = web_ad(g)
    for mod in (N, E):
        r = cl.post("/api/ad/start", json={"symbol": mod.SYMBOL, "tf": mod.TF, "close_t": 1, "native": True})
        assert r.status_code == 400                             # nothing to open there: the checks still come first


def test_a_huge_but_signed_call_is_refused(g):
    u = mkuser()
    t = start_native(u)
    p = params(t, u) + [("extra", "z" * 4100)]
    with pytest.raises(ValueError, match="not a confirmation"):
        ads.verify_ssv(sign(g.priv, p), g.net)


def test_start_gives_the_phone_app_the_two_values_for_google(g):
    u = mkuser()
    r = ads.start(u, "BTCUSDT", "1h", 1, native=True)
    assert r["user_id"] == str(u) and r["custom_data"] == r["token"]
    plain = ads.start(u, "BTCUSDT", "1h", 2)
    assert "user_id" not in plain and "custom_data" not in plain          # the browser never gets them


def test_the_app_script_sends_the_flag_and_retries():
    js = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "static", "app.js"), encoding="utf-8").read()
    assert "native: hasNativeAd()" in js and "user_id: start.user_id, custom_data: start.custom_data" in js
    assert "tries >= 8" in js
