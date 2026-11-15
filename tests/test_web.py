import json
import os
import re
import subprocess

import pytest
from helpers import *
from fakes import FakeNet, new_device
from app import config, users, web
from app import runner as RN


class FakeRunner:
    def __init__(self):
        self.status = {}
        self.boots = 0

    def bootstrap_all(self):
        self.boots += 1


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "w.db"))
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT"])
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    monkeypatch.setattr(config, "VAPID_SUBJECT", "mailto:owner@example.com")
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", "")
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", "")
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setattr(config, "TELEGRAM_BOT_USERNAME", "trade_alert_bot")
    rn = FakeRunner()
    push, tg = FakeNet(), FakeNet()
    app = web.create_app(rn, push, tg)
    return app, rn, push, tg


def signup(cl, email="a@x.com", pw="password1", accept=True):
    return cl.post("/api/signup", json={"email": email, "password": pw, "accept": accept})


# ---------------------------------------------------------------- files
def test_pages_and_files(env):
    app, *_ = env
    cl = app.test_client()
    r = cl.get("/")
    assert r.status_code == 200 and b"/app.js" in r.data and b"manifest.webmanifest" in r.data
    assert b"<script>" not in r.data and b"onclick" not in r.data
    assert cl.get("/app.js").mimetype == "text/javascript" and cl.get("/app.css").mimetype == "text/css"
    sw = cl.get("/sw.js")
    assert sw.mimetype == "text/javascript" and sw.headers["Service-Worker-Allowed"] == "/"
    assert b"showNotification" in sw.data
    m = cl.get("/manifest.webmanifest")
    assert m.mimetype == "application/manifest+json"
    j = m.get_json()
    assert j["start_url"] == "/" and j["display"] == "standalone" and j["name"] == "Trade Alert"
    sizes = {(i["sizes"], i["purpose"]) for i in j["icons"]}
    assert ("192x192", "any") in sizes and ("512x512", "any") in sizes and ("512x512", "maskable") in sizes
    for i in j["icons"]:
        r = cl.get(i["src"])
        assert r.status_code == 200 and r.mimetype == "image/png" and r.data[:8] == b"\x89PNG\r\n\x1a\n"
    assert cl.get("/icons/apple-touch-icon.png").status_code == 200 and cl.get("/icons/badge-96.png").status_code == 200
    assert cl.get("/icons/nope.png").status_code == 404 and cl.get("/icons/secret.txt").status_code == 404
    assert cl.get("/icons/../app.py").status_code in (404, 308)
    assert cl.get("/healthz").get_json() == {"ok": True}
    t = cl.get("/terms").get_data(as_text=True)
    assert "Not financial advice" in t and "{{" not in t and "Trade Alert" in t


def test_png_sizes_are_what_the_manifest_says():
    from PIL import Image
    d = os.path.join(os.path.dirname(web.__file__), "static", "icons")
    for name, size in (("icon-192.png", 192), ("icon-512.png", 512), ("icon-maskable-512.png", 512),
                       ("apple-touch-icon.png", 180), ("badge-96.png", 96)):
        assert Image.open(os.path.join(d, name)).size == (size, size), name


def test_security_headers(env):
    app, *_ = env
    r = app.test_client().get("/")
    assert "script-src 'self'" in r.headers["Content-Security-Policy"] and "unsafe-inline" not in r.headers["Content-Security-Policy"]
    assert r.headers["X-Frame-Options"] == "DENY" and r.headers["X-Content-Type-Options"] == "nosniff"
    assert app.test_client().get("/api/public").headers["Cache-Control"] == "no-store"


def test_terms_contact_line_only_when_set(env, monkeypatch):
    app, *_ = env
    monkeypatch.setenv("CONTACT_EMAIL", "owner@example.com")
    assert "Contact: owner@example.com" in app.test_client().get("/terms").get_data(as_text=True)
    monkeypatch.setenv("CONTACT_EMAIL", "<script>x</script>")
    assert "<script>x" not in app.test_client().get("/terms").get_data(as_text=True)
    monkeypatch.delenv("CONTACT_EMAIL")
    assert "Contact:" not in app.test_client().get("/terms").get_data(as_text=True)


