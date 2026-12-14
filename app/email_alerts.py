"""Alerts by email, a third way to be told next to the phone push and Telegram. Information only, like every other alert.

A person adds an address and confirms it with a link we send. Then, in Settings, they choose:
  - which kinds of alert come by email (signals, Live, Market, My Rules, Common Strategy, news, whales, calendar), and for the signal, rule
    and strategy kinds optionally only some of their pairs and timeframes;
  - one email for each alert at once ("now"), or one summary a day at an hour they pick ("daily").
Every email carries the disclaimer and a one-click unsubscribe. The confirm email also has a "this was not me" link that blocks the address.
A person gets at most `email_per_day` emails a day (plan key); more are not sent and the next email says how many were left out.
The provider is a setting (config.EMAIL_PROVIDER: resend, sendgrid, mailgun or smtp). With none set, email is off and the app says so.
Written from the providers' public documentation; tested with fakes, never against a real service.
"""
import base64
import json
import re
import secrets
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage
from html import escape

import requests
import sqlalchemy as sa

from . import config, db, i18n, plans, users
from .models import EmailBlock, EmailConf, EmailDay, EmailQueue, UserEmail

KINDS = ("signal", "live", "market", "rule", "strategy", "news", "whale", "calendar", "mock")
FILTERED = ("signal", "rule", "strategy")        # the kinds that belong to the person's own pairs and timeframes (the pair and timeframe ticks apply to these)
MODES = ("now", "daily")
TOKEN_HOURS = 48
RESEND_SECONDS = 60
ADDRESS_COOLDOWN = 3600            # the same address gets a confirm email at most once an hour, from any account
QUEUE_MAX = 500                    # most alerts waiting for one person's daily summary
QUEUE_KEEP_SECONDS = 3 * 86400
SUMMARY_SHOW = 200
DEFAULT_HOUR = 8
TIMEOUT = 15
RETRY_SLEEP = 0.5
PROVIDERS = ("resend", "sendgrid", "mailgun", "smtp")

session = None                     # tests put a fake network here
_smtp = smtplib                    # tests put a fake SMTP here
_lock = threading.Lock()
_day_lock = threading.Lock()

ADDR_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+$")
LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")


# ---------------------------------------------------------------- what is set up
def from_address():
    return config.EMAIL_FROM if clean_address(config.EMAIL_FROM) else ""


def ready():
    """True when a provider is chosen, has everything it needs, and the links in the emails can be made."""
    p = config.EMAIL_PROVIDER
    if p not in PROVIDERS or not from_address() or not config.PUBLIC_URL.startswith(("http://", "https://")):
        return False
    if p in ("resend", "sendgrid"):
        return bool(config.EMAIL_API_KEY)
    if p == "mailgun":
        return bool(config.EMAIL_API_KEY and config.MAILGUN_DOMAIN)
    return bool(config.SMTP_HOST and 0 < config.SMTP_PORT < 65536 and config.SMTP_SECURITY in ("starttls", "ssl", "none"))


def allowed(u):
    return bool(plans.of(u).get("email_alerts"))


def per_day(u):
    return max(0, int(plans.of(u).get("email_per_day") or 0)) if allowed(u) else 0


def clean_address(v):
    """The address as it will be kept (domain in lower case), or "" when it is not one we will use."""
    if not isinstance(v, str):
        return ""
    s = v.strip()
    if not s or len(s) > 254 or s.count("@") != 1:
        return ""
    local, domain = s.split("@")
    domain = domain.lower()
    if not local or len(local) > 64 or local[0] == "." or local[-1] == "." or ".." in local or not ADDR_RE.match(local):
        return ""
    labels = domain.split(".")
    if len(labels) < 2 or not all(LABEL_RE.match(x) for x in labels) or labels[-1].isdigit() or len(labels[-1]) < 2:
        return ""
    return f"{local}@{domain}"


