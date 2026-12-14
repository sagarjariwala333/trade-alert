"""Payments (Stripe Checkout) and free trials.

OFF until keys are set: no STRIPE_SECRET_KEY = no checkout; no STRIPE_WEBHOOK_SECRET = the webhook refuses everything.
Nothing here was run against the real Stripe: it was written from Stripe's public documentation and tested with fakes.
Every number below (prices, trial days, which plan a trial gives) is a placeholder in config.py. Change it there.

Money flow:  person taps a plan -> we ask Stripe for a Checkout page -> person pays on Stripe's page ->
Stripe tells us (webhook, signed) -> we set the person's plan. We never see or keep card details.
Trials (all switched off by default, config.TRIAL_ENABLED):
  1. TRIAL1_DAYS free, no payment details. Gives config.TRIAL_PLAN. Once per person. After it: Free Pack.
  2. TRIAL2_DAYS free, with payment details (Stripe collects them; the first charge comes after the trial). Once per person.
Past-due payments keep the plan until Stripe cancels the subscription (Stripe's own retry period).
"""
import hashlib
import hmac
import json
import time

import sqlalchemy as sa

from . import config, db, plans, pricing, users
from .models import Billing, BillingEvent

PAID = ("basic", "max")
ACTIVE = ("active", "trialing", "past_due")
ENDED = ("canceled", "unpaid", "incomplete_expired")
TOLERANCE = 300                      # seconds a webhook signature stays valid
API = "https://api.stripe.com/v1"
DAY = 86400


def enabled():
    return bool(config.STRIPE_SECRET_KEY)


def webhook_enabled():
    return bool(config.STRIPE_WEBHOOK_SECRET)


# ---------------------------------------------------------------- what we keep per person
def get(uid):
    q = sa.select(Billing.customer, Billing.sub, Billing.status, Billing.plan, Billing.period_end, Billing.trial1_started,
                  Billing.trial2_used).where(Billing.user_id == uid)
    r = users._run(lambda s: s.execute(q).first())
    if not r:
        return {"customer": "", "sub": "", "status": "", "plan": "", "period_end": None, "trial1_started": None, "trial2_used": False}
    return {"customer": r[0], "sub": r[1], "status": r[2], "plan": r[3], "period_end": r[4], "trial1_started": r[5], "trial2_used": bool(r[6])}


def _save(uid, **kw):
    cur = get(uid)
    cur.update(kw)
    row = {"user_id": uid, "customer": cur["customer"], "sub": cur["sub"], "status": cur["status"], "plan": cur["plan"],
           "period_end": cur["period_end"], "trial1_started": cur["trial1_started"], "trial2_used": int(cur["trial2_used"])}
    users._run(lambda s: db.upsert(s, Billing, row))


def subscribed(uid):
    return get(uid)["status"] in ACTIVE


def _find(customer="", sub="", uid=None):
    """The user a Stripe object belongs to: by our own id if it carries one, else by the subscription or customer we stored."""
    if isinstance(uid, int) and not isinstance(uid, bool) and users.get_user(uid):
        return uid
    for col, val in (("sub", sub), ("customer", customer)):
        if val:
            q = sa.select(Billing.user_id).where(getattr(Billing, col) == val).order_by(Billing.user_id).limit(1)
            r = users._run(lambda s: s.scalar(q))
            if r is not None:
                return r
    return None


# ---------------------------------------------------------------- trials
def trial1_end(uid):
    t = get(uid)["trial1_started"]
    return t + config.TRIAL1_DAYS * DAY if t else None


def trial_state(u, now=None):
    now = now if now is not None else time.time()
    b = get(u["id"])
    end = trial1_end(u["id"])
    on = bool(end and now < end)
    return {"enabled": bool(config.TRIAL_ENABLED), "days": config.TRIAL1_DAYS, "available": bool(config.TRIAL_ENABLED and config.TRIAL1_DAYS > 0 and config.TRIAL_PLAN in plans.PLANS
                                                                                          and not b["trial1_started"] and b["status"] not in ACTIVE),
            "active": on, "ends": int(end) if on else None,
            "days2": config.TRIAL2_DAYS, "available2": bool(config.TRIAL_ENABLED and config.TRIAL2_DAYS > 0 and not b["trial2_used"] and b["status"] not in ACTIVE)}


