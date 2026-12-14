"""The affiliate program: an ID for everyone, join and leave, sign-up with an ID, the admin's two percentages with dated promotions,
the bonus of each payment, and the notices when a person leaves. The app only records; it never moves money."""
import calendar
import time

import pytest

from app import affiliate as aff, billing, config, pricing, qr, users
from test_launch_fixes import make_app, signup, PW          # noqa: F401
from test_live import db                                    # noqa: F401  (autouse database)

BOSS = "boss@x.com"


def ts(y, m, d, hh=12):
    return calendar.timegm((y, m, d, hh, 0, 0))


def free_join(uid, now=None):
    """In the program with free access far into the future (so these tests are about the bonus, not about who may join)."""
    return aff.join(uid, now, granted_until=ts(2099, 1, 1), via="admin")


def person(email):
    return users.create_user(email, PW, True)


def pct(**k):
    return {"signup": k.get("signup", ""), "ongoing": k.get("ongoing", ""), "months": k.get("months", "")}


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr(config, "ADMIN_EMAILS", [BOSS])
    app = make_app()
    return app, signup(app, BOSS)


# ---------------------------------------------------------------- IDs
def test_every_person_gets_one_id_that_stays_and_is_unique():
    a, b = person("a@x.com"), person("b@x.com")
    ia, ib = aff.ref_id_of(a["id"]), aff.ref_id_of(b["id"])
    assert ia != ib and aff.ref_id_of(a["id"]) == ia
    assert len(ia) == 9 and ia.startswith("TA-") and not set(ia[3:]) & set("01OIL")


def test_old_accounts_without_an_id_are_given_one_at_start_up():
    a = person("a@x.com")
    assert aff.assign_missing() == 1 and aff.assign_missing() == 0
    assert aff.ref_id_of(a["id"]).startswith("TA-")


def test_an_id_typed_in_any_style_is_found():
    a = person("a@x.com")
    c = aff.ref_id_of(a["id"])
    for t in (c, c.lower(), " " + c.replace("-", " ") + " ", c.replace("TA-", "ta")):
        assert aff.uid_of_code(t) == a["id"]
    assert aff.uid_of_code("TA-AAAAAA") is None and aff.uid_of_code("nonsense") is None and aff.uid_of_code("") is None


# ---------------------------------------------------------------- join and leave
def test_join_and_leave_are_recorded_and_can_repeat():
    a = person("a@x.com")
    assert not aff.is_member(a["id"]) and free_join(a["id"], 100) and aff.is_member(a["id"])
    assert free_join(a["id"], 101) is False                          # already in
    assert aff.leave(a["id"], 200) and not aff.is_member(a["id"]) and aff.leave(a["id"], 201) is False
    assert free_join(a["id"], 300) and aff.is_member(a["id"])
    assert [(e["kind"]) for e in reversed(aff.admin_view()["events"])] == ["join", "leave", "join"]


# ---------------------------------------------------------------- sign-up with an ID
def test_sign_up_with_an_active_id_records_who_brought_whom(world):
    app, _ = world
    host = person("host@x.com")
    free_join(host["id"])
    code = aff.ref_id_of(host["id"])
    c = app.test_client()
    assert c.post("/api/signup", json={"email": "new@x.com", "password": PW, "accept": True, "ref": code.lower()}).status_code == 200
    new = users.user_by_email("new@x.com")
    v = aff.member_view(host["id"], "http://x")
    assert v["count"] == 1 and v["referrals"][0]["who"] == "n***@x.com"
    me = c.get("/api/me").get_json()
    assert me["ref_id"].startswith("TA-") and me["ref_id"] != code
    assert aff.member_view(new["id"], "http://x")["referred_by"]["code"] == code


def test_a_wrong_or_inactive_id_stops_the_sign_up_with_a_clear_message(world):
    app, _ = world
    host = person("host@x.com")                                       # has an ID but is not in the program
    for bad in ("TA-ZZZZZZ", aff.ref_id_of(host["id"]), "rubbish"):
        r = app.test_client().post("/api/signup", json={"email": "n@x.com", "password": PW, "accept": True, "ref": bad})
        assert r.status_code == 400 and "referral ID" in r.get_json()["error"]
    assert users.user_by_email("n@x.com") is None


def test_no_id_is_fine(world):
    app, _ = world
    assert app.test_client().post("/api/signup", json={"email": "n@x.com", "password": PW, "accept": True, "ref": ""}).status_code == 200


# ---------------------------------------------------------------- rules and bonus
def setup_pair(signup_day=None):
    host, kid = person("host@x.com"), person("kid@x.com")
    free_join(host["id"], ts(2026, 1, 1))
    aff.attach(kid["id"], host["id"], aff.ref_id_of(host["id"]), signup_day or ts(2026, 1, 5))
    return host, kid


def test_two_columns_new_sign_up_then_ongoing():
    aff.set_default("o", pct(signup="30", ongoing="10"))
    host, kid = setup_pair()
    aff.record_payment("o", {"who": "kid@x.com", "amount": "20", "date": "2026-01-06"})
    aff.record_payment("o", {"who": "kid@x.com", "amount": "20", "date": "2026-02-06"})
    p = {x["kind"]: x for x in aff.admin_view()["payments"]}
    assert (p["signup"]["pct"], p["signup"]["commission"]) == (30.0, 600) and (p["ongoing"]["pct"], p["ongoing"]["commission"]) == (10.0, 200)
    assert aff.owed_cents(host["id"]) == 800 and aff.paid_cents(host["id"]) == 0


def test_a_promotion_sets_the_new_sign_up_share_on_the_sign_up_day_and_ongoing_on_the_payment_day():
    aff.set_default("o", pct(signup="30", ongoing="10"))
    aff.add_promo("o", {"name": "New year", "start": "2026-01-01", "end": "2026-01-31", "signup": "50", "ongoing": "20"})
    host, kid = setup_pair(ts(2026, 1, 20))                          # signed up inside the promotion
    aff.record_payment("o", {"who": "kid@x.com", "amount": "100", "date": "2026-02-03"})      # first payment AFTER the promotion
    aff.record_payment("o", {"who": "kid@x.com", "amount": "100", "date": "2026-02-20"})      # ongoing, promotion over
    aff.record_payment("o", {"who": "kid@x.com", "amount": "100", "date": "2026-01-25"})      # ongoing, inside the promotion
    got = sorted(aff.admin_view()["payments"], key=lambda x: x["id"])
    assert [x["pct"] for x in got] == [50.0, 10.0, 20.0] and [x["commission"] for x in got] == [5000, 1000, 2000]