# ---------------------------------------------------------------- the person's settings
def _row(r):
    def lst(x):
        try:
            v = json.loads(x) if x else None
        except ValueError:
            return None
        return v if isinstance(v, list) else None
    return {"uid": r[0], "address": r[1], "confirmed": bool(r[2]), "enabled": bool(r[3]), "token": r[4], "token_at": r[5], "unsub": r[6], "mode": r[7],
            "hour": r[8], "kinds": [k for k in (lst(r[9]) or []) if k in KINDS], "pairs": lst(r[10]), "tfs": lst(r[11]), "summary_day": r[12]}


def _cols():
    e = UserEmail
    return (e.user_id, e.address, e.confirmed, e.enabled, e.token, e.token_at, e.unsub, e.mode, e.hour, e.kinds, e.pairs, e.tfs, e.summary_day)


def get(uid):
    r = users._run(lambda ses: ses.execute(sa.select(*_cols()).where(UserEmail.user_id == uid)).first())
    return _row(r) if r else None


def _day(now):
    return time.strftime("%Y-%m-%d", time.gmtime(now))


def sent_today(uid, now=None):
    day = _day(now if now is not None else time.time())
    r = users._run(lambda ses: ses.scalar(sa.select(EmailDay.sent).where(EmailDay.user_id == uid, EmailDay.day == day)))
    return r if r is not None else 0


def queued(uid):
    return users._run(lambda ses: db.count(ses, EmailQueue, EmailQueue.user_id == uid))


def status(u):
    """What the Settings box shows."""
    s = get(u["id"]) if allowed(u) else None
    return {"allowed": allowed(u), "ready": ready(), "address": s["address"] if s else "", "confirmed": bool(s and s["confirmed"]),
            "enabled": bool(s and s["confirmed"] and s["enabled"]), "mode": s["mode"] if s else "now", "hour": s["hour"] if s else DEFAULT_HOUR,
            "kinds": s["kinds"] if s else list(KINDS), "pairs": s["pairs"] if s else None, "tfs": s["tfs"] if s else None,
            "all_kinds": list(KINDS), "filtered": list(FILTERED), "own_pairs": list(u["pairs"]), "own_tfs": list(u["tfs"]),
            "per_day": per_day(u), "sent_today": sent_today(u["id"]) if s else 0, "queued": queued(u["id"]) if s else 0}


def _clean_subset(v, allowed_values, what):
    if v is None:
        return None
    if not isinstance(v, list) or any(not isinstance(x, str) for x in v):
        raise ValueError(f"{what} is not right")
    out = []
    for x in v:
        if x not in allowed_values:
            raise ValueError(f"{what} is not right")
        if x not in out:
            out.append(x)
    return out or None                 # nothing ticked = all of the person's own


def save_settings(u, enabled, mode, hour, kinds, pairs, tfs):
    """Switch email on or off and choose what and how. Raises ValueError for a choice that cannot be made."""
    if not allowed(u):
        raise ValueError("email alerts are not in your plan")
    s = get(u["id"])
    if not s:
        raise ValueError("add your email address first")
    if not isinstance(enabled, bool):
        raise ValueError("email on or off is not right")
    if mode not in MODES:
        raise ValueError("pick one email for each alert, or a daily summary")
    if isinstance(hour, bool) or not isinstance(hour, int) or not 0 <= hour <= 23:
        raise ValueError("the hour is from 0 to 23")
    ks = _clean_subset(kinds, KINDS, "the kinds of alert")
    ps = _clean_subset(pairs, list(config.PAIR_CATALOG) + config.spot_pairs(), "the pairs")
    ts = _clean_subset(tfs, config.ALLOWED_TIMEFRAMES, "the timeframes")
    if enabled and not s["confirmed"]:
        raise ValueError("confirm your address first: use the link we sent")
    if enabled and not ks:
        raise ValueError("tick at least one kind of alert")
    q = sa.update(UserEmail).where(UserEmail.user_id == u["id"]).values(
        enabled=int(enabled), mode=mode, hour=hour, kinds=json.dumps(ks or []),
        pairs=json.dumps(ps) if ps else None, tfs=json.dumps(ts) if ts else None)
    users._run(lambda ses: ses.execute(q))
    return status(users.get_user(u["id"]))


