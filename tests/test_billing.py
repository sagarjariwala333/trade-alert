"""Payments (Stripe, with a fake Stripe) and free trials. Both are off by default."""
import hashlib
import hmac
import json
import time

import pytest
from fakes import FakeNet, Resp
import dbq
from app import billing, config, plans, users, web, runner as RN
from test_live import db, mk, FR      # noqa: F401  (db is the autouse fixture)

NOW = 1_800_000_000
SECRET = "whsec_test"


@pytest.fixture(autouse=True)
def stripe_config(monkeypatch):
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_x")
    monkeypatch.setattr(config, "STRIPE_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(config, "STRIPE_PRICES", {"basic": "price_B", "max": "price_M"})
    monkeypatch.setattr(config, "PUBLIC_URL", "https://app.example")
    monkeypatch.setattr(config, "TRIAL_ENABLED", False)
    monkeypatch.setattr(config, "TRIAL1_DAYS", 14)
    monkeypatch.setattr(config, "TRIAL2_DAYS", 30)
    monkeypatch.setattr(config, "TRIAL_PLAN", "max")
    yield


class Stripe:
    """A fake Stripe: records the calls, answers with what it was given."""
    def __init__(self, code=200, js=None):
        self.code, self.js, self.calls = code, js if js is not None else {"url": "https://checkout.stripe.com/c/pay/abc"}, []

    def post(self, url, data=None, auth=None, timeout=None):
        self.calls.append({"url": url, "data": data, "auth": auth})
        return Resp(self.code, self.js)

    def delete(self, url, auth=None, timeout=None):
        self.calls.append({"url": url, "auth": auth, "method": "DELETE"})
        return Resp(self.code, {})


def sign(payload, secret=SECRET, t=NOW):
    return f"t={t},v1=" + hmac.new(secret.encode(), f"{t}.".encode() + payload, hashlib.sha256).hexdigest()


_n = [0]


def ev(kind, obj, eid=None):
    _n[0] += 1
    return {"id": eid or f"evt_{_n[0]}", "type": kind, "data": {"object": obj}}


def completed(u, plan="max", customer="cus_1", sub="sub_1", trial2=False, mode="subscription"):
    md = {"plan": plan, "uid": str(u["id"])}
    if trial2:
        md["trial2"] = "1"
    return ev("checkout.session.completed", {"mode": mode, "client_reference_id": str(u["id"]), "customer": customer, "subscription": sub, "metadata": md})


def sub_obj(status="active", price="price_M", customer="cus_1", sid="sub_1", md=None, period=NOW + 30 * 86400):
    return {"id": sid, "customer": customer, "status": status, "current_period_end": period, "metadata": md or {},
            "items": {"data": [{"price": {"id": price}}]}}


def plan_of(email):
    return users.user_by_email(email)["plan"]


# ---------------------------------------------------------------- the signature
def test_a_good_signature_passes():
    body = b'{"a": 1}'
    assert billing.verify(body, sign(body), NOW)


@pytest.mark.parametrize("make,why", [
    (lambda b: sign(b, "other_secret"), "wrong secret"),
    (lambda b: sign(b + b" "), "body changed"),
    (lambda b: sign(b, t=NOW - 301), "too old"),
    (lambda b: sign(b, t=NOW + 301), "too far ahead"),
    (lambda b: "v1=" + sign(b).split("v1=")[1], "no time"),
    (lambda b: "t=abc,v1=" + sign(b).split("v1=")[1], "time not a number"),
    (lambda b: f"t={NOW}", "no signature"),
    (lambda b: f"t={NOW},v1=", "empty signature"),
    (lambda b: f"t={NOW},v0=" + sign(b).split("v1=")[1], "wrong scheme"),
    (lambda b: "", "empty header"),
    (lambda b: None, "no header"),
    (lambda b: 5, "header not text"),
])
def test_bad_signatures_fail(make, why):
    body = b'{"a": 1}'
    assert not billing.verify(body, make(body), NOW), why


def test_the_time_window_is_five_minutes_either_side():
    body = b"x"
    assert billing.verify(body, sign(body, t=NOW - 300), NOW) and billing.verify(body, sign(body, t=NOW + 300), NOW)


def test_one_good_signature_among_several_is_enough():
    body = b"x"
    good = sign(body).split("v1=")[1]
    assert billing.verify(body, f"t={NOW},v1=deadbeef,v1={good}", NOW) and billing.verify(body, f"t={NOW},v1={good},v1=deadbeef", NOW)


def test_with_no_secret_nothing_passes(monkeypatch):
    monkeypatch.setattr(config, "STRIPE_WEBHOOK_SECRET", "")
    assert not billing.verify(b"x", sign(b"x", ""), NOW)
    assert not billing.verify(b"x", sign(b"x", ""), NOW, secret="")


def test_the_body_must_be_bytes():
    assert not billing.verify("x", sign(b"x"), NOW) and not billing.verify(None, sign(b"x"), NOW)


# ---------------------------------------------------------------- receive
def test_receive_answers():
    body = json.dumps(ev("unknown.thing", {"a": 1})).encode()
    assert billing.receive(body, sign(body), NOW) == (200, "ok")
    assert billing.receive(body, sign(body, "no"), NOW) == (400, "bad signature")
    for raw in (b"not json", b"[1]", b'"x"', b""):
        assert billing.receive(raw, sign(raw), NOW)[0] == 400, raw
    assert billing.receive(body, sign(body), NOW + 1000)[0] == 400


def test_receive_is_off_without_a_secret(monkeypatch):
    monkeypatch.setattr(config, "STRIPE_WEBHOOK_SECRET", "")
    body = b"{}"
    assert billing.receive(body, sign(body, ""), NOW)[0] == 503


# ---------------------------------------------------------------- Stripe says the person paid
def test_a_finished_checkout_sets_the_plan_and_remembers_stripe_ids():
    u = mk("a@x.com", "free")
    assert billing.handle(completed(u, "max"), NOW) is True
    assert plan_of("a@x.com") == "max"
    assert billing.get(u["id"]) | {"period_end": None} == {"customer": "cus_1", "sub": "sub_1", "status": "active", "plan": "max", "period_end": None,
                                                         "trial1_started": None, "trial2_used": False}
    assert billing.subscribed(u["id"])


def test_the_same_event_twice_changes_nothing_the_second_time():
    u = mk("a@x.com", "free")
    e = completed(u, "basic")
    assert billing.handle(e, NOW) is True
    users.set_plan(u["id"], "free")                                   # something else changed the plan in between
    assert billing.handle(e, NOW + 5) is False and plan_of("a@x.com") == "free"


@pytest.mark.parametrize("change", [
    {"mode": "payment"}, {"mode": None}, {"plan": "free"}, {"plan": "gold"}, {"plan": None},
])
def test_checkouts_that_are_not_ours_are_ignored(change):
    u = mk("a@x.com", "free")
    e = completed(u)
    obj = e["data"]["object"]
    for k, v in change.items():
        if k == "mode":
            obj["mode"] = v
        else:
            obj["metadata"]["plan"] = v
    assert billing.handle(e, NOW) is False and plan_of("a@x.com") == "free" and billing.get(u["id"])["status"] == ""


def test_a_checkout_for_nobody_is_ignored():
    u = mk("a@x.com", "free")
    e = completed(u)
    e["data"]["object"]["client_reference_id"] = "9999"
    assert billing.handle(e, NOW) is False
    e = completed(u)
    e["data"]["object"]["client_reference_id"] = "abc"
    assert billing.handle(e, NOW) is False and plan_of("a@x.com") == "free"


def test_the_second_free_trial_is_marked_used_when_the_checkout_finishes():
    u = mk("a@x.com", "free")
    assert billing.get(u["id"])["trial2_used"] is False
    billing.handle(completed(u, "basic", trial2=True), NOW)
    assert billing.get(u["id"])["trial2_used"] is True
    u2 = mk("b@x.com", "free")
    billing.handle(completed(u2, "basic", customer="cus_2", sub="sub_2"), NOW)
    assert billing.get(u2["id"])["trial2_used"] is False


# ---------------------------------------------------------------- the subscription changes
def started(email="a@x.com", plan="max"):
    u = mk(email, "free")
    billing.handle(completed(u, plan, customer="cus_" + email, sub="sub_" + email), NOW)
    return u


def update(u, **kw):
    kw.setdefault("customer", "cus_" + u["email"])
    kw.setdefault("sid", "sub_" + u["email"])
    return billing.handle(ev("customer.subscription.updated", sub_obj(**kw)), NOW + 10)


def test_a_plan_change_follows_the_price():
    u = started()
    assert update(u, price="price_B") and plan_of("a@x.com") == "basic" and billing.get(u["id"])["plan"] == "basic"
    assert update(u, price="price_M") and plan_of("a@x.com") == "max"


@pytest.mark.parametrize("status", ["active", "trialing", "past_due"])
def test_these_statuses_keep_the_plan(status):
    u = started(plan="basic")
    update(u, status=status, price="price_B")
    assert plan_of("a@x.com") == "basic" and billing.subscribed(u["id"])


@pytest.mark.parametrize("status", ["canceled", "unpaid", "incomplete_expired"])
def test_these_statuses_end_the_plan(status):
    u = started()
    update(u, status=status)
    assert plan_of("a@x.com") == "free" and not billing.subscribed(u["id"]) and billing.get(u["id"])["status"] == status


def test_an_incomplete_payment_changes_nothing():
    u = started()
    assert update(u, status="incomplete") is False and plan_of("a@x.com") == "max" and billing.get(u["id"])["status"] == "active"


def test_a_deleted_subscription_goes_back_to_free():
    u = started()
    assert billing.handle(ev("customer.subscription.deleted", sub_obj(status="active", customer="cus_a@x.com", sid="sub_a@x.com")), NOW + 20)
    assert plan_of("a@x.com") == "free" and billing.get(u["id"])["status"] == "canceled"


def test_a_deleted_subscription_during_the_first_trial_goes_back_to_the_trial(monkeypatch):
    monkeypatch.setattr(config, "TRIAL_ENABLED", True)
    monkeypatch.setattr(config, "TRIAL_PLAN", "basic")
    u = mk("a@x.com", "free")
    billing.start_trial(u, NOW)
    billing.handle(completed(u, "max", customer="c", sub="s"), NOW + 100)
    assert plan_of("a@x.com") == "max"
    billing.handle(ev("customer.subscription.deleted", sub_obj(customer="c", sid="s")), NOW + 200)
    assert plan_of("a@x.com") == "basic"                                     # trial days are still left
    billing.handle(ev("customer.subscription.deleted", sub_obj(customer="c", sid="s")), NOW + 15 * 86400)
    billing.handle(ev("customer.subscription.updated", sub_obj(status="canceled", customer="c", sid="s")), NOW + 15 * 86400)
    assert plan_of("a@x.com") == "free"


def test_the_plan_can_come_from_our_own_note_if_the_price_is_unknown():
    u = started(plan="max")
    update(u, price="price_other", md={"plan": "basic"})
    assert plan_of("a@x.com") == "basic"
    update(u, price="price_other", md={"plan": "free"})                       # not a paid plan: keep what we had
    assert plan_of("a@x.com") == "basic"
    update(u, price="price_other")
    assert plan_of("a@x.com") == "basic"


def test_a_subscription_is_found_by_customer_or_by_our_user_note():
    u = started()
    assert billing.handle(ev("customer.subscription.updated", sub_obj(price="price_B", customer="cus_a@x.com", sid="sub_new")), NOW + 5)
    assert plan_of("a@x.com") == "basic" and billing.get(u["id"])["sub"] == "sub_new"
    v = mk("b@x.com", "free")
    assert billing.handle(ev("customer.subscription.created", sub_obj(price="price_M", customer="cus_zz", sid="sub_zz", md={"uid": str(v["id"])})), NOW + 6)
    assert plan_of("b@x.com") == "max" and billing.get(v["id"])["customer"] == "cus_zz"


def test_a_subscription_nobody_owns_is_ignored():
    mk("a@x.com", "free")
    assert billing.handle(ev("customer.subscription.updated", sub_obj(customer="cus_nobody", sid="sub_nobody")), NOW) is False
    assert billing.handle(ev("customer.subscription.updated", sub_obj(md={"uid": "999"})), NOW) is False
    assert billing.handle(ev("customer.subscription.updated", sub_obj(md={"uid": "x"})), NOW) is False


def test_the_period_end_is_kept_when_it_is_a_number():
    u = started()
    update(u, period=NOW + 99)
    assert billing.get(u["id"])["period_end"] == NOW + 99
    update(u, period="soon")
    assert billing.get(u["id"])["period_end"] is None


def test_a_failed_payment_is_noted_but_the_plan_stays():
    u = started()
    assert billing.handle(ev("invoice.payment_failed", {"customer": "cus_a@x.com", "subscription": "sub_a@x.com"}), NOW + 5)
    assert billing.get(u["id"])["status"] == "past_due" and plan_of("a@x.com") == "max" and billing.subscribed(u["id"])
    assert billing.handle(ev("invoice.payment_failed", {"customer": "cus_nobody"}), NOW + 6) is False


@pytest.mark.parametrize("event", [
    {}, {"id": "e", "type": "customer.subscription.updated"}, {"id": 5, "type": "customer.subscription.updated", "data": {"object": {}}},
    {"id": "e", "type": 5, "data": {"object": {}}}, {"id": "e", "type": "customer.subscription.updated", "data": {"object": "x"}},
    {"id": "e", "type": "customer.subscription.updated", "data": None},
])
def test_broken_events_are_ignored(event):
    assert billing.handle(event, NOW) is False


def test_events_we_do_not_use_are_not_used_up():
    assert billing.handle(ev("charge.refunded", {"a": 1}, "evt_x"), NOW) is False
    assert dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM billing_events").fetchone()[0]) == 0


def test_an_event_that_failed_to_be_handled_is_tried_again_when_stripe_resends_it(monkeypatch):
    u = mk("a@x.com", "free")
    e = completed(u)
    real = billing._handle
    monkeypatch.setattr(billing, "_handle", lambda *a: (_ for _ in ()).throw(OSError("db down")))
    with pytest.raises(OSError):
        billing.handle(e, NOW)
    monkeypatch.setattr(billing, "_handle", real)
    assert billing.handle(e, NOW + 60) is True and plan_of("a@x.com") == "max"


def test_old_event_notes_are_cleaned_up():
    dbq.run(lambda c: c.execute("INSERT INTO billing_events VALUES('old', ?)", (NOW - 61 * 86400,)))
    dbq.run(lambda c: c.execute("INSERT INTO billing_events VALUES('new', ?)", (NOW - 59 * 86400,)))
    billing.expire_trials(NOW)
    assert [r[0] for r in dbq.run(lambda c: c.execute("SELECT id FROM billing_events").fetchall())] == ["new"]


# ---------------------------------------------------------------- asking Stripe for a page
def test_checkout_asks_stripe_for_a_page_with_the_right_things():
    u = mk("a@x.com", "free")
    s = Stripe()
    assert billing.checkout(u, "basic", s, NOW) == "https://checkout.stripe.com/c/pay/abc"
    c = s.calls[0]
    assert c["url"] == "https://api.stripe.com/v1/checkout/sessions" and c["auth"] == ("sk_test_x", "")
    d = c["data"]
    assert d == {"mode": "subscription", "line_items[0][price]": "price_B", "line_items[0][quantity]": "1", "client_reference_id": str(u["id"]),
                 "success_url": "https://app.example/?billing=ok", "cancel_url": "https://app.example/?billing=cancel",
                 "metadata[plan]": "basic", "metadata[uid]": str(u["id"]), "subscription_data[metadata][plan]": "basic",
                 "subscription_data[metadata][uid]": str(u["id"]), "customer_email": "a@x.com"}
    assert "card" not in json.dumps(d).lower()


def test_checkout_reuses_the_customer_stripe_already_knows():
    u = mk("a@x.com", "free")
    billing.handle(completed(u, "basic", customer="cus_known", sub="sub_old"), NOW)
    billing.handle(ev("customer.subscription.deleted", sub_obj(customer="cus_known", sid="sub_old")), NOW + 1)
    s = Stripe()
    billing.checkout(users.get_user(u["id"]), "max", s, NOW)
    assert s.calls[0]["data"]["customer"] == "cus_known" and "customer_email" not in s.calls[0]["data"]


@pytest.mark.parametrize("setup,plan,msg", [
    ({"STRIPE_SECRET_KEY": ""}, "max", "switched on"),
    ({}, "free", "pick"), ({}, "gold", "pick"), ({}, None, "pick"), ({}, "MAX", "pick"),
    ({"STRIPE_PRICES": {"basic": "price_B", "max": ""}}, "max", "pick"),
    ({"PUBLIC_URL": ""}, "max", "set up"),
])
def test_checkout_refuses(monkeypatch, setup, plan, msg):
    for k, v in setup.items():
        monkeypatch.setattr(config, k, v)
    s = Stripe()
    with pytest.raises(ValueError, match=msg):
        billing.checkout(mk("a@x.com", "free"), plan, s, NOW)
    assert s.calls == []                                                          # and Stripe was not even asked


def test_someone_who_already_pays_is_sent_to_manage_billing():
    u = started()
    s = Stripe()
    with pytest.raises(ValueError, match="manage"):
        billing.checkout(users.get_user(u["id"]), "basic", s, NOW)
    assert s.calls == []


@pytest.mark.parametrize("code,js", [(400, {"error": "x"}), (500, {}), (200, {"url": "http://insecure.example"}), (200, {"url": ""}), (200, {}),
                                     (200, {"url": 5}), (200, [1]), (400, {"url": "https://checkout.stripe.com/c/pay/abc"}), (500, {"url": "https://checkout.stripe.com/c/pay/abc"})])
def test_a_bad_answer_from_stripe_is_refused(code, js):
    with pytest.raises(ValueError):
        billing.checkout(mk("a@x.com", "free"), "max", Stripe(code, js), NOW)


def test_stripe_not_answering_json_is_refused():
    class Bad(Stripe):
        def post(self, *a, **k):
            r = super().post(*a, **k)
            r.json = lambda: (_ for _ in ()).throw(ValueError("no json"))
            return r
    with pytest.raises(ValueError):
        billing.checkout(mk("a@x.com", "free"), "max", Bad(), NOW)


def test_the_portal_needs_a_customer():
    u = mk("a@x.com", "free")
    with pytest.raises(ValueError, match="no subscription"):
        billing.portal(u, Stripe())
    billing.handle(completed(u, "max", customer="cus_p"), NOW)
    s = Stripe(js={"url": "https://billing.stripe.com/p/session/x"})
    assert billing.portal(users.get_user(u["id"]), s) == "https://billing.stripe.com/p/session/x"
    assert s.calls[0]["url"] == "https://api.stripe.com/v1/billing_portal/sessions" and s.calls[0]["data"] == {"customer": "cus_p", "return_url": "https://app.example/"}


def test_the_portal_is_off_without_keys(monkeypatch):
    u = mk("a@x.com", "free")
    billing.handle(completed(u, "max", customer="cus_p"), NOW)
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "")
    with pytest.raises(ValueError, match="switched on"):
        billing.portal(u, Stripe())
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "k")
    monkeypatch.setattr(config, "PUBLIC_URL", "")
    with pytest.raises(ValueError, match="set up"):
        billing.portal(u, Stripe())


