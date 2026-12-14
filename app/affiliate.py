"""The affiliate program: everyone has an ID, a person may join (and leave) the program, a new person may sign up with an ID,
and the admin keeps the bonus rules. The app only RECORDS who brought whom and what bonus is owed; it never sends money.

Percentages are kept in hundredths of a percent (50 % = 5000), money in cents. A blank percentage means "not set": no bonus is worked out yet.
Rules (admin): a default, promotions with dates, and an own deal for one person. Each has: new sign-up %, ongoing %, and
for how many ongoing payments the ongoing % is paid (blank = no end). The new sign-up % is fixed on the day the person signs up.
"""
import json
import math
import re
import secrets
import time
from datetime import datetime, timezone

from sqlalchemy import delete, func, select, update

from . import billing, plans, users
from .models import AffEvent, AffMember, AffPayment, Notice, Referral, User

_ALPHA = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"          # no 0 O 1 I L: nothing to mix up when typing or reading aloud
_CODE = re.compile(r"^TA-[2-9A-HJKMNP-Z]{6}$")
CURRENCY = "USD"


def _run(fn):
    return users._run(fn)


# ---------------------------------------------------------------- the ID of every person
def clean_code(text):
    """What a person typed, tidied: capitals, no spaces; 'ta7k3q9x' and 'TA-7K3Q9X' are the same. '' when empty."""
    t = re.sub(r"[\s\-_]", "", str(text or "").upper())
    if t.startswith("TA"):
        t = t[2:]
    return "TA-" + t if t else ""


def _new_code(s):
    while True:
        c = "TA-" + "".join(secrets.choice(_ALPHA) for _ in range(6))
        if not s.execute(select(User.id).where(User.ref_id == c)).first():
            return c


def ref_id_of(uid):
    """The person's ID; made now if they do not have one yet."""
    def go(s):
        r = s.execute(select(User.ref_id).where(User.id == uid)).first()
        if r is None:
            return ""
        if r[0]:
            return r[0]
        c = _new_code(s)
        s.execute(update(User).where(User.id == uid).values(ref_id=c))
        return c
    return _run(go)


def assign_missing():
    """Give an ID to every account that has none (at start-up). Returns how many."""
    def go(s):
        ids = [r[0] for r in s.execute(select(User.id).where(User.ref_id == "")).all()]
        for i in ids:
            s.execute(update(User).where(User.id == i).values(ref_id=_new_code(s)))
        return len(ids)
    return _run(go)


def uid_of_code(code):
    c = clean_code(code)
    if not _CODE.match(c):
        return None
    r = _run(lambda s: s.execute(select(User.id).where(User.ref_id == c)).first())
    return r[0] if r else None


# ---------------------------------------------------------------- join and leave
def is_member(uid):
    r = _run(lambda s: s.get(AffMember, uid))
    return bool(r and r.active)


def _active_at(s, uid, at):
    """Was the person in the program at that time? Decided by the last join or leave before it."""
    ev = s.execute(select(AffEvent.kind).where(AffEvent.user_id == uid, AffEvent.at <= at).order_by(AffEvent.at.desc(), AffEvent.id.desc())).first()
    return bool(ev and ev[0] == "join")


def paying(uid):
    """A real paying customer: the subscription is active (a trial is not paying)."""
    return billing.get(uid)["status"] in ("active", "past_due")


def add_months(ts, n):
    d = datetime.fromtimestamp(ts, timezone.utc)
    y, mo = divmod(d.month - 1 + n, 12)
    y, mo = d.year + y, mo + 1
    day = min(d.day, [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][mo - 1])
    return int(d.replace(year=y, month=mo, day=day).timestamp())


def _member_ok(m, now):
    """May this member stay in the program? Yes while the admin's free period runs, or while they pay."""
    return bool(m.granted_until and m.granted_until > now) or paying(m.user_id)


def can_join(uid, now=None):
    """(True, "") or (False, why). A person joins on their own only when they pay."""
    return (True, "") if paying(uid) else (False, "only paying customers can join. You can also be chosen by us")


def self_join(uid, now=None):
    ok, why = can_join(uid, now)
    if not ok:
        raise ValueError(why)
    return join(uid, now)