# ---------------------------------------------------------------- the address and its confirmation
def _new_token():
    return secrets.token_hex(16)


def _link(path, token):
    return f"{config.PUBLIC_URL}{path}?t={token}"


def _key(address):
    """How an address is compared for the block list and the cooldown: no difference between capitals and small letters."""
    return str(address).lower()


def blocked(address):
    return users._run(lambda ses: ses.get(EmailBlock, _key(address))) is not None


def _confirm_cooldown(address, now):
    """True when this address was sent a confirm email less than an hour ago (by anybody)."""
    r = users._run(lambda ses: ses.scalar(sa.select(EmailConf.at).where(EmailConf.address == _key(address))))
    return bool(r is not None and now - r < ADDRESS_COOLDOWN)


def _send_confirm(u, s, now):
    lang = i18n.lang_of(u)
    body = i18n.t(lang, "server.email.confirm.body", link=_link("/email/confirm", s["token"]), notme=_link("/email/notme", s["token"]), hours=TOKEN_HOURS)
    res = send_raw(s["address"], i18n.t(lang, "server.email.confirm.subject", app=config.APP_NAME), body + "\n\n" + config.NOTICE, None, {})
    if res != "ok":
        raise ValueError("the email could not be sent now: try again in a minute")
    users._run(lambda ses: db.upsert(ses, EmailConf, {"address": _key(s["address"]), "at": now}))


def set_address(u, address, now=None):
    """Keep a new address (not confirmed yet) and send the confirm email. Raises ValueError."""
    if not allowed(u):
        raise ValueError("email alerts are not in your plan")
    if not ready():
        raise ValueError("email is not set up yet")
    addr = clean_address(address)
    if not addr:
        raise ValueError("that is not an email address")
    now = now if now is not None else time.time()
    s = get(u["id"])
    if s and s["address"] == addr:
        if s["confirmed"]:
            return status(u)
        return resend(u, now)
    if blocked(addr):
        raise ValueError("that address cannot be used")
    if _confirm_cooldown(addr, now):
        raise ValueError("a confirm email was sent to that address a moment ago: try again in an hour")
    if s and now - s["token_at"] < RESEND_SECONDS:
        raise ValueError("wait a minute, then try again")
    token = _new_token()
    if s:
        q = (sa.update(UserEmail).where(UserEmail.user_id == u["id"])
             .values(address=addr, confirmed=0, enabled=0, token=token, token_at=now, unsub=_new_token(), summary_day=""))
        users._run(lambda ses: ses.execute(q))
        users._run(lambda ses: ses.execute(sa.delete(EmailQueue).where(EmailQueue.user_id == u["id"])))
    else:
        row = UserEmail(user_id=u["id"], address=addr, confirmed=0, enabled=0, token=token, token_at=now, unsub=_new_token(),
                        mode="now", hour=DEFAULT_HOUR, kinds=json.dumps(list(KINDS)), created=now)
        users._run(lambda ses: ses.add(row))
    _send_confirm(u, get(u["id"]), now)
    return status(u)


def resend(u, now=None):
    """Send the confirm email again (a new link, the old one stops working)."""
    s = get(u["id"]) if allowed(u) else None
    if not s or s["confirmed"]:
        raise ValueError("there is nothing to confirm")
    if not ready():
        raise ValueError("email is not set up yet")
    now = now if now is not None else time.time()
    if now - s["token_at"] < RESEND_SECONDS:
        raise ValueError("wait a minute, then try again")
    if _confirm_cooldown(s["address"], now):
        raise ValueError("a confirm email was sent to that address a moment ago: try again in an hour")
    users._run(lambda ses: ses.execute(sa.update(UserEmail).where(UserEmail.user_id == u["id"]).values(token=_new_token(), token_at=now)))
    _send_confirm(u, get(u["id"]), now)
    return status(u)


def _by_token(token):
    if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token):
        return None
    r = users._run(lambda ses: ses.execute(sa.select(*_cols()).where(UserEmail.token == token)).first())
    return _row(r) if r else None