def test_a_promotion_with_one_column_leaves_the_other_to_the_default():
    aff.set_default("o", pct(signup="30", ongoing="10"))
    aff.add_promo("o", {"name": "x", "start": "2026-01-01", "end": "2026-01-31", "signup": "50"})
    r = aff.rates_for(1, ts(2026, 1, 10))
    assert (r["signup_bp"], r["ongoing_bp"]) == (5000, 1000)
    assert aff.rates_for(1, ts(2026, 3, 1))["signup_bp"] == 3000


def test_an_own_deal_beats_a_promotion_and_the_default():
    aff.set_default("o", pct(signup="30", ongoing="10"))
    host, kid = setup_pair()
    aff.set_override("o", dict(pct(signup="70", ongoing="40", months="2"), who=aff.ref_id_of(host["id"])))
    assert aff.rates_for(host["id"], ts(2026, 6, 1))["ongoing_bp"] == 4000
    aff.set_override("o", dict(pct(), who="host@x.com"))             # all blank = removed
    assert aff.rates_for(host["id"], ts(2026, 6, 1))["ongoing_bp"] == 1000


def test_the_ongoing_share_stops_after_the_number_of_payments_set():
    aff.set_default("o", pct(signup="30", ongoing="10", months="2"))
    host, kid = setup_pair()
    for d in ("2026-01-06", "2026-02-06", "2026-03-06", "2026-04-06", "2026-05-06"):
        aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": d})
    st = [x["status"] for x in sorted(aff.admin_view()["payments"], key=lambda x: x["id"])]
    assert st == ["owed", "owed", "owed", "none", "none"]            # the sign-up one + 2 ongoing earn; the rest do not


def test_blank_percentages_mean_no_bonus_yet_and_can_be_worked_out_later():
    host, kid = setup_pair()
    aff.record_payment("o", {"who": "kid@x.com", "amount": "20", "date": "2026-01-06"})
    assert aff.admin_view()["payments"][0]["status"] == "norate" and aff.owed_cents(host["id"]) == 0
    aff.set_default("o", pct(signup="25", ongoing="10"))
    aff.set_default("o", pct(signup="25", ongoing="10"))
    # the sign-up share was blank on the sign-up day, so today's rule is used: nothing is lost because the admin filled it in late
    assert aff.recalc("o") == 1
    p = aff.admin_view()["payments"][0]
    assert (p["status"], p["pct"], p["commission"]) == ("owed", 25.0, 500) and aff.owed_cents(host["id"]) == 500


def test_a_payment_of_a_person_nobody_referred_is_refused():
    person("alone@x.com")
    with pytest.raises(ValueError, match="not referred"):
        aff.record_payment("o", {"who": "alone@x.com", "amount": "5"})


@pytest.mark.parametrize("bad", [dict(signup="101"), dict(signup="-1"), dict(signup="abc"), dict(months="0"), dict(months="1.5"), dict(ongoing="5", months="x")])
def test_wrong_numbers_are_refused(bad):
    with pytest.raises(ValueError):
        aff.set_default("o", pct(**bad))


def test_wrong_promotion_dates_are_refused():
    with pytest.raises(ValueError, match="before"):
        aff.add_promo("o", {"start": "2026-02-01", "end": "2026-01-01", "signup": "5"})
    with pytest.raises(ValueError, match="date"):
        aff.add_promo("o", {"start": "soon", "end": "2026-01-01", "signup": "5"})
    with pytest.raises(ValueError, match="at least one"):
        aff.add_promo("o", {"start": "2026-01-01", "end": "2026-01-02"})


def test_marking_paid_moves_the_money_from_owed_to_paid_once():
    aff.set_default("o", pct(signup="50"))
    host, kid = setup_pair()
    pid = aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-01-06"})[0]
    aff.mark_paid("o", pid)
    assert (aff.owed_cents(host["id"]), aff.paid_cents(host["id"])) == (0, 500)
    with pytest.raises(ValueError):
        aff.mark_paid("o", pid)


# ---------------------------------------------------------------- leaving
def test_after_a_leave_no_new_bonus_but_what_was_earned_stays_owed():
    aff.set_default("o", pct(signup="50", ongoing="20"))
    host, kid = setup_pair()
    aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-01-06"})
    aff.leave(host["id"], ts(2026, 2, 1))
    aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-02-06"})
    aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-01-20"})     # a payment from BEFORE the leave still counts
    pays = sorted(aff.admin_view()["payments"], key=lambda x: x["id"])
    assert [x["status"] for x in pays] == ["owed", "none", "owed"] and aff.owed_cents(host["id"]) == 500 + 200
    free_join(host["id"], ts(2026, 3, 1))                              # joins again: bonus runs again from that day
    aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-03-06"})
    assert aff.admin_view()["payments"][0]["status"] == "owed"


def confirm_mail(uid, address):
    """The person has a confirmed email address for alerts (the only address the program writes to)."""
    from app.models import UserEmail
    users._run(lambda s: s.add(UserEmail(user_id=uid, address=address, confirmed=1, enabled=1, unsub="u" + str(uid), created=1.0)))


def test_leaving_tells_the_person_and_everyone_they_brought(monkeypatch):
    sent = []
    from app import email_alerts
    monkeypatch.setattr(email_alerts, "send_raw", lambda to, sub, text, html, h, now=None: sent.append((to, sub, text)) or "ok")
    aff.set_default("o", pct(signup="50"))
    host, kid = setup_pair()
    confirm_mail(host["id"], "host@x.com")
    confirm_mail(kid["id"], "kid@x.com")
    aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-01-06"})
    aff.leave(host["id"], ts(2026, 2, 1))
    mine, theirs = aff.notices_of(host["id"]), aff.notices_of(kid["id"])
    assert [n["kind"] for n in mine] == ["aff_left_you"] and mine[0]["data"]["owed"] == "USD 5.00" and mine[0]["data"]["date"] == "01 Feb 2026 12:00 UTC"
    assert [n["kind"] for n in theirs] == ["aff_left_ref"]
    assert {s[0] for s in sent} == {"host@x.com", "kid@x.com"} and "continue as normal" in [s for s in sent if s[0] == "kid@x.com"][0][2]
    aff.dismiss(kid["id"], theirs[0]["id"])
    assert aff.notices_of(kid["id"]) == [] and len(aff.notices_of(host["id"])) == 1
    aff.dismiss(host["id"], theirs[0]["id"])                           # someone else's notice id changes nothing for me
    assert len(aff.notices_of(host["id"])) == 1


def test_email_that_is_not_set_up_never_breaks_a_leave():
    host, kid = setup_pair()
    assert aff.leave(host["id"]) and aff.notices_of(kid["id"])


