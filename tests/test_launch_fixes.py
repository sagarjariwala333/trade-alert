"""The fixes from the pre-launch audit: ending the subscription when an account is deleted, logging out everywhere, admin remove/block,
download my data, the on/off switches for outside data, the saved text of what people accepted, the owner's reset-password tool."""
import json
import sys
import time

import pytest
from fakes import FakeNet, Resp
import dbq
from app.models import Base
from app import billing, config, email_alerts, legal, mock_trade as M, news, plans, runner as RN, users, web
from test_live import db, FR      # noqa: F401  (db is the autouse fixture)
from test_billing import Stripe, completed, NOW, stripe_config      # noqa: F401  (stripe_config: the autouse settings)

PW = "password1"


def make_app(pay=None):
    return web.create_app(FR(), FakeNet(), FakeNet(), pay or Stripe())


def signup(app, email, plan="max"):
    cl = app.test_client()
    assert cl.post("/api/signup", json={"email": email, "password": PW, "accept": True}).status_code == 200
    users.set_plan(users.user_by_email(email)["id"], plan)
    return cl


def login(app, email, password=PW):
    cl = app.test_client()
    r = cl.post("/api/login", json={"email": email, "password": password})
    return cl, r


def subscribe(email, sub="sub_1"):
    u = users.user_by_email(email)
    billing.handle(completed(u, "max", sub=sub), NOW)
    assert billing.get(u["id"])["status"] in billing.ACTIVE
    return u


# ---------------------------------------------------------------- the subscription ends with the account
def test_deleting_the_account_ends_the_subscription_first():
    pay = Stripe()
    app = make_app(pay)
    cl = signup(app, "d@x.com")
    subscribe("d@x.com")
    assert cl.post("/api/account/delete", json={"password": PW}).status_code == 200
    ends = [c for c in pay.calls if c.get("method") == "DELETE"]
    assert len(ends) == 1 and ends[0]["url"] == "https://api.stripe.com/v1/subscriptions/sub_1" and ends[0]["auth"] == ("sk_test_x", "")
    assert users.user_by_email("d@x.com") is None


@pytest.mark.parametrize("code", [500, 402, 403, 429])
def test_if_stripe_refuses_the_account_stays_and_says_why(code):
    pay = Stripe(code=code)
    app = make_app(pay)
    cl = signup(app, "d@x.com")
    subscribe("d@x.com")
    r = cl.post("/api/account/delete", json={"password": PW})
    assert r.status_code == 400 and "subscription" in r.get_json()["error"] and "not deleted" in r.get_json()["error"]
    assert users.user_by_email("d@x.com") is not None and billing.get(users.user_by_email("d@x.com")["id"])["status"] == "active"
    assert cl.get("/api/me").status_code == 200


def test_if_stripe_cannot_be_reached_the_account_stays():
    class Down(Stripe):
        def delete(self, *a, **k):
            raise OSError("down")
    app = make_app(Down())
    cl = signup(app, "d@x.com")
    subscribe("d@x.com")
    assert cl.post("/api/account/delete", json={"password": PW}).status_code == 400
    assert users.user_by_email("d@x.com") is not None


def test_stripe_not_knowing_the_subscription_any_more_lets_the_delete_through():
    app = make_app(Stripe(code=404))
    cl = signup(app, "d@x.com")
    subscribe("d@x.com")
    assert cl.post("/api/account/delete", json={"password": PW}).status_code == 200


def test_after_ending_the_subscription_the_row_says_cancelled():
    pay = Stripe()
    make_app(pay)
    signup(make_app(pay), "d@x.com")
    u = subscribe("d@x.com")
    assert billing.cancel_for_delete(u["id"], pay) is True
    assert billing.get(u["id"])["status"] == "canceled"
    assert billing.cancel_for_delete(u["id"], pay) is False          # nothing more to end


def test_nothing_is_sent_to_stripe_without_a_paid_subscription_or_a_right_password(monkeypatch):
    pay = Stripe()
    app = make_app(pay)
    cl = signup(app, "d@x.com")
    subscribe("d@x.com")
    assert cl.post("/api/account/delete", json={"password": "wrong-pass"}).status_code == 400      # wrong password: Stripe not touched
    assert not [c for c in pay.calls if c.get("method") == "DELETE"]
    cl2 = signup(app, "e@x.com")                                                                      # no subscription at all
    assert cl2.post("/api/account/delete", json={"password": PW}).status_code == 200
    u = users.user_by_email("d@x.com")
    billing._save(u["id"], status="canceled")                                                        # already cancelled
    assert cl.post("/api/account/delete", json={"password": PW}).status_code == 200
    assert not [c for c in pay.calls if c.get("method") == "DELETE"]
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "")                                              # payments off
    cl3 = signup(app, "f@x.com")
    assert cl3.post("/api/account/delete", json={"password": PW}).status_code == 200