# ---------------------------------------------------------------- trials
def test_trials_are_off_by_default():
    u = mk("a@x.com", "free")
    st = billing.trial_state(u, NOW)
    assert st["enabled"] is False and st["available"] is False and st["available2"] is False and st["active"] is False
    with pytest.raises(ValueError):
        billing.start_trial(u, NOW)
    assert plan_of("a@x.com") == "free"


def test_the_first_trial_gives_the_trial_plan_once(monkeypatch):
    monkeypatch.setattr(config, "TRIAL_ENABLED", True)
    u = mk("a@x.com", "free")
    st = billing.trial_state(u, NOW)
    assert st["available"] and st["days"] == 14 and st["ends"] is None
    got = billing.start_trial(u, NOW)
    assert plan_of("a@x.com") == "max" and got["active"] is True and got["available"] is False and got["ends"] == NOW + 14 * 86400
    with pytest.raises(ValueError):
        billing.start_trial(users.get_user(u["id"]), NOW + 5)


def test_the_trial_ends_after_the_days_and_the_person_goes_back_to_free(monkeypatch):
    monkeypatch.setattr(config, "TRIAL_ENABLED", True)
    u = mk("a@x.com", "free")
    billing.start_trial(u, NOW)
    assert billing.expire_trials(NOW + 14 * 86400 - 1) == 0 and plan_of("a@x.com") == "max"
    assert billing.expire_trials(NOW + 14 * 86400) == 1 and plan_of("a@x.com") == "free"
    assert billing.expire_trials(NOW + 15 * 86400) == 0
    assert billing.trial_state(users.get_user(u["id"]), NOW + 15 * 86400)["active"] is False
    with pytest.raises(ValueError):
        billing.start_trial(users.get_user(u["id"]), NOW + 16 * 86400)                 # only once