# ---------------------------------------------------------------- web
def test_the_web_flow_for_a_person(world):
    app, _ = world
    c = signup(app, "p@x.com")
    v = c.get("/api/affiliate").get_json()
    assert v["active"] is False and v["ref_id"].startswith("TA-") and v["link"] == "" and v["can_join"] is False
    assert c.post("/api/affiliate/join", json={}).status_code == 400            # not paying: cannot join on their own
    assert c.get("/api/affiliate/qr.svg").status_code == 403
    billing._save(users.user_by_email("p@x.com")["id"], status="active", plan="max")
    v = c.post("/api/affiliate/join", json={}).get_json()
    assert v["active"] and v["link"].endswith("/?ref=" + v["ref_id"])
    r = c.get("/api/affiliate/qr.svg")
    assert r.status_code == 200 and r.mimetype == "image/svg+xml" and b"<svg" in r.data
    assert c.post("/api/affiliate/leave", json={}).get_json()["active"] is False
    assert any(n["kind"] == "aff_left_you" for n in c.get("/api/me").get_json()["notices"])
    nid = c.get("/api/me").get_json()["notices"][0]["id"]
    assert c.post("/api/notices/dismiss", json={"id": nid}).status_code == 200 and c.get("/api/me").get_json()["notices"] == []
    assert c.post("/api/notices/dismiss", json={"id": "x"}).status_code == 400
    assert app.test_client().get("/api/affiliate").status_code == 401


def test_the_admin_endpoints_are_for_the_admin_only(world):
    app, boss = world
    p = signup(app, "p@x.com")
    for method, url in (("get", "/api/admin/affiliate"), ("post", "/api/admin/affiliate/default"), ("post", "/api/admin/affiliate/payment")):
        assert getattr(p, method)(url, json={}).status_code == 403
        assert getattr(app.test_client(), method)(url, json={}).status_code == 401
    assert boss.post("/api/admin/affiliate/default", json=pct(signup="40", ongoing="15")).get_json()["default"]["signup_bp"] == 4000
    r = boss.post("/api/admin/affiliate/promo", json={"name": "Jan", "start": "2026-01-01", "end": "2026-01-31", "signup": "50", "ongoing": "20"}).get_json()
    assert r["promos"][0]["signup_bp"] == 5000
    assert boss.post("/api/admin/affiliate/promo", json={"start": "x", "end": "y"}).status_code == 400
    assert boss.post("/api/admin/affiliate/promo/delete", json={"id": r["promos"][0]["id"]}).get_json()["promos"] == []
    assert boss.post("/api/admin/affiliate/payment", json={"who": "nobody@x.com", "amount": "5"}).status_code == 400


def test_the_admin_sees_members_referrals_payments_and_events(world):
    app, boss = world
    aff.set_default("o", pct(signup="50"))
    host, kid = setup_pair()
    boss.post("/api/admin/affiliate/payment", json={"who": "kid@x.com", "amount": "10", "date": "2026-01-06"})
    v = boss.get("/api/admin/affiliate").get_json()
    assert v["members"][0]["email"] == "host@x.com" and v["members"][0]["referrals"] == 1 and v["members"][0]["owed"] == 500
    assert v["referrals"][0]["referred"] == "kid@x.com" and v["payments"][0]["commission"] == 500 and v["events"][0]["kind"] == "join"
    assert v["log"] == [] or isinstance(v["log"], list)


# ---------------------------------------------------------------- the QR code
def test_the_qr_code_reads_back_as_the_same_text():
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    det = cv2.QRCodeDetector()
    for text in ("https://app.up.railway.app/?ref=TA-7K3Q9X", "x", "https://a-very-long-name.example.com/some/where/?ref=TA-ABCDEF" * 2, "é€"):
        g = qr.matrix(text)
        n = len(g)
        img = np.full(((n + 8) * 8, (n + 8) * 8), 255, np.uint8)
        for r in range(n):
            for c in range(n):
                if g[r][c]:
                    img[(r + 4) * 8:(r + 5) * 8, (c + 4) * 8:(c + 5) * 8] = 0
        assert det.detectAndDecode(img)[0] == text


def test_a_text_that_is_too_long_is_refused():
    with pytest.raises(ValueError):
        qr.matrix("a" * 300)


# ---------------------------------------------------------------- who may be an affiliate
def test_a_person_joins_on_their_own_only_when_paying():
    a = person("a@x.com")
    with pytest.raises(ValueError, match="paying"):
        aff.self_join(a["id"])
    for st in ("trialing", "canceled", "incomplete"):
        billing._save(a["id"], status=st)
        assert aff.can_join(a["id"])[0] is False
    for st in ("active", "past_due"):
        billing._save(a["id"], status=st)
        assert aff.can_join(a["id"])[0] is True
    assert aff.self_join(a["id"]) and aff.is_member(a["id"])


def test_the_admin_chooses_a_person_for_a_free_period_and_the_person_is_told(monkeypatch):
    a = person("a@x.com")
    v = aff.appoint("o", {"who": "a@x.com", "months": "12"}, ts(2026, 1, 15))
    m = v["members"][0]
    assert m["via"] == "admin" and m["active"] and m["free_until"] == ts(2027, 1, 15)
    assert [n["kind"] for n in aff.notices_of(a["id"])] == ["aff_chosen"] and aff.notices_of(a["id"])[0]["data"]["date"] == "15 Jan 2027"
    assert aff.is_member(a["id"])


def test_the_free_period_defaults_to_12_months_and_a_wrong_number_is_refused():
    a = person("a@x.com")
    now = ts(2026, 3, 31)
    assert aff.appoint("o", {"who": a["email"]}, now)["members"][0]["free_until"] == ts(2027, 3, 31)
    with pytest.raises(ValueError):
        aff.appoint("o", {"who": a["email"], "months": "0"}, now)
    with pytest.raises(ValueError, match="no such"):
        aff.appoint("o", {"who": "nobody@x.com"}, now)


def test_month_end_dates_do_not_overflow():
    assert aff.add_months(ts(2026, 1, 31), 1) == ts(2026, 2, 28) and aff.add_months(ts(2027, 12, 15), 2) == ts(2028, 2, 15)
    assert aff.add_months(ts(2028, 1, 31), 1) == ts(2028, 2, 29)


