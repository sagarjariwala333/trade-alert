import json
import jwt
import pytest
from helpers import *
from fakes import FakeNet, Resp, new_device, decrypt_push
from app import config, notify, telegram, users, webpush as W
from app import runner as RN
from cryptography.hazmat.primitives.asymmetric import ec


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "a.db"))
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT"])
    monkeypatch.setattr(config, "VAPID_SUBJECT", "mailto:owner@example.com")
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", "")
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", "")
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setattr(config, "TELEGRAM_BOT_USERNAME", "trade_alert_bot")
    monkeypatch.setattr(notify, "RETRY_SLEEP", 0)


# ---------------------------------------------------------------- web push crypto
def test_rfc8291_example_is_matched_byte_for_byte():
    """The example in RFC 8291 appendix A. If this matches, phones can read what we send."""
    as_priv = W.load_private("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw")
    assert W.b64u(W._pub_bytes(as_priv)) == "BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"
    body = W.encrypt(b"When I grow up, I want to be a watermelon",
                     "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
                     "BTBZMqHH6r4Tts7J_aSIgg", as_private=as_priv, salt=W.b64u_dec("DGv6ra1nlYgDCS1FRnbzlw"))
    assert W.b64u(body) == ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK"
                            "6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def test_encrypt_round_trip_and_random_each_time():
    priv, sub, auth = new_device()
    msg = json.dumps({"title": "BTCUSDT 4h: Double Bottom", "body": "café ▲"}).encode()
    b1, b2 = W.encrypt(msg, sub["p256dh"], sub["auth"]), W.encrypt(msg, sub["p256dh"], sub["auth"])
    assert decrypt_push(b1, priv, auth) == msg and decrypt_push(b2, priv, auth) == msg
    assert b1 != b2                                                # new salt and key each time
    other, _, _ = new_device()
    with pytest.raises(Exception):
        decrypt_push(b1, other, auth)                              # only that phone can read it


def test_encrypt_rejects_bad_input():
    priv, sub, auth = new_device()
    with pytest.raises(ValueError):
        W.encrypt(b"x" * 3001, sub["p256dh"], sub["auth"])
    with pytest.raises(ValueError):
        W.encrypt(b"x", "AAAA", sub["auth"])
    with pytest.raises(ValueError):
        W.encrypt(b"x", sub["p256dh"], "AAAA")
    assert len(W.encrypt(b"x" * 3000, sub["p256dh"], sub["auth"])) < 4096


def test_vapid_keys_made_once_and_header_verifies():
    k1 = W.vapid_keys()
    assert W.vapid_keys() == k1 and len(W.b64u_dec(k1["public"])) == 65 and len(W.b64u_dec(k1["private"])) == 32
    hdr = W.vapid_header("https://fcm.googleapis.com/fcm/send/abc", k1, now=1_800_000_000)
    assert hdr.startswith("vapid t=") and f", k={k1['public']}" in hdr
    tok = hdr[len("vapid t="):hdr.index(", k=")]
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), W.b64u_dec(k1["public"]))
    claims = jwt.decode(tok, pub, algorithms=["ES256"], audience="https://fcm.googleapis.com", options={"verify_exp": False})
    assert claims["sub"] == "mailto:owner@example.com" and claims["exp"] == 1_800_000_000 + 12 * 3600
    assert claims["aud"] == "https://fcm.googleapis.com"
    bad = ec.generate_private_key(ec.SECP256R1()).public_key()
    with pytest.raises(jwt.InvalidTokenError):
        jwt.decode(tok, bad, algorithms=["ES256"], audience="https://fcm.googleapis.com", options={"verify_exp": False})


def test_vapid_from_environment(monkeypatch):
    k = W.new_vapid_keys()
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", k["public"])
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", k["private"])
    assert W.vapid_keys() == k and W.public_key() == k["public"]


def test_push_needs_a_contact_address(monkeypatch):
    assert W.ready() is True
    monkeypatch.setattr(config, "VAPID_SUBJECT", "")
    assert W.ready() is False
    monkeypatch.setattr(config, "VAPID_SUBJECT", "owner@example.com")      # not mailto:
    assert W.ready() is False
    monkeypatch.setattr(config, "VAPID_SUBJECT", "https://example.com")
    assert W.ready() is True


