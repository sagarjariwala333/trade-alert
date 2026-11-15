"""Phone push for the store apps (Firebase, with a fake Google), the device list, and the /terms language fallback."""
import json
import os
import shutil
import time

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fakes import FakeNet, Resp, new_device, decrypt_push
import dbq
from app import config, fcm, i18n, notify, users, web
from test_live import db, mk, FR, client      # noqa: F401  (db is the autouse fixture)

NOW = 1_800_000_000
TOKEN_URI = "https://oauth2.example/token"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
PUB = KEY.public_key()
ACCOUNT = {"client_email": "svc@proj.iam.example", "private_key": PEM, "token_uri": TOKEN_URI}
DEV1, DEV2 = "d" * 40, "e" * 40


@pytest.fixture(autouse=True)
def firebase(monkeypatch):
    monkeypatch.setattr(config, "FCM_PROJECT_ID", "my-proj")
    monkeypatch.setattr(config, "FCM_SERVICE_ACCOUNT", json.dumps(ACCOUNT))
    fcm.reset()
    yield
    fcm.reset()


class Google:
    """A fake Google: hands out access tokens (checking the signed request) and answers sends with `status`."""
    def __init__(self, status=200, token_status=200, life=3600, body=None):
        self.status, self.token_status, self.life, self.body = status, token_status, life, body
        self.token_calls, self.sends, self.n = [], [], 0

    def post(self, url, data=None, json=None, headers=None, timeout=None):
        if url == TOKEN_URI:
            self.token_calls.append(data)
            if self.token_status == "down":
                raise OSError("down")
            if self.token_status != 200:
                return Resp(self.token_status, {})
            self.n += 1
            return Resp(200, {"access_token": f"at{self.n}", "expires_in": self.life} if self.life is not None else {"access_token": f"at{self.n}"})
        self.sends.append({"url": url, "json": json, "headers": headers})
        return Resp(self.status, self.body if self.body is not None else {})


# ---------------------------------------------------------------- the service account
def test_the_account_can_be_the_json_or_a_file(tmp_path, monkeypatch):
    assert fcm.account() == ACCOUNT and fcm.ready()
    f = tmp_path / "sa.json"
    f.write_text(json.dumps(ACCOUNT))
    monkeypatch.setattr(config, "FCM_SERVICE_ACCOUNT", str(f))
    assert fcm.account() == ACCOUNT and fcm.ready()


@pytest.mark.parametrize("raw", ["", "   ", "{not json", "/no/such/file.json", "[]", '{"client_email": "a"}', '{"private_key": "k"}',
                                 json.dumps({"client_email": 5, "private_key": PEM}), json.dumps({"client_email": "a", "private_key": None})])
def test_a_missing_or_broken_account_means_off(monkeypatch, raw):
    monkeypatch.setattr(config, "FCM_SERVICE_ACCOUNT", raw)
    assert fcm.account() is None and fcm.ready() is False


def test_off_without_a_project(monkeypatch):
    monkeypatch.setattr(config, "FCM_PROJECT_ID", "")
    assert fcm.ready() is False


def test_the_token_address_must_be_https_else_the_default_is_used(monkeypatch):
    monkeypatch.setattr(config, "FCM_SERVICE_ACCOUNT", json.dumps(dict(ACCOUNT, token_uri="http://evil.example/t")))
    assert fcm.account()["token_uri"] == fcm.DEFAULT_TOKEN_URI
    monkeypatch.setattr(config, "FCM_SERVICE_ACCOUNT", json.dumps({k: v for k, v in ACCOUNT.items() if k != "token_uri"}))
    assert fcm.account()["token_uri"] == fcm.DEFAULT_TOKEN_URI


# ---------------------------------------------------------------- sending
MSG = {"title": "BTCUSDT 1h: Hammer", "body": "Past UP 60%", "tag": "BTCUSDT-1h", "url": "/?s=BTCUSDT&tf=1h&c=5"}