def test_when_the_free_period_ends_a_person_who_does_not_pay_drops_out_and_all_are_told():
    base, day = int(time.time()), 86400
    aff.set_default("o", pct(signup="50"))
    host, kid = person("host@x.com"), person("kid@x.com")
    aff.appoint("o", {"who": "host@x.com", "months": "1"}, base)
    until = aff.add_months(base, 1)
    aff.attach(kid["id"], host["id"], aff.ref_id_of(host["id"]), base + day)
    aff.record_payment("o", {"who": "kid@x.com", "amount": "10"}, base + 2 * day)
    assert aff.expire_lapsed(base + 10 * day) == 0                       # still inside the free month
    assert aff.expire_lapsed(until + 5 * day) == 1 and not aff.is_member(host["id"])
    kinds = [n["kind"] for n in aff.notices_of(host["id"])]
    assert "aff_lapsed" in kinds and [n["kind"] for n in aff.notices_of(kid["id"])] == ["aff_left_ref"]
    assert [n for n in aff.notices_of(host["id"]) if n["kind"] == "aff_lapsed"][0]["data"]["owed"] == "USD 5.00"
    assert aff.expire_lapsed(until + 9 * day) == 0                       # only once
    leave = [e for e in aff.admin_view()["events"] if e["kind"] == "leave"][0]
    assert leave["at"] == until                                          # dated at the END of the free period, not the day it was noticed


def test_a_person_who_pays_stays_after_the_free_period_and_drops_when_the_payments_stop():
    base, day = int(time.time()), 86400
    host = person("host@x.com")
    aff.appoint("o", {"who": "host@x.com", "months": "1"}, base)
    billing._save(host["id"], status="active")
    assert aff.expire_lapsed(base + 90 * day) == 0 and aff.is_member(host["id"])
    billing._save(host["id"], status="canceled")
    assert aff.expire_lapsed(base + 91 * day) == 1


def test_a_self_joined_person_drops_out_when_the_subscription_ends():
    a = person("a@x.com")
    billing._save(a["id"], status="active")
    aff.self_join(a["id"])
    assert aff.expire_lapsed() == 0
    billing._save(a["id"], status="canceled")
    assert aff.expire_lapsed() == 1 and not aff.is_member(a["id"])


def test_the_admin_can_take_a_person_out_and_everyone_is_told(world):
    app, boss = world
    host, kid = setup_pair()
    r = boss.post("/api/admin/affiliate/remove", json={"user_id": host["id"]})
    assert r.status_code == 200 and not aff.is_member(host["id"])
    assert aff.notices_of(kid["id"]) and boss.post("/api/admin/affiliate/remove", json={"user_id": host["id"]}).status_code == 400
    assert boss.post("/api/admin/affiliate/remove", json={"user_id": "x"}).status_code == 400


def test_the_web_appoint(world):
    app, boss = world
    person("a@x.com")
    r = boss.post("/api/admin/affiliate/appoint", json={"who": "a@x.com", "months": "6"})
    assert r.status_code == 200 and r.get_json()["members"][0]["via"] == "admin"
    p = signup(app, "p@x.com")
    assert p.post("/api/admin/affiliate/appoint", json={"who": "p@x.com"}).status_code == 403


def test_a_wrong_id_check_also_drops_lapsed_hosts():
    host = person("host@x.com")
    aff.appoint("o", {"who": "host@x.com", "months": "1"}, ts(2020, 1, 1))     # long over
    with pytest.raises(ValueError, match="not active"):
        aff.check_code(aff.ref_id_of(host["id"]))


# ---------------------------------------------------------------- prices and offers
def test_normal_prices_and_an_offer_for_a_number_of_months():
    pricing.set_list("o", {"basic": "50", "max": "100", "currency": "usd"})
    pricing.add_promo("o", {"plan": "max", "name": "Black Friday", "price": "20", "months": "24", "start": "2026-11-20", "end": "2026-12-05", "coupon": "BF24"})
    v = pricing.view(ts(2026, 11, 25))
    assert v["currency"] == "USD" and v["plans"]["max"]["list_cents"] == 10000
    o = v["plans"]["max"]["offer"]
    assert (o["price_cents"], o["months"], o["discount_pct"], o["ends"]) == (2000, 24, 80, "2026-12-05")
    assert v["plans"]["basic"]["offer"] is None
    assert pricing.view(ts(2026, 12, 6))["plans"]["max"]["offer"] is None and pricing.view(ts(2026, 11, 19))["plans"]["max"]["offer"] is None


def test_an_offer_must_be_lower_than_the_normal_price_and_have_dates():
    with pytest.raises(ValueError, match="normal price of this plan first"):
        pricing.add_promo("o", {"plan": "max", "price": "20", "months": "6", "start": "2026-01-01", "end": "2026-01-02"})
    pricing.set_list("o", {"basic": "50", "max": "100"})
    bad = [dict(price="100"), dict(price="120"), dict(price=""), dict(months="0"), dict(months="x"), dict(months="121"), dict(end="2025-01-01"),
           dict(start="soon"), dict(plan="free"), dict(coupon="a b;c")]
    for b in bad:
        d = dict(plan="max", price="20", months="6", start="2026-01-01", end="2026-01-31", coupon="")
        d.update(b)
        with pytest.raises(ValueError):
            pricing.add_promo("o", d)


def test_the_normal_price_cannot_go_below_a_running_offer():
    pricing.set_list("o", {"basic": "50", "max": "100"})
    pricing.add_promo("o", {"plan": "max", "price": "60", "months": "6", "start": "2026-01-01", "end": "2026-01-31"})
    with pytest.raises(ValueError, match="remove it first"):
        pricing.set_list("o", {"basic": "50", "max": "55"})


def test_with_payments_on_an_offer_without_a_stripe_coupon_is_not_shown(monkeypatch):
    pricing.set_list("o", {"basic": "50", "max": "100"})
    pricing.add_promo("o", {"plan": "max", "price": "20", "months": "6", "start": "2026-01-01", "end": "2026-12-31"})
    assert pricing.view(ts(2026, 6, 1))["plans"]["max"]["offer"] is not None            # payments off: shown (to look at it)
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_x")
    assert pricing.view(ts(2026, 6, 1))["plans"]["max"]["offer"] is None                # payments on, no coupon: not promised
    assert pricing.admin_view()["promos"][0]["shown"] is False


def test_the_price_is_locked_for_the_months_from_the_day_the_payment_goes_through():
    u = person("a@x.com")
    pricing.set_list("o", {"basic": "50", "max": "100"})
    pricing.add_promo("o", {"plan": "max", "name": "BF", "price": "20", "months": "24", "start": "2026-01-01", "end": "2026-12-31", "coupon": "BF"})
    o = pricing.offer_for("max", ts(2026, 6, 1))
    pricing.note_checkout(u["id"], "max", o)
    assert pricing.lock_of(u["id"], ts(2026, 6, 2)) is None                              # not paid yet: nothing locked
    pricing.confirm_lock(u["id"], "max", ts(2026, 6, 10))
    k = pricing.lock_of(u["id"], ts(2026, 7, 1))
    assert (k["price_cents"], k["list_cents"], k["until"]) == (2000, 10000, ts(2028, 6, 10))
    pricing.confirm_lock(u["id"], "max", ts(2027, 1, 1))                                  # the same event again changes nothing
    assert pricing.lock_of(u["id"], ts(2027, 1, 2))["until"] == ts(2028, 6, 10)
    assert pricing.lock_of(u["id"], ts(2028, 7, 1)) is None                               # after the months: the normal price
    pricing.clear_lock(u["id"])
    assert pricing.lock_of(u["id"], ts(2026, 7, 1)) is None