def join(uid, now=None, granted_until=0, via="self"):
    """Put a person in the program (no check: self_join and appoint do the checks)."""
    now = int(now or time.time())

    def go(s):
        m = s.get(AffMember, uid)
        if m and m.active:
            if granted_until and via == "admin":
                m.granted_until, m.via = granted_until, "admin"
            return False
        if m:
            m.active, m.since, m.granted_until, m.via = 1, now, granted_until, via
        else:
            s.add(AffMember(user_id=uid, active=1, since=now, left_at=0, granted_until=granted_until, via=via))
        s.add(AffEvent(user_id=uid, at=now, kind="join"))
        return True
    done = _run(go)
    ref_id_of(uid)
    return done


def appoint(who, b, now=None):
    """The admin chooses a person (ID or email): free access for some months (default 12), then they must pay."""
    now = int(now or time.time())
    uid = _find_person(b.get("who"))
    n = _months(b.get("months")) or 12
    until = add_months(now, n)
    join(uid, now, granted_until=until, via="admin")
    day = datetime.fromtimestamp(until, timezone.utc).strftime("%d %b %Y")
    add_notice(uid, "aff_chosen", {"date": day})
    _mail(uid, "You were chosen for the referral program",
          f"You were chosen for the referral program. Your access is free until {day}. After that you need an active subscription to stay in.")
    r = _rules()
    _save(r, who, f"chose {_name(uid)} as affiliate, free until {day}", now)
    return admin_view()


def forget(uid, now=None):
    """The person deletes their account: they leave the program first (so the people they brought are told and no bonus is worked out for them any more),
    and their own notices are dropped. The money records stay, as a ledger must."""
    left = leave(uid, now)
    _run(lambda s: s.execute(delete(Notice).where(Notice.user_id == uid)))
    return left


def remove(who, uid, now=None):
    """The admin takes a person out of the program. They and the people they brought are told (the same as a leave)."""
    uid = _id(uid)
    if not leave(uid, now):
        raise ValueError("this person is not in the program")
    r = _rules()
    _save(r, who, f"took {_name(uid)} out of the program", now)
    return admin_view()


def expire_lapsed(now=None):
    """Anyone whose free period ended and who does not pay leaves the program (told, with the date). Returns how many."""
    now = int(now or time.time())
    rows = _run(lambda s: [(m.user_id, m.granted_until) for m in s.execute(select(AffMember).where(AffMember.active == 1)).scalars().all()
                           if not _member_ok(m, now)])
    for uid, until in rows:
        leave(uid, min(now, until) if until else now, lapsed=True)
    return len(rows)


def owed_cents(uid):
    return _run(lambda s: int(s.execute(select(func.coalesce(func.sum(AffPayment.commission), 0)).where(
        AffPayment.referrer_id == uid, AffPayment.status == "owed")).scalar() or 0))


def ready_cents(uid, now=None):
    """What can be paid out now: bonuses (and refund deductions) whose holding period is over."""
    now = int(now or time.time())
    return _run(lambda s: int(s.execute(select(func.coalesce(func.sum(AffPayment.commission), 0)).where(
        AffPayment.referrer_id == uid, AffPayment.status == "owed", AffPayment.hold_until <= now)).scalar() or 0))


def paid_cents(uid):
    return _run(lambda s: int(s.execute(select(func.coalesce(func.sum(AffPayment.commission), 0)).where(
        AffPayment.referrer_id == uid, AffPayment.status == "paid")).scalar() or 0))


def money(cents):
    return f"{CURRENCY} {cents / 100:,.2f}"