# ---------------------------------------------------------------- accounts over the web
def test_signup_login_logout(env):
    app, rn, *_ = env
    cl = app.test_client()
    assert cl.get("/api/me").status_code == 401
    assert signup(cl, accept=False).status_code == 400
    assert signup(cl, pw="short").status_code == 400
    assert signup(cl, email="nope").status_code == 400
    assert rn.boots == 0
    assert signup(cl).status_code == 200 and rn.boots == 1
    me = cl.get("/api/me").get_json()
    assert me["email"] == "a@x.com" and me["pairs"] == ["BTCUSDT"] and me["tfs"] == ["1h", "4h", "12h", "1d"]
    assert '"pw"' not in json.dumps(me) and "pw" not in me and me["config"]["catalog"] == ["BTCUSDT", "ETHUSDT"]
    assert me["config"]["push_ready"] is True and len(me["config"]["vapid_public"]) > 60
    assert me["config"]["telegram_ready"] is True and me["devices"] == 0 and me["tg_linked"] is False
    assert cl.post("/api/logout", json={}).status_code == 200
    assert cl.get("/api/me").status_code == 401
    assert signup(cl).status_code == 400                                          # email taken
    other = app.test_client()
    assert other.post("/api/login", json={"email": "a@x.com", "password": "wrong"}).status_code == 401
    assert other.get("/api/me").status_code == 401
    assert other.post("/api/login", json={"email": "A@X.com", "password": "password1"}).status_code == 200
    assert other.get("/api/me").status_code == 200


def test_cookie_flags(env, monkeypatch):
    app, *_ = env
    cl = app.test_client()
    signup(cl)
    c = [h for h in cl.post("/api/login", json={"email": "a@x.com", "password": "password1"}).headers.getlist("Set-Cookie")][0]
    assert "HttpOnly" in c and "SameSite=Lax" in c and "ta_session=" in c and "Secure" not in c
    monkeypatch.setattr(config, "COOKIE_SECURE", True)
    app2 = web.create_app(FakeRunner())
    c = app2.test_client().post("/api/login", json={"email": "a@x.com", "password": "password1"},
                                base_url="https://localhost").headers.getlist("Set-Cookie")[0]
    assert "Secure" in c


def test_login_is_slowed_after_failures(env):
    app, *_ = env
    cl = app.test_client()
    signup(cl)
    cl.post("/api/logout", json={})
    for k in range(8):
        assert cl.post("/api/login", json={"email": "a@x.com", "password": f"bad{k}"}).status_code == 401
    r = cl.post("/api/login", json={"email": "a@x.com", "password": "password1"})
    assert r.status_code == 429                                                   # even the right one waits
    assert cl.post("/api/login", json={"email": "b@x.com", "password": "x"}).status_code == 401     # other email is separate


def test_signup_is_slowed(env):
    app, *_ = env
    cl = app.test_client()
    for k in range(5):
        assert signup(cl, email=f"u{k}@x.com").status_code == 200
    assert signup(cl, email="u9@x.com").status_code == 429


def test_session_dies_when_the_account_is_gone(env):
    app, *_ = env
    cl = app.test_client()
    signup(cl)
    users.delete_user(users.authenticate("a@x.com", "password1")["id"], "password1")
    assert cl.get("/api/me").status_code == 401 and cl.get("/api/latest").status_code == 401


def test_everything_private_needs_login(env):
    app, *_ = env
    cl = app.test_client()
    for method, path in (("get", "/api/me"), ("get", "/api/latest"), ("get", "/api/history?symbol=BTCUSDT"),
                         ("post", "/api/prefs"), ("post", "/api/password"), ("post", "/api/account/delete"),
                         ("post", "/api/push/subscribe"), ("post", "/api/push/unsubscribe"),
                         ("post", "/api/telegram/link"), ("post", "/api/telegram/unlink"), ("post", "/api/test-alert")):
        r = getattr(cl, method)(path, json={}) if method == "post" else cl.get(path)
        assert r.status_code == 401, path