def test_someone_who_pays_is_not_moved_when_the_trial_ends(monkeypatch):
    monkeypatch.setattr(config, "TRIAL_ENABLED", True)
    u = mk("a@x.com", "free")
    billing.start_trial(u, NOW)
    billing.handle(completed(u, "basic", customer="c", sub="s"), NOW + 100)
    assert billing.expire_trials(NOW + 20 * 86400) == 0 and plan_of("a@x.com") == "basic"


def test_someone_given_another_plan_by_hand_is_not_moved(monkeypatch):
    monkeypatch.setattr(config, "TRIAL_ENABLED", True)
    monkeypatch.setattr(config, "TRIAL_PLAN", "basic")
    u = mk("a@x.com", "free")
    billing.start_trial(u, NOW)
    users.set_plan(u["id"], "max")
    assert billing.expire_trials(NOW + 20 * 86400) == 0 and plan_of("a@x.com") == "max"


def test_a_subscriber_cannot_start_a_trial(monkeypatch):
    monkeypatch.setattr(config, "TRIAL_ENABLED", True)
    u = started()
    st = billing.trial_state(users.get_user(u["id"]), NOW)
    assert st["available"] is False and st["available2"] is False


@pytest.mark.parametrize("change", [{"TRIAL1_DAYS": 0}, {"TRIAL_PLAN": "gold"}])
def test_a_trial_with_no_days_or_a_missing_plan_is_not_offered(monkeypatch, change):
    monkeypatch.setattr(config, "TRIAL_ENABLED", True)
    for k, v in change.items():
        monkeypatch.setattr(config, k, v)
    u = mk("a@x.com", "free")
    assert billing.trial_state(u, NOW)["available"] is False
    with pytest.raises(ValueError):
        billing.start_trial(u, NOW)
    assert billing.get(u["id"])["trial1_started"] is None