def test_send_what_the_phone_receives():
    priv, sub, auth = new_device()
    net = FakeNet()
    s = {"endpoint": "https://push.example.net/abc", **sub}
    assert W.send(s, {"title": "T", "body": "B"}, net) == "ok"
    p = net.posts[0]
    assert p["url"] == s["endpoint"]
    h = p["headers"]
    assert h["Content-Encoding"] == "aes128gcm" and h["Content-Type"] == "application/octet-stream"
    assert h["TTL"] == "3600" and h["Authorization"].startswith("vapid t=")
    assert json.loads(decrypt_push(p["data"], priv, auth)) == {"title": "T", "body": "B"}


@pytest.mark.parametrize("code,res", [(201, "ok"), (200, "ok"), (202, "ok"), (404, "gone"), (410, "gone"),
                                      (429, "retry"), (500, "retry"), (503, "retry"), (400, "error"),
                                      (401, "error"), (403, "error")])
def test_send_results(code, res):
    _, sub, _ = new_device()
    assert W.send({"endpoint": "https://p.example/x", **sub}, "hi", FakeNet(code=code)) == res


def test_send_network_error_and_bad_keys():
    _, sub, _ = new_device()
    net = FakeNet(); net.fail = True
    assert W.send({"endpoint": "https://p.example/x", **sub}, "hi", net) == "error"
    assert W.send({"endpoint": "https://p.example/x", "p256dh": "zz", "auth": "zz"}, "hi", FakeNet()) == "error"


# ---------------------------------------------------------------- the alert text
def pat(name="Double Bottom", detail="neckline 135.20, reversal", target=((("target", 150.8),)), n=40, few=False,
        up=55.0, down=20.0, side=25.0, web=True):
    p = {"name": name, "family": "Chart Pattern", "bias": "bullish", "detail": detail,
         "target": [list(t) for t in target] if target else None,
         "past": {"n": n, "up": up, "down": down, "sideways": side, "few": few, "candles": 3000, "counts": {}}}
    p["web"] = {"status": "ok", "up": 30.0, "down": 50.0, "sideways": 20.0, "basis": "b"} if web else {"status": "off"}
    return p


def payload(pats, sym="BTCUSDT", tf="4h", close_t=1_800_000_000_000):
    return {"symbol": sym, "tf": tf, "close_t": close_t, "close_label": "2026-10-31 08:00 SGT", "price": 135.4,
            "status": "ok", "patterns": pats}


def test_message_for_one_pattern():
    m = notify.build(payload([pat()]))
    assert m["title"] == "BTCUSDT 4h: Double Bottom" and m["tag"] == "BTCUSDT-4h"
    t = m["text"]
    assert "neckline 135.20, reversal" in t and "Textbook target 150.80" in t
    assert "up 55% / down 20% / sideways 25% -> most likely UP" in t
    assert "AI web forecast: up 30% / down 50% / sideways 20% -> most likely DOWN" in t
    assert "Candle closed 2026-10-31 08:00 SGT, close 135.40" in t and config.NOTICE in t
    assert m["push_body"] == "Past UP 55% | AI DOWN 50% | target 150.80"


def test_message_two_targets_few_and_no_past():
    m = notify.build(payload([pat("Bullish Gartley", "D 108.36, reversal", (("38.2%", 120.5), ("61.8%", 128.04)), few=True),
                              pat("Hammer", "", None, n=0, web=False)]))
    t = m["text"]
    assert "Textbook targets 38.2% 120.50, 61.8% 128.04" in t and "(40 cases, few)" in t
    assert "Past data: no earlier cases of this pattern" in t
    assert m["title"] == "BTCUSDT 4h: 2 patterns formed" and m["push_body"] == "Bullish Gartley, Hammer"


def test_message_is_cut_to_fit():
    many = [pat(f"Pattern number {k}", "x" * 80) for k in range(60)]
    m = notify.build(payload(many))
    assert len(m["text"]) <= telegram.MAX_TEXT and "more in the app" in m["text"] and config.NOTICE in m["text"]
    assert len(m["push_body"]) <= notify.PUSH_BODY_MAX
    assert len(json.dumps({"title": m["title"], "body": m["push_body"]})) < W.MAX_PAYLOAD