def peek(token, now=None):
    """The address a confirm or 'not me' link belongs to (for the page that asks), or "" when the link is not good."""
    s = _by_token(token)
    now = now if now is not None else time.time()
    return s["address"] if s and now - s["token_at"] <= TOKEN_HOURS * 3600 else ""


def confirm(token, now=None):
    """The link in the confirm email was used: the address is confirmed and email alerts switch on. Returns True or False."""
    s = _by_token(token)
    now = now if now is not None else time.time()
    if not s or now - s["token_at"] > TOKEN_HOURS * 3600:
        return False
    users._run(lambda ses: ses.execute(sa.update(UserEmail).where(UserEmail.user_id == s["uid"]).values(confirmed=1, enabled=1, token="")))
    return True


def not_me(token, now=None):
    """The 'this was not me' link: the address is blocked for good and removed from the account that added it."""
    s = _by_token(token)
    now = now if now is not None else time.time()
    if not s or now - s["token_at"] > TOKEN_HOURS * 3600:
        return False

    def go(ses):
        db.upsert(ses, EmailBlock, {"address": _key(s["address"]), "at": now})
        ses.execute(sa.delete(UserEmail).where(sa.func.lower(UserEmail.address) == _key(s["address"])))
    users._run(go)
    return True


def unsubscribe(token):
    """The unsubscribe link in every email: email alerts are switched off (the address and the choices are kept)."""
    if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token):
        return False
    return users._run(lambda ses: ses.execute(sa.update(UserEmail).where(UserEmail.unsub == token).values(enabled=0)).rowcount) == 1


def remove(u):
    users._run(lambda ses: ses.execute(sa.delete(UserEmail).where(UserEmail.user_id == u["id"])))
    users._run(lambda ses: ses.execute(sa.delete(EmailQueue).where(EmailQueue.user_id == u["id"])))
    return status(u)


# ---------------------------------------------------------------- sending
def _clean_line(s, n=200):
    return " ".join(str(s).split())[:n]


def _headers(unsub_url):
    return {"List-Unsubscribe": f"<{unsub_url}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"} if unsub_url else {}


def _sender():
    return {"email": from_address(), "name": _clean_line(config.EMAIL_FROM_NAME or config.APP_NAME, 80)}


def _status(code):
    if 200 <= code < 300:
        return "ok"
    return "retry" if code == 429 or code >= 500 else "bad"


def send_raw(to, subject, text, html, headers, now=None):
    """One email through the chosen provider. Returns 'ok', 'retry' (try again), 'bad' (it will not work) or 'off'."""
    if not ready():
        return "off"
    to = clean_address(to)
    if not to:
        return "bad"
    subject = _clean_line(subject, 200)
    frm, headers = _sender(), {k: _clean_line(v, 500) for k, v in (headers or {}).items()}
    try:
        p = config.EMAIL_PROVIDER
        if p == "smtp":
            return _send_smtp(to, subject, text, html, headers, frm)
        s = session or requests
        if p == "resend":
            body = {"from": f"{frm['name']} <{frm['email']}>", "to": [to], "subject": subject, "text": text}
            if html:
                body["html"] = html
            if headers:
                body["headers"] = headers
            if config.EMAIL_REPLY_TO:
                body["reply_to"] = config.EMAIL_REPLY_TO
            r = s.post("https://api.resend.com/emails", json=body, headers={"Authorization": f"Bearer {config.EMAIL_API_KEY}"}, timeout=TIMEOUT)
        elif p == "sendgrid":
            content = [{"type": "text/plain", "value": text}] + ([{"type": "text/html", "value": html}] if html else [])
            body = {"personalizations": [{"to": [{"email": to}]}], "from": frm, "subject": subject, "content": content}
            if headers:
                body["headers"] = headers
            if config.EMAIL_REPLY_TO:
                body["reply_to"] = {"email": config.EMAIL_REPLY_TO}
            r = s.post("https://api.sendgrid.com/v3/mail/send", json=body, headers={"Authorization": f"Bearer {config.EMAIL_API_KEY}"}, timeout=TIMEOUT)
        else:
            auth = base64.b64encode(f"api:{config.EMAIL_API_KEY}".encode()).decode()
            data = {"from": f"{frm['name']} <{frm['email']}>", "to": to, "subject": subject, "text": text}
            if html:
                data["html"] = html
            if config.EMAIL_REPLY_TO:
                data["h:Reply-To"] = config.EMAIL_REPLY_TO
            for k, v in headers.items():
                data["h:" + k] = v
            r = s.post(f"{config.MAILGUN_API}/v3/{config.MAILGUN_DOMAIN}/messages", data=data, headers={"Authorization": f"Basic {auth}"}, timeout=TIMEOUT)
        return _status(int(r.status_code))
    except (OSError, ValueError, requests.RequestException):
        return "retry"