def test_a_send_asks_for_a_token_with_a_signed_request_then_sends():
    g = Google()
    assert fcm.send(DEV1, MSG, g, NOW) == "ok"
    claims = jwt.decode(g.token_calls[0]["assertion"], PUB, algorithms=["RS256"], audience=TOKEN_URI, options={"verify_exp": False, "verify_iat": False})
    assert g.token_calls[0]["grant_type"] == "urn:ietf:params:oauth:grant-type:jwt-bearer"
    assert claims == {"iss": "svc@proj.iam.example", "scope": "https://www.googleapis.com/auth/firebase.messaging", "aud": TOKEN_URI, "iat": NOW, "exp": NOW + 3600}
    s = g.sends[0]
    assert s["url"] == "https://fcm.googleapis.com/v1/projects/my-proj/messages:send" and s["headers"] == {"Authorization": "Bearer at1"}
    assert s["json"] == {"message": {"token": DEV1, "notification": {"title": "BTCUSDT 1h: Hammer", "body": "Past UP 60%"},
                                     "data": {"url": "/?s=BTCUSDT&tf=1h&c=5", "tag": "BTCUSDT-1h"},
                                     "android": {"priority": "HIGH", "notification": {"tag": "BTCUSDT-1h"}},
                                     "apns": {"headers": {"apns-priority": "10"}, "payload": {"aps": {"thread-id": "BTCUSDT-1h"}}}}}


def test_a_signature_made_with_another_key_would_not_pass():
    g = Google()
    fcm.send(DEV1, MSG, g, NOW)
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()
    with pytest.raises(jwt.InvalidSignatureError):
        jwt.decode(g.token_calls[0]["assertion"], other, algorithms=["RS256"], audience=TOKEN_URI, options={"verify_exp": False, "verify_iat": False})


def test_the_access_token_is_reused_until_a_minute_before_it_ends():
    g = Google(life=3600)
    fcm.send(DEV1, MSG, g, NOW)
    fcm.send(DEV2, MSG, g, NOW + 3000)
    assert len(g.token_calls) == 1 and g.sends[1]["headers"] == {"Authorization": "Bearer at1"}
    fcm.send(DEV1, MSG, g, NOW + 3600 - 60)                       # a minute left: ask again
    assert len(g.token_calls) == 2 and g.sends[2]["headers"] == {"Authorization": "Bearer at2"}


def test_a_token_without_a_stated_life_is_kept_for_fifty_minutes():
    g = Google(life=None)
    fcm.send(DEV1, MSG, g, NOW)
    fcm.send(DEV1, MSG, g, NOW + 2900)
    assert len(g.token_calls) == 1
    fcm.send(DEV1, MSG, g, NOW + 2950)
    assert len(g.token_calls) == 2


@pytest.mark.parametrize("status,body,expect", [
    (200, None, "ok"), (404, None, "gone"), (401, None, "retry"), (429, None, "retry"), (500, None, "retry"), (503, None, "retry"),
    (400, {"error": {"details": [{"errorCode": "UNREGISTERED"}]}}, "gone"),
    (400, {"error": {"details": [{"errorCode": "INVALID_ARGUMENT"}]}}, "error"),
    (400, {"error": {"details": "x"}}, "error"), (400, {"error": "x"}, "error"), (400, {}, "error"), (400, [], "error"),
    (403, None, "error"), (418, None, "error"),
])
def test_what_google_says_becomes_ok_gone_retry_or_error(status, body, expect):
    assert fcm.send(DEV1, MSG, Google(status=status, body=body), NOW) == expect


def test_a_refused_access_token_is_thrown_away():
    g = Google(status=401)
    assert fcm.send(DEV1, MSG, g, NOW) == "retry"
    g.status = 200
    assert fcm.send(DEV1, MSG, g, NOW + 1) == "ok" and len(g.token_calls) == 2


@pytest.mark.parametrize("token_status", [500, 400, "down"])
def test_no_access_token_means_error_and_nothing_is_sent(token_status):
    g = Google(token_status=token_status)
    assert fcm.send(DEV1, MSG, g, NOW) == "error" and g.sends == []


def test_an_answer_without_a_token_is_an_error():
    class NoTok(Google):
        def post(self, url, **k):
            if url == TOKEN_URI:
                return Resp(200, {"access_token": ""})
            return super().post(url, **k)
    g = NoTok()
    assert fcm.send(DEV1, MSG, g, NOW) == "error" and g.sends == []


