"""Email alerts: the address and its confirmation, what is sent and how, the daily summary, the limit, the unsubscribe, the providers,
the hooks in every alert path, and the web routes and pages."""
import json
import re
import smtplib
import time

import pytest

import dbq
from app import config, email_alerts as E, i18n, notify, plans, users
from fakes import FakeNet, Resp
from test_live import db, client      # noqa: F401  (db is the autouse fixture)
from test_chart_tab import person, web_person
from test_alerts import pat, payload

T = 1_800_000_000.0           # a fixed "now" (UTC): 2027-01-15 08:00:00
HOUR = time.gmtime(T).tm_hour


@pytest.fixture(autouse=True)
def mail(monkeypatch):
    net = FakeNet(code=lambda url: 200)
    monkeypatch.setattr(config, "EMAIL_PROVIDER", "resend")
    monkeypatch.setattr(config, "EMAIL_API_KEY", "key123")
    monkeypatch.setattr(config, "EMAIL_FROM", "alerts@example.com")
    monkeypatch.setattr(config, "EMAIL_FROM_NAME", "")
    monkeypatch.setattr(config, "EMAIL_REPLY_TO", "")
    monkeypatch.setattr(config, "PUBLIC_URL", "https://app.example")
    monkeypatch.setattr(E, "session", net)
    monkeypatch.setattr(E, "RETRY_SLEEP", 0)
    return net


def sent(net):
    return [p for p in net.posts if "resend" in p["url"]]


def token_in(net, which="confirm"):
    body = sent(net)[-1]["json"]["text"]
    return re.search(r"/email/%s\?t=([0-9a-f]{32})" % which, body).group(1)


def confirmed(email="m@x.com", address="me@mail.example", **kw):
    """A Max person with a confirmed address and email on."""
    u = person(email, **kw)
    E.set_address(u, address, now=T)
    s = E.get(u["id"])
    assert E.confirm(s["token"], now=T + 1)
    return users.get_user(u["id"])


MSG = {"title": "BTCUSDT 4h: Double Bottom", "push_body": "Past UP 55% | target 150.80", "text": "x", "tag": "t", "url": "/?s=BTCUSDT&tf=4h&c=1"}


# ---------------------------------------------------------------- addresses and the setup
def test_addresses_that_are_kept_and_refused():
    ok = ["a@b.co", "A.B+tag@Example.COM", "first.last@sub.domain.org", "x_y-z@a-b.io", "o'neil@mail.example", "{a}@b.cc"]
    assert [E.clean_address(a) for a in ok] == ["a@b.co", "A.B+tag@example.com", "first.last@sub.domain.org", "x_y-z@a-b.io", "o'neil@mail.example", "{a}@b.cc"]
    bad = ["", " ", "a", "a@", "@b.co", "a@b", "a@@b.co", "a b@c.co", "a@b .co", "a@b.c", "a@-b.co", "a@b-.co", "a@b..co", ".a@b.co", "a.@b.co", "a..b@b.co",
           "a@b.co\nBcc: x@y.z", "a@b.co\r\nBcc: x", "<a@b.co>", "a,b@c.co", "a;b@c.co", 'a"b@c.co', "a@b.co>", "a@1.2.3.4", "é@b.co", "a@bé.co", "x" * 65 + "@b.co", "a@" + "x" * 64 + ".co",
           "a@" + ("x" * 60 + ".") * 5 + "com", None, 5, ["a@b.co"], b"a@b.co"]
    for b in bad:
        assert E.clean_address(b) == "", b
    assert E.clean_address(" a@b.co ") == "a@b.co"


def test_ready_for_each_provider(monkeypatch):
    assert E.ready()
    monkeypatch.setattr(config, "EMAIL_PROVIDER", "")
    assert not E.ready()
    monkeypatch.setattr(config, "EMAIL_PROVIDER", "nope")
    assert not E.ready()
    for prov, need in (("resend", {"EMAIL_API_KEY": "k"}), ("sendgrid", {"EMAIL_API_KEY": "k"}), ("mailgun", {"EMAIL_API_KEY": "k", "MAILGUN_DOMAIN": "mg.example.com"}),
                       ("smtp", {"SMTP_HOST": "smtp.example.com"})):
        for name in ("EMAIL_API_KEY", "MAILGUN_DOMAIN", "SMTP_HOST"):
            monkeypatch.setattr(config, name, "")
        monkeypatch.setattr(config, "EMAIL_PROVIDER", prov)
        assert not E.ready(), prov
        for k, v in need.items():
            monkeypatch.setattr(config, k, v)
        assert E.ready(), prov
        monkeypatch.setattr(config, "EMAIL_FROM", "")
        assert not E.ready(), prov
        monkeypatch.setattr(config, "EMAIL_FROM", "not an address")
        assert not E.ready(), prov
        monkeypatch.setattr(config, "EMAIL_FROM", "alerts@example.com")
        monkeypatch.setattr(config, "PUBLIC_URL", "")
        assert not E.ready(), prov
        monkeypatch.setattr(config, "PUBLIC_URL", "app.example")
        assert not E.ready(), prov
        monkeypatch.setattr(config, "PUBLIC_URL", "https://app.example")
    monkeypatch.setattr(config, "SMTP_PORT", 0)
    assert not E.ready()
    monkeypatch.setattr(config, "SMTP_PORT", 587)
    monkeypatch.setattr(config, "SMTP_SECURITY", "weird")
    assert not E.ready()


def test_only_the_plans_with_email_have_it():
    assert E.allowed(person("a@x.com", "max")) and E.per_day(person("a2@x.com", "max")) == 50
    for plan in ("free", "basic"):
        u = person(plan + "@x.com", plan)
        assert not E.allowed(u) and E.per_day(u) == 0
        with pytest.raises(ValueError):
            E.set_address(u, "a@b.co", now=T)
        with pytest.raises(ValueError):
            E.save_settings(u, True, "now", 8, ["signal"], None, None)
        assert E.deliver(u, MSG, "signal", "BTCUSDT", "4h") == "off"
        assert E.status(u)["allowed"] is False and E.status(u)["address"] == ""


def test_nothing_without_a_provider(monkeypatch, mail):
    u = confirmed()
    monkeypatch.setattr(config, "EMAIL_PROVIDER", "")
    n = len(mail.posts)
    assert E.deliver(u, MSG, "signal", "BTCUSDT", "4h") == "off" and E.status(u)["ready"] is False and not E.wants(u) and E.summary_tick(T) == 0
    with pytest.raises(ValueError):
        E.set_address(person("n@x.com"), "a@b.co", now=T)
    assert len(mail.posts) == n