def test_the_second_trial_needs_the_payment_page_and_is_once(monkeypatch):
    monkeypatch.setattr(config, "TRIAL_ENABLED", True)
    u = mk("a@x.com", "free")
    assert billing.trial_state(u, NOW)["available2"] and billing.trial_state(u, NOW)["days2"] == 30
    s = Stripe()
    billing.checkout(u, "max", s, NOW)
    d = s.calls[0]["data"]
    assert d["subscription_data[trial_period_days]"] == "30" and d["payment_method_collection"] == "always" and d["metadata[trial2]"] == "1"
    billing.handle(completed(u, "max", trial2=True), NOW + 5)
    billing.handle(ev("customer.subscription.deleted", sub_obj()), NOW + 6)                 # they cancelled
    s2 = Stripe()
    billing.checkout(users.get_user(u["id"]), "max", s2, NOW + 10)
    assert "subscription_data[trial_period_days]" not in s2.calls[0]["data"] and "payment_method_collection" not in s2.calls[0]["data"]
    assert billing.trial_state(users.get_user(u["id"]), NOW + 10)["available2"] is False


def test_no_trial_days_in_the_checkout_when_trials_are_off():
    s = Stripe()
    billing.checkout(mk("a@x.com", "free"), "max", s, NOW)
    assert "subscription_data[trial_period_days]" not in s.calls[0]["data"] and "metadata[trial2]" not in s.calls[0]["data"]