def test_small_prices_keep_their_digits():
    assert notify.px(135.2) == "135.20" and notify.px(2.5) == "2.5000" and notify.px(0.01234) == "0.012340"
    assert notify.px(81234.5) == "81,234.50"


# ---------------------------------------------------------------- who gets what
def people(n_devices=1):
    a = users.create_user("a@x.com", "password1", True)
    b = users.create_user("b@x.com", "password1", True)
    c = users.create_user("c@x.com", "password1", True)
    d = users.create_user("d@x.com", "password1", True)
    devs = {}
    for u in (a, b, c, d):
        users.save_prefs(u["id"], ["BTCUSDT"], ["1h", "4h"], True, True)
    users.save_prefs(c["id"], ["ETHUSDT"], ["4h"], True, True)               # c watches another pair
    users.save_prefs(d["id"], ["BTCUSDT"], ["1d"], True, True)               # d watches another timeframe
    priv, sub, auth = new_device()
    users.add_push(a["id"], "https://push.example/a", sub["p256dh"], sub["auth"])
    users.add_push(b["id"], "https://push.example/b", sub["p256dh"], sub["auth"])
    users.add_push(c["id"], "https://push.example/c", sub["p256dh"], sub["auth"])
    users.link_telegram(users.new_tg_token(a["id"]), 111)
    return a, b, c, d, (priv, auth)


def test_dispatch_goes_to_the_right_people_once():
    a, b, c, d, (priv, auth) = people()
    push, tg = FakeNet(), FakeNet()
    out = notify.dispatch(payload([pat()]), push, tg)
    urls = sorted(p["url"] for p in push.posts)
    assert urls == ["https://push.example/a", "https://push.example/b"]          # not c (other pair), not d (other tf)
    assert [p["json"]["chat_id"] for p in tg.posts] == ["111"]                    # only a linked Telegram
    assert "Double Bottom" in tg.posts[0]["json"]["text"]
    assert out == {"people": 2, "push": 2, "telegram": 1}
    msg = json.loads(decrypt_push(push.posts[0]["data"], priv, auth))
    assert msg["title"] == "BTCUSDT 4h: Double Bottom" and msg["url"] == "/?s=BTCUSDT&tf=4h&c=1800000000000" and msg["tag"] == "BTCUSDT-4h"
    # the same close again: nobody is told twice
    push2, tg2 = FakeNet(), FakeNet()
    assert notify.dispatch(payload([pat()]), push2, tg2) == {"people": 0, "push": 0, "telegram": 0}
    assert push2.posts == [] and tg2.posts == []
    # the next close is new
    out = notify.dispatch(payload([pat()], close_t=1_800_000_000_000 + 4 * 3600_000), FakeNet(), FakeNet())
    assert out["people"] == 2


def test_one_alert_per_close_even_with_many_patterns():
    a, b, c, d, _ = people()
    push, tg = FakeNet(), FakeNet()
    notify.dispatch(payload([pat(f"P{k}") for k in range(5)]), push, tg)
    assert len(push.posts) == 2 and len(tg.posts) == 1


def test_switches_are_respected():
    a, b, c, d, _ = people()
    users.save_prefs(a["id"], ["BTCUSDT"], ["1h", "4h"], False, True)            # a: no phone alerts
    users.save_prefs(b["id"], ["BTCUSDT"], ["1h", "4h"], True, False)            # b: no Telegram (and none linked)
    push, tg = FakeNet(), FakeNet()
    notify.dispatch(payload([pat()]), push, tg)
    assert [p["url"] for p in push.posts] == ["https://push.example/b"]
    assert [p["json"]["chat_id"] for p in tg.posts] == ["111"]
    users.save_prefs(a["id"], ["BTCUSDT"], ["1h", "4h"], False, False)           # a: everything off -> not even logged
    push, tg = FakeNet(), FakeNet()
    notify.dispatch(payload([pat()], close_t=5), push, tg)
    assert tg.posts == []