# ---------------------------------------------------------------- the headers
def test_hsts_is_sent_over_https_only(monkeypatch):
    monkeypatch.setattr(config, "COOKIE_SECURE", True)
    app = make_app()
    assert "max-age=31536000" in app.test_client().get("/terms").headers["Strict-Transport-Security"]
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    assert "Strict-Transport-Security" not in app.test_client().get("/terms").headers


# ---------------------------------------------------------------- logged out everywhere
def test_changing_the_password_logs_the_other_devices_out_but_not_this_one():
    app = make_app()
    a = signup(app, "p@x.com")
    b, r = login(app, "p@x.com")
    assert r.status_code == 200 and b.get("/api/me").status_code == 200
    assert a.post("/api/password", json={"old": PW, "new": "newpassword2"}).status_code == 200
    assert a.get("/api/me").status_code == 200                       # the device that changed it stays in
    assert b.get("/api/me").status_code == 401                       # the other one is out
    assert login(app, "p@x.com")[1].status_code == 401              # the old password no longer works
    c, r = login(app, "p@x.com", "newpassword2")
    assert r.status_code == 200 and c.get("/api/me").status_code == 200 and a.get("/api/me").status_code == 200


def test_a_cookie_made_before_the_session_number_existed_still_works():
    app = make_app()
    cl = signup(app, "p@x.com")
    with cl.session_transaction() as s:
        s.pop("sv", None)
    assert cl.get("/api/me").status_code == 200


# ---------------------------------------------------------------- the admin: stop sharing, block
@pytest.fixture
def admin_app(monkeypatch):
    monkeypatch.setattr(config, "ADMIN_EMAILS", ["boss@x.com"])
    app = make_app()
    boss = signup(app, "boss@x.com")
    return app, boss


def share_a_slot(app, email):
    cl = signup(app, email)
    u = users.user_by_email(email)
    users.save_prefs(u["id"], ["BTCUSDT"], ["1h"], False, False)
    u = users.user_by_email(email)
    M.accept(u)
    M.create(u, 1, "mine", "BTCUSDT", "1h", {"kind": "signal"}, {}, 1000.0)
    M.update(u, 1, {"share": True, "show_results": True})
    return cl, u


def test_the_admin_stops_a_set_up_being_shared(admin_app):
    app, boss = admin_app
    cl, u = share_a_slot(app, "s@x.com")
    sid = M.state(u)["slots"][0]["id"]
    M.accept(users.user_by_email("boss@x.com"))
    assert any(x["id"] == sid for x in M.shared_list(users.user_by_email("boss@x.com")))
    assert cl.post("/api/admin/mock/unshare", json={"id": sid}).status_code == 403            # not the admin
    assert boss.post("/api/admin/mock/unshare", json={"id": sid}).status_code == 200
    one = M.state(users.user_by_email("s@x.com"))["slots"][0]
    assert one["share"] is False and one["show_results"] is False
    assert not M.shared_list(users.user_by_email("boss@x.com"))
    assert boss.post("/api/admin/mock/unshare", json={"id": 9999}).status_code == 400
    assert boss.post("/api/admin/mock/unshare", json={"id": True}).status_code == 400
    assert boss.post("/api/admin/mock/unshare", json={}).status_code == 400


def test_the_admin_blocks_and_unblocks_a_person(admin_app):
    app, boss = admin_app
    cl, u = share_a_slot(app, "s@x.com")
    other, r = login(app, "s@x.com")
    assert cl.post("/api/admin/block", json={"user_id": u["id"], "blocked": True}).status_code == 403
    assert boss.post("/api/admin/block", json={"user_id": u["id"], "blocked": True}).status_code == 200
    assert cl.get("/api/me").status_code == 401 and other.get("/api/me").status_code == 401        # out on every device
    assert login(app, "s@x.com")[1].status_code == 401                                          # cannot log in
    one = M.state(users.user_by_email("s@x.com"))["slots"][0]
    assert one["active"] is False and one["share"] is False and one["show_results"] is False
    ov = boss.get("/api/admin/mock").get_json()
    assert [s["blocked"] for s in ov["slots"] if s["email"] == "s@x.com"] == [True]
    assert boss.post("/api/admin/block", json={"user_id": u["id"], "blocked": False}).status_code == 200
    c2, r = login(app, "s@x.com")
    assert r.status_code == 200 and c2.get("/api/me").status_code == 200
    assert M.state(users.user_by_email("s@x.com"))["slots"][0]["active"] is False               # stays paused; the person turns it on