def _send_smtp(to, subject, text, html, headers, frm):
    msg = EmailMessage()
    msg["From"] = f"{frm['name']} <{frm['email']}>"
    msg["To"] = to
    msg["Subject"] = subject
    if config.EMAIL_REPLY_TO:
        msg["Reply-To"] = config.EMAIL_REPLY_TO
    for k, v in headers.items():
        msg[k] = v
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    try:
        if config.SMTP_SECURITY == "ssl":
            srv = _smtp.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=TIMEOUT, context=ssl.create_default_context())
        else:
            srv = _smtp.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=TIMEOUT)
        with srv:
            if config.SMTP_SECURITY == "starttls":
                srv.starttls(context=ssl.create_default_context())
            if config.SMTP_USER:
                srv.login(config.SMTP_USER, config.SMTP_PASSWORD)
            srv.send_message(msg)
        return "ok"
    except smtplib.SMTPRecipientsRefused:
        return "bad"
    except smtplib.SMTPResponseException as e:
        return "bad" if 500 <= e.smtp_code < 600 and e.smtp_code not in (503, 521) else "retry"
    except (OSError, smtplib.SMTPException):
        return "retry"


def _send_retry(to, subject, text, html, headers):
    res = send_raw(to, subject, text, html, headers)
    if res == "retry":
        time.sleep(RETRY_SLEEP)
        res = send_raw(to, subject, text, html, headers)
    return res


# ---------------------------------------------------------------- the text of an email
def _footer(lang, s):
    unsub = _link("/email/unsub", s["unsub"])
    who = ", ".join(x for x in (config.OPERATOR_NAME, config.OPERATOR_ADDRESS) if x)      # who sends this (some countries require it)
    return i18n.t(lang, "server.email.footer", app=config.APP_NAME, link=unsub) + (f" {who}" if who else ""), unsub


def _html(parts, footer):
    body = "".join(f"<p>{escape(p).replace(chr(10), '<br>')}</p>" for p in parts if p)
    return f"<div style=\"font-family:system-ui,Arial,sans-serif;font-size:15px;line-height:1.45;color:#14171c\">{body}<hr><p style=\"font-size:12px;color:#657080\">{escape(config.NOTICE)}<br>{escape(footer)}</p></div>"


def compose_alert(lang, s, msg, dropped=0):
    """(subject, text, html, unsub_url) of one alert email."""
    foot, unsub = _footer(lang, s)
    link = f"{config.PUBLIC_URL}{msg['url']}" if msg.get("url", "").startswith("/") else ""
    parts = [msg["title"], msg.get("push_body", ""), i18n.t(lang, "server.email.open", link=link) if link else "",
             i18n.t(lang, "server.email.dropped", n=dropped) if dropped else ""]
    text = "\n\n".join(p for p in parts if p) + f"\n\n{config.NOTICE}\n{foot}"
    return f"{config.APP_NAME}: {_clean_line(msg['title'], 150)}", text, _html(parts, foot), unsub