def test_nothing_sent_without_a_pattern_or_when_not_ok():
    people()
    push, tg = FakeNet(), FakeNet()
    assert notify.dispatch({"status": "no_pattern", "patterns": []}, push, tg)["people"] == 0
    assert notify.dispatch({**payload([pat()]), "status": "error"}, push, tg)["people"] == 0
    assert notify.dispatch(payload([]), push, tg)["people"] == 0
    assert push.posts == [] and tg.posts == []


def test_dead_devices_and_blocked_chats_are_cleaned_up():
    a, b, c, d, _ = people()
    push, tg = FakeNet(code=410), FakeNet(code=403)
    out = notify.dispatch(payload([pat()]), push, tg)
    assert users.push_subs(a["id"]) == [] and users.push_subs(b["id"]) == []
    assert users.get_user(a["id"])["tg_chat"] is None
    assert out == {"people": 0, "push": 0, "telegram": 0}
    assert len(users.push_subs(c["id"])) == 1                                    # c was not involved


def test_one_retry_on_busy_service():
    a, b, c, d, _ = people()
    seen = []

    def code(url):
        seen.append(url)
        return 429 if seen.count(url) == 1 else (201 if "push.example" in url else 200)
    push, tg = FakeNet(code=code), FakeNet(code=code)
    out = notify.dispatch(payload([pat()]), push, tg)
    assert out == {"people": 2, "push": 2, "telegram": 1} and len(push.posts) == 4


def test_a_broken_send_does_not_stop_the_others():
    a, b, c, d, _ = people()
    push = FakeNet(); push.fail = True
    out = notify.dispatch(payload([pat()]), push, FakeNet())
    assert out["telegram"] == 1


def test_push_stays_off_without_server_setup(monkeypatch):
    a, b, c, d, _ = people()
    monkeypatch.setattr(config, "VAPID_SUBJECT", "")
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "")
    push, tg = FakeNet(), FakeNet()
    assert notify.dispatch(payload([pat()]), push, tg) == {"people": 0, "push": 0, "telegram": 0}
    assert push.posts == [] and tg.posts == []


def test_test_alert():
    a, *_ = people()
    push, tg = FakeNet(), FakeNet()
    assert notify.send_test(users.get_user(a["id"]), push, tg) == {"push": 1, "telegram": 1}
    assert "test alert" in tg.posts[0]["json"]["text"]


# ---------------------------------------------------------------- Telegram bot
def upd(text, chat=111, uid=1, kind="private"):
    return {"update_id": uid, "message": {"text": text, "chat": {"id": chat, "type": kind}}}


def test_telegram_link_by_start_code():
    a = users.create_user("a@x.com", "password1", True)
    tok = users.new_tg_token(a["id"])
    net = FakeNet()
    telegram.handle_update(upd(f"/start {tok}", chat=900), net)
    assert users.get_user(a["id"])["tg_chat"] == "900"
    assert "Linked to a@x.com" in net.posts[0]["json"]["text"] and net.posts[0]["json"]["chat_id"] == 900
    net = FakeNet()
    telegram.handle_update(upd(f"/start {tok}", chat=901), net)                  # used code
    assert "expired" in net.posts[0]["json"]["text"] and users.get_user(a["id"])["tg_chat"] == "900"


def test_telegram_other_commands():
    a = users.create_user("a@x.com", "password1", True)
    users.link_telegram(users.new_tg_token(a["id"]), 900)
    net = FakeNet()
    telegram.handle_update(upd("/start", chat=900), net)
    assert "tap Link Telegram" in net.posts[0]["json"]["text"]
    telegram.handle_update(upd("/stop", chat=900), net)
    assert users.get_user(a["id"])["tg_chat"] is None
    n = len(net.posts)
    telegram.handle_update(upd("hello"), net)                                    # plain text: ignored
    telegram.handle_update(upd("/start abc", chat=5, kind="group"), net)         # groups: ignored
    telegram.handle_update({"update_id": 3}, net)                                # no message
    assert len(net.posts) == n
    telegram.handle_update(upd("/start@trade_alert_bot nope"), net)              # command with bot name
    assert "expired" in net.posts[-1]["json"]["text"]


