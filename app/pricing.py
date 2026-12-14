"""Prices the owner sets in the admin panel. The monthly price of each paid plan is FIXED (the normal price). An offer is a lower price
that a person keeps for a number of months (for example 24) if they sign up between two dates. After those months they pay the normal price.

The charge itself is made by Stripe. For an offer, the owner makes one coupon in Stripe (a percentage off, for the same number of months)
and types its ID here. Without a coupon a real checkout cannot give the offer price, so then the offer is not shown to people.
Written from Stripe's public documentation; not run against the real Stripe.
"""
import json
import re
import time
from datetime import datetime

from . import config, plans, users

PAID = ("basic", "max")
_COUPON = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")


def _rules():
    try:
        r = json.loads(users.kv_get("price:rules") or "{}")
    except ValueError:
        r = {}
    r.setdefault("currency", "USD")
    r.setdefault("list", {"basic": None, "max": None})
    r.setdefault("promos", [])
    r.setdefault("next", 1)
    r.setdefault("log", [])
    return r


def _save(r, who, what, now=None):
    r["log"] = ([{"t": int(now or time.time()), "who": who, "what": what}] + r["log"])[:60]
    users.kv_set("price:rules", json.dumps(r))


def _cents(v, what):
    if v is None or str(v).strip() == "":
        return None
    try:
        x = float(str(v).strip().replace(",", ""))
    except ValueError:
        raise ValueError(f"{what} must be a number")
    if not 0 <= x <= 100000:
        raise ValueError(f"{what} must be between 0 and 100000")
    return int(round(x * 100))