def compose_summary(lang, s, items, total, dropped=0):
    foot, unsub = _footer(lang, s)
    lines = []
    for it in items:
        lines.append(f"{time.strftime('%H:%M', time.gmtime(it['at']))} UTC  {it['title']}" + (f"\n    {it['body']}" if it["body"] else ""))
    more = i18n.t(lang, "server.email.summary.more", n=total - len(items)) if total > len(items) else ""
    open_ = i18n.t(lang, "server.email.open", link=config.PUBLIC_URL + "/")
    parts = [i18n.t(lang, "server.email.summary.intro", n=total), "\n".join(lines), more, open_, i18n.t(lang, "server.email.dropped", n=dropped) if dropped else ""]
    text = "\n\n".join(p for p in parts if p) + f"\n\n{config.NOTICE}\n{foot}"
    return i18n.t(lang, "server.email.summary.subject", app=config.APP_NAME, n=total), text, _html(parts, foot), unsub


# ---------------------------------------------------------------- the daily count and the limit
def _take_slot(uid, limit, now):
    """Count one email for today. False (and one counted as left out) when the person has reached the limit."""
    day = _day(now)
    with _day_lock:
        def go(ses):
            db.insert_ignore(ses, EmailDay, {"user_id": uid, "day": day})
            same = (EmailDay.user_id == uid, EmailDay.day == day)
            # one statement takes the slot only while the count is under the limit (safe even with two servers)
            if ses.execute(sa.update(EmailDay).where(*same, EmailDay.sent < limit).values(sent=EmailDay.sent + 1)).rowcount == 1:
                return True
            ses.execute(sa.update(EmailDay).where(*same).values(dropped=EmailDay.dropped + 1))
            return False
        return users._run(go)


def _give_back(uid, now):
    q = (sa.update(EmailDay).where(EmailDay.user_id == uid, EmailDay.day == _day(now), EmailDay.sent > 0)
         .values(sent=EmailDay.sent - 1))
    users._run(lambda ses: ses.execute(q))


def _unreported(uid, now):
    """How many alerts were left out on earlier days because of the limit and not yet told about."""
    q = sa.select(sa.func.coalesce(sa.func.sum(EmailDay.dropped), 0)).where(
        EmailDay.user_id == uid, EmailDay.day < _day(now), EmailDay.noted == 0, EmailDay.dropped > 0)
    return int(users._run(lambda ses: ses.scalar(q)) or 0)


def _mark_reported(uid, now):
    q = sa.update(EmailDay).where(EmailDay.user_id == uid, EmailDay.day < _day(now), EmailDay.dropped > 0).values(noted=1)
    users._run(lambda ses: ses.execute(q))


# ---------------------------------------------------------------- an alert comes in
def eligible(u, kind, sym="", tf=""):
    """The person's settings when this alert may be emailed to them, else None."""
    if kind not in KINDS or not allowed(u) or not ready():
        return None
    s = get(u["id"])
    if not s or not s["confirmed"] or not s["enabled"] or kind not in s["kinds"]:
        return None
    if kind in FILTERED:
        if s["pairs"] is not None and sym not in s["pairs"]:
            return None
        if s["tfs"] is not None and tf not in s["tfs"]:
            return None
    return s


def wants(u):
    """Cheap check used before an alert is worked out: could this person get email at all?"""
    if not allowed(u) or not ready():
        return False
    s = get(u["id"])
    return bool(s and s["confirmed"] and s["enabled"])


def deliver(u, msg, kind, sym="", tf="", now=None):
    """Email one alert, or keep it for the daily summary. Returns 'sent', 'queued', 'capped', 'failed' or 'off'. Never raises."""
    try:
        s = eligible(u, kind, sym, tf)
        if s is None:
            return "off"
        now = now if now is not None else time.time()
        if s["mode"] == "daily":
            return _queue(u, s, msg, kind, now)
        if not _take_slot(u["id"], per_day(u), now):
            return "capped"
        lang = i18n.lang_of(u)
        dropped = _unreported(u["id"], now)
        subject, text, html, unsub = compose_alert(lang, s, msg, dropped)
        if _send_retry(s["address"], subject, text, html, _headers(unsub)) != "ok":
            _give_back(u["id"], now)
            return "failed"
        if dropped:
            _mark_reported(u["id"], now)
        return "sent"
    except Exception:      # noqa: BLE001 - email must never stop the other ways of telling
        return "failed"