def test_the_admin_cannot_block_an_admin_or_nobody(admin_app, monkeypatch):
    app, boss = admin_app
    monkeypatch.setattr(config, "ADMIN_EMAILS", ["boss@x.com", "two@x.com"])
    signup(app, "two@x.com")
    bid, tid = users.user_by_email("boss@x.com")["id"], users.user_by_email("two@x.com")["id"]
    for uid in (bid, tid, 9999, True, None, "1"):
        assert boss.post("/api/admin/block", json={"user_id": uid, "blocked": True}).status_code == 400
    assert not users.is_blocked(bid) and not users.is_blocked(tid)


def test_the_admin_view_carries_what_the_buttons_need(admin_app):
    app, boss = admin_app
    share_a_slot(app, "s@x.com")
    ov = boss.get("/api/admin/mock").get_json()
    row = ov["slots"][0]
    assert row["user_id"] == users.user_by_email("s@x.com")["id"] and row["blocked"] is False and row["is_admin"] is False and row["share"] is True


def test_the_admin_buttons_are_rate_limited(admin_app):
    app, boss = admin_app
    codes = [boss.post("/api/admin/mock/unshare", json={"id": 9999}).status_code for _ in range(32)]
    assert codes[:30] == [400] * 30 and codes[30] == 429


# ---------------------------------------------------------------- download my data
def test_a_person_downloads_their_own_data_and_nobody_else_s():
    app = make_app()
    cl = signup(app, "m@x.com")
    other = signup(app, "o@x.com")
    for who in ("m@x.com", "o@x.com"):
        u = users.user_by_email(who)
        users.save_prefs(u["id"], ["BTCUSDT"], ["1h"], False, False)
        M.accept(users.user_by_email(who))
        M.create(users.user_by_email(who), 1, "slot" + who[0], "BTCUSDT", "1h", {"kind": "signal"}, {}, 1000.0)
    mine = users.user_by_email("m@x.com")
    users.save_push(mine["id"], "https://push.example/endpoint-secret", "KEY-P256DH", "AUTH-SECRET") if hasattr(users, "save_push") else None
    r = cl.post("/api/account/export", json={"password": PW})
    assert r.status_code == 200 and "attachment" in r.headers["Content-Disposition"]
    j = json.loads(r.data)
    assert j["data"]["users"][0]["email"] == "m@x.com"
    assert [x["name"] for x in j["data"]["mock_slots"]] == ["slotm"]
    text = r.data.decode()
    assert "o@x.com" not in text and "sloto" not in text
    assert "pbkdf2" not in text and "scrypt" not in text and '"pw"' not in text            # no password hash
    assert "endpoint-secret" not in text and "KEY-P256DH" not in text and "AUTH-SECRET" not in text
    assert "acks" in j["data"] and j["data"]["acks"][0]["kind"]


def test_the_export_needs_the_password_and_is_limited():
    app = make_app()
    cl = signup(app, "m@x.com")
    assert cl.post("/api/account/export", json={"password": "nope-nope"}).status_code == 400
    assert cl.post("/api/account/export", json={}).status_code == 400
    assert app.test_client().post("/api/account/export", json={"password": PW}).status_code == 401
    codes = [cl.post("/api/account/export", json={"password": PW}).status_code for _ in range(6)]
    assert codes[:5] == [200] * 5 and codes[5] == 429


def test_export_leaves_out_every_secret_column():
    cols = set()
    for t in Base.metadata.tables.values():
        for c in t.columns:
            if c.name in ("pw", "token", "auth", "p256dh", "endpoint"):
                cols.add((t.name, c.name))
    assert ("users", "pw") in cols and ("push_subs", "auth") in cols and ("tg_links", "token") in cols       # they exist, so leaving them out matters
    app = make_app()
    cl = signup(app, "m@x.com")
    u = users.user_by_email("m@x.com")
    dbq.run(lambda c: c.execute("INSERT INTO push_subs(user_id,endpoint,p256dh,auth,created) VALUES(?,?,?,?,?)", (u["id"], "https://e.example/x", "PKEY", "AKEY", 1)))
    dbq.run(lambda c: c.execute("INSERT INTO tg_links(token,user_id,created) VALUES(?,?,?)", ("TGTOKEN", u["id"], 1)))
    out = users.export_data(u["id"])
    flat = json.dumps(out, default=str)
    assert "PKEY" not in flat and "AKEY" not in flat and "TGTOKEN" not in flat and "https://e.example/x" not in flat
    assert out["push_subs"][0]["created"] == 1 and "endpoint" not in out["push_subs"][0]