def test_a_wrong_plan_does_not_confirm_the_lock():
    u = person("a@x.com")
    pricing.set_list("o", {"basic": "50", "max": "100"})
    pricing.add_promo("o", {"plan": "max", "price": "20", "months": "6", "start": "2026-01-01", "end": "2026-12-31", "coupon": "BF"})
    pricing.note_checkout(u["id"], "max", pricing.offer_for("max", ts(2026, 6, 1)))
    pricing.confirm_lock(u["id"], "basic", ts(2026, 6, 10))
    assert pricing.lock_of(u["id"], ts(2026, 6, 11)) is None


def test_checkout_attaches_the_coupon_of_the_offer(monkeypatch):
    seen = {}

    class S:
        def post(self, url, data=None, headers=None, timeout=None, **k):
            seen.update(data or {})
            class R:
                status_code = 200
                def json(self): return {"url": "https://pay.example/x"}
            return R()
    u = person("a@x.com")
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_x")
    monkeypatch.setattr(config, "PUBLIC_URL", "https://app.example")
    pricing.set_list("o", {"basic": "50", "max": "100"})
    pricing.add_promo("o", {"plan": "max", "name": "BF", "price": "20", "months": "24", "start": "2020-01-01", "end": "2099-12-31", "coupon": "BF24"})
    billing.checkout(u, "max", session=S())
    assert seen["discounts[0][coupon]"] == "BF24" and seen["metadata[promo]"] == "1"
    seen.clear()
    pricing.del_promo("o", 1)
    billing.checkout(u, "max", session=S())
    assert not any(k.startswith("discounts") for k in seen)


def test_the_billing_status_carries_the_prices_and_the_lock():
    u = person("a@x.com")
    pricing.set_list("o", {"basic": "50", "max": "100"})
    s = billing.status(users.get_user(u["id"]))
    assert s["pricing"]["plans"]["max"]["list_cents"] == 10000 and s["lock"] is None


def test_the_admin_pricing_endpoints_are_for_the_admin_only(world):
    app, boss = world
    p = signup(app, "p@x.com")
    assert p.get("/api/admin/pricing").status_code == 403 and app.test_client().get("/api/admin/pricing").status_code == 401
    assert boss.post("/api/admin/pricing/list", json={"basic": "50", "max": "100", "currency": "USD"}).get_json()["list"]["max"] == 10000
    r = boss.post("/api/admin/pricing/promo", json={"plan": "max", "name": "BF", "price": "20", "months": "24", "start": "2026-11-20", "end": "2026-12-05", "coupon": "BF24"})
    assert r.status_code == 200 and r.get_json()["promos"][0]["months"] == 24
    assert boss.post("/api/admin/pricing/promo", json={"plan": "max", "price": "500", "months": "24", "start": "2026-11-20", "end": "2026-12-05"}).status_code == 400
    assert boss.post("/api/admin/pricing/promo/delete", json={"id": 1}).get_json()["promos"] == []
    assert boss.post("/api/admin/pricing/promo/delete", json={"id": 99}).status_code == 400


# ---------------------------------------------------------------- money rules: holding period, smallest payout, refunds
DAY = 86400


def paid_setup(sig="50", ong="20"):
    aff.set_default("o", pct(signup=sig, ongoing=ong))
    return setup_pair()


def test_by_default_there_is_no_holding_period_and_no_minimum():
    host, kid = paid_setup()
    pid = aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-01-06"})[0]
    assert aff.ready_cents(host["id"]) == 500
    aff.mark_paid("o", pid)
    assert aff.paid_cents(host["id"]) == 500


def test_a_bonus_cannot_be_paid_before_its_holding_period_is_over():
    host, kid = paid_setup()
    aff.set_money("o", {"hold": "30"})
    t = ts(2026, 1, 6)
    pid = aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-01-06"})[0]
    assert aff.owed_cents(host["id"]) == 500 and aff.ready_cents(host["id"], t + 29 * DAY) == 0 and aff.ready_cents(host["id"], t + 31 * DAY) == 500
    with pytest.raises(ValueError, match="holding period"):
        aff.mark_paid("o", pid, t + 10 * DAY)
    with pytest.raises(ValueError, match="nothing is ready"):
        aff.payout("o", host["id"], t + 10 * DAY)
    aff.mark_paid("o", pid, t + 31 * DAY)
    assert aff.paid_cents(host["id"]) == 500


def test_the_holding_period_is_fixed_when_the_payment_is_recorded():
    host, kid = paid_setup()
    aff.set_money("o", {"hold": "30"})
    aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-01-06"})
    aff.set_money("o", {})                                              # the owner turns it off later: old payments keep their dates
    p = aff.admin_view()["payments"][0]
    assert p["hold_until"] == ts(2026, 1, 6) + 30 * DAY


def test_the_smallest_payout_is_checked_on_the_total_and_one_click_pays_everything_ready():
    host, kid = paid_setup(sig="50", ong="50")
    aff.set_money("o", {"min": "12"})
    aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-01-06"})        # 5.00
    with pytest.raises(ValueError, match="below the smallest payout"):
        aff.payout("o", host["id"])
    aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-02-06"})        # + 5.00
    aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-03-06"})        # + 5.00 = 15.00
    v = aff.payout("o", host["id"])
    assert (aff.owed_cents(host["id"]), aff.paid_cents(host["id"])) == (0, 1500)
    assert all(p["status"] == "paid" for p in v["payments"])
    with pytest.raises(ValueError, match="nothing is ready"):
        aff.payout("o", host["id"])


def test_the_money_rules_are_checked():
    for bad in (dict(hold="0"), dict(hold="400"), dict(hold="x"), dict(day="29"), dict(day="0"), dict(min="0"), dict(min="abc")):
        with pytest.raises(ValueError):
            aff.set_money("o", bad)
    v = aff.set_money("o", {"hold": "14", "min": "25.50", "day": "5"})
    assert v["money"] == {"hold_days": 14, "min_cents": 2550, "payout_day": 5}
    assert aff.set_money("o", {})["money"] == {"hold_days": None, "min_cents": None, "payout_day": None}