def start_trial(u, now=None):
    now = now if now is not None else time.time()
    st = trial_state(u, now)
    if not st["available"]:
        raise ValueError("a free trial is not available")
    _save(u["id"], trial1_started=now)
    users.set_plan(u["id"], config.TRIAL_PLAN)
    return trial_state(users.get_user(u["id"]), now)


def fallback_plan(uid, now):
    """The plan a person has when they have no paid subscription: the trial plan while the first trial runs, else Free."""
    end = trial1_end(uid)
    return config.TRIAL_PLAN if end and now < end else "free"


def expire_trials(now=None):
    """Put people whose first trial has ended back on the Free Pack (unless they pay). Returns how many were moved."""
    now = now if now is not None else time.time()
    users._run(lambda s: s.execute(sa.delete(BillingEvent).where(BillingEvent.created < now - 60 * DAY)))
    q = sa.select(Billing.user_id, Billing.trial1_started, Billing.status).where(Billing.trial1_started.is_not(None))
    rows = users._run(lambda s: s.execute(q).all())
    n = 0
    for uid, started, status in rows:
        u = users.get_user(uid)
        if u and status not in ACTIVE and now >= started + config.TRIAL1_DAYS * DAY and u["plan"] == config.TRIAL_PLAN:
            users.set_plan(uid, "free")
            n += 1
    return n


# ---------------------------------------------------------------- talking to Stripe
def _post(path, form, session=None):
    import requests
    s = session or requests
    r = s.post(API + path, data=form, auth=(config.STRIPE_SECRET_KEY, ""), timeout=15)
    try:
        j = r.json()
    except ValueError:
        j = {}
    if r.status_code != 200 or not isinstance(j, dict):
        raise ValueError("the payment service did not accept that, try again later")
    return j


def cancel_for_delete(uid, session=None):
    """The person deletes the account: end their paid subscription at Stripe first so they are never charged again.
    Returns True if one was ended. Raises ValueError (and the account is NOT deleted) if Stripe could not be reached or refused."""
    b = get(uid)
    if not enabled() or not b["sub"] or b["status"] not in ACTIVE:
        return False
    import requests
    s = session or requests
    try:
        r = s.delete(f"{API}/subscriptions/{b['sub']}", auth=(config.STRIPE_SECRET_KEY, ""), timeout=15)
        code = r.status_code
    except Exception:       # noqa: BLE001 - any network problem means: do not delete yet
        code = 0
    if code not in (200, 404):          # 404: Stripe no longer knows it, nothing left to charge
        raise ValueError("we could not end your subscription, so the account was not deleted. Please try again in a little while")
    _save(uid, status="canceled")
    return True


def _get(path, session=None):
    import requests
    s = session or requests
    r = s.get(API + path, auth=(config.STRIPE_SECRET_KEY, ""), timeout=15)
    j = r.json()
    if r.status_code != 200 or not isinstance(j, dict):
        raise ValueError("the payment service did not answer")
    return j


def stripe_price(plan, session=None):
    """What Stripe really charges for this plan: {'cents', 'currency'}, or None if it cannot be asked (then nothing is blocked)."""
    try:
        j = _get("/prices/" + str(config.STRIPE_PRICES.get(plan, "")), session)
        return {"cents": int(j["unit_amount"]), "currency": str(j["currency"])}
    except Exception:       # noqa: BLE001 - not reachable or odd answer: unknown
        return None


def stripe_coupon(coupon_id, session=None):
    """The coupon as Stripe has it (duration, duration_in_months, percent_off, amount_off), or None if it cannot be asked."""
    try:
        return _get("/coupons/" + str(coupon_id), session)
    except Exception:       # noqa: BLE001
        return None


def _page(j):
    url = j.get("url")
    if not isinstance(url, str) or not url.startswith("https://"):
        raise ValueError("the payment service did not answer properly, try again later")
    return url