# ---------------------------------------------------------------- confirming
def test_address_confirm_flow(mail):
    u = person()
    st = E.set_address(u, "Me@Mail.Example", now=T)
    assert st["address"] == "Me@mail.example" and not st["confirmed"] and not st["enabled"]
    assert len(sent(mail)) == 1
    p = sent(mail)[0]
    assert p["url"] == "https://api.resend.com/emails" and p["headers"]["Authorization"] == "Bearer key123"
    b = p["json"]
    assert b["to"] == ["Me@mail.example"] and b["from"] == "Trade Alert <alerts@example.com>" and "Confirm your email" in b["subject"]
    assert re.search(r"https://app\.example/email/confirm\?t=[0-9a-f]{32}", b["text"]) and re.search(r"https://app\.example/email/notme\?t=[0-9a-f]{32}", b["text"])
    assert "48 hours" in b["text"] and config.NOTICE in b["text"]
    assert E.deliver(users.get_user(u["id"]), MSG, "signal", "BTCUSDT", "4h") == "off"      # not confirmed: nothing goes
    tok = token_in(mail)
    assert E.peek(tok, now=T + 5) == "Me@mail.example"
    assert E.confirm(tok, now=T + 5) is True
    s = E.get(u["id"])
    assert s["confirmed"] and s["enabled"] and s["token"] == "" and s["kinds"] == list(E.KINDS)
    assert E.confirm(tok, now=T + 6) is False and E.peek(tok) == ""                 # a link works once
    assert E.status(users.get_user(u["id"]))["enabled"] is True


def test_bad_and_old_links():
    u = person()
    E.set_address(u, "me@mail.example", now=T)
    tok = E.get(u["id"])["token"]
    for bad in ("", "x", "g" * 32, tok.upper(), tok + "0", tok[:-1], None, 5, ["a"], "0" * 32):
        assert E.confirm(bad, now=T) is False and E.not_me(bad, now=T) is False and E.peek(bad) == ""
    assert E.confirm(tok, now=T + E.TOKEN_HOURS * 3600 + 1) is False and E.not_me(tok, now=T + E.TOKEN_HOURS * 3600 + 1) is False
    assert not E.get(u["id"])["confirmed"]
    assert E.confirm(tok, now=T + E.TOKEN_HOURS * 3600) is True                       # the last second still counts


def test_resend_cooldowns_and_a_new_link_each_time(mail):
    u = person()
    E.set_address(u, "me@mail.example", now=T)
    first = token_in(mail)
    with pytest.raises(ValueError):
        E.resend(u, now=T + 30)
    with pytest.raises(ValueError):
        E.set_address(u, "me@mail.example", now=T + 30)                                 # the same address again counts as a resend
    assert len(sent(mail)) == 1
    with pytest.raises(ValueError):
        E.resend(u, now=T + 120)                                                        # the address itself was mailed less than an hour ago
    E.resend(u, now=T + E.ADDRESS_COOLDOWN + 1)
    second = token_in(mail)
    assert second != first and len(sent(mail)) == 2
    assert E.confirm(first, now=T + 4000) is False and E.confirm(second, now=T + 4000) is True
    with pytest.raises(ValueError):
        E.resend(u, now=T + 9000)                                                       # nothing left to confirm
    assert E.set_address(users.get_user(u["id"]), "me@mail.example", now=T + 9000)["confirmed"] is True      # same confirmed address: nothing sent
    assert len(sent(mail)) == 2


def test_one_address_cannot_be_used_to_spam(mail):
    a, b = person("a@x.com"), person("b@x.com")
    E.set_address(a, "victim@mail.example", now=T)
    with pytest.raises(ValueError):
        E.set_address(b, "victim@mail.example", now=T + 100)                           # nobody else may mail that address within the hour
    assert len(sent(mail)) == 1
    E.set_address(b, "victim@mail.example", now=T + E.ADDRESS_COOLDOWN + 1)
    assert len(sent(mail)) == 2


def test_changing_the_address_starts_again(mail):
    u = confirmed()
    E.save_settings(users.get_user(u["id"]), True, "daily", 5, ["news"], None, None)
    E.deliver(u, MSG, "news")
    assert E.queued(u["id"]) == 1
    old = E.get(u["id"])
    with pytest.raises(ValueError):
        E.set_address(u, "other@mail.example", now=T + 10)                              # one minute between changes of address
    E.set_address(u, "other@mail.example", now=T + 100)
    s = E.get(u["id"])
    assert s["address"] == "other@mail.example" and not s["confirmed"] and not s["enabled"] and s["unsub"] != old["unsub"]
    assert s["mode"] == "daily" and s["hour"] == 5 and s["kinds"] == ["news"]           # the choices stay
    assert E.queued(u["id"]) == 0                                                       # what waited for the old address is gone
    assert E.deliver(u, MSG, "news") == "off"


def test_a_failed_confirm_email_says_so(mail):
    mail.code = lambda url: 500
    with pytest.raises(ValueError):
        E.set_address(person(), "me@mail.example", now=T)
    mail.code = lambda url: 200
    u = users.user_by_email("c@x.com")
    E.resend(u, now=T + 100)                                                           # the row was kept: a new try works
    assert len(sent(mail)) == 2 and not E.get(u["id"])["confirmed"]            # the failed one and the new one


def test_not_me_blocks_the_address(mail):
    a = person("a@x.com")
    E.set_address(a, "victim@mail.example", now=T)
    tok = token_in(mail, "notme")
    assert E.not_me(tok, now=T + 5) is True
    assert E.get(a["id"]) is None and E.blocked("victim@mail.example")
    b = person("b@x.com")
    with pytest.raises(ValueError):
        E.set_address(b, "victim@mail.example", now=T + 99999)
    assert E.not_me(tok, now=T + 6) is False
    n = len(sent(mail))
    with pytest.raises(ValueError):
        E.set_address(a, "VICTIM@mail.example", now=T + 99999)                         # any spelling
    assert len(sent(mail)) == n


def test_not_me_removes_the_address_from_every_account_that_has_it(mail):
    a = confirmed("a@x.com", "same@mail.example")
    b = person("b@x.com")
    E.set_address(b, "same@mail.example", now=T + E.ADDRESS_COOLDOWN + 5)
    assert E.not_me(token_in(mail, "notme"), now=T + E.ADDRESS_COOLDOWN + 6)
    assert E.get(a["id"]) is None and E.get(b["id"]) is None


# ---------------------------------------------------------------- the person's choices
def test_settings_are_checked():
    u = person()
    with pytest.raises(ValueError):
        E.save_settings(u, True, "now", 8, ["signal"], None, None)                        # no address yet
    u = confirmed("s@x.com")
    ok = lambda **k: E.save_settings(u, **{"enabled": True, "mode": "now", "hour": 8, "kinds": ["signal"], "pairs": None, "tfs": None, **k})
    st = ok(kinds=["signal", "news", "signal"], pairs=["BTCUSDT"], tfs=["1h", "4h"], mode="daily", hour=23)
    assert st["kinds"] == ["signal", "news"] and st["pairs"] == ["BTCUSDT"] and st["tfs"] == ["1h", "4h"] and st["mode"] == "daily" and st["hour"] == 23 and st["enabled"]
    assert ok(pairs=[], tfs=[])["pairs"] is None and ok(pairs=None)["tfs"] is None                      # nothing ticked = all
    assert ok(enabled=False, kinds=[])["enabled"] is False
    for bad in ({"enabled": 1}, {"enabled": "yes"}, {"mode": "weekly"}, {"mode": None}, {"hour": 24}, {"hour": -1}, {"hour": True}, {"hour": 8.0}, {"hour": "8"},
                {"kinds": ["nope"]}, {"kinds": "signal"}, {"kinds": [5]}, {"kinds": []}, {"kinds": None}, {"pairs": ["NOPEUSDT"]}, {"pairs": "BTCUSDT"}, {"tfs": ["2m"]}, {"tfs": [1]}):
        with pytest.raises(ValueError):
            ok(**bad)
    st = E.status(users.get_user(u["id"]))
    assert set(st) >= {"allowed", "ready", "address", "confirmed", "enabled", "mode", "hour", "kinds", "pairs", "tfs", "all_kinds", "own_pairs", "own_tfs", "per_day", "sent_today", "queued"}