def test_poll_remembers_where_it_stopped():
    a = users.create_user("a@x.com", "password1", True)
    tok = users.new_tg_token(a["id"])
    net = FakeNet(updates=[upd(f"/start {tok}", chat=900, uid=41), upd("/stop", chat=7, uid=42)])
    assert telegram.poll_once(net, timeout=0) == 2
    assert net.gets[0]["params"]["offset"] == 0 and users.kv_get("tg_offset") == "43"
    assert users.get_user(a["id"])["tg_chat"] == "900"
    assert telegram.poll_once(net, timeout=0) == 0
    assert net.gets[1]["params"]["offset"] == 43


def test_poll_survives_a_bad_message(monkeypatch):
    net = FakeNet(updates=[upd("/start x", uid=1), upd("/start y", uid=2)])
    calls = []

    def boom(u, s=None):
        calls.append(u["update_id"])
        if u["update_id"] == 1:
            raise RuntimeError("bad")
    monkeypatch.setattr(telegram, "handle_update", boom)
    assert telegram.poll_once(net, timeout=0) == 2 and calls == [1, 2] and users.kv_get("tg_offset") == "3"


def test_telegram_send_results(monkeypatch):
    assert telegram.send(1, "x", FakeNet(code=200)) == "ok"
    assert telegram.send(1, "x", FakeNet(code=403)) == "blocked"
    assert telegram.send(1, "x", FakeNet(code=400)) == "blocked"
    assert telegram.send(1, "x", FakeNet(code=429)) == "retry"
    assert telegram.send(1, "x", FakeNet(code=502)) == "retry"
    assert telegram.send(1, "x", FakeNet(code=401)) == "error"
    n = FakeNet(); n.fail = True
    assert telegram.send(1, "x", n) == "error"
    net = FakeNet()
    telegram.send(1, "y" * 9000, net)
    assert len(net.posts[0]["json"]["text"]) == telegram.MAX_TEXT
    assert net.posts[0]["url"] == "https://api.telegram.org/bot123:abc/sendMessage"
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "")
    assert telegram.send(1, "x", FakeNet()) == "error" and telegram.link_ready() is False


def test_telegram_link_url():
    assert telegram.link_url("tok") == "https://t.me/trade_alert_bot?start=tok"


# ---------------------------------------------------------------- runner hands finished analyses to the alerts
def test_runner_sends_alerts_only_for_real_patterns(monkeypatch):
    sent = []
    rn = RN.Runner(notifier=lambda p: sent.append(p))
    rn.retries, rn.retry_sleep = 1, 0
    monkeypatch.setattr(rn, "_error_payload", RN.Runner._error_payload.__get__(rn))
    import app.runner as R
    monkeypatch.setattr(R, "analyse", lambda *a, **k: {**payload([pat()]), "status": "ok"})
    monkeypatch.setattr(R.data, "sync", lambda *a, **k: 0)
    monkeypatch.setattr(R.stats, "update", lambda *a, **k: 0)

    class C:
        t = [1_800_000_000_000 - 4 * 3600_000]
        def __len__(self): return 1
    monkeypatch.setattr(R.data, "load", lambda *a, **k: C())
    out = rn.process("BTCUSDT", "4h", 1_800_000_000_000)
    assert len(sent) == 1 and out["status"] == "ok"
    monkeypatch.setattr(R, "analyse", lambda *a, **k: {**payload([]), "status": "no_pattern"})
    rn.process("BTCUSDT", "4h", 1_800_000_000_000 + 4 * 3600_000)
    assert len(sent) == 1                                                        # no pattern: no alert


def test_a_failing_alert_never_loses_the_analysis(monkeypatch):
    def boom(p):
        raise RuntimeError("alerts down")
    rn = RN.Runner(notifier=boom)
    rn.retries, rn.retry_sleep = 1, 0
    import app.runner as R
    monkeypatch.setattr(R, "analyse", lambda *a, **k: {**payload([pat()]), "status": "ok"})
    monkeypatch.setattr(R.data, "sync", lambda *a, **k: 0)
    monkeypatch.setattr(R.stats, "update", lambda *a, **k: 0)

    class C:
        t = [1_800_000_000_000 - 4 * 3600_000]
        def __len__(self): return 1
    monkeypatch.setattr(R.data, "load", lambda *a, **k: C())
    rn.process("BTCUSDT", "4h", 1_800_000_000_000)
    assert RN.latest("BTCUSDT", "4h")["status"] == "ok"