def checkout(u, plan, session=None, now=None):
    """The address of a Stripe Checkout page for this plan."""
    if not enabled():
        raise ValueError("payments are not switched on yet")
    if plan not in PAID or not config.STRIPE_PRICES.get(plan):
        raise ValueError("pick Pro or Pro Max")
    if not config.PUBLIC_URL:
        raise ValueError("payments are not set up yet")
    b = get(u["id"])
    if b["status"] in ACTIVE:
        raise ValueError("you already have a plan: use manage billing")
    uid = str(u["id"])
    form = {"mode": "subscription", "line_items[0][price]": config.STRIPE_PRICES[plan], "line_items[0][quantity]": "1",
            "client_reference_id": uid, "success_url": config.PUBLIC_URL + "/?billing=ok", "cancel_url": config.PUBLIC_URL + "/?billing=cancel",
            "metadata[plan]": plan, "metadata[uid]": uid, "subscription_data[metadata][plan]": plan, "subscription_data[metadata][uid]": uid}
    live = pricing.list_cents(plan)
    if live is not None:                                 # what is shown must be what is charged
        got = stripe_price(plan, session)
        if got and got["cents"] != live:
            raise ValueError("the price is being updated, please try again later")
    coupon, offer = pricing.coupon_for(plan, now)
    if coupon:                                       # the offer price for the months the owner set (a coupon made in Stripe)
        form["discounts[0][coupon]"] = coupon
        form["metadata[promo]"] = str(offer["id"])
    pricing.note_checkout(u["id"], plan, offer if coupon else None, now)
    if b["customer"]:
        form["customer"] = b["customer"]
    else:
        form["customer_email"] = u["email"]
    if trial_state(u, now)["available2"]:
        form["subscription_data[trial_period_days]"] = str(config.TRIAL2_DAYS)
        form["payment_method_collection"] = "always"
        form["metadata[trial2]"] = "1"
    return _page(_post("/checkout/sessions", form, session))


def portal(u, session=None):
    """The address of Stripe's page where the person changes card, plan or cancels."""
    if not enabled():
        raise ValueError("payments are not switched on yet")
    b = get(u["id"])
    if not b["customer"]:
        raise ValueError("you have no subscription yet")
    if not config.PUBLIC_URL:
        raise ValueError("payments are not set up yet")
    return _page(_post("/billing_portal/sessions", {"customer": b["customer"], "return_url": config.PUBLIC_URL + "/"}, session))


# ---------------------------------------------------------------- what Stripe tells us
def verify(payload, header, now=None, secret=None):
    """Stripe's signature check: header 't=<time>,v1=<hmac>[,v1=...]', hmac = SHA-256 of '<time>.<body>' with the signing secret."""
    now = now if now is not None else time.time()
    secret = config.STRIPE_WEBHOOK_SECRET if secret is None else secret
    if not secret or not isinstance(payload, (bytes, bytearray)) or not isinstance(header, str):
        return False
    t, sigs = None, []
    for part in header.split(","):
        k, _, v = part.strip().partition("=")
        if k == "t":
            t = v
        elif k == "v1":
            sigs.append(v)
    try:
        ts = int(t)
    except (TypeError, ValueError):
        return False
    if abs(now - ts) > TOLERANCE or not sigs:
        return False
    want = hmac.new(secret.encode(), f"{ts}.".encode() + bytes(payload), hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(want, s) for s in sigs)


def plan_of_price(price_id):
    for plan, pid in config.STRIPE_PRICES.items():
        if pid and pid == price_id:
            return plan
    return None


def _first_price(sub):
    try:
        return sub["items"]["data"][0]["price"]["id"]
    except (KeyError, IndexError, TypeError):
        return None


def _apply(uid, status, plan, now, lock=True):
    """Set the person's plan from a subscription status. The locked offer months start with the first real payment (status 'active'), not in a free trial."""
    if status in ACTIVE and plan in PAID:
        users.set_plan(uid, plan)
        if lock and status in ("active", "past_due"):
            pricing.confirm_lock(uid, plan, now)
    elif status in ENDED:
        users.set_plan(uid, fallback_plan(uid, now))
        pricing.clear_lock(uid)