def test_cannot_switch_on_before_confirming():
    u = person()
    E.set_address(u, "me@mail.example", now=T)
    with pytest.raises(ValueError):
        E.save_settings(u, True, "now", 8, ["signal"], None, None)
    E.save_settings(u, False, "daily", 7, ["signal"], None, None)                        # choices can be made first
    assert E.get(u["id"])["mode"] == "daily"


def test_remove_forgets_everything(mail):
    u = confirmed()
    E.save_settings(u, True, "daily", 8, ["news"], None, None)
    E.deliver(u, MSG, "news")
    st = E.remove(u)
    assert st["address"] == "" and E.get(u["id"]) is None and E.queued(u["id"]) == 0 and E.deliver(u, MSG, "news") == "off"


def test_deleting_the_account_removes_the_email_rows():
    u = confirmed()
    E.save_settings(u, True, "daily", 8, ["news"], None, None)
    E.deliver(u, MSG, "news")
    E.deliver(u, MSG, "news")
    users.delete_user(u["id"], "password1")
    for t in ("user_email", "email_queue", "email_day"):
        assert dbq.run(lambda c: c.execute(f"SELECT COUNT(*) FROM {t} WHERE user_id=?", (u["id"],)).fetchone()[0]) == 0, t


# ---------------------------------------------------------------- an alert comes in
def test_which_alerts_go_by_email(mail):
    u = confirmed()
    E.save_settings(u, True, "now", 8, ["signal", "news"], ["BTCUSDT"], ["4h"])
    sent0 = len(sent(mail))
    assert E.deliver(u, MSG, "signal", "BTCUSDT", "4h") == "sent"
    assert E.deliver(u, MSG, "signal", "ETHUSDT", "4h") == "off"             # not a ticked pair
    assert E.deliver(u, MSG, "signal", "BTCUSDT", "1h") == "off"             # not a ticked timeframe
    assert E.deliver(u, MSG, "rule", "BTCUSDT", "4h") == "off"               # not a ticked kind
    assert E.deliver(u, MSG, "news") == "sent"                               # news has no pair and timeframe
    assert E.deliver(u, MSG, "live", "ETHUSDT") == "off" and E.deliver(u, MSG, "bogus") == "off"
    assert len(sent(mail)) == sent0 + 2
    E.save_settings(u, True, "now", 8, ["live", "rule", "strategy", "market", "whale", "calendar"], ["BTCUSDT"], ["4h"])
    assert E.deliver(u, MSG, "live", "ETHUSDT") == "sent" and E.deliver(u, MSG, "market", "ETHUSDT") == "sent"      # the pair ticks are only for signal, rule, strategy
    assert E.deliver(u, MSG, "rule", "ETHUSDT", "4h") == "off" and E.deliver(u, MSG, "strategy", "BTCUSDT", "1h") == "off" and E.deliver(u, MSG, "strategy", "BTCUSDT", "4h") == "sent"
    assert E.deliver(u, MSG, "whale", "ETHUSDT") == "sent" and E.deliver(u, MSG, "calendar") == "sent"
    E.save_settings(u, False, "now", 8, ["signal"], None, None)
    assert E.deliver(u, MSG, "signal", "BTCUSDT", "4h") == "off" and not E.wants(u)