# ---------------------------------------------------------------- the on/off switches for outside data
def test_the_switches_turn_the_tabs_off_for_everyone(monkeypatch):
    app = make_app()
    cl = signup(app, "m@x.com")
    me = cl.get("/api/me").get_json()["plan"]
    assert me["news"] and me["calendar"] and me["whales"]
    assert cl.get("/api/news").status_code == 200 and cl.get("/api/calendar").status_code == 200 and cl.get("/api/whales").status_code == 200
    monkeypatch.setattr(config, "NEWS_ON", False)
    monkeypatch.setattr(config, "CALENDAR_ON", False)
    monkeypatch.setattr(config, "WHALES_ON", False)
    me = cl.get("/api/me").get_json()["plan"]
    assert not me["news"] and not me["calendar"] and not me["whales"]
    for path in ("/api/news", "/api/calendar", "/api/whales"):
        assert cl.get(path).status_code == 403
    assert plans.of(users.user_by_email("m@x.com"))["news"] is False
    assert plans.PLANS["max"]["news"]                 # the plan itself is untouched; only the answer is switched
    assert plans.of(users.user_by_email("m@x.com")).get("backtest")      # other things stay


def test_the_switches_stop_the_fetching_too(monkeypatch):
    calls = []
    rn = RN.Runner.__new__(RN.Runner)
    rn.session = None
    rn._cal_fetch_at = 0.0
    monkeypatch.setattr(RN.news, "fetch_feed", lambda *a, **k: calls.append("feed") or [])
    monkeypatch.setattr(RN.econ, "fetch", lambda *a, **k: calls.append("cal") or [])
    monkeypatch.setattr(RN.whales, "symbols_for", lambda *a, **k: calls.append("whale") or set())
    monkeypatch.setattr(config, "NEWS_ON", False)
    monkeypatch.setattr(config, "CALENDAR_ON", False)
    monkeypatch.setattr(config, "WHALES_ON", False)
    assert rn.news_tick(1000.0) == [] and rn.calendar_tick(1000.0) == [] and rn.whale_tick(1000.0) == []
    stored = []
    monkeypatch.setattr(RN.whales, "add_event", lambda w: stored.append(w) or True)
    monkeypatch.setattr(RN.notify, "whale_dispatch", lambda *a, **k: None)
    big = {"symbol": "BTCUSDT", "side": "long", "usd": 5_000_000, "price": 70000.0, "ts": 1000.0}
    rn.on_liquidation(big)
    assert calls == [] and stored == []               # switched off: not even kept
    monkeypatch.setattr(config, "WHALES_ON", True)
    rn.on_liquidation(big)
    assert len(stored) == 1
    monkeypatch.setattr(config, "WHALES_ON", False)
    monkeypatch.setattr(config, "NEWS_ON", True)
    monkeypatch.setattr(config, "CALENDAR_ON", True)
    rn.news_tick(10_000.0)
    rn.calendar_tick(10_000.0)
    assert "feed" in calls and "cal" in calls


# ---------------------------------------------------------------- the text people accepted is kept
def test_every_acceptance_keeps_the_fingerprint_of_the_text_and_the_text_is_archived():
    app = make_app()
    signup(app, "a@x.com")
    u = users.user_by_email("a@x.com")
    users.record_ack(u["id"], "gate")
    rows = dbq.run(lambda c: c.execute("SELECT hash FROM acks WHERE user_id=?", (u["id"],)).fetchall())
    assert rows and all(r[0] == legal.current_hash() and len(r[0]) == 64 for r in rows)
    kept = dbq.run(lambda c: c.execute("SELECT version,text FROM terms_text WHERE hash=?", (legal.current_hash(),)).fetchone())
    assert kept and "Notice and privacy" in kept[1] and "Mock Trade is pretend" in kept[1] and "I understand" in kept[1]
    users.set_plan(u["id"], "max")
    M.accept(users.user_by_email("a@x.com"))
    assert dbq.run(lambda c: c.execute("SELECT hash FROM mock_ack WHERE user_id=?", (u["id"],)).fetchone())[0] == legal.current_hash()


def test_the_fingerprint_changes_when_any_accepted_text_changes(monkeypatch):
    before = legal.current_hash()
    monkeypatch.setattr(config, "OPERATOR_NAME", "Some Company Pte Ltd")
    assert legal.current_hash() != before
    monkeypatch.setattr(config, "OPERATOR_NAME", "")
    assert legal.current_hash() == before
    monkeypatch.setattr(config, "MOCK_TERMS_VERSION", "2")
    assert legal.current_hash() != before