def test_forged_and_odd_requests(env):
    app, *_ = env
    cl = app.test_client()
    signup(cl)
    assert cl.post("/api/prefs", data="pairs=BTCUSDT", content_type="application/x-www-form-urlencoded").status_code == 415
    assert cl.post("/api/prefs", json={"pairs": ["BTCUSDT"], "tfs": ["1h"]}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert cl.post("/api/prefs", json={"pairs": ["BTCUSDT"], "tfs": ["1h"]}, headers={"Origin": "http://localhost"}).status_code == 200
    assert cl.post("/api/prefs", data="not json", content_type="application/json").status_code == 400
    big = cl.post("/api/prefs", data=json.dumps({"x": "a" * 40000}), content_type="application/json")
    assert big.status_code == 413
    assert cl.get("/api/me").status_code == 200


# ---------------------------------------------------------------- watch list
def test_prefs_and_scan_list(env):
    app, rn, *_ = env
    cl = app.test_client()
    signup(cl)
    b = rn.boots
    r = cl.post("/api/prefs", json={"pairs": ["ETHUSDT", "BTCUSDT"], "tfs": ["4h", "1h"], "push_on": False, "tg_on": True})
    assert r.status_code == 200 and rn.boots == b + 1
    me = cl.get("/api/me").get_json()
    assert me["pairs"] == ["ETHUSDT", "BTCUSDT"] and me["tfs"] == ["1h", "4h"] and me["push_on"] is False
    assert ("ETHUSDT", "4h") in users.active_combos()
    for bad in ({"pairs": ["DOGEUSDT"], "tfs": ["1h"]}, {"pairs": ["BTCUSDT"], "tfs": ["9m"]},
                {"pairs": [], "tfs": ["1h"]}, {"pairs": "BTCUSDT", "tfs": ["1h"]}, {"tfs": ["1h"]}):
        assert cl.post("/api/prefs", json=bad).status_code == 400, bad
    assert cl.get("/api/me").get_json()["pairs"] == ["ETHUSDT", "BTCUSDT"]


def test_people_only_see_their_own_list(env):
    app, rn, *_ = env
    a, b = app.test_client(), app.test_client()
    signup(a, "a@x.com"); signup(b, "b@x.com")
    a.post("/api/prefs", json={"pairs": ["BTCUSDT"], "tfs": ["1h", "4h"]})
    b.post("/api/prefs", json={"pairs": ["ETHUSDT"], "tfs": ["1d"]})
    RN.save_analysis("BTCUSDT", "1h", 1000, {"symbol": "BTCUSDT", "tf": "1h", "close_t": 1000, "status": "no_pattern", "patterns": []})
    RN.save_analysis("ETHUSDT", "1d", 2000, {"symbol": "ETHUSDT", "tf": "1d", "close_t": 2000, "status": "no_pattern", "patterns": []})
    ja, jb = a.get("/api/latest").get_json(), b.get("/api/latest").get_json()
    assert ja["pairs"] == ["BTCUSDT"] and list(ja["items"]["BTCUSDT"]) == ["1h", "4h"] and ja["items"]["BTCUSDT"]["1h"]["close_t"] == 1000
    assert jb["pairs"] == ["ETHUSDT"] and list(jb["items"]["ETHUSDT"]) == ["1d"] and jb["items"]["ETHUSDT"]["1d"]["close_t"] == 2000
    assert a.get("/api/history?symbol=ETHUSDT").status_code == 400                # not on a's list
    assert [x["tf"] for x in a.get("/api/history?symbol=BTCUSDT").get_json()] == ["1h"]


def test_history_only_shows_my_timeframes(env):
    app, *_ = env
    cl = app.test_client()
    signup(cl)
    cl.post("/api/prefs", json={"pairs": ["BTCUSDT"], "tfs": ["4h"]})
    for tf in ("1h", "4h", "1d"):
        RN.save_analysis("BTCUSDT", tf, 1000, {"symbol": "BTCUSDT", "tf": tf, "close_t": 1000, "status": "no_pattern", "patterns": []})
    assert [x["tf"] for x in cl.get("/api/history?symbol=BTCUSDT").get_json()] == ["4h"]
    assert cl.get("/api/history").status_code == 400


# ---------------------------------------------------------------- alerts over the web
def test_push_devices(env):
    app, rn, push, tg = env
    cl, other = app.test_client(), app.test_client()
    signup(cl, "a@x.com"); signup(other, "b@x.com")
    _, sub, _ = new_device()

    def body(ep):
        return {"endpoint": ep, "expirationTime": None, "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}}
    assert cl.post("/api/push/subscribe", json=body("https://push.example/1")).status_code == 200
    assert cl.get("/api/me").get_json()["devices"] == 1
    assert cl.post("/api/push/subscribe", json=body("http://push.example/1")).status_code == 400
    assert cl.post("/api/push/subscribe", json={"endpoint": "https://p/x"}).status_code == 400
    for k in range(2, 6):
        assert cl.post("/api/push/subscribe", json=body(f"https://push.example/{k}")).status_code == 200
    assert cl.post("/api/push/subscribe", json=body("https://push.example/6")).status_code == 400   # 5 devices at most
    assert cl.post("/api/push/subscribe", json=body("https://push.example/3")).status_code == 200    # known one is fine
    other.post("/api/push/unsubscribe", json={"endpoint": "https://push.example/1"})                 # not theirs
    assert cl.get("/api/me").get_json()["devices"] == 5
    cl.post("/api/push/unsubscribe", json={"endpoint": "https://push.example/1"})
    assert cl.get("/api/me").get_json()["devices"] == 4


def test_push_off_when_server_not_set_up(env, monkeypatch):
    app, *_ = env
    cl = app.test_client()
    signup(cl)
    monkeypatch.setattr(config, "VAPID_SUBJECT", "")
    me = cl.get("/api/me").get_json()
    assert me["config"]["push_ready"] is False and me["config"]["vapid_public"] == ""
    assert cl.post("/api/push/subscribe", json={"endpoint": "https://p/x", "keys": {"p256dh": "a", "auth": "b"}}).status_code == 400


def test_telegram_link_endpoints(env, monkeypatch):
    app, *_ = env
    cl = app.test_client()
    signup(cl)
    r = cl.post("/api/telegram/link", json={})
    url = r.get_json()["url"]
    m = re.match(r"^https://t\.me/trade_alert_bot\?start=([A-Za-z0-9_-]{16,})$", url)
    assert m
    assert users.link_telegram(m.group(1), 4242) == "a@x.com"
    assert cl.get("/api/me").get_json()["tg_linked"] is True
    cl.post("/api/telegram/unlink", json={})
    assert cl.get("/api/me").get_json()["tg_linked"] is False
    monkeypatch.setattr(config, "TELEGRAM_BOT_USERNAME", "")
    assert cl.post("/api/telegram/link", json={}).status_code == 400
    assert cl.get("/api/me").get_json()["config"]["telegram_ready"] is False


def test_test_alert_button(env):
    app, rn, push, tg = env
    cl = app.test_client()
    signup(cl)
    _, sub, _ = new_device()
    cl.post("/api/push/subscribe", json={"endpoint": "https://push.example/1", "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}})
    users.link_telegram(users.new_tg_token(users.authenticate("a@x.com", "password1")["id"]), 77)
    r = cl.post("/api/test-alert", json={})
    assert r.get_json() == {"push": 1, "telegram": 1}
    assert len(push.posts) == 1 and push.posts[0]["url"] == "https://push.example/1" and tg.posts[0]["json"]["chat_id"] == "77"
    assert cl.post("/api/test-alert", json={}).status_code == 429                    # not twice in 30 seconds


def test_change_password_and_delete(env):
    app, *_ = env
    cl = app.test_client()
    signup(cl)
    assert cl.post("/api/password", json={"old": "wrong", "new": "newpassword"}).status_code == 400
    assert cl.post("/api/password", json={"old": "password1", "new": "short"}).status_code == 400
    assert cl.post("/api/password", json={"old": "password1", "new": "newpassword"}).status_code == 200
    assert users.authenticate("a@x.com", "newpassword")
    assert cl.post("/api/account/delete", json={"password": "wrong"}).status_code == 400
    assert cl.get("/api/me").status_code == 200
    assert cl.post("/api/account/delete", json={"password": "newpassword"}).status_code == 200
    assert cl.get("/api/me").status_code == 401 and users.count_users() == 0


def test_password_guessing_is_slowed(env):
    app, *_ = env
    cl = app.test_client()
    signup(cl)
    for k in range(8):
        cl.post("/api/account/delete", json={"password": f"x{k}"})
    assert cl.post("/api/account/delete", json={"password": "password1"}).status_code == 429
    assert cl.get("/api/me").status_code == 200


# ---------------------------------------------------------------- the browser code
def test_front_end_scripts_parse():
    d = os.path.join(os.path.dirname(web.__file__), "static")
    for f in ("app.js", "sw.js"):
        r = subprocess.run(["node", "--check", os.path.join(d, f)], capture_output=True, text=True)
        assert r.returncode == 0, (f, r.stderr)


def test_front_end_has_no_inline_handlers():
    d = os.path.join(os.path.dirname(web.__file__), "static")
    for f in ("app.js", "index.html", "terms.html"):
        s = open(os.path.join(d, f), encoding="utf-8").read()
        assert not re.search(r"\son(click|change|submit|load|error)\s*=", s), f
        assert "javascript:" not in s and "eval(" not in s and "document.write" not in s, f
        assert 'style="' not in s and "style='" not in s, f          # the page policy blocks inline styles
    assert "<script>" not in open(os.path.join(d, "index.html")).read()