def handle(event, now=None):
    """One verified event. Returns True if it changed something. The same event twice changes nothing the second time."""
    now = now if now is not None else time.time()
    eid, kind, obj = event.get("id"), event.get("type"), (event.get("data") or {}).get("object")
    if not isinstance(eid, str) or not isinstance(kind, str) or not isinstance(obj, dict):
        return False
    if kind not in ("checkout.session.completed", "customer.subscription.created", "customer.subscription.updated",
                    "customer.subscription.deleted", "invoice.payment_failed"):
        return False
    fresh = users._run(lambda s: db.insert_ignore(s, BillingEvent, {"id": eid, "created": now})) == 1
    if not fresh:
        return False
    try:
        return _handle(kind, obj, now)
    except Exception:
        users._run(lambda s: s.execute(sa.delete(BillingEvent).where(BillingEvent.id == eid)))      # not used up: Stripe sends it again
        raise


def _handle(kind, obj, now):
    md = obj.get("metadata") if isinstance(obj.get("metadata"), dict) else {}
    try:
        meta_uid = int(md.get("uid"))
    except (TypeError, ValueError):
        meta_uid = None
    if kind == "checkout.session.completed":
        try:
            ref = int(obj.get("client_reference_id"))
        except (TypeError, ValueError):
            ref = None
        uid = _find(obj.get("customer") or "", obj.get("subscription") or "", ref)
        plan = md.get("plan")
        if uid is None or obj.get("mode") != "subscription" or plan not in PAID:
            return False
        keep = {"customer": obj.get("customer") or "", "sub": obj.get("subscription") or "", "plan": plan, "status": "active"}
        if md.get("trial2") == "1":
            keep["trial2_used"] = True
        _save(uid, **keep)
        _apply(uid, "active", plan, now, lock=md.get("trial2") != "1")
        return True
    if kind == "invoice.payment_failed":
        uid = _find(obj.get("customer") or "", obj.get("subscription") or "")
        if uid is None:
            return False
        _save(uid, status="past_due")
        return True
    # customer.subscription.created / updated / deleted
    uid = _find(obj.get("customer") or "", obj.get("id") or "", meta_uid)
    if uid is None:
        return False
    status = "canceled" if kind == "customer.subscription.deleted" else obj.get("status")
    plan = plan_of_price(_first_price(obj)) or md.get("plan")
    if plan not in PAID:
        plan = get(uid)["plan"]
    if status == "incomplete":
        return False
    period = obj.get("current_period_end")
    _save(uid, customer=obj.get("customer") or get(uid)["customer"], sub=obj.get("id") or get(uid)["sub"], status=str(status or ""), plan=plan or "",
          period_end=float(period) if isinstance(period, (int, float)) and not isinstance(period, bool) else None)
    _apply(uid, status, plan, now)
    return True


def receive(payload, header, now=None):
    """The webhook: (http status, text). 200 for everything we could verify, even events we do not use."""
    if not webhook_enabled():
        return 503, "payments are not switched on"
    if not verify(payload, header, now):
        return 400, "bad signature"
    try:
        event = json.loads(bytes(payload).decode("utf-8"))
    except ValueError:
        return 400, "bad body"
    if not isinstance(event, dict):
        return 400, "bad body"
    handle(event, now)
    return 200, "ok"


# ---------------------------------------------------------------- for the app
def _lock_if_same_plan(uid, b, now):
    """The offer terms the person keeps, shown only while they are subscribed to the plan the offer was for."""
    lock = pricing.lock_of(uid, now)
    return lock if lock and b["status"] in ACTIVE and lock["plan"] == b["plan"] else None


def status(u, now=None):
    b = get(u["id"])
    return {"payments": enabled(), "subscribed": b["status"] in ACTIVE, "status": b["status"], "plan": b["plan"] if b["status"] in ACTIVE else "",
            "paid_plans": [p for p in PAID if config.STRIPE_PRICES.get(p)], "prices": {p: config.PRICE_TEXT.get(p, "") for p in PAID}, "pricing": pricing.view(now), "lock": _lock_if_same_plan(u["id"], b, now),
            "trial": trial_state(u, now)}