def test_archiving_twice_keeps_one_copy_and_never_raises(monkeypatch):
    h = legal.archive(100)
    assert legal.archive(200) == h
    assert dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM terms_text WHERE hash=?", (h,)).fetchone()[0]) == 1
    monkeypatch.setattr(legal, "bundle", lambda: (_ for _ in ()).throw(OSError("disk")))
    assert legal.archive() == ""


def test_the_records_are_deleted_with_the_account_but_not_the_archive():
    app = make_app()
    cl = signup(app, "a@x.com")
    u = users.user_by_email("a@x.com")
    users.record_ack(u["id"], "gate")
    assert cl.post("/api/account/delete", json={"password": PW}).status_code == 200
    assert dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM acks WHERE user_id=?", (u["id"],)).fetchone()[0]) == 0
    assert dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM terms_text").fetchone()[0]) >= 1


# ---------------------------------------------------------------- the notice page and the email footer
def test_the_notice_page_has_the_operator_the_age_and_no_loose_placeholders(monkeypatch):
    app = make_app()
    page = app.test_client().get("/terms").get_data(as_text=True)
    assert "{{" not in page and "Run by:" not in page and "18 years or older" in page
    for part in ("Who handles your data", "Your choices and rights", "Download my data", "Paid plans", "responsible", "Anthropic", "Stripe", "Telegram", "stop list"):
        assert part in page
    monkeypatch.setattr(config, "OPERATOR_NAME", "Acme <b>Pte</b> Ltd")
    monkeypatch.setattr(config, "OPERATOR_ADDRESS", "1 Road, Singapore")
    page = app.test_client().get("/terms").get_data(as_text=True)
    assert "Run by: Acme &lt;b&gt;Pte&lt;/b&gt; Ltd, 1 Road, Singapore" in page and "<b>Pte" not in page


def test_the_email_footer_names_the_sender_when_known(monkeypatch):
    s = {"unsub": "a" * 32}
    foot, _ = email_alerts._footer("en", s)
    monkeypatch.setattr(config, "OPERATOR_NAME", "Acme Pte Ltd")
    monkeypatch.setattr(config, "OPERATOR_ADDRESS", "1 Road, Singapore")
    foot2, _ = email_alerts._footer("en", s)
    assert foot2 == foot + " Acme Pte Ltd, 1 Road, Singapore"


def test_the_signup_and_gate_screens_say_18_and_the_agreed_text_is_unchanged():
    from app import i18n
    assert "18" in i18n.t("en", "auth.adult")
    js = open("app/static/app.js", encoding="utf-8").read()
    assert js.count("th('auth.adult')") == 2


# ---------------------------------------------------------------- the owner's reset-password tool
def test_the_reset_tool_sets_a_new_password_and_logs_everyone_out(capsys):
    sys.path.insert(0, "tools")
    import reset_password as T
    app = make_app()
    cl = signup(app, "f@x.com")
    answers = iter(["brand-new-pass", "brand-new-pass"])
    assert T.main(["x", "f@x.com"], ask=lambda _: next(answers)) == 0
    assert cl.get("/api/me").status_code == 401
    assert login(app, "f@x.com")[1].status_code == 401
    assert login(app, "f@x.com", "brand-new-pass")[1].status_code == 200


def test_the_reset_tool_refuses_in_the_right_cases(capsys):
    sys.path.insert(0, "tools")
    import reset_password as T
    app = make_app()
    signup(app, "f@x.com")
    assert T.main(["x"], ask=lambda _: "x") == 2
    assert T.main(["x", "nobody@x.com"], ask=lambda _: "brand-new-pass") == 1
    seq = iter(["brand-new-pass", "different-pass"])
    assert T.main(["x", "f@x.com"], ask=lambda _: next(seq)) == 1
    assert login(app, "f@x.com")[1].status_code == 200                       # nothing changed
    assert T.main(["x", "f@x.com"], ask=lambda _: "short") == 1              # too short
    assert login(app, "f@x.com")[1].status_code == 200


# ---------------------------------------------------------------- the warning about an admin address nobody has signed up with
def test_start_up_warns_when_an_admin_address_has_no_account(monkeypatch, capsys):
    monkeypatch.setattr(config, "ADMIN_EMAILS", ["boss@x.com", "have@x.com"])
    users.create_user("have@x.com", PW, True)
    make_app()
    out = capsys.readouterr().out
    assert "boss@x.com is an admin address but has no account yet" in out and "have@x.com is an admin address" not in out