def test_the_trial_can_be_taken_first_and_the_second_one_after_it(monkeypatch):
    monkeypatch.setattr(config, "TRIAL_ENABLED", True)
    u = mk("a@x.com", "free")
    billing.start_trial(u, NOW)
    billing.expire_trials(NOW + 15 * 86400)
    st = billing.trial_state(users.get_user(u["id"]), NOW + 15 * 86400)
    assert st["available"] is False and st["available2"] is True


def test_fallback_plan():
    u = mk("a@x.com", "free")
    assert billing.fallback_plan(u["id"], NOW) == "free"
    billing._save(u["id"], trial1_started=NOW)
    assert billing.fallback_plan(u["id"], NOW + 14 * 86400 - 1) == "max" and billing.fallback_plan(u["id"], NOW + 14 * 86400) == "free"


# ---------------------------------------------------------------- the web
def app_client(email="w@x.com", plan="free", stripe=None):
    cl = web.create_app(FR(), FakeNet(), FakeNet(), stripe or Stripe()).test_client()
    assert cl.post("/api/signup", json={"email": email, "password": "password1", "accept": True}).status_code == 200
    users.set_plan(users.user_by_email(email)["id"], plan)
    return cl


def test_web_status_and_checkout_and_portal():
    s = Stripe()
    cl = app_client(stripe=s)
    j = cl.get("/api/billing").get_json()
    assert j["payments"] is True and j["subscribed"] is False and j["paid_plans"] == ["basic", "max"] and j["prices"] == {"basic": "$9 / month", "max": "$19 / month"}
    assert j["trial"]["available"] is False
    r = cl.post("/api/billing/checkout", json={"plan": "max"})
    assert r.status_code == 200 and r.get_json() == {"url": "https://checkout.stripe.com/c/pay/abc"} and s.calls[0]["data"]["line_items[0][price]"] == "price_M"
    assert cl.post("/api/billing/checkout", json={"plan": "gold"}).status_code == 400
    assert cl.post("/api/billing/portal", json={}).status_code == 400                         # no subscription yet
    u = users.user_by_email("w@x.com")
    billing.handle(completed(u, "max", customer="cus_w"), NOW)
    s.js = {"url": "https://billing.stripe.com/p/x"}
    assert cl.post("/api/billing/portal", json={}).get_json() == {"url": "https://billing.stripe.com/p/x"}
    assert cl.get("/api/billing").get_json()["subscribed"] is True and cl.get("/api/billing").get_json()["plan"] == "max"