def leave(uid, now=None, lapsed=False):
    """Leave the program. Bonus already earned stays owed. From now on new payments of the people they brought earn no bonus.
    The person and every person they brought get a notice (and an email when email is set up), so nobody is surprised later."""
    now = int(now or time.time())

    def go(s):
        m = s.get(AffMember, uid)
        if not m or not m.active:
            return None
        m.active, m.left_at = 0, now
        s.add(AffEvent(user_id=uid, at=now, kind="leave"))
        return [r[0] for r in s.execute(select(Referral.referred_id).where(Referral.referrer_id == uid)).all()]
    referred = _run(go)
    if referred is None:
        return False
    day = datetime.fromtimestamp(now, timezone.utc).strftime("%d %b %Y %H:%M UTC")
    owed = owed_cents(uid)
    if lapsed:
        add_notice(uid, "aff_lapsed", {"date": day, "owed": money(owed)})
        _mail(uid, "Your referral access ended",
              f"Your referral access ended on {day} because there is no active subscription.\n\nBonus you already earned stays yours: {money(owed)} is still to be paid.\n"
              "New payments of the people you brought earn no bonus from this date. Subscribe to join again.")
    else:
        add_notice(uid, "aff_left_you", {"date": day, "owed": money(owed)})
        _mail(uid, "You left the referral program",
              f"You left the referral program on {day}.\n\nBonus you already earned stays yours: {money(owed)} is still to be paid.\n"
              "New payments of the people you brought earn no bonus from this date. You can join again at any time.")
    for r in referred:
        add_notice(r, "aff_left_ref", {"date": day})
        _mail(r, "About the person who referred you",
              f"The person who referred you left the referral program on {day}.\n\nYour account and your service continue as normal. Nothing changes for you.")
    return True


# ---------------------------------------------------------------- notices
def add_notice(uid, kind, data, now=None):
    _run(lambda s: s.add(Notice(user_id=uid, at=int(now or time.time()), kind=kind, data=json.dumps(data), seen=0)))


def notices_of(uid):
    rows = _run(lambda s: s.execute(select(Notice.id, Notice.at, Notice.kind, Notice.data).where(
        Notice.user_id == uid, Notice.seen == 0).order_by(Notice.id)).all())
    return [{"id": r[0], "at": r[1], "kind": r[2], "data": json.loads(r[3] or "{}")} for r in rows]


def dismiss(uid, nid):
    nid = _id(nid)
    _run(lambda s: s.execute(update(Notice).where(Notice.id == nid, Notice.user_id == uid).values(seen=1)))


def _mail(uid, subject, text):
    """Best effort: a short email to the account address. Nothing happens (and nothing breaks) when email is not set up."""
    try:
        from . import email_alerts
        st = email_alerts.get(uid)              # only the address the person has confirmed; the account email is not confirmed yet, so it is never used
        if st and st["confirmed"] and st["address"]:
            email_alerts.send_raw(st["address"], subject, text, "<p>" + text.replace("\n\n", "</p><p>").replace("\n", "<br>") + "</p>", {})
    except Exception:
        pass


# ---------------------------------------------------------------- the admin's rules
def _bp(v, what="percentage"):
    if v is None or str(v).strip() == "":
        return None
    try:
        x = float(str(v).strip().rstrip("%"))
    except ValueError:
        raise ValueError(f"{what} must be a number")
    if not 0 <= x <= 100:
        raise ValueError(f"{what} must be between 0 and 100")
    return int(round(x * 100))


NO_LIMIT = 0              # an own deal with months = 0 means "no limit" (a blank column means "use the default")


def _months(v):
    if v is None or str(v).strip() == "":
        return None
    try:
        n = int(str(v).strip())
    except ValueError:
        raise ValueError("months must be a whole number")
    if not 1 <= n <= 600:
        raise ValueError("months must be between 1 and 600")
    return n


def _id(v):
    """An id sent by the screen: a whole number in a sensible range, else a plain message (never a server error)."""
    if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= 2 ** 53:
        raise ValueError("no such item")
    return v


def _cents(v, what):
    """Money typed by the admin -> cents. Only a plain finite number: 'inf', 'nan' and absurd sizes are refused with a message."""
    try:
        x = float(str(v).strip().replace(",", ""))
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a number")
    if not math.isfinite(x) or not 0 < x <= 10_000_000:
        raise ValueError(f"{what} must be more than 0 and at most 10,000,000")
    return int(round(x * 100))