def test_a_refund_before_payout_cancels_the_bonus():
    host, kid = paid_setup()
    pid = aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-01-06"})[0]
    aff.refund("o", pid)
    assert aff.owed_cents(host["id"]) == 0 and aff.admin_view()["payments"][0]["status"] == "refunded"
    with pytest.raises(ValueError, match="already refunded"):
        aff.refund("o", pid)
    with pytest.raises(ValueError, match="not waiting"):
        aff.mark_paid("o", pid)


def test_a_refund_after_payout_takes_the_bonus_off_the_next_payout():
    host, kid = paid_setup(sig="50", ong="50")
    p1 = aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-01-06"})[0]       # 5.00
    aff.payout("o", host["id"])
    aff.refund("o", p1)
    assert aff.owed_cents(host["id"]) == -500 and aff.paid_cents(host["id"]) == 500                  # the 5.00 paid is taken back later
    with pytest.raises(ValueError, match="already refunded"):
        aff.refund("o", p1)
    aff.record_payment("o", {"who": "kid@x.com", "amount": "20", "date": "2026-02-06"})              # + 10.00
    aff.payout("o", host["id"])
    assert (aff.owed_cents(host["id"]), aff.paid_cents(host["id"])) == (0, 1000)               # 5.00 paid, -5.00 taken back, 10.00 new
    rows = {p["kind"]: p for p in aff.admin_view()["payments"]}
    assert rows["refund"]["commission"] == -500 and rows["refund"]["amount"] == -1000 and rows["refund"]["status"] == "paid"


def test_a_refund_of_a_refund_row_or_a_missing_payment_is_refused():
    host, kid = paid_setup()
    p1 = aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-01-06"})[0]
    aff.payout("o", host["id"])
    aff.refund("o", p1)
    minus = [p for p in aff.admin_view()["payments"] if p["kind"] == "refund"][0]
    with pytest.raises(ValueError, match="no such payment"):
        aff.refund("o", minus["id"])
    with pytest.raises(ValueError, match="no such payment"):
        aff.refund("o", 999)


def test_the_web_money_endpoints(world):
    app, boss = world
    p = signup(app, "p@x.com")
    for url in ("/api/admin/affiliate/money", "/api/admin/affiliate/refund", "/api/admin/affiliate/payout"):
        assert p.post(url, json={}).status_code == 403 and app.test_client().post(url, json={}).status_code == 401
    assert boss.post("/api/admin/affiliate/money", json={"hold": "7", "min": "10", "day": "3"}).get_json()["money"]["hold_days"] == 7
    assert boss.post("/api/admin/affiliate/money", json={"hold": "x"}).status_code == 400
    host, kid = paid_setup()
    boss.post("/api/admin/affiliate/money", json={})
    pid = aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-01-06"})[0]
    assert boss.post("/api/admin/affiliate/payout", json={"user_id": host["id"]}).status_code == 200
    assert boss.post("/api/admin/affiliate/payout", json={"user_id": "x"}).status_code == 400
    assert boss.post("/api/admin/affiliate/refund", json={"id": pid}).status_code == 200
    assert boss.post("/api/admin/affiliate/refund", json={"id": pid}).status_code == 400
    m = aff.member_view(host["id"], "http://x")
    assert m["money"]["hold_days"] is None and m["paid"] == 500


# ---------------------------------------------------------------- fixes after the code review (14 Dec 2026)
def test_an_unconfirmed_account_email_is_never_written_to(monkeypatch):
    sent = []
    from app import email_alerts
    monkeypatch.setattr(email_alerts, "send_raw", lambda to, sub, text, html, h, now=None: sent.append(to) or "ok")
    host, kid = setup_pair()
    aff.leave(host["id"], ts(2026, 2, 1))
    assert sent == [] and [n["kind"] for n in aff.notices_of(kid["id"])] == ["aff_left_ref"]          # the notices in the app still go out


def test_deleting_an_affiliate_account_tells_the_people_they_brought_and_stops_the_bonus():
    aff.set_default("o", pct(signup="50", ongoing="20"))
    host, kid = setup_pair()
    aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-01-06"})
    assert aff.forget(host["id"]) is True
    users.delete_user(host["id"], PW)
    assert not aff.is_member(host["id"]) and aff.notices_of(host["id"]) == []
    assert [n["kind"] for n in aff.notices_of(kid["id"])] == ["aff_left_ref"]
    p = aff.record_payment("o", {"who": "kid@x.com", "amount": "10"})          # paid today, after they left
    assert p[1] == "none" and p[2] == 0                              # no bonus for a person who is gone
    assert aff.owed_cents(host["id"]) == 500                          # what was earned before stays in the ledger


def test_deleting_the_account_over_the_web_does_the_same(world):
    app, _ = world
    host, kid = setup_pair()
    c = app.test_client()
    assert c.post("/api/login", json={"email": "host@x.com", "password": PW}).status_code == 200
    assert c.post("/api/account/delete", json={"password": PW}).status_code == 200
    assert [n["kind"] for n in aff.notices_of(kid["id"])] == ["aff_left_ref"] and not aff.is_member(host["id"])


def test_a_forget_for_a_person_not_in_the_program_is_harmless():
    p = person("p@x.com")
    assert aff.forget(p["id"]) is False


@pytest.mark.parametrize("bad", ["inf", "-inf", "nan", "1e999", "1e400", "abc", "0", "-5", "99999999999"])
def test_money_typed_by_the_admin_is_refused_with_a_message_never_a_crash(bad):
    host, kid = setup_pair()
    with pytest.raises(ValueError):
        aff.record_payment("o", {"who": "kid@x.com", "amount": bad, "date": "2026-01-06"})
    with pytest.raises(ValueError):
        aff.set_money("o", {"min": bad})


def test_an_own_deal_with_a_blank_column_takes_that_column_from_the_default():
    aff.set_default("o", pct(signup="50", ongoing="20", months="6"))
    host, kid = setup_pair()
    aff.set_override("o", {"who": "host@x.com", "signup": "", "ongoing": "10", "months": ""})
    r = aff.rates_for(host["id"], ts(2026, 1, 6))
    assert (r["signup_bp"], r["ongoing_bp"], r["months"], r["source"]) == (5000, 1000, 6, "own deal")
    p = aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": "2026-01-06"})
    assert (p[1], p[2]) == ("owed", 500)                              # the blank sign-up column no longer means "no bonus"


def test_an_own_deal_also_takes_a_blank_column_from_a_running_promotion():
    aff.set_default("o", pct(signup="10", ongoing="5"))
    aff.add_promo("o", {"name": "NY", "start": "2026-01-01", "end": "2026-01-31", "signup": "40", "ongoing": "", "months": ""})
    host, kid = setup_pair()
    aff.set_override("o", {"who": "host@x.com", "signup": "", "ongoing": "15", "months": ""})
    r = aff.rates_for(host["id"], ts(2026, 1, 6))
    assert (r["signup_bp"], r["ongoing_bp"]) == (4000, 1500)
    assert aff.rates_for(host["id"], ts(2026, 3, 1))["signup_bp"] == 1000