def test_web_trial(monkeypatch):
    monkeypatch.setattr(config, "TRIAL_ENABLED", True)
    cl = app_client()
    assert cl.get("/api/billing").get_json()["trial"]["available"] is True
    r = cl.post("/api/billing/trial", json={})
    assert r.status_code == 200 and r.get_json()["plan"] == "max" and r.get_json()["trial"]["active"] is True
    assert cl.get("/api/me").get_json()["plan"]["name"] == "max"
    assert cl.post("/api/billing/trial", json={}).status_code == 400


def test_web_payments_off_by_default_gives_a_clear_answer(monkeypatch):
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "")
    cl = app_client()
    assert cl.get("/api/billing").get_json()["payments"] is False
    r = cl.post("/api/billing/checkout", json={"plan": "max"})
    assert r.status_code == 400 and "not switched on" in r.get_json()["error"]


def test_web_login_notice_and_slow_down():
    anon = web.create_app(FR(), FakeNet(), FakeNet(), Stripe()).test_client()
    assert anon.get("/api/billing").status_code == 401
    for p in ("trial", "checkout", "portal"):
        assert anon.post("/api/billing/" + p, json={}).status_code == 401
    cl = app_client()
    codes = [cl.post("/api/billing/checkout", json={"plan": "gold"}).status_code for _ in range(12)]
    assert codes[:10] == [400] * 10 and codes[10:] == [429, 429]
    with cl.session_transaction() as s:
        s["ack_at"] = time.time() - 5 * 3600
    assert cl.get("/api/billing").status_code == 403 and cl.post("/api/billing/trial", json={}).status_code == 403