def test_a_broken_key_is_an_error_not_a_crash(monkeypatch):
    monkeypatch.setattr(config, "FCM_SERVICE_ACCOUNT", json.dumps(dict(ACCOUNT, private_key="not a key")))
    g = Google()
    assert fcm.send(DEV1, MSG, g, NOW) == "error" and g.token_calls == []


def test_the_message_is_made_of_text_only():
    g = Google()
    fcm.send(DEV1, {"title": None, "body": 5, "tag": None}, g, NOW)
    m = g.sends[0]["json"]["message"]
    assert m["notification"] == {"title": "", "body": "5"} and m["data"] == {"url": "/", "tag": ""}


# ---------------------------------------------------------------- devices in the database
def test_devices_are_added_listed_replaced_and_removed():
    a, b = mk("a@x.com"), mk("b@x.com")
    users.add_fcm(a["id"], DEV1, "android")
    users.add_fcm(a["id"], DEV2, "ios")
    assert users.fcm_tokens(a["id"]) == [{"token": DEV1, "platform": "android"}, {"token": DEV2, "platform": "ios"}]
    users.add_fcm(b["id"], DEV1, "ios")                                          # same phone, new login: it moves
    assert users.fcm_tokens(a["id"]) == [{"token": DEV2, "platform": "ios"}] and users.fcm_tokens(b["id"]) == [{"token": DEV1, "platform": "ios"}]
    users.remove_fcm(DEV1, uid=a["id"])                                          # not a's any more: nothing happens
    assert len(users.fcm_tokens(b["id"])) == 1
    users.remove_fcm(DEV1, uid=b["id"])
    users.remove_fcm(DEV2)
    assert users.fcm_tokens(a["id"]) == [] and users.fcm_tokens(b["id"]) == []


@pytest.mark.parametrize("token,platform", [("short", "android"), ("x" * 4097, "android"), ("a b" + "c" * 40, "android"), ("a\n" + "c" * 40, "ios"),
                                            ("é" * 30, "ios"), (None, "android"), (DEV1, "windows"), (DEV1, None), (DEV1, "Android")])
def test_bad_devices_are_refused(token, platform):
    u = mk()
    with pytest.raises(ValueError):
        users.add_fcm(u["id"], token, platform)
    assert users.fcm_tokens(u["id"]) == []


def test_deleting_the_account_removes_the_devices():
    cl = client("d@x.com")
    u = users.user_by_email("d@x.com")
    users.add_fcm(u["id"], DEV1, "android")
    assert cl.post("/api/account/delete", json={"password": "password1"}).status_code == 200
    assert dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM fcm_tokens").fetchone()[0]) == 0


# ---------------------------------------------------------------- the alert goes to the app too
def alert():
    return {"title": "T", "push_body": "B", "text": "T\nB", "tag": "tag1", "url": "/?x"}


def test_an_alert_reaches_the_web_device_and_the_app_device_both():
    u = mk()
    priv, sub, auth = new_device()
    users.add_push(u["id"], "https://push.example/web", sub["p256dh"], sub["auth"])
    users.add_fcm(u["id"], DEV1, "android")

    class Both(Google):
        def post(self, url, data=None, json=None, headers=None, timeout=None):
            if url.startswith("https://push.example/"):
                self.web = (url, data)
                return Resp(201)
            return super().post(url, data=data, json=json, headers=headers, timeout=timeout)
    g = Both()
    assert notify._push_user(u, alert(), g) == 2
    assert json.loads(decrypt_push(g.web[1], priv, auth)) == {"title": "T", "body": "B", "tag": "tag1", "url": "/?x"}
    assert g.sends[0]["json"]["message"]["notification"] == {"title": "T", "body": "B"}


def test_the_app_device_alone_works_and_web_push_alone_still_works(monkeypatch):
    u = mk()
    users.add_fcm(u["id"], DEV1, "android")
    users.add_fcm(u["id"], DEV2, "ios")
    g = Google()
    assert notify._push_user(u, alert(), g) == 2 and len(g.sends) == 2
    monkeypatch.setattr(config, "FCM_PROJECT_ID", "")
    g2 = Google()
    assert notify._push_user(u, alert(), g2) == 0 and g2.sends == []           # app alerts off at the server: nothing sent