def _day(v, what):
    try:
        return datetime.strptime(str(v or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"{what} must be a date (YYYY-MM-DD)")


def _rules():
    try:
        r = json.loads(users.kv_get("aff:rules") or "{}")
    except ValueError:
        r = {}
    r.setdefault("default", {"signup_bp": None, "ongoing_bp": None, "months": None})
    r.setdefault("promos", [])
    r.setdefault("over", {})
    r.setdefault("money", {"hold_days": None, "min_cents": None, "payout_day": None})
    r.setdefault("log", [])
    r.setdefault("next", 1)
    return r


def _save(r, who, what, now=None):
    r["log"] = ([{"t": int(now or time.time()), "who": who, "what": what}] + r["log"])[:60]
    users.kv_set("aff:rules", json.dumps(r))


def set_money(who, b, now=None):
    """The money rules: holding days (a bonus can be paid only after them), the smallest payout, the day of the month it is paid. Blank = off."""
    def whole(v, what, lo, hi):
        if v is None or str(v).strip() == "":
            return None
        try:
            n = int(str(v).strip())
        except ValueError:
            raise ValueError(f"{what} must be a whole number")
        if not lo <= n <= hi:
            raise ValueError(f"{what} must be between {lo} and {hi}")
        return n
    mn = _cents(b.get("min"), "the smallest payout") if str(b.get("min") or "").strip() else None
    r = _rules()
    r["money"] = {"hold_days": whole(b.get("hold"), "holding days", 1, 365), "min_cents": mn, "payout_day": whole(b.get("day"), "payout day", 1, 28)}
    mo = r["money"]
    _save(r, who, "money rules: holding " + ("none" if mo["hold_days"] is None else f"{mo['hold_days']} days") + ", smallest payout " +
          ("none" if mn is None else money(mn)) + ", payout day " + ("not set" if mo["payout_day"] is None else str(mo["payout_day"])), now)
    return admin_view()


def set_default(who, b, now=None):
    r = _rules()
    r["default"] = {"signup_bp": _bp(b.get("signup"), "new sign-up %"), "ongoing_bp": _bp(b.get("ongoing"), "ongoing %"), "months": _months(b.get("months"))}
    _save(r, who, "default: " + _txt(r["default"]), now)
    return admin_view()


def add_promo(who, b, now=None):
    r = _rules()
    start, end = _day(b.get("start"), "start"), _day(b.get("end"), "end")
    if end < start:
        raise ValueError("the end date is before the start date")
    p = {"id": r["next"], "name": str(b.get("name") or "").strip()[:80], "start": start.isoformat(), "end": end.isoformat(),
         "signup_bp": _bp(b.get("signup"), "new sign-up %"), "ongoing_bp": _bp(b.get("ongoing"), "ongoing %"), "months": _months(b.get("months"))}
    if p["signup_bp"] is None and p["ongoing_bp"] is None:
        raise ValueError("fill at least one percentage")
    r["next"] += 1
    r["promos"].append(p)
    _save(r, who, f"promotion {p['name'] or p['id']}: {p['start']} to {p['end']}, " + _txt(p), now)
    return admin_view()


def del_promo(who, pid, now=None):
    pid = _id(pid)
    r = _rules()
    keep = [p for p in r["promos"] if p["id"] != pid]
    if len(keep) == len(r["promos"]):
        raise ValueError("no such promotion")
    r["promos"] = keep
    _save(r, who, f"promotion {pid} removed", now)
    return admin_view()


def set_override(who, b, now=None):
    """An own deal for one person (looked up by their ID or email). All three blank = the deal is removed."""
    uid = _find_person(b.get("who"))
    r = _rules()
    months = _months(b.get("months"))
    if b.get("nolimit") is True:                 # "no limit" for this person even if the default has a limit: stored as 0
        if months is not None:
            raise ValueError("choose either a number of payments or no limit, not both")
        months = NO_LIMIT
    d = {"signup_bp": _bp(b.get("signup"), "new sign-up %"), "ongoing_bp": _bp(b.get("ongoing"), "ongoing %"), "months": months}
    if all(v is None for v in d.values()):
        r["over"].pop(str(uid), None)
        _save(r, who, f"own deal removed for {_name(uid)}", now)
    else:
        r["over"][str(uid)] = d
        _save(r, who, f"own deal for {_name(uid)}: " + _txt(d, own=True), now)
    return admin_view()


def _txt(d, own=False):
    f = lambda x: ("the default" if own else "not set") if x is None else f"{x / 100:g}%"
    m = d.get("months")
    ends = ("the default number of payments" if own else "no end") if m is None else "no end" if m == NO_LIMIT else f"{m} payments"
    return f"new sign-up {f(d.get('signup_bp'))}, ongoing {f(d.get('ongoing_bp'))}, for " + ends


def _name(uid):
    u = users.get_user(uid)
    return f"{u['email']} ({ref_id_of(uid)})" if u else str(uid)


def _find_person(text):
    t = str(text or "").strip()
    if not t:
        raise ValueError("enter an ID or an email")
    if "@" in t:
        r = _run(lambda s: s.execute(select(User.id).where(User.email == t.lower())).first())
        uid = r[0] if r else None
    else:
        uid = uid_of_code(t)
    if not uid:
        raise ValueError("no such account")
    return uid


def rates_for(referrer_id, at):
    """The rule in force on that time: the person's own deal, else a promotion that covers the day, else the default."""
    r = _rules()
    day = datetime.fromtimestamp(at, plans.SGT).date().isoformat()          # one rule for "a day": Singapore time, like the plan promotions
    live = [p for p in r["promos"] if p["start"] <= day <= p["end"]]
    d = r["default"]
    if live:
        p = sorted(live, key=lambda x: (x["start"], x["id"]))[-1]
        base = {"signup_bp": p["signup_bp"] if p["signup_bp"] is not None else d["signup_bp"],      # a promotion may fill only one column: the other comes from the default
                "ongoing_bp": p["ongoing_bp"] if p["ongoing_bp"] is not None else d["ongoing_bp"],
                "months": p["months"] if p["months"] is not None else d["months"], "source": "promotion " + (p["name"] or str(p["id"]))}
    else:
        base = dict(d, source="default")
    o = r["over"].get(str(referrer_id))
    if o:                                                                    # an own deal wins; a column left blank comes from the promotion or default, the same way
        base = {k: (o[k] if o.get(k) is not None else base[k]) for k in ("signup_bp", "ongoing_bp", "months")} | {"source": "own deal"}
        if base["months"] == NO_LIMIT:                                       # "no limit" chosen for this person
            base["months"] = None
    return base


# ---------------------------------------------------------------- sign-up with an ID
def check_code(code):
    """The referrer's account number for an ID typed at sign-up (None when the ID is empty). A wrong or inactive ID is an error."""
    if not str(code or "").strip():
        return None
    expire_lapsed()
    uid = uid_of_code(code)
    if not uid or not is_member(uid):
        raise ValueError("that referral ID is not active. Check it, or leave it empty")
    return uid


def attach(referred_id, referrer_id, code, now=None):
    now = int(now or time.time())
    if referred_id == referrer_id:
        return
    bp = rates_for(referrer_id, now)["signup_bp"]
    _run(lambda s: s.add(Referral(referred_id=referred_id, referrer_id=referrer_id, at=now, code=clean_code(code), signup_bp=bp)))


# ---------------------------------------------------------------- payments entered by the admin
def record_payment(who, b, now=None):
    expire_lapsed(now)
    uid = _find_person(b.get("who"))
    amount = _cents(b.get("amount"), "amount")
    at = int(now or time.time())
    if str(b.get("date") or "").strip():
        at = int(datetime.combine(_day(b.get("date"), "date"), datetime.min.time(), tzinfo=timezone.utc).timestamp()) + 12 * 3600
    note = str(b.get("note") or "").strip()[:120]

    def go(s):
        ref = s.get(Referral, uid)
        if not ref:
            raise ValueError("this person was not referred by anyone")
        first = not s.execute(select(AffPayment.id).where(AffPayment.referred_id == uid, AffPayment.kind == "signup")).first()
        kind = "signup" if first else "ongoing"
        row = AffPayment(referred_id=uid, referrer_id=ref.referrer_id, at=at, amount=amount, kind=kind, note=note)
        _price(s, row, ref)
        s.add(row)
        s.flush()
        return row.id, row.status, row.commission
    return _run(go)


def _price(s, row, ref):
    """Work out the bonus of one payment and set its status."""
    if not _active_at(s, row.referrer_id, row.at):
        row.pct_bp, row.commission, row.status = None, 0, "none"
        row.note = (row.note + " " if row.note else "") + "(the referrer was not in the program)"
        return
    rates = rates_for(row.referrer_id, row.at)
    if row.kind == "signup":
        bp = ref.signup_bp if ref.signup_bp is not None else rates["signup_bp"]      # fixed on the sign-up day; if it was blank then, today's rule is used
    else:
        bp = rates["ongoing_bp"]
        cap = rates["months"]
        before = s.execute(select(func.count(AffPayment.id)).where(AffPayment.referred_id == row.referred_id, AffPayment.kind == "ongoing",
                                                                 AffPayment.status.in_(("owed", "paid")), AffPayment.id != (row.id or 0))).scalar() or 0
        if cap is not None and before >= cap:
            row.pct_bp, row.commission, row.status = None, 0, "none"
            row.note = (row.note + " " if row.note else "") + "(ongoing bonus period is over)"
            return
    if bp is None:
        row.pct_bp, row.commission, row.status = None, 0, "norate"
        return
    row.pct_bp, row.commission, row.status = bp, int(row.amount * bp / 10000 + 0.5), "owed"
    hd = _rules()["money"].get("hold_days")
    row.hold_until = row.at + hd * 86400 if hd else 0


def recalc(who, now=None):
    """Work out again the payments that were saved before a percentage was set."""
    def go(s):
        n = 0
        for row in s.execute(select(AffPayment).where(AffPayment.status == "norate").order_by(AffPayment.at, AffPayment.id)).scalars():
            ref = s.get(Referral, row.referred_id)
            if ref:
                _price(s, row, ref)
                n += row.status != "norate"
        return n
    n = _run(go)
    r = _rules()
    _save(r, who, f"worked out again: {n} payments", now)
    return n


def mark_paid(who, pid, now=None):
    pid = _id(pid)
    t = int(now or time.time())

    def go(s):
        row = s.get(AffPayment, pid)
        if not row or row.status != "owed":
            raise ValueError("this payment is not waiting to be paid")
        if row.hold_until > t:
            raise ValueError("this bonus is still in the holding period until " + datetime.fromtimestamp(row.hold_until, timezone.utc).strftime("%d %b %Y"))
        row.status, row.paid_at = "paid", t
        return row.referrer_id
    _run(go)
    r = _rules()
    _save(r, who, f"bonus {pid} marked paid", now)
    return admin_view()


def payout(who, uid, now=None):
    """Pay out one person: every bonus (and refund deduction) past its holding period is marked paid, if the total reaches the smallest payout."""
    uid = _id(uid)
    t = int(now or time.time())
    mn = _rules()["money"].get("min_cents")

    def go(s):
        rows = s.execute(select(AffPayment).where(AffPayment.referrer_id == uid, AffPayment.status == "owed", AffPayment.hold_until <= t)).scalars().all()
        total = sum(x.commission for x in rows)
        if not rows or total <= 0:
            raise ValueError("nothing is ready to pay for this person")
        if mn is not None and total < mn:
            raise ValueError(f"the total {money(total)} is below the smallest payout {money(mn)}")
        for x in rows:
            x.status, x.paid_at = "paid", t
        return total
    total = _run(go)
    _save(_rules(), who, f"paid out {money(total)} to {_name(uid)}", t)
    return admin_view()


def refund(who, pid, now=None):
    """A payment was refunded or charged back: its bonus is taken back. Not yet paid: it is cancelled. Already paid: a minus row is added,
    which is taken off the next payout."""
    pid = _id(pid)
    t = int(now or time.time())

    def go(s):
        row = s.get(AffPayment, pid)
        if not row or row.kind == "refund":
            raise ValueError("no such payment")
        if row.status == "refunded" or s.execute(select(AffPayment.id).where(AffPayment.refund_of == pid)).first():
            raise ValueError("this payment was already refunded")
        if row.status == "paid":
            s.add(AffPayment(referred_id=row.referred_id, referrer_id=row.referrer_id, at=t, amount=-row.amount, kind="refund", pct_bp=row.pct_bp,
                             commission=-row.commission, status="owed", note=f"takes back payment {pid}", refund_of=pid))
            return "minus row"
        row.status = "refunded"
        return "cancelled"
    out = _run(go)
    _save(_rules(), who, f"payment {pid} refunded ({out})", t)
    return admin_view()


# ---------------------------------------------------------------- what people and the admin see
def mask(email):
    n, _, d = email.partition("@")
    return (n[:1] + "***@" + d) if d else "***"


def member_view(uid, link_base):
    expire_lapsed()
    code = ref_id_of(uid)
    m = _run(lambda s: s.get(AffMember, uid))
    active = bool(m and m.active)
    refs = _run(lambda s: s.execute(select(Referral.referred_id, Referral.at).where(Referral.referrer_id == uid).order_by(Referral.at.desc())).all())
    plan_of = {u["id"]: u for u in users.all_users()}
    pay = _run(lambda s: s.execute(select(AffPayment).where(AffPayment.referrer_id == uid).order_by(AffPayment.at.desc(), AffPayment.id.desc()).limit(50)).scalars().all())
    by = _run(lambda s: s.get(Referral, uid))
    out = {"ref_id": code, "active": active, "ever": bool(m), "link": f"{link_base}/?ref={code}" if active else "",
           "since": m.since if m else 0, "left_at": m.left_at if (m and not active) else 0,
           "referrals": [{"who": mask(plan_of[r[0]]["email"]) if r[0] in plan_of else "?", "at": r[1]} for r in refs[:100]], "count": len(refs),
           "owed": owed_cents(uid), "ready": ready_cents(uid), "paid": paid_cents(uid), "currency": CURRENCY, "money": _rules()["money"],
           "payments": [{"at": p.at, "amount": p.amount, "kind": p.kind, "pct": None if p.pct_bp is None else p.pct_bp / 100, "commission": p.commission, "status": p.status, "hold_until": p.hold_until} for p in pay],
           "referred_by": None, "can_join": can_join(uid)[0],
           "granted_until": m.granted_until if (m and active and m.granted_until > time.time()) else 0,
           "paying": paying(uid)}
    if by:
        out["referred_by"] = {"code": by.code, "at": by.at}
    return out


def admin_view():
    expire_lapsed()
    r = _rules()
    members = _run(lambda s: s.execute(select(AffMember).order_by(AffMember.since)).scalars().all())
    all_u = {u["id"]: u for u in users.all_users()}
    rows = []
    for m in members:
        u = all_u.get(m.user_id)
        if not u:
            continue
        cnt = _run(lambda s: s.execute(select(func.count(Referral.referred_id)).where(Referral.referrer_id == m.user_id)).scalar() or 0)
        rows.append({"id": m.user_id, "email": u["email"], "ref_id": ref_id_of(m.user_id), "active": bool(m.active), "since": m.since, "left_at": m.left_at, "via": m.via,
                     "free_until": m.granted_until if m.granted_until > time.time() else 0, "paying": paying(m.user_id),
                     "referrals": cnt, "owed": owed_cents(m.user_id), "ready": ready_cents(m.user_id), "paid": paid_cents(m.user_id),
                     "own": r["over"].get(str(m.user_id))})
    pays = _run(lambda s: s.execute(select(AffPayment).order_by(AffPayment.id.desc()).limit(60)).scalars().all())
    refs = _run(lambda s: s.execute(select(Referral).order_by(Referral.at.desc()).limit(60)).scalars().all())
    evs = _run(lambda s: s.execute(select(AffEvent).order_by(AffEvent.id.desc()).limit(40)).scalars().all())
    em = lambda i: all_u[i]["email"] if i in all_u else str(i)
    return {"currency": CURRENCY, "default": r["default"], "promos": sorted(r["promos"], key=lambda p: p["start"]), "log": r["log"],
            "today": datetime.now(plans.SGT).date().isoformat(), "members": rows, "money": r["money"],
            "referrals": [{"referred": em(x.referred_id), "referrer": em(x.referrer_id), "code": x.code, "at": x.at, "signup_bp": x.signup_bp} for x in refs],
            "payments": [{"id": p.id, "referred": em(p.referred_id), "referrer": em(p.referrer_id), "at": p.at, "amount": p.amount, "kind": p.kind,
                          "pct": None if p.pct_bp is None else p.pct_bp / 100, "commission": p.commission, "status": p.status, "note": p.note, "hold_until": p.hold_until} for p in pays],
            "events": [{"who": em(e.user_id), "at": e.at, "kind": e.kind} for e in evs]}