def _day(v, what):
    try:
        return datetime.strptime(str(v or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"{what} must be a date (YYYY-MM-DD)")


def set_list(who, b, now=None):
    r = _rules()
    cur = str(b.get("currency") or r["currency"]).strip().upper()
    if not re.match(r"^[A-Z]{3}$", cur):
        raise ValueError("currency must be 3 letters, for example USD")
    new = {p: _cents(b.get(p), "the price") for p in PAID}
    for pr in r["promos"]:                                   # an offer must stay lower than the normal price
        lp = new.get(pr["plan"])
        if lp is None or pr["price_cents"] >= lp:
            raise ValueError(f"the offer '{pr['name'] or pr['id']}' would no longer be lower than the normal price: remove it first")
    for plan in PAID:                                         # changing a normal price changes what people in an offer pay (their coupon is a percentage), so not while any are in one
        if new[plan] != r["list"].get(plan) and r["list"].get(plan) is not None:
            n = people_in_offer(plan, now)
            if n:
                raise ValueError(f"{n} people are in an offer on {'Pro' if plan == 'basic' else 'Pro Max'}. Changing its normal price would change what they pay. Wait until their offers end")
    today = _today(now)
    for plan in PAID:                                         # an offer that can still be taken has a coupon worked out from the normal price: remove it first
        if new[plan] != r["list"].get(plan) and r["list"].get(plan) is not None:
            live = [x for x in r["promos"] if x["plan"] == plan and x["coupon"] and x["end"] >= today]
            if live:
                raise ValueError(f"the offer '{live[0]['name'] or live[0]['id']}' on {'Pro' if plan == 'basic' else 'Pro Max'} still runs and its Stripe coupon was made for the old normal price: remove the offer first")
    bad = _stripe_differs(new, cur)
    if bad:
        raise ValueError(bad)
    r["currency"], r["list"] = cur, new
    _save(r, who, "normal prices: " + ", ".join(f"{p} {'not set' if new[p] is None else new[p] / 100}" for p in PAID) + f" {cur}", now)
    return admin_view()


def _stripe_differs(new, cur):
    """When payments are on: does Stripe charge what the owner types here? A message if not, else ''. If Stripe cannot be asked, it is checked again at checkout."""
    if not config.STRIPE_SECRET_KEY:
        return ""
    from . import billing
    for plan in PAID:
        if new.get(plan) is None or not config.STRIPE_PRICES.get(plan):
            continue
        got = billing.stripe_price(plan)
        if got and (got["cents"] != new[plan] or got["currency"].upper() != cur):
            label = "Pro" if plan == "basic" else "Pro Max"
            return f"Stripe charges {got['currency'].upper()} {got['cents'] / 100:g} for {label}, not {cur} {new[plan] / 100:g}. Change the price in Stripe, or type the same price here"
    return ""


def _stripe_coupon_differs(coupon, plan, price, months, lp):
    """When payments are on: is the Stripe coupon really this offer (same months, same final price)? A message if not, else ''."""
    if not config.STRIPE_SECRET_KEY or not coupon:
        return ""
    from . import billing
    c = billing.stripe_coupon(coupon)
    if not c:
        return ""
    if c.get("duration") != "repeating" or c.get("duration_in_months") != months:
        return f"the Stripe coupon is not for {months} months (it is '{c.get('duration')}' {c.get('duration_in_months') or ''})".replace("  ", " ")
    if c.get("percent_off") is not None:
        final = lp * (1 - float(c["percent_off"]) / 100)
    elif c.get("amount_off") is not None:
        final = lp - int(c["amount_off"])
    else:
        return "the Stripe coupon has no discount"
    if abs(final - price) > 1.01:
        return f"the Stripe coupon gives a price of {final / 100:.2f}, not {price / 100:.2f}"
    return ""


def people_in_offer(plan, now=None):
    """How many people keep an offer price on this plan right now (a locked offer that has started and has not run out)."""
    n, t = 0, time.time() if now is None else now
    for k, v in users.kv_prefix("price:lock:"):
        try:
            d = json.loads(v or "{}")
        except ValueError:
            continue
        if d and d.get("plan") == plan and d.get("until") and d["until"] > t:
            n += 1
    return n


def add_promo(who, b, now=None):
    r = _rules()
    plan = str(b.get("plan") or "")
    if plan not in PAID:
        raise ValueError("pick Pro or Pro Max")
    lp = r["list"].get(plan)
    if lp is None:
        raise ValueError("set the normal price of this plan first")
    price = _cents(b.get("price"), "the offer price")
    if price is None or price >= lp:
        raise ValueError("the offer price must be lower than the normal price")
    try:
        months = int(str(b.get("months")).strip())
    except ValueError:
        raise ValueError("months must be a whole number")
    if not 1 <= months <= 120:
        raise ValueError("months must be between 1 and 120")
    start, end = _day(b.get("start"), "start"), _day(b.get("end"), "end")
    if end < start:
        raise ValueError("the end date is before the start date")
    coupon = str(b.get("coupon") or "").strip()
    if coupon and not _COUPON.match(coupon):
        raise ValueError("the Stripe coupon ID has letters, numbers, - and _ only")
    bad = _stripe_coupon_differs(coupon, plan, price, months, lp)
    if bad:
        raise ValueError(bad)
    p = {"id": r["next"], "plan": plan, "name": str(b.get("name") or "").strip()[:80], "price_cents": price, "months": months,
         "start": start.isoformat(), "end": end.isoformat(), "coupon": coupon}
    r["next"] += 1
    r["promos"].append(p)
    _save(r, who, f"offer {p['name'] or p['id']}: {plan} {price / 100} for {months} months, sign up {p['start']} to {p['end']}", now)
    return admin_view()


def del_promo(who, pid, now=None):
    r = _rules()
    keep = [p for p in r["promos"] if p["id"] != pid]
    if len(keep) == len(r["promos"]):
        raise ValueError("no such offer")
    r["promos"] = keep
    _save(r, who, f"offer {pid} removed", now)
    return admin_view()


def _today(now=None):
    """The day an offer is judged by: Singapore time, the same as the plan promotions."""
    return datetime.fromtimestamp(now or time.time(), plans.SGT).date().isoformat()


def _live(p, today):
    return p["start"] <= today <= p["end"]


def _shown(p):
    """An offer is shown to people when a real checkout can give it (a coupon is set) or when payments are not switched on at all."""
    return bool(p["coupon"]) or not config.STRIPE_SECRET_KEY


def offer_for(plan, now=None):
    """The offer a new subscriber would get today for this plan (or None)."""
    r = _rules()
    today = _today(now)
    live = [p for p in r["promos"] if p["plan"] == plan and _live(p, today) and _shown(p)]
    if not live or r["list"].get(plan) is None:
        return None
    p = sorted(live, key=lambda x: (x["start"], x["id"]))[-1]
    lp = r["list"][plan]
    return dict(p, list_cents=lp, discount_pct=int(round((1 - p["price_cents"] / lp) * 100)), currency=r["currency"])


def view(now=None):
    """What people see: the normal price of each plan and the offer, if there is one."""
    r = _rules()
    out = {}
    for p in PAID:
        lp = r["list"].get(p)
        o = offer_for(p, now)
        out[p] = {"list_cents": lp, "text": config.PRICE_TEXT.get(p, "") if lp is None else None,
                  "offer": None if not o else {"price_cents": o["price_cents"], "months": o["months"], "ends": o["end"], "name": o["name"], "discount_pct": o["discount_pct"]}}
    return {"currency": r["currency"], "plans": out}


def list_cents(plan):
    """The normal price the owner typed for this plan (None if not set)."""
    return _rules()["list"].get(plan)


def coupon_for(plan, now=None):
    o = offer_for(plan, now)
    return (o["coupon"], o) if o and o["coupon"] else ("", o)


# ---------------------------------------------------------------- the price a person keeps
def _lock_key(uid):
    return f"price:lock:{uid}"


def note_checkout(uid, plan, offer, now=None):
    """Remember, when a checkout starts, which terms the person was shown. It becomes final only when the payment goes through."""
    if not offer:
        users.kv_set(_lock_key(uid), json.dumps({}))
        return
    users.kv_set(_lock_key(uid), json.dumps({"plan": plan, "promo_id": offer["id"], "name": offer["name"], "price_cents": offer["price_cents"],
                                             "list_cents": offer["list_cents"], "months": offer["months"], "currency": offer["currency"], "since": 0, "until": 0}))


def confirm_lock(uid, plan, now=None):
    """The payment went through: start the locked months now."""
    from .affiliate import add_months
    try:
        d = json.loads(users.kv_get(_lock_key(uid)) or "{}")
    except ValueError:
        d = {}
    if d and d.get("plan") == plan and not d.get("since"):
        now = int(now or time.time())
        d["since"], d["until"] = now, add_months(now, int(d["months"]))
        users.kv_set(_lock_key(uid), json.dumps(d))


def clear_lock(uid):
    users.kv_set(_lock_key(uid), json.dumps({}))


def lock_of(uid, now=None):
    """The terms the person keeps, while they still run: {plan, price_cents, list_cents, until, currency} or None."""
    try:
        d = json.loads(users.kv_get(_lock_key(uid)) or "{}")
    except ValueError:
        return None
    if d and d.get("until") and d["until"] > (now or time.time()):
        return {k: d[k] for k in ("plan", "name", "price_cents", "list_cents", "months", "currency", "since", "until")}
    return None


def admin_view():
    r = _rules()
    today = _today()
    return {"currency": r["currency"], "list": r["list"], "today": today, "log": r["log"], "stripe_on": bool(config.STRIPE_SECRET_KEY),
            "promos": [dict(p, live=_live(p, today), shown=_shown(p)) for p in sorted(r["promos"], key=lambda x: x["start"])]}