def test_a_person_with_push_switched_off_gets_nothing():
    u = mk()
    users.add_fcm(u["id"], DEV1, "android")
    users.save_prefs(u["id"], u["pairs"], u["tfs"], False, False)
    g = Google()
    assert notify._push_user(users.get_user(u["id"]), alert(), g) == 0 and g.sends == [] and g.token_calls == []


def test_a_dead_app_device_is_forgotten_and_a_busy_google_is_asked_twice(monkeypatch):
    monkeypatch.setattr(notify, "RETRY_SLEEP", 0)
    u = mk()
    users.add_fcm(u["id"], DEV1, "android")
    assert notify._push_user(u, alert(), Google(status=404)) == 0
    assert users.fcm_tokens(u["id"]) == []
    users.add_fcm(u["id"], DEV2, "ios")
    g = Google(status=500)
    assert notify._push_user(u, alert(), g) == 0 and len(g.sends) == 2 and len(users.fcm_tokens(u["id"])) == 1       # asked twice, kept


def test_a_failing_google_does_not_stop_the_other_devices():
    u = mk()
    users.add_fcm(u["id"], DEV1, "android")
    users.add_fcm(u["id"], DEV2, "ios")

    class Flaky(Google):
        def post(self, url, data=None, json=None, headers=None, timeout=None):
            if json and json["message"]["token"] == DEV1:
                return Resp(403, {})
            return super().post(url, data=data, json=json, headers=headers, timeout=timeout)
    assert notify._push_user(u, alert(), Flaky()) == 1


# ---------------------------------------------------------------- the web
def test_web_register_and_remove_a_device():
    cl = client()
    u = users.user_by_email("w@x.com")
    assert cl.post("/api/push/device", json={"token": DEV1, "platform": "android"}).status_code == 200
    assert users.fcm_tokens(u["id"]) == [{"token": DEV1, "platform": "android"}]
    assert cl.get("/api/me").get_json()["app_devices"] == 1
    assert cl.post("/api/push/device", json={"token": DEV1, "platform": "android"}).status_code == 200            # the same again: still one
    assert len(users.fcm_tokens(u["id"])) == 1
    assert cl.post("/api/push/device", json={"token": "short", "platform": "android"}).status_code == 400
    assert cl.post("/api/push/device/remove", json={"token": DEV1}).status_code == 200
    assert users.fcm_tokens(u["id"]) == [] and cl.get("/api/me").get_json()["app_devices"] == 0


def test_web_device_calls_need_login_and_a_switched_on_server(monkeypatch):
    anon = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    assert anon.post("/api/push/device", json={"token": DEV1, "platform": "ios"}).status_code == 401
    assert anon.post("/api/push/device/remove", json={"token": DEV1}).status_code == 401
    cl = client()
    monkeypatch.setattr(config, "FCM_PROJECT_ID", "")
    r = cl.post("/api/push/device", json={"token": DEV1, "platform": "ios"})
    assert r.status_code == 400 and "not switched on" in r.get_json()["error"]


def test_web_only_so_many_devices_and_one_person_cannot_remove_anothers():
    cl = client()
    u = users.user_by_email("w@x.com")
    for k in range(web.MAX_DEVICES):
        assert cl.post("/api/push/device", json={"token": f"{k:02d}" + "t" * 38, "platform": "ios"}).status_code == 200
    assert cl.post("/api/push/device", json={"token": "z" * 40, "platform": "ios"}).status_code == 400
    assert cl.post("/api/push/device", json={"token": "00" + "t" * 38, "platform": "ios"}).status_code == 200       # an old one again is fine
    other = client("o@x.com")
    other.post("/api/push/device/remove", json={"token": "00" + "t" * 38})
    assert len(users.fcm_tokens(u["id"])) == web.MAX_DEVICES


def test_web_too_many_calls_in_a_minute():
    cl = client()
    codes = [cl.post("/api/push/device", json={"token": "bad", "platform": "ios"}).status_code for _ in range(22)]
    assert codes[:20] == [400] * 20 and codes[20:] == [429, 429]


# ---------------------------------------------------------------- /terms in the person's language
@pytest.fixture
def pages(tmp_path, monkeypatch):
    d = tmp_path / "static"
    shutil.copytree(web.STATIC_DIR, d)
    (d / "terms.xx.html").write_text('<!doctype html><html lang="xx"><body><div class="card"><h1>XX notice</h1><p>{{app_name}}</p>{{contact}}</div></body></html>', encoding="utf-8")
    monkeypatch.setattr(web, "STATIC_DIR", str(d))
    return d