def _queue(u, s, msg, kind, now):
    def go(ses):
        if db.count(ses, EmailQueue, EmailQueue.user_id == u["id"]) >= QUEUE_MAX:
            return False
        ses.add(EmailQueue(user_id=u["id"], kind=kind, title=_clean_line(msg["title"], 300),
                           body=_clean_line(msg.get("push_body", ""), 600), url=str(msg.get("url", ""))[:300], at=now))
        return True
    return "queued" if users._run(go) else "capped"


def summary_tick(now=None):
    """Once a minute: send each person's daily summary when their hour (UTC) comes, and clear what is too old. Returns how many were sent."""
    now = now if now is not None else time.time()
    users._run(lambda ses: ses.execute(sa.delete(EmailQueue).where(EmailQueue.at < now - QUEUE_KEEP_SECONDS)))
    users._run(lambda ses: ses.execute(sa.delete(EmailDay).where(EmailDay.day < _day(now - 40 * 86400))))
    if not ready():
        return 0
    today, hour = _day(now), time.gmtime(now).tm_hour
    uids = users._run(lambda ses: ses.scalars(sa.select(EmailQueue.user_id).distinct().order_by(EmailQueue.user_id)).all())
    n = 0
    for uid in uids:
        try:
            u = users.get_user(uid)
            s = get(uid)
            if not u or not s or not allowed(u):
                continue
            if not (s["confirmed"] and s["enabled"]):
                users._run(lambda ses: ses.execute(sa.delete(EmailQueue).where(EmailQueue.user_id == uid)))      # switched off: nothing is kept for later
                continue
            if s["hour"] != hour or s["summary_day"] == today:
                continue
            n += 1 if _send_summary(u, s, now) else 0
        except Exception:      # noqa: BLE001 - one person's failure must not stop the others
            continue
    return n


def _send_summary(u, s, now):
    q = (sa.select(EmailQueue.id, EmailQueue.kind, EmailQueue.title, EmailQueue.body, EmailQueue.url, EmailQueue.at)
         .where(EmailQueue.user_id == u["id"]).order_by(EmailQueue.at, EmailQueue.id))
    rows = users._run(lambda ses: ses.execute(q).all())
    if not rows:
        return False
    items = [{"id": r[0], "kind": r[1], "title": r[2], "body": r[3], "url": r[4], "at": r[5]} for r in rows]
    shown = items[:SUMMARY_SHOW]
    dropped = _unreported(u["id"], now)
    subject, text, html, unsub = compose_summary(i18n.lang_of(u), s, shown, len(items), dropped)
    if _send_retry(s["address"], subject, text, html, _headers(unsub)) != "ok":
        return False
    last = items[-1]["id"]
    day = _day(now)

    def go(ses):
        ses.execute(sa.delete(EmailQueue).where(EmailQueue.user_id == u["id"], EmailQueue.id <= last))
        ses.execute(sa.update(UserEmail).where(UserEmail.user_id == u["id"]).values(summary_day=day))
        db.insert_ignore(ses, EmailDay, {"user_id": u["id"], "day": day})
        ses.execute(sa.update(EmailDay).where(EmailDay.user_id == u["id"], EmailDay.day == day).values(sent=EmailDay.sent + 1))      # a summary counts as one email
    users._run(go)
    if dropped:
        _mark_reported(u["id"], now)
    return True


def send_test(u, now=None):
    """A test email to the person's confirmed address (the Test button). Returns 1 when it went, else 0."""
    s = get(u["id"]) if allowed(u) and ready() else None
    if not s or not s["confirmed"] or not s["enabled"]:
        return 0
    now = now if now is not None else time.time()
    if not _take_slot(u["id"], per_day(u), now):
        return 0
    lang = i18n.lang_of(u)
    msg = {"title": i18n.t(lang, "server.email.test.title", app=config.APP_NAME), "push_body": i18n.t(lang, "server.email.test.body"), "url": "/"}
    subject, text, html, unsub = compose_alert(lang, s, msg)
    if _send_retry(s["address"], subject, text, html, _headers(unsub)) != "ok":
        _give_back(u["id"], now)
        return 0
    return 1