def hook(cl, payload, sig=None, **kw):
    t = int(time.time())
    return cl.post("/api/stripe/webhook", data=payload, content_type="application/json",
                   headers={"Stripe-Signature": sig if sig is not None else sign(payload, t=t)}, **kw)


def test_web_the_webhook_sets_the_plan_when_the_signature_is_right():
    cl = app_client("w@x.com", "free")
    u = users.user_by_email("w@x.com")
    body = json.dumps(completed(u, "basic", customer="cus_h", sub="sub_h")).encode()
    anon = web.create_app(FR(), FakeNet(), FakeNet(), Stripe()).test_client()                 # Stripe is not logged in: no cookie
    r = hook(anon, body)
    assert r.status_code == 200 and r.get_data(as_text=True) == "ok" and plan_of("w@x.com") == "basic"
    assert cl.get("/api/me").get_json()["plan"]["name"] == "basic"


def test_web_the_webhook_refuses_bad_signatures_and_changes_nothing():
    cl = app_client("w@x.com", "free")
    u = users.user_by_email("w@x.com")
    body = json.dumps(completed(u, "max")).encode()
    assert hook(cl, body, sig=sign(body, "wrong", int(time.time()))).status_code == 400
    assert hook(cl, body, sig="").status_code == 400
    assert hook(cl, body, sig=sign(body, t=1)).status_code == 400
    assert plan_of("w@x.com") == "free"