def test_a_day_is_a_singapore_day_for_promotions():
    aff.set_default("o", pct(signup="10", ongoing="5"))
    aff.add_promo("o", {"name": "NY", "start": "2026-01-01", "end": "2026-01-10", "signup": "40", "ongoing": "20"})
    host, kid = setup_pair()
    assert aff.rates_for(host["id"], ts(2026, 1, 10, 15))["signup_bp"] == 4000          # 15:00 UTC = 23:00 on 10 Jan in Singapore: still in
    assert aff.rates_for(host["id"], ts(2026, 1, 10, 17))["signup_bp"] == 1000          # 17:00 UTC = 01:00 on 11 Jan in Singapore: over


def test_the_admin_today_label_is_the_singapore_day():
    from datetime import datetime
    from app import plans
    assert aff.admin_view()["today"] == datetime.now(plans.SGT).date().isoformat() == pricing.admin_view()["today"]


@pytest.mark.parametrize("bad", [[], {}, None, "x", True, -1, 0, 10 ** 30, 1.5])
def test_ids_that_make_no_sense_are_refused_with_a_message(bad):
    host, kid = setup_pair()
    for fn in (aff.mark_paid, aff.refund):
        with pytest.raises(ValueError, match="no such item"):
            fn("o", bad)
    with pytest.raises(ValueError, match="no such item"):
        aff.payout("o", bad)
    with pytest.raises(ValueError, match="no such item"):
        aff.remove("o", bad)
    with pytest.raises(ValueError, match="no such item"):
        aff.del_promo("o", bad)
    with pytest.raises(ValueError, match="no such item"):
        aff.dismiss(host["id"], bad)


def test_the_web_never_answers_a_server_error_to_odd_input(world):
    app, boss = world
    p = signup(app, "odd@x.com")
    for url in ("/api/admin/affiliate/paid", "/api/admin/affiliate/refund", "/api/admin/affiliate/remove", "/api/admin/affiliate/payout",
                "/api/admin/affiliate/promo/delete", "/api/admin/pricing/promo/delete", "/api/admin/promo/delete", "/api/admin/block", "/api/admin/mock/unshare", "/api/admin/plans/set", "/api/admin/plans/reset"):
        for v in ([], {}, 10 ** 30, "x"):
            r = boss.post(url, json={"id": v, "user_id": v, "plan": v, "values": v, "target": v, "gets": v})
            assert r.status_code < 500, (url, v, r.status_code)
    for url in ("/api/notices/dismiss", "/api/rules/delete", "/api/live/delete", "/api/mock/delete", "/api/market/alerts/delete"):
        for v in ([], {}, 10 ** 30, "x"):
            assert p.post(url, json={"id": v}).status_code < 500, (url, v)
    assert p.post("/api/prefs", json={"pairs": 5, "tfs": ["1h"]}).status_code == 400
    assert p.post("/api/prefs", json={"pairs": ["BTCUSDT"], "tfs": True}).status_code == 400


def test_a_device_with_odd_keys_is_refused_not_crashed(world, monkeypatch):
    from app import webpush
    monkeypatch.setattr(webpush, "ready", lambda: True)
    app, _ = world
    p = signup(app, "dev@x.com")
    assert p.post("/api/push/subscribe", json={"endpoint": "https://e/x", "keys": "x"}).status_code == 400


# ---- prices: what is shown must be what is charged
def _stripe_on(monkeypatch, cents=10000, cur="usd"):
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_x")
    monkeypatch.setattr(config, "STRIPE_PRICES", {"basic": "price_B", "max": "price_M"})
    monkeypatch.setattr(billing, "stripe_price", lambda plan, session=None: {"cents": cents, "currency": cur} if cents is not None else None)


def test_the_normal_price_must_be_what_stripe_charges(monkeypatch):
    _stripe_on(monkeypatch, 10000)
    with pytest.raises(ValueError, match="Stripe charges USD 100"):
        pricing.set_list("o", {"basic": "100", "max": "99"})
    with pytest.raises(ValueError, match="Stripe charges"):
        pricing.set_list("o", {"basic": "100", "max": "100", "currency": "SGD"})
    assert pricing.set_list("o", {"basic": "100", "max": "100"})["list"]["max"] == 10000


def test_if_stripe_cannot_be_asked_the_price_is_saved_and_checked_again_at_checkout(monkeypatch):
    _stripe_on(monkeypatch, None)
    assert pricing.set_list("o", {"basic": "50", "max": "100"})["list"]["max"] == 10000


def test_checkout_stops_when_stripe_charges_another_price_than_the_one_shown(monkeypatch):
    u = person("a@x.com")
    monkeypatch.setattr(config, "PUBLIC_URL", "https://app.example")
    pricing.set_list("o", {"basic": "50", "max": "100"})
    _stripe_on(monkeypatch, 9900)
    with pytest.raises(ValueError, match="being updated"):
        billing.checkout(u, "max", session=object())


def test_the_stripe_coupon_must_be_the_offer(monkeypatch):
    _stripe_on(monkeypatch, 10000)
    pricing.set_list("o", {"basic": "100", "max": "100"})
    offer = {"plan": "max", "name": "BF", "price": "20", "months": "24", "start": "2026-11-20", "end": "2026-12-05", "coupon": "BF24"}
    monkeypatch.setattr(billing, "stripe_coupon", lambda c, session=None: {"duration": "repeating", "duration_in_months": 12, "percent_off": 80})
    with pytest.raises(ValueError, match="not for 24 months"):
        pricing.add_promo("o", offer)
    monkeypatch.setattr(billing, "stripe_coupon", lambda c, session=None: {"duration": "forever", "percent_off": 80})
    with pytest.raises(ValueError, match="not for 24 months"):
        pricing.add_promo("o", offer)
    monkeypatch.setattr(billing, "stripe_coupon", lambda c, session=None: {"duration": "repeating", "duration_in_months": 24, "percent_off": 50})
    with pytest.raises(ValueError, match="gives a price of 50.00, not 20.00"):
        pricing.add_promo("o", offer)
    monkeypatch.setattr(billing, "stripe_coupon", lambda c, session=None: {"duration": "repeating", "duration_in_months": 24, "percent_off": 80})
    assert pricing.add_promo("o", offer)["promos"][0]["coupon"] == "BF24"
    monkeypatch.setattr(billing, "stripe_coupon", lambda c, session=None: {"duration": "repeating", "duration_in_months": 24, "amount_off": 8000})
    assert len(pricing.add_promo("o", dict(offer, name="B2"))["promos"]) == 2
    monkeypatch.setattr(billing, "stripe_coupon", lambda c, session=None: None)                 # Stripe cannot be asked: not blocked
    assert len(pricing.add_promo("o", dict(offer, name="B3"))["promos"]) == 3