def test_the_email_itself(mail):
    u = confirmed()
    n = len(sent(mail))
    assert E.deliver(u, dict(MSG, title="A <b>bold</b> & \"quoted\"\r\nBcc: x@y.z", push_body="Line one\nLine <two>"), "signal", "BTCUSDT", "4h") == "sent"
    p = sent(mail)[n]
    b, s = p["json"], E.get(u["id"])
    assert b["to"] == ["me@mail.example"] and b["subject"].startswith("Trade Alert: A <b>bold</b>") and "\n" not in b["subject"] and "\r" not in b["subject"]
    assert "Bcc: x@y.z" in b["subject"] and "\n" not in b["subject"]
    assert b["text"].startswith("A <b>bold</b>") and "Line one\nLine <two>" in b["text"]
    assert "Open: https://app.example/?s=BTCUSDT&tf=4h&c=1" in b["text"] and config.NOTICE in b["text"]
    unsub = "https://app.example/email/unsub?t=" + s["unsub"]
    assert unsub in b["text"] and b["headers"] == {"List-Unsubscribe": f"<{unsub}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
    assert "<b>bold</b>" not in b["html"] and "&lt;b&gt;bold&lt;/b&gt;" in b["html"] and "<two>" not in b["html"] and "Line one<br>Line &lt;two&gt;" in b["html"]
    assert "A &lt;b&gt;bold&lt;/b&gt; &amp; &quot;quoted&quot;" in b["html"]
    assert "reply_to" not in b


def test_reply_to_and_sender_name(mail, monkeypatch):
    monkeypatch.setattr(config, "EMAIL_REPLY_TO", "help@example.com")
    monkeypatch.setattr(config, "EMAIL_FROM_NAME", "Alerts Team")
    u = confirmed()
    E.deliver(u, MSG, "news")
    b = sent(mail)[-1]["json"]
    assert b["reply_to"] == "help@example.com" and b["from"] == "Alerts Team <alerts@example.com>"


def test_text_follows_the_persons_language(mail, monkeypatch):
    real = i18n.load
    monkeypatch.setattr(i18n, "lang_of", lambda u: "xx")
    monkeypatch.setattr(i18n, "load", lambda code: {"server.email.footer": "XX-FOOTER {link}", "server.email.open": "XX-OPEN {link}"} if code == "xx" else real(code))
    u = confirmed()
    E.deliver(u, MSG, "news")
    t = sent(mail)[-1]["json"]["text"]
    assert "XX-FOOTER https://app.example/email/unsub?t=" in t and "XX-OPEN" in t and "Stop them with one click" not in t


# ---------------------------------------------------------------- the daily limit
def test_the_daily_limit_and_the_note_after_it(mail, monkeypatch):
    monkeypatch.setitem(plans.PLANS["max"], "email_per_day", 2)
    u = confirmed()
    n = len(sent(mail))
    assert [E.deliver(u, MSG, "news", now=T + i) for i in range(4)] == ["sent", "sent", "capped", "capped"]
    assert len(sent(mail)) == n + 2 and E.sent_today(u["id"], T) == 2
    assert dbq.run(lambda c: c.execute("SELECT dropped FROM email_day WHERE user_id=?", (u["id"],)).fetchone()[0]) == 2
    assert "not emailed" not in sent(mail)[-1]["json"]["text"]
    assert E.deliver(u, MSG, "news", now=T + 86400) == "sent"                       # a new day
    assert "2 alerts were not emailed earlier" in sent(mail)[-1]["json"]["text"]
    assert E.deliver(u, MSG, "news", now=T + 86400 + 5) == "sent"
    assert "not emailed" not in sent(mail)[-1]["json"]["text"]                       # told once


def test_a_failed_send_does_not_use_up_the_limit(mail, monkeypatch):
    monkeypatch.setitem(plans.PLANS["max"], "email_per_day", 1)
    u = confirmed()
    mail.code = lambda url: 500
    n = len(mail.posts)
    assert E.deliver(u, MSG, "news", now=T) == "failed"
    assert len(mail.posts) == n + 2                                                  # one try and one retry
    assert E.sent_today(u["id"], T) == 0
    mail.code = lambda url: 400
    n = len(mail.posts)
    assert E.deliver(u, MSG, "news", now=T) == "failed" and len(mail.posts) == n + 1  # a refusal is not tried again
    mail.code = lambda url: 200
    assert E.deliver(u, MSG, "news", now=T) == "sent" and E.deliver(u, MSG, "news", now=T) == "capped"


def test_a_provider_that_is_down_never_breaks_the_alert(mail):
    u = confirmed()
    mail.fail = True
    assert E.deliver(u, MSG, "news", now=T) == "failed"
    mail.fail = False
    assert E.deliver(u, MSG, "news", now=T) == "sent"


def test_a_retry_that_works_counts_once(mail):
    u = confirmed()
    codes = iter([503, 200])
    mail.code = lambda url: next(codes)
    assert E.deliver(u, MSG, "news", now=T) == "sent" and E.sent_today(u["id"], T) == 1


# ---------------------------------------------------------------- the daily summary
def daily(email="d@x.com", hour=HOUR, kinds=("signal", "news", "live")):
    u = confirmed(email, email.split("@")[0] + "@mail.example")
    E.save_settings(u, True, "daily", hour, list(kinds), None, None)
    return users.get_user(u["id"])


def test_daily_mode_keeps_alerts_and_sends_one_summary(mail):
    u = daily()
    n = len(sent(mail))
    for i, k in enumerate(("signal", "news", "live")):
        assert E.deliver(u, dict(MSG, title=f"Alert {i}", push_body=f"body {i}"), k, "BTCUSDT", "4h", now=T - 100 + i) == "queued"
    assert E.deliver(u, MSG, "whale", now=T) == "off"                                 # not a ticked kind
    assert len(sent(mail)) == n and E.queued(u["id"]) == 3
    assert E.summary_tick(T - 3600) == 0 and len(sent(mail)) == n                     # not their hour
    assert E.summary_tick(T) == 1
    b = sent(mail)[-1]["json"]
    assert b["subject"] == "Trade Alert: daily summary (3)" and "Alerts since your last summary (3)" in b["text"]
    assert b["text"].index("Alert 0") < b["text"].index("Alert 1") < b["text"].index("Alert 2") and "body 1" in b["text"] and "UTC" in b["text"]
    assert "List-Unsubscribe" in b["headers"] and config.NOTICE in b["text"] and "https://app.example/" in b["text"]
    assert E.queued(u["id"]) == 0 and E.sent_today(u["id"], T) == 1
    assert E.summary_tick(T + 60) == 0 and len(sent(mail)) == n + 1                   # once a day
    E.deliver(u, MSG, "news", now=T + 100)
    assert E.summary_tick(T + 120) == 0 and E.queued(u["id"]) == 1                    # same day: it waits for tomorrow
    assert E.summary_tick(T + 86400) == 1 and E.queued(u["id"]) == 0


def test_summary_only_at_the_persons_own_hour(mail):
    a, b = daily("a@x.com", HOUR), daily("b@x.com", (HOUR + 5) % 24)
    E.deliver(a, MSG, "news", now=T)
    E.deliver(b, MSG, "news", now=T)
    assert E.summary_tick(T) == 1 and E.queued(a["id"]) == 0 and E.queued(b["id"]) == 1
    assert E.summary_tick(T + 5 * 3600) == 1 and E.queued(b["id"]) == 0
    assert [p["json"]["to"][0] for p in sent(mail)[-2:]] == ["a@mail.example", "b@mail.example"]


def test_a_summary_with_very_many_alerts(mail):
    u = daily()
    for i in range(E.SUMMARY_SHOW + 30):
        E.deliver(u, dict(MSG, title=f"A{i}"), "news", now=T - 5000 + i)
    assert E.summary_tick(T) == 1
    t = sent(mail)[-1]["json"]["text"]
    assert f"({E.SUMMARY_SHOW + 30})" in t and "A0" in t and f"A{E.SUMMARY_SHOW - 1}\n" in t + "\n" and f"A{E.SUMMARY_SHOW}\n" not in t + "\n" and "... and 30 more" in t
    assert E.queued(u["id"]) == 0                                                    # everything that waited is cleared


def test_the_queue_has_a_ceiling_and_old_alerts_go(mail, monkeypatch):
    monkeypatch.setattr(E, "QUEUE_MAX", 3)
    u = daily()
    assert [E.deliver(u, MSG, "news", now=T - 10 * i) for i in range(5)] == ["queued"] * 3 + ["capped"] * 2
    assert E.summary_tick(T + E.QUEUE_KEEP_SECONDS + 100) == 0 and E.queued(u["id"]) == 0


def test_a_failed_summary_is_tried_again_and_nothing_is_lost(mail):
    u = daily()
    E.deliver(u, MSG, "news", now=T - 10)
    mail.code = lambda url: 500
    assert E.summary_tick(T) == 0 and E.queued(u["id"]) == 1 and E.get(u["id"])["summary_day"] == ""
    mail.code = lambda url: 200
    assert E.summary_tick(T + 60) == 1 and E.queued(u["id"]) == 0 and E.get(u["id"])["summary_day"] == "2027-01-15"


def test_alerts_that_arrive_while_the_summary_is_sent_are_kept(mail, monkeypatch):
    u = daily()
    E.deliver(u, MSG, "news", now=T - 10)
    real = E._send_retry

    def late(*a, **k):
        E.deliver(u, dict(MSG, title="late one"), "news", now=T + 1)
        return real(*a, **k)
    monkeypatch.setattr(E, "_send_retry", late)
    assert E.summary_tick(T) == 1
    assert E.queued(u["id"]) == 1 and "late one" not in sent(mail)[-1]["json"]["text"]


def test_summary_when_email_was_switched_off_or_the_plan_lost(mail):
    u = daily()
    E.deliver(u, MSG, "news", now=T - 10)
    E.save_settings(u, False, "daily", HOUR, ["news"], None, None)
    n = len(sent(mail))
    assert E.summary_tick(T) == 0 and E.queued(u["id"]) == 0 and len(sent(mail)) == n
    v = daily("v@x.com")
    n = len(sent(mail))
    E.deliver(v, MSG, "news", now=T - 10)
    users.set_plan(v["id"], "free")
    assert E.summary_tick(T) == 0 and len(sent(mail)) == n


def test_summary_carries_the_note_about_left_out_alerts(mail, monkeypatch):
    monkeypatch.setitem(plans.PLANS["max"], "email_per_day", 1)
    u = confirmed("n@x.com")
    E.deliver(u, MSG, "news", now=T - 86400)
    E.deliver(u, MSG, "news", now=T - 86400 + 1)                                     # left out
    E.save_settings(u, True, "daily", HOUR, ["news"], None, None)
    E.deliver(u, MSG, "news", now=T - 5)
    assert E.summary_tick(T) == 1
    assert "1 alerts were not emailed earlier" in sent(mail)[-1]["json"]["text"]


def test_the_summary_counts_as_one_email(mail, monkeypatch):
    u = daily()
    for i in range(10):
        E.deliver(u, MSG, "news", now=T - 100 + i)
    E.summary_tick(T)
    assert E.sent_today(u["id"], T) == 1


# ---------------------------------------------------------------- the providers
def test_sendgrid(mail, monkeypatch):
    monkeypatch.setattr(config, "EMAIL_PROVIDER", "sendgrid")
    monkeypatch.setattr(config, "EMAIL_REPLY_TO", "r@example.com")
    assert E.send_raw("a@b.co", "Hi\nthere", "text", "<p>h</p>", {"List-Unsubscribe": "<u>"}) == "ok"
    p = mail.posts[-1]
    assert p["url"] == "https://api.sendgrid.com/v3/mail/send" and p["headers"]["Authorization"] == "Bearer key123"
    j = p["json"]
    assert j["personalizations"] == [{"to": [{"email": "a@b.co"}]}] and j["from"] == {"email": "alerts@example.com", "name": "Trade Alert"} and j["subject"] == "Hi there"
    assert j["content"] == [{"type": "text/plain", "value": "text"}, {"type": "text/html", "value": "<p>h</p>"}] and j["headers"] == {"List-Unsubscribe": "<u>"} and j["reply_to"] == {"email": "r@example.com"}
    mail.code = lambda url: 202
    assert E.send_raw("a@b.co", "s", "t", None, {}) == "ok" and "headers" not in mail.posts[-1]["json"] and mail.posts[-1]["json"]["content"] == [{"type": "text/plain", "value": "t"}]


def test_mailgun(mail, monkeypatch):
    monkeypatch.setattr(config, "EMAIL_PROVIDER", "mailgun")
    monkeypatch.setattr(config, "MAILGUN_DOMAIN", "mg.example.com")
    monkeypatch.setattr(config, "MAILGUN_API", "https://api.eu.mailgun.net")
    assert E.send_raw("a@b.co", "Subj", "text", "<p>h</p>", {"List-Unsubscribe": "<u>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}) == "ok"
    p = mail.posts[-1]
    import base64
    assert p["url"] == "https://api.eu.mailgun.net/v3/mg.example.com/messages" and p["headers"]["Authorization"] == "Basic " + base64.b64encode(b"api:key123").decode()
    d = p["data"]
    assert d["to"] == "a@b.co" and d["from"] == "Trade Alert <alerts@example.com>" and d["subject"] == "Subj" and d["text"] == "text" and d["html"] == "<p>h</p>"
    assert d["h:List-Unsubscribe"] == "<u>" and d["h:List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"


class FakeSMTP:
    log = []
    fail = None

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port, self.ssl = host, port, context is not None
        FakeSMTP.log.append(("connect", host, port, self.ssl))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        FakeSMTP.log.append(("starttls",))

    def login(self, u, p):
        FakeSMTP.log.append(("login", u, p))

    def send_message(self, msg):
        if FakeSMTP.fail:
            raise FakeSMTP.fail
        FakeSMTP.log.append(("send", msg))


class FakeSmtpModule:
    SMTP = FakeSMTP

    class SMTP_SSL(FakeSMTP):
        pass


def smtp_setup(monkeypatch, security="starttls", user="u", pw="p"):
    FakeSMTP.log, FakeSMTP.fail = [], None
    monkeypatch.setattr(config, "EMAIL_PROVIDER", "smtp")
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(config, "SMTP_PORT", 587 if security != "ssl" else 465)
    monkeypatch.setattr(config, "SMTP_USER", user)
    monkeypatch.setattr(config, "SMTP_PASSWORD", pw)
    monkeypatch.setattr(config, "SMTP_SECURITY", security)
    monkeypatch.setattr(E, "_smtp", FakeSmtpModule)


def test_smtp_starttls_ssl_and_none(monkeypatch):
    smtp_setup(monkeypatch)
    assert E.send_raw("a@b.co", "Subj", "text", "<p>h</p>", {"List-Unsubscribe": "<u>"}) == "ok"
    assert [x[0] for x in FakeSMTP.log] == ["connect", "starttls", "login", "send"] and FakeSMTP.log[0][1:3] == ("smtp.example.com", 587) and FakeSMTP.log[2][1:] == ("u", "p")
    m = FakeSMTP.log[-1][1]
    assert m["To"] == "a@b.co" and m["From"] == "Trade Alert <alerts@example.com>" and m["Subject"] == "Subj" and m["List-Unsubscribe"] == "<u>"
    assert m.get_body(("plain",)).get_content().strip() == "text" and "<p>h</p>" in m.get_body(("html",)).get_content()
    smtp_setup(monkeypatch, "ssl")
    assert E.send_raw("a@b.co", "s", "t", None, {}) == "ok" and [x[0] for x in FakeSMTP.log] == ["connect", "login", "send"] and FakeSMTP.log[0][3] is True
    smtp_setup(monkeypatch, "none", user="", pw="")
    assert E.send_raw("a@b.co", "s", "t", None, {}) == "ok" and [x[0] for x in FakeSMTP.log] == ["connect", "send"]
    assert FakeSMTP.log[-1][1].get_body(("html",)) is None


def test_smtp_errors(monkeypatch):
    smtp_setup(monkeypatch)
    for exc, want in ((smtplib.SMTPRecipientsRefused({"a@b.co": (550, b"no")}), "bad"), (smtplib.SMTPResponseException(550, b"no"), "bad"),
                      (smtplib.SMTPResponseException(451, b"later"), "retry"), (smtplib.SMTPResponseException(503, b"x"), "retry"), (smtplib.SMTPException("x"), "retry"),
                      (smtplib.SMTPServerDisconnected("x"), "retry"), (OSError("down"), "retry"), (TimeoutError(), "retry")):
        FakeSMTP.fail = exc
        assert E.send_raw("a@b.co", "s", "t", None, {}) == want, exc
    FakeSMTP.fail = None


def test_smtp_through_a_whole_alert(monkeypatch):
    smtp_setup(monkeypatch)
    u = confirmed()
    assert E.deliver(u, MSG, "news", now=T) == "sent"
    assert [x[0] for x in FakeSMTP.log].count("send") == 2                            # the confirm email and the alert


def test_provider_answers(mail):
    for code, want in ((200, "ok"), (201, "ok"), (202, "ok"), (204, "ok"), (400, "bad"), (401, "bad"), (403, "bad"), (404, "bad"), (422, "bad"), (429, "retry"), (500, "retry"), (503, "retry")):
        mail.code = lambda url, c=code: c
        assert E.send_raw("a@b.co", "s", "t", None, {}) == want, code
    mail.fail = True
    assert E.send_raw("a@b.co", "s", "t", None, {}) == "retry"
    mail.fail = False
    mail.code = lambda url: 200
    assert E.send_raw("not an address", "s", "t", None, {}) == "bad" and E.send_raw("a@b.co\nBcc: x@y.z", "s", "t", None, {}) == "bad"
    b = E.send_raw("a@b.co", "s" * 400, "t", None, {"X": "a\nb"})
    assert b == "ok" and len(mail.posts[-1]["json"]["subject"]) == 200 and mail.posts[-1]["json"]["headers"] == {"X": "a b"}


# ---------------------------------------------------------------- unsubscribe
def test_unsubscribe_keeps_the_address_and_choices(mail):
    u = confirmed()
    E.save_settings(u, True, "daily", 6, ["news", "whale"], None, None)
    tok = E.get(u["id"])["unsub"]
    assert E.unsubscribe(tok) is True
    s = E.get(u["id"])
    assert not s["enabled"] and s["confirmed"] and s["address"] == "me@mail.example" and s["kinds"] == ["news", "whale"] and s["mode"] == "daily"
    assert E.unsubscribe(tok) is True                                                   # again: still fine
    assert E.deliver(users.get_user(u["id"]), MSG, "news") == "off"
    for bad in ("", "x", "0" * 32, tok.upper(), None, 5, tok[:-1]):
        assert E.unsubscribe(bad) is False


def test_each_person_has_their_own_unsubscribe_link():
    a, b = confirmed("a@x.com", "a@mail.example"), confirmed("b@x.com", "b@mail.example")
    ta, tb = E.get(a["id"])["unsub"], E.get(b["id"])["unsub"]
    assert ta != tb and re.fullmatch(r"[0-9a-f]{32}", ta)
    E.unsubscribe(ta)
    assert E.wants(users.get_user(b["id"])) and not E.wants(users.get_user(a["id"]))


# ---------------------------------------------------------------- the hooks in the alert paths
def test_a_signal_close_is_emailed_by_dispatch(mail):
    u = confirmed()
    users.save_prefs(u["id"], ["BTCUSDT"], ["4h"], False, False)                       # no push and no Telegram: email alone
    E.save_settings(users.get_user(u["id"]), True, "now", 8, ["signal"], None, None)
    n = len(sent(mail))
    out = notify.dispatch(payload([pat()]), FakeNet(), FakeNet())
    assert out == {"people": 0, "push": 0, "telegram": 0}
    assert len(sent(mail)) == n + 1
    b = sent(mail)[-1]["json"]
    assert "BTCUSDT 4h" in b["subject"] and "Double Bottom" in b["text"] or "Signal Identified" in b["text"]
    notify.dispatch(payload([pat()]), FakeNet(), FakeNet())
    assert len(sent(mail)) == n + 1                                                     # one alert for each close, also by email


def test_signal_email_for_a_plan_with_ads_hides_what_the_signal_is(mail, monkeypatch):
    u = confirmed()
    users.save_prefs(u["id"], ["BTCUSDT"], ["4h"], False, False)
    monkeypatch.setitem(plans.PLANS["max"], "ads", True)
    notify.dispatch(payload([pat("Secret Name")]), FakeNet(), FakeNet())
    t = sent(mail)[-1]["json"]["text"]
    assert "Secret Name" not in t and "Signal Identified" in t


def test_email_comes_with_push_and_does_not_change_it(mail):
    from test_live import person as tperson
    u, priv, auth = tperson()
    users.set_plan(u["id"], "max")
    users.save_prefs(u["id"], ["BTCUSDT"], ["4h"], True, True)
    u = users.get_user(u["id"])
    E.set_address(u, "me@mail.example", now=T)
    E.confirm(E.get(u["id"])["token"], now=T + 1)
    push, tg = FakeNet(), FakeNet()
    out = notify.dispatch(payload([pat()]), push, tg)
    assert out["push"] >= 1 and out["telegram"] == 1 and len(sent(mail)) == 2
    assert users.snooze_count(u["id"]) == 1                                              # the snooze is for push and Telegram only


def test_every_other_alert_kind_calls_email(monkeypatch):
    calls = []
    monkeypatch.setattr(E, "deliver", lambda u, msg, kind, sym="", tf="", now=None: calls.append((kind, sym, tf)) or "sent")
    from test_live import person as tperson
    from test_market_tools import ev
    from test_news import item
    u, priv, auth = tperson()
    u = users.get_user(u["id"])
    push, tg = FakeNet(), FakeNet()
    notify.send_market(u, ev("high24"), push, tg)
    notify.send_news(u, item(), push, tg)
    notify.send_whale(u, {"kind": "trade", "side": "buy", "symbol": "BTCUSDT", "usd": 1e6, "price": 70000.0, "seq": 1, "coin": "", "ts": 1.0}, push, tg)
    notify.send_calendar(u, {"id": 1, "title": "CPI", "country": "US", "forecast": "", "previous": "", "at": 1.0}, 15, push, tg)
    a = {"id": 1, "symbol": "BTCUSDT", "metric": "price", "op": "cross_up", "level": 70000.0, "window_min": 0, "fired_at": 1.0}
    notify.send_live(u, a, 70001.0, None, push, tg)
    assert [c[0] for c in calls] == ["market", "news", "whale", "calendar", "live"] and calls[0][1] == "BTCUSDT" and calls[4][1] == "BTCUSDT"


def test_rules_and_strategies_call_email(monkeypatch):
    from app import rules, strategies
    calls = []
    monkeypatch.setattr(E, "deliver", lambda u, msg, kind, sym="", tf="", now=None: calls.append((kind, sym, tf, u["id"])) or "queued")
    u = person("r@x.com", pairs=("BTCUSDT",), tfs=("4h",))
    monkeypatch.setattr(rules, "fired", lambda uid, recent: [({"id": 7, "name": "mine"}, "detail")])
    monkeypatch.setattr(rules, "record_hit", lambda *a: True)
    monkeypatch.setattr(rules, "limit", lambda u: 5)
    assert notify.rules_dispatch([], "BTCUSDT", "4h", 1, FakeNet(), FakeNet()) == 1                    # told counts the email alone
    assert calls == [("rule", "BTCUSDT", "4h", u["id"])]
    calls.clear()
    key = next(iter(strategies.SPECS))
    cn = strategies.canon(strategies.defaults(key))
    monkeypatch.setattr(strategies, "needs", lambda u: {key: cn})
    monkeypatch.setattr(strategies, "record_hit", lambda *a: True)
    monkeypatch.setattr(strategies, "allowed", lambda u: True)
    monkeypatch.setattr(strategies, "clean_fired", lambda f: f)
    assert notify.strategies_dispatch([(key, "bullish", cn)], "BTCUSDT", "4h", 1, FakeNet(), FakeNet()) == 1
    assert calls == [("strategy", "BTCUSDT", "4h", u["id"])]


def test_email_trouble_never_stops_the_other_ways(monkeypatch):
    from test_live import person as tperson
    u, priv, auth = tperson()
    users.save_prefs(u["id"], ["BTCUSDT"], ["4h"], True, True)
    monkeypatch.setattr(E, "wants", lambda u: True)
    monkeypatch.setattr(E, "eligible", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    out = notify.dispatch(payload([pat()]), FakeNet(), FakeNet())
    assert out["push"] >= 1 and out["telegram"] == 1
    assert E.deliver(users.get_user(u["id"]), MSG, "news") == "failed"


def test_the_runner_loop_sends_summaries(monkeypatch):
    import threading
    from app import runner as RN
    calls = []
    monkeypatch.setattr(E, "summary_tick", lambda *a, **k: calls.append(1) or 0)
    monkeypatch.setattr(RN.Runner, "tick", lambda self, now_ms=None: None)
    rn = RN.Runner()
    rn._mail_at = -1e12
    th = threading.Thread(target=rn.loop, daemon=True)
    th.start()
    deadline = time.time() + 5
    while not calls and time.time() < deadline:
        time.sleep(0.05)
    rn.stop()
    th.join(3)
    assert calls


# ---------------------------------------------------------------- the web
def test_web_routes_need_login_the_notice_and_the_plan(mail):
    cl = client("w@x.com", "max")
    anon = cl.application.test_client()
    for m, path in (("get", "/api/email"), ("post", "/api/email/address"), ("post", "/api/email/resend"), ("post", "/api/email/settings"), ("post", "/api/email/remove")):
        r = getattr(anon, m)(path, **({"json": {}} if m == "post" else {}))
        assert r.status_code == 401, path
    free, _ = web_person("f@x.com", "free")
    for m, path in (("get", "/api/email"), ("post", "/api/email/address"), ("post", "/api/email/settings")):
        assert getattr(free, m)(path, **({"json": {"address": "a@b.co"}} if m == "post" else {})).status_code == 403, path
    with cl.session_transaction() as s:
        s["ack_at"] = time.time() - 5 * 3600
    assert cl.get("/api/email").status_code == 403 and cl.get("/api/email").get_json().get("ack_needed")


def test_web_address_settings_remove_and_the_limit(mail):
    cl, u = web_person("w@x.com")
    st = cl.get("/api/email").get_json()
    assert st["allowed"] and st["ready"] and st["address"] == "" and st["kinds"] == list(E.KINDS) and st["per_day"] == 50
    assert cl.post("/api/email/address", json={"address": "bad"}).status_code == 400
    assert cl.post("/api/email/address", json={}).status_code == 400 and cl.post("/api/email/address", json={"address": 5}).status_code == 400
    r = cl.post("/api/email/address", json={"address": "me@mail.example"})
    assert r.status_code == 200 and r.get_json()["address"] == "me@mail.example" and not r.get_json()["confirmed"]
    assert cl.post("/api/email/settings", json={"enabled": True, "mode": "now", "hour": 8, "kinds": ["signal"]}).status_code == 400       # not confirmed yet
    E.confirm(E.get(u["id"])["token"], now=time.time())
    r = cl.post("/api/email/settings", json={"enabled": True, "mode": "daily", "hour": 9, "kinds": ["signal", "news"], "pairs": ["BTCUSDT"], "tfs": ["1h"]})
    assert r.status_code == 200 and r.get_json()["mode"] == "daily" and r.get_json()["hour"] == 9 and r.get_json()["pairs"] == ["BTCUSDT"] and r.get_json()["enabled"]
    assert cl.post("/api/email/settings", json={"enabled": True, "mode": "x", "hour": 9, "kinds": ["signal"]}).status_code == 400
    assert cl.post("/api/email/resend", json={}).status_code == 400
    assert cl.post("/api/email/remove", json={}).get_json()["address"] == "" and cl.get("/api/email").get_json()["address"] == ""
    me = cl.get("/api/me").get_json()
    assert me["plan"]["email"] is True
    free, _ = web_person("f@x.com", "free")
    assert free.get("/api/me").get_json()["plan"]["email"] is False


def test_web_address_is_limited_to_six_an_hour(mail):
    cl, u = web_person("w@x.com")
    codes = [cl.post("/api/email/address", json={"address": "bad"}).status_code for _ in range(8)]
    assert codes == [400] * 6 + [429] * 2


def test_the_pages_of_the_links(mail):
    cl, u = web_person("w@x.com")
    cl.post("/api/email/address", json={"address": "me@mail.example"})
    tok = E.get(u["id"])["token"]
    anon = cl.application.test_client()
    r = anon.get("/email/confirm?t=" + tok)
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "me@mail.example" in html and "<form" in html and 'action="/email/confirm?t=' + tok in html and r.headers["Cache-Control"] == "no-store"
    assert not E.get(u["id"])["confirmed"]                                               # opening the link changes nothing
    assert anon.get("/email/notme?t=" + tok).status_code == 200 and not E.get(u["id"])["confirmed"] and E.get(u["id"]) is not None
    assert anon.get("/email/unsub?t=" + E.get(u["id"])["unsub"]).status_code == 200
    r = anon.post("/email/confirm?t=" + tok)                                             # a form post: no JSON needed
    assert r.status_code == 200 and "Email alerts are on" in r.get_data(as_text=True) and E.get(u["id"])["confirmed"]
    assert "not valid" in anon.post("/email/confirm?t=" + tok).get_data(as_text=True) and "not valid" in anon.get("/email/confirm?t=" + tok).get_data(as_text=True)
    bad = anon.get("/email/confirm?t=<script>alert(1)</script>").get_data(as_text=True)
    assert "<script>alert" not in bad and "not valid" in bad
    assert "<script>" not in anon.get("/email/confirm?t=" + tok + "&lang=<script>").get_data(as_text=True)
    assert 'lang="en"' in anon.get("/email/unsub?lang=zz").get_data(as_text=True)


def test_one_click_unsubscribe_from_a_mail_app(mail):
    cl, u = web_person("w@x.com")
    E.set_address(u, "me@mail.example", now=T)
    E.confirm(E.get(u["id"])["token"], now=T + 1)
    unsub = E.get(u["id"])["unsub"]
    anon = cl.application.test_client()
    r = anon.post("/email/unsub?t=" + unsub, data={"List-Unsubscribe": "One-Click"}, content_type="application/x-www-form-urlencoded")
    assert r.status_code == 200 and "Email alerts are off" in r.get_data(as_text=True) and not E.get(u["id"])["enabled"]
    r = anon.post("/email/unsub", data={"t": unsub})
    assert r.status_code == 200 and "Email alerts are off" in r.get_data(as_text=True)
    assert "not valid" in anon.post("/email/unsub?t=" + "0" * 32).get_data(as_text=True)
    assert anon.post("/api/email/settings", data={"x": 1}).status_code == 415                # the rest of the app still needs JSON


def test_not_me_page_blocks(mail):
    cl, u = web_person("w@x.com")
    cl.post("/api/email/address", json={"address": "victim@mail.example"})
    tok = E.get(u["id"])["token"]
    anon = cl.application.test_client()
    assert "Block victim@mail.example" in anon.get("/email/notme?t=" + tok).get_data(as_text=True)
    assert "will not email that address" in anon.post("/email/notme?t=" + tok).get_data(as_text=True)
    assert E.blocked("victim@mail.example") and E.get(u["id"]) is None


def test_link_pages_have_a_rate_limit(mail):
    cl, u = web_person("w@x.com")
    anon = cl.application.test_client()
    codes = [anon.post("/email/unsub?t=" + "0" * 32).status_code for _ in range(33)]
    assert codes[:30] == [200] * 30 and codes[30:] == [429] * 3


def test_test_alert_includes_email_only_when_it_is_on(mail):
    cl, u = web_person("w@x.com")
    r = cl.post("/api/test-alert", json={}).get_json()
    assert "email" not in r
    E.set_address(u, "me@mail.example", now=T)
    E.confirm(E.get(u["id"])["token"], now=T + 1)
    n = len(sent(mail))
    assert E.send_test(users.get_user(u["id"]), now=T + 5) == 1 and len(sent(mail)) == n + 1
    assert sent(mail)[-1]["json"]["subject"] == "Trade Alert: Test email" and "Your email alerts work." in sent(mail)[-1]["json"]["text"]
    E.save_settings(users.get_user(u["id"]), False, "now", 8, ["signal"], None, None)
    assert E.send_test(users.get_user(u["id"]), now=T + 6) == 0


def test_the_test_button_route_sends_the_email(mail, monkeypatch):
    cl, u = web_person("t@x.com")
    E.set_address(u, "me@mail.example", now=T)
    E.confirm(E.get(u["id"])["token"], now=T + 1)
    n = len(sent(mail))
    r = cl.post("/api/test-alert", json={}).get_json()
    assert r["email"] == 1 and len(sent(mail)) == n + 1


# ---------------------------------------------------------------- the edges of every limit
def test_address_length_edges():
    assert E.clean_address("a" * 64 + "@b.co") == "a" * 64 + "@b.co" and E.clean_address("a" * 65 + "@b.co") == ""
    make = lambda n: "a@" + ".".join(["x" * 63] * 3 + ["y" * n, "co"])
    assert len(make(57)) == 254 and E.clean_address(make(57)) == make(57)
    assert len(make(58)) == 255 and E.clean_address(make(58)) == ""
    assert E.clean_address("a@" + "x" * 63 + ".co") != "" and E.clean_address("a@" + "x" * 64 + ".co") == ""


def test_resend_and_address_cooldown_edges(mail):
    u = person()
    E.set_address(u, "me@mail.example", now=T)
    with pytest.raises(ValueError):
        E.resend(u, now=T + E.RESEND_SECONDS - 1)
    with pytest.raises(ValueError):
        E.resend(u, now=T + E.ADDRESS_COOLDOWN - 1)                    # the address cooldown still holds
    E.resend(u, now=T + E.ADDRESS_COOLDOWN)                            # exactly an hour later it works
    v = confirmed("v@x.com", "v@mail.example")
    with pytest.raises(ValueError):
        E.set_address(v, "w@mail.example", now=T + E.RESEND_SECONDS - 1)
    E.set_address(v, "w@mail.example", now=T + E.RESEND_SECONDS)


def test_the_resend_wait_is_exactly_one_minute(mail):
    u = person("r@x.com")
    E.set_address(u, "one@mail.example", now=T)
    other = person("o@x.com")
    E.set_address(other, "zzz@mail.example", now=T - E.ADDRESS_COOLDOWN * 2)                       # so only the person's own wait matters below
    dbq.run(lambda c: c.execute("DELETE FROM email_conf"))                                       # forget the address cooldown
    with pytest.raises(ValueError):
        E.resend(u, now=T + E.RESEND_SECONDS - 1)
    E.resend(u, now=T + E.RESEND_SECONDS)


def test_not_me_link_expiry_edge():
    u = person()
    E.set_address(u, "me@mail.example", now=T)
    tok = E.get(u["id"])["token"]
    assert E.not_me(tok, now=T + E.TOKEN_HOURS * 3600 + 1) is False
    assert E.peek(tok, now=T + E.TOKEN_HOURS * 3600 + 1) == "" and E.peek(tok, now=T + E.TOKEN_HOURS * 3600) == "me@mail.example"
    assert E.not_me(tok, now=T + E.TOKEN_HOURS * 3600) is True


def test_smtp_code_edges(monkeypatch):
    smtp_setup(monkeypatch)
    for code, want in ((499, "retry"), (500, "bad"), (550, "bad"), (599, "bad"), (600, "retry"), (503, "retry"), (521, "retry")):
        FakeSMTP.fail = smtplib.SMTPResponseException(code, b"x")
        assert E.send_raw("a@b.co", "s", "t", None, {}) == want, code
    FakeSMTP.fail = None


def test_http_code_edges(mail):
    for code, want in ((199, "bad"), (299, "ok"), (300, "bad"), (301, "bad")):
        mail.code = lambda url, c=code: c
        assert E.send_raw("a@b.co", "s", "t", None, {}) == want, code


def test_a_test_email_needs_the_plan_and_the_setup(mail, monkeypatch):
    u = confirmed()
    assert E.send_test(u, now=T + 5) == 1 and E.sent_today(u["id"], T + 5) == 1 and E.sent_today(u["id"], T + 5 + 86400) == 0
    users.set_plan(u["id"], "free")
    assert E.send_test(users.get_user(u["id"]), now=T + 6) == 0
    users.set_plan(u["id"], "max")
    monkeypatch.setattr(config, "EMAIL_PROVIDER", "")
    assert E.send_test(users.get_user(u["id"]), now=T + 7) == 0


def test_a_summary_with_exactly_the_shown_count_has_no_more_line(mail):
    u = daily()
    for i in range(3):
        E.deliver(u, MSG, "news", now=T - 50 + i)
    E.summary_tick(T)
    assert " more" not in sent(mail)[-1]["json"]["text"]
    v = daily("v@x.com")
    for i in range(E.SUMMARY_SHOW):
        E.deliver(v, MSG, "news", now=T - 5000 + i)
    E.summary_tick(T)
    assert "... and" not in sent(mail)[-1]["json"]["text"]                                       # exactly 200: nothing more to say