def get_terms(cl, q=""):
    r = cl.get("/terms" + q)
    return r.status_code, r.get_data(as_text=True)


def test_terms_default_is_english_with_no_banner(pages):
    cl = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    code, html = get_terms(cl)
    assert code == 200 and "Notice and privacy" in html and "not been translated" not in html and config.APP_NAME in html


def test_a_translated_file_is_used_when_asked_for(pages):
    cl = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    code, html = get_terms(cl, "?lang=xx")
    assert code == 200 and "XX notice" in html and config.APP_NAME in html and "{{" not in html and "not been translated" not in html


def test_without_a_translation_it_is_english_with_a_line_saying_so(pages):
    cl = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    code, html = get_terms(cl, "?lang=de")
    assert code == 200 and "Notice and privacy" in html and "This notice is in English because it has not been translated into your language yet." in html
    assert html.count("not been translated") == 1


def test_the_line_is_in_the_persons_language_when_the_app_has_it(pages, tmp_path, monkeypatch):
    d = tmp_path / "i18n"
    d.mkdir()
    for f in os.listdir(i18n.DIR):
        shutil.copy(os.path.join(i18n.DIR, f), d / f)
    (d / "de.json").write_text(json.dumps({"lang.name": "Deutsch", "server.terms.fallback": "Dieser Hinweis ist nur auf Englisch <b>&</b>."}), encoding="utf-8")
    monkeypatch.setattr(i18n, "DIR", str(d))
    cl = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    code, html = get_terms(cl, "?lang=de")
    assert "Dieser Hinweis ist nur auf Englisch &lt;b&gt;&amp;&lt;/b&gt;." in html and "<b>&</b>" not in html


@pytest.mark.parametrize("q", ["?lang=../etc/passwd", "?lang=..%2Fterms", "?lang=xx/../../x", "?lang=EN", "?lang=", "?lang=a", "?lang=xx.html", "?lang=%00",
                               "?lang=" + "x" * 50, "?lang[]=xx"])
def test_a_strange_language_never_reads_another_file(pages, q):
    cl = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    code, html = get_terms(cl, q)
    assert code == 200 and "Notice and privacy" in html and "root:" not in html and "XX notice" not in html


def test_a_logged_in_person_gets_their_own_language(pages, tmp_path, monkeypatch):
    d = tmp_path / "i18n"
    shutil.copytree(i18n.DIR, d)
    (d / "xx.json").write_text(json.dumps({"lang.name": "Xx"}), encoding="utf-8")
    monkeypatch.setattr(i18n, "DIR", str(d))
    cl = client()
    u = users.user_by_email("w@x.com")
    assert "Notice and privacy" in get_terms(cl)[1]                              # their language is English first
    dbq.run(lambda c: c.execute("UPDATE users SET lang='xx' WHERE id=?", (u["id"],)))
    assert "XX notice" in get_terms(cl)[1]
    assert "Notice and privacy" in get_terms(cl, "?lang=en")[1]                  # an asked-for language wins


def test_the_english_file_is_never_replaced_by_a_file_named_en(pages):
    (pages / "terms.en.html").write_text("<div class='card'>EVIL</div>", encoding="utf-8")
    cl = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    assert "EVIL" not in get_terms(cl, "?lang=en")[1] and "Notice and privacy" in get_terms(cl, "?lang=en")[1]


def test_the_contact_line_is_filled_in(pages, monkeypatch):
    monkeypatch.setenv("CONTACT_EMAIL", "help@example.com")
    cl = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    assert "Contact: help@example.com" in get_terms(cl, "?lang=xx")[1]
    monkeypatch.setenv("CONTACT_EMAIL", "<script>x</script>")
    assert "<script>" not in get_terms(cl, "?lang=xx")[1]


def test_the_notice_says_what_is_stored_for_the_new_features():
    html = open(os.path.join(web.STATIC_DIR, "terms.html"), encoding="utf-8").read()
    for word in ("device code", "your own rules", "Stripe", "never see or keep your card"):
        assert word in html