def test_the_normal_price_cannot_change_while_people_are_in_an_offer_on_that_plan():
    u = person("a@x.com")
    pricing.set_list("o", {"basic": "50", "max": "100"})
    pricing.add_promo("o", {"plan": "max", "name": "BF", "price": "20", "months": "24", "start": "2026-01-01", "end": "2099-12-31", "coupon": "BF"})
    pricing.note_checkout(u["id"], "max", pricing.offer_for("max", ts(2026, 6, 1)))
    assert pricing.people_in_offer("max") == 0                              # a checkout that was not paid is nobody
    pricing.confirm_lock(u["id"], "max", int(time.time()))
    assert pricing.people_in_offer("max") == 1 and pricing.people_in_offer("basic") == 0
    with pytest.raises(ValueError, match="1 people are in an offer on Pro Max"):
        pricing.set_list("o", {"basic": "50", "max": "120"})
    assert pricing.set_list("o", {"basic": "60", "max": "100"})["list"]["basic"] == 6000          # the other plan, and the same price, are fine
    pricing.clear_lock(u["id"])
    assert pricing.people_in_offer("max") == 0


def test_a_lock_shows_only_while_the_person_is_on_the_plan_it_was_for():
    u = person("a@x.com")
    pricing.set_list("o", {"basic": "50", "max": "100"})
    pricing.add_promo("o", {"plan": "max", "price": "20", "months": "24", "start": "2026-01-01", "end": "2099-12-31", "coupon": "BF"})
    pricing.note_checkout(u["id"], "max", pricing.offer_for("max", ts(2026, 6, 1)))
    billing._save(u["id"], status="active", plan="max")
    pricing.confirm_lock(u["id"], "max", int(time.time()))
    assert billing.status(users.get_user(u["id"]))["lock"]["plan"] == "max"
    billing._save(u["id"], plan="basic")                                    # moved to another plan: the old offer is not shown
    assert billing.status(users.get_user(u["id"]))["lock"] is None


def test_the_locked_months_start_with_the_first_payment_not_with_a_free_trial():
    u = person("a@x.com")
    pricing.set_list("o", {"basic": "50", "max": "100"})
    pricing.add_promo("o", {"plan": "max", "price": "20", "months": "24", "start": "2026-01-01", "end": "2099-12-31", "coupon": "BF"})
    pricing.note_checkout(u["id"], "max", pricing.offer_for("max", ts(2026, 6, 1)))
    now = time.time()
    done = {"id": "e1", "type": "checkout.session.completed", "data": {"object": {"mode": "subscription", "customer": "c1", "subscription": "s1",
            "client_reference_id": str(u["id"]), "metadata": {"plan": "max", "uid": str(u["id"]), "trial2": "1"}}}}
    assert billing.handle(done, now)
    assert pricing.lock_of(u["id"], now + 1) is None                                    # in the free trial: not started
    sub = lambda eid, st: {"id": eid, "type": "customer.subscription.updated", "data": {"object": {"id": "s1", "customer": "c1", "status": st, "metadata": {"plan": "max", "uid": str(u["id"])}}}}
    assert billing.handle(sub("e2", "trialing"), now + 10) and pricing.lock_of(u["id"], now + 11) is None
    assert billing.handle(sub("e3", "active"), now + 14 * 86400)                       # the first real payment
    assert pricing.lock_of(u["id"], now + 14 * 86400 + 1)["since"] == int(now + 14 * 86400)


def test_the_normal_price_cannot_change_while_an_offer_with_a_coupon_can_still_be_taken():
    pricing.set_list("o", {"basic": "50", "max": "100"})
    pricing.add_promo("o", {"plan": "max", "name": "BF", "price": "20", "months": "24", "start": "2026-01-01", "end": "2099-12-31", "coupon": "BF"})
    with pytest.raises(ValueError, match="remove the offer first"):
        pricing.set_list("o", {"basic": "50", "max": "120"})
    pricing.del_promo("o", 1)
    assert pricing.set_list("o", {"basic": "50", "max": "120"})["list"]["max"] == 12000


def test_an_own_deal_can_say_no_limit_even_when_the_default_has_a_limit():
    aff.set_default("o", pct(signup="50", ongoing="20", months="2"))
    host, kid = setup_pair()
    aff.set_override("o", {"who": "host@x.com", "signup": "", "ongoing": "30", "months": "", "nolimit": True})
    assert aff.rates_for(host["id"], ts(2026, 1, 6))["months"] is None
    assert aff.admin_view()["members"][0]["own"]["months"] == 0
    got = [aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": f"2026-0{m}-06"}) for m in range(1, 6)]
    assert [g[1] for g in got] == ["owed"] * 5 and [g[2] for g in got] == [500, 300, 300, 300, 300]      # a 6th and later still earn: no end


def test_without_no_limit_the_blank_months_of_an_own_deal_still_uses_the_default_limit():
    aff.set_default("o", pct(signup="50", ongoing="20", months="2"))
    host, kid = setup_pair()
    aff.set_override("o", {"who": "host@x.com", "signup": "", "ongoing": "30", "months": ""})
    got = [aff.record_payment("o", {"who": "kid@x.com", "amount": "10", "date": f"2026-0{m}-06"}) for m in range(1, 5)]
    assert [g[1] for g in got] == ["owed", "owed", "owed", "none"]                                      # sign-up + 2 ongoing, then the default limit stops it


def test_a_number_of_payments_and_no_limit_together_are_refused_and_no_limit_alone_is_a_deal():
    host, kid = setup_pair()
    with pytest.raises(ValueError, match="either a number of payments or no limit"):
        aff.set_override("o", {"who": "host@x.com", "months": "5", "nolimit": True})
    assert aff.set_override("o", {"who": "host@x.com", "nolimit": True})["members"][0]["own"] == {"signup_bp": None, "ongoing_bp": None, "months": 0}
    assert aff.set_override("o", {"who": "host@x.com"})["members"][0]["own"] is None                       # all blank: the deal is removed


def test_the_web_takes_no_limit_for_an_own_deal(world):
    app, boss = world
    host, kid = setup_pair()
    r = boss.post("/api/admin/affiliate/own", json={"who": "host@x.com", "ongoing": "10", "nolimit": True})
    assert r.status_code == 200 and r.get_json()["members"][0]["own"]["months"] == 0
    assert boss.post("/api/admin/affiliate/own", json={"who": "host@x.com", "months": "3", "nolimit": True}).status_code == 400