def test_web_the_webhook_is_off_without_a_secret(monkeypatch):
    cl = app_client()
    monkeypatch.setattr(config, "STRIPE_WEBHOOK_SECRET", "")
    assert hook(cl, b"{}", sig="t=1,v1=x").status_code == 503


def test_web_the_webhook_takes_big_bodies_but_not_huge_ones():
    cl = app_client()
    big = json.dumps({"id": "evt_big", "type": "other", "data": {"object": {"x": "y" * 100_000}}}).encode()
    assert hook(cl, big).status_code == 200
    huge = b'{"x": "' + b"y" * (600 * 1024) + b'"}'
    assert hook(cl, huge).status_code == 413


def test_web_other_calls_still_have_the_small_limit():
    cl = app_client()
    assert cl.post("/api/billing/checkout", data=b'{"plan": "' + b"y" * 100_000 + b'"}', content_type="application/json").status_code == 413


def test_the_webhook_also_works_from_another_origin_header():
    cl = app_client()
    r = cl.post("/api/stripe/webhook", data=b"{}", content_type="application/json", headers={"Stripe-Signature": "bad"})
    assert r.status_code == 400                                          # reached the signature check (no 403 from the origin guard)


def test_deleting_the_account_removes_the_billing_row():
    cl = app_client("w@x.com", "free")
    u = users.user_by_email("w@x.com")
    billing.handle(completed(u, "max"), NOW)
    assert cl.post("/api/account/delete", json={"password": "password1"}).status_code == 200
    assert dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM billing").fetchone()[0]) == 0


# ---------------------------------------------------------------- the runner
def test_the_runner_moves_ended_trials_back_to_free(monkeypatch):
    monkeypatch.setattr(config, "TRIAL_ENABLED", True)
    u = mk("a@x.com", "free")
    billing.start_trial(u, NOW)
    rn = RN.Runner(session=FakeNet())
    assert rn.billing_tick(NOW + 5) == 0 and rn.billing_tick(NOW + 15 * 86400) == 1 and plan_of("a@x.com") == "free"


def test_someone_who_pays_for_the_same_plan_the_trial_gave_is_not_moved(monkeypatch):
    monkeypatch.setattr(config, "TRIAL_ENABLED", True)
    u = mk("a@x.com", "free")
    billing.start_trial(u, NOW)                                                      # trial plan is max
    billing.handle(completed(u, "max", customer="c", sub="s"), NOW + 100)
    assert plan_of("a@x.com") == "max"
    assert billing.expire_trials(NOW + 20 * 86400) == 0 and plan_of("a@x.com") == "max"
