"""Accounts, plans, devices and the small things kept per person. All database work goes through app/db.py (SQLAlchemy)."""
import json
import re
import secrets
import threading
import time

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from . import config, db, i18n, plans
from .models import (Ack, Base, FcmToken, Kv, MockSlot, MockTrade, PushSub, Reveal, Sent, Snooze, TgLink, User,
                     UserSignal, UserAlert, AdSession)

_lock = threading.RLock()
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s.]{2,}$")
PW_MIN, PW_MAX = 8, 200
TG_LINK_MINUTES = 60
_DUMMY_HASH = None


def _run(fn):
    """fn(session) -> result, committed at the end (one place for every module: users._run)."""
    with _lock:
        return db.run(fn)


# ---------------------------------------------------------------- small key/value store (secrets made once)
def kv_get(key, default=None):
    r = _run(lambda s: s.get(Kv, key))
    return r.v if r else default


def kv_prefix(prefix):
    """Every (key, value) whose key starts with the prefix."""
    return _run(lambda s: [(r.k, r.v) for r in s.execute(select(Kv).where(Kv.k.like(prefix.replace("%", "\\%").replace("_", "\\_") + "%", escape="\\"))).scalars().all()])


def kv_set(key, value):
    _run(lambda s: db.upsert(s, Kv, {"k": key, "v": value}))


def kv_get_or_make(key, make):
    with _lock:
        v = kv_get(key)
        if v is None:
            v = make()
            kv_set(key, v)
        return v


def secret_key():
    return config.SECRET_KEY or kv_get_or_make("secret_key", lambda: secrets.token_hex(32))


# ---------------------------------------------------------------- checks
def clean_email(raw):
    e = str(raw or "").strip().lower()
    if not EMAIL_RE.match(e) or len(e) > 254:
        raise ValueError("that email does not look right")
    return e


def clean_password(raw):
    p = str(raw or "")
    if len(p) < PW_MIN:
        raise ValueError(f"password needs at least {PW_MIN} characters")
    if len(p) > PW_MAX:
        raise ValueError(f"password can be at most {PW_MAX} characters")
    return p


def clean_pairs(raw):
    if raw is not None and not isinstance(raw, (list, tuple)):
        raise ValueError("pairs must be a list")
    out = []
    for p in raw or []:
        p = str(p).strip().upper()
        if not config.valid_pair(p):
            raise ValueError(f"'{p}' is not on the list")
        if p not in out:
            out.append(p)
    if not out:
        raise ValueError("pick at least one pair")
    if len(out) > config.MAX_PAIRS_PER_USER:
        raise ValueError(f"at most {config.MAX_PAIRS_PER_USER} pairs")
    return out


def clean_timeframes(raw):
    if raw is not None and not isinstance(raw, (list, tuple)):
        raise ValueError("timeframes must be a list")
    out = []
    for t in raw or []:
        t = str(t).strip().lower()
        if t not in config.ALLOWED_TIMEFRAMES:
            raise ValueError(f"'{t}' is not available")
        if t not in out:
            out.append(t)
    if not out:
        raise ValueError("pick at least one timeframe")
    if len(out) > config.MAX_TFS_PER_USER:
        raise ValueError(f"at most {config.MAX_TFS_PER_USER} timeframes")
    out.sort(key=lambda x: config.TF_MINUTES[x])
    return out


def default_pairs():
    return [p for p in config.DEFAULT_PAIRS if p in config.PAIR_CATALOG] or config.PAIR_CATALOG[:1]


def default_timeframes(plan=None):
    plan = plan or plans.get_effective(plans.default_name())
    d = [t for t in config.DEFAULT_TIMEFRAMES if t in config.ALLOWED_TIMEFRAMES and plans.tf_ok(plan, t)]
    if not d:
        d = [t for t in config.ALLOWED_TIMEFRAMES if plans.tf_ok(plan, t)]
    return d[:config.MAX_TFS_PER_USER] or config.ALLOWED_TIMEFRAMES[:1]



# ---------------------------------------------------------------- accounts
def _public(row):
    (uid, email, created, pairs, tfs, push_on, tg_on, tg_chat, accepted, plan, lang) = row
    u = {"id": uid, "email": email, "created": created, "pairs": json.loads(pairs), "tfs": json.loads(tfs),
         "push_on": bool(push_on), "tg_on": bool(tg_on), "tg_chat": tg_chat, "accepted": bool(accepted),
         "plan": plan if plan in plans.PLANS else plans.default_name(), "lang": lang or ""}
    # a timeframe the plan does not allow is never used (for example after a move to a smaller plan)
    eff = plans.get_effective(u["plan"])
    ok = plans.filter_tfs(eff, u["tfs"])
    u["tfs"] = (ok or default_timeframes(eff))[:plans.cap(eff, "max_tfs", config.MAX_TFS_PER_USER)]
    u["pairs"] = u["pairs"][:plans.cap(eff, "max_pairs", config.MAX_PAIRS_PER_USER)]
    return u


def _cols():
    return (User.id, User.email, User.created, User.pairs, User.tfs, User.push_on, User.tg_on, User.tg_chat,
            User.accepted, User.plan, User.lang)


def count_users():
    return _run(lambda s: db.count(s, User))


def create_user(email, password, accepted):
    email = clean_email(email)
    password = clean_password(password)
    if not accepted:
        raise ValueError("please accept the notice to continue")
    if config.MAX_USERS and count_users() >= config.MAX_USERS:
        raise ValueError("sign-ups are closed for now")
    pw = generate_password_hash(password)
    plan = plans.default_name()

    def go(s):
        row = User(email=email, pw=pw, created=int(time.time()), pairs=json.dumps(default_pairs()),
                   tfs=json.dumps(default_timeframes(plans.get_effective(plan))), accepted=1, plan=plan)
        s.add(row)
        try:
            s.flush()
        except IntegrityError:
            raise ValueError("this email already has an account")
        return row.id
    uid = _run(go)
    return get_user(uid)


def authenticate(email, password):
    """The user dict if email + password are right, else None (same work either way)."""
    global _DUMMY_HASH
    try:
        email = clean_email(email)
    except ValueError:
        email = ""
    row = _run(lambda s: s.execute(select(User.id, User.pw, User.blocked).where(User.email == email)).first())
    if _DUMMY_HASH is None:
        _DUMMY_HASH = generate_password_hash("not-a-real-password")
    ok = check_password_hash(row[1] if row else _DUMMY_HASH, str(password or "")[:PW_MAX])
    return get_user(row[0]) if (row and ok and not row[2]) else None


def get_user(uid):
    r = _run(lambda s: s.execute(select(*_cols()).where(User.id == uid)).first())
    return _public(r) if r else None


def all_users():
    rows = _run(lambda s: s.execute(select(*_cols()).order_by(User.id)).all())
    return [_public(r) for r in rows]


def save_prefs(uid, pairs, tfs, push_on, tg_on, lang=None):
    u = get_user(uid)
    if not u:
        raise ValueError("no such account")
    pairs, tfs = clean_pairs(pairs), clean_timeframes(tfs)
    plan = plans.of(u)
    for t in tfs:
        if not plans.tf_ok(plan, t):
            raise ValueError(f"'{t}' is not in the {plan['label']}")
    if len(pairs) > plans.cap(plan, "max_pairs", config.MAX_PAIRS_PER_USER):
        raise ValueError(f"at most {plans.cap(plan, 'max_pairs', config.MAX_PAIRS_PER_USER)} pairs in the {plan['label']}")
    if len(tfs) > plans.cap(plan, "max_tfs", config.MAX_TFS_PER_USER):
        raise ValueError(f"at most {plans.cap(plan, 'max_tfs', config.MAX_TFS_PER_USER)} timeframes in the {plan['label']}")
    if lang is None:
        lang = u["lang"]
    elif lang != "" and not i18n.valid(lang):
        raise ValueError("that language is not available")
    def go(s):
        s.execute(update(User).where(User.id == uid).values(
            pairs=json.dumps(pairs), tfs=json.dumps(tfs), push_on=int(bool(push_on)), tg_on=int(bool(tg_on)), lang=lang))
        if alert_slots(plan) is not None:               # an alert on a timeframe that is no longer watched would never fire
            s.execute(delete(UserAlert).where(UserAlert.user_id == uid, UserAlert.tf.notin_(tfs)))
    _run(go)
    return get_user(uid)


# ---------------------------------------------------------------- plan, signals, disclaimer record
def set_plan(uid, plan):
    if plan not in plans.PLANS:
        raise ValueError(f"plan must be one of {', '.join(plans.PLANS)}")
    _run(lambda s: s.execute(update(User).where(User.id == uid).values(plan=plan)))
    return get_user(uid)


def user_by_email(email):
    key = str(email or "").strip().lower()
    r = _run(lambda s: s.scalar(select(User.id).where(User.email == key)))
    return get_user(r) if r is not None else None


def chosen_signals(uid):
    """{signal: since_ms} for the signals this person picked themselves."""
    rows = _run(lambda s: s.execute(select(UserSignal.signal, UserSignal.since_ms).where(UserSignal.user_id == uid)).all())
    return {sig: ms for sig, ms in rows}


def save_chosen_signals(uid, chosen, now_ms=None):
    """Replace the person's own picks. A signal that stays keeps its start time. A signal that is new, or comes back
    after being dropped, starts NOW, so switching never shows the past."""
    u = get_user(uid)
    if not u:
        raise ValueError("no such account")
    plan = plans.of(u)
    sig = plan.get("signals")
    if not sig:
        raise ValueError("your plan does not need a choice")
    out = []
    for s in chosen or []:
        s = str(s)
        if s in sig["fixed"]:
            continue
        if s not in plans.choosable(plan):
            raise ValueError(f"'{s}' is not a signal")
        if s not in out:
            out.append(s)
    if len(out) > sig["slots"]:
        raise ValueError(f"you can pick {sig['slots']} signal" + ("" if sig["slots"] == 1 else "s"))
    now_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    old = chosen_signals(uid)

    def go(ses):
        for name in old:
            if name not in out:
                ses.execute(delete(UserSignal).where(UserSignal.user_id == uid, UserSignal.signal == name))
        for name in out:
            if name not in old:
                ses.add(UserSignal(user_id=uid, signal=name, since_ms=now_ms))
    _run(go)
    return chosen_signals(uid)


# ---------------------------------------------------------------- alerts: a signal + a timeframe, as many as the plan allows
ALERT_KINDS = ("family", "pattern")


def alert_slots(plan):
    """How many alerts this plan allows, or None when the plan has no such limit (every signal on every timeframe the person watches)."""
    n = plan.get("alert_slots")
    return None if n is None else max(0, int(n))


def alerts_of(u):
    """The person's alerts as they count today: [{kind, name, tf, since_ms}], oldest first. What the plan no longer allows (more than
    the plan's number, a timeframe it does not allow) is left out, so a move to a smaller plan never breaks anything."""
    plan = plans.of(u)
    n = alert_slots(plan)
    if n is None:
        return []
    rows = _run(lambda s: s.execute(select(UserAlert.kind, UserAlert.name, UserAlert.tf, UserAlert.since_ms)
                                    .where(UserAlert.user_id == u["id"])).all())
    out = [{"kind": k, "name": nm, "tf": tf, "since_ms": ms} for k, nm, tf, ms in rows if plans.tf_ok(plan, tf)]
    out.sort(key=lambda a: (a["since_ms"], a["kind"], a["name"], config.TF_MINUTES.get(a["tf"], 0)))
    return out[:n]


def save_alerts(uid, items, now_ms=None):
    """Replace the person's alerts. An alert that stays keeps its start time. A new one (or one that comes back) starts NOW, so
    adding never shows the past. Every timeframe used is added to the timeframes the person watches. Raises ValueError."""
    from . import writeups
    u = get_user(uid)
    if not u:
        raise ValueError("no such account")
    plan = plans.of(u)
    n = alert_slots(plan)
    if n is None:
        raise ValueError("your plan does not need alerts to be picked")
    if not isinstance(items, list):
        raise ValueError("choose a list of alerts")
    families = set(plans.catalog())
    names = set(writeups.names())
    out, seen = [], set()
    for it in items:
        if not isinstance(it, dict) or set(it) - {"kind", "name", "tf"}:
            raise ValueError("the alerts are not right")
        kind, name, tf = it.get("kind"), it.get("name"), it.get("tf")
        if kind not in ALERT_KINDS or not isinstance(name, str) or not isinstance(tf, str):
            raise ValueError("the alerts are not right")
        if kind == "family" and name not in families or kind == "pattern" and name not in names:
            raise ValueError(f"'{name}' is not a signal")
        if tf not in config.ALLOWED_TIMEFRAMES:
            raise ValueError(f"'{tf}' is not a timeframe")
        if not plans.tf_ok(plan, tf):
            raise ValueError(f"'{tf}' is not in the {plan['label']}")
        key = (kind, name, tf)
        if key not in seen:
            seen.add(key)
            out.append(key)
    if len(out) > n:
        raise ValueError(f"you can have {n} alert" + ("" if n == 1 else "s") + " in the " + plan["label"])
    tfs = set(u["tfs"]) | {tf for _k, _n, tf in out}
    cap = plans.cap(plan, "max_tfs", config.MAX_TFS_PER_USER)
    if len(tfs) > cap:
        raise ValueError(f"at most {cap} timeframes are watched in the {plan['label']}: remove a timeframe in Settings or use fewer timeframes")
    now_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    old = {(a["kind"], a["name"], a["tf"]) for a in alerts_of(u)}

    def go(ses):
        ses.execute(delete(UserAlert).where(UserAlert.user_id == uid))
        have = {(a["kind"], a["name"], a["tf"]): a["since_ms"] for a in kept}
        for key in out:
            ses.add(UserAlert(user_id=uid, kind=key[0], name=key[1], tf=key[2], since_ms=have.get(key, now_ms)))
        if tfs != set(u["tfs"]):
            ses.execute(update(User).where(User.id == uid).values(tfs=json.dumps(sorted(tfs, key=lambda x: config.TF_MINUTES[x]))))
    kept = alerts_of(u)
    _run(go)
    return alerts_of(get_user(uid))


def signal_starts(u):
    """{signal: first close_t (ms) it may be seen from} for a person on a plan that limits signals, else None (all)."""
    sig = plans.of(u).get("signals")
    if not sig:
        return None
    m = {s: 0 for s in sig["fixed"]}
    m.update(chosen_signals(u["id"]))
    return m


def record_ack(uid, kind, now=None):
    from . import legal
    h = legal.current_hash()
    at = int(now if now is not None else time.time())
    _run(lambda s: s.add(Ack(user_id=uid, at=at, kind=kind, version=config.ACK_VERSION, hash=h)))


def acks(uid):
    rows = _run(lambda s: s.execute(select(Ack.at, Ack.kind, Ack.version).where(Ack.user_id == uid).order_by(Ack.id)).all())
    return [{"at": a, "kind": k, "version": v} for a, k, v in rows]


def _pw_of(uid):
    return _run(lambda s: s.scalar(select(User.pw).where(User.id == uid)))


def change_password(uid, old, new):
    """Sets the new password and logs the person out everywhere else (the session number goes up). Returns the new session number."""
    r = _pw_of(uid)
    if not r or not check_password_hash(r, str(old or "")[:PW_MAX]):
        raise ValueError("the current password is not right")
    pw = generate_password_hash(clean_password(new))
    _run(lambda s: s.execute(update(User).where(User.id == uid).values(pw=pw, sv=User.sv + 1)))
    return session_version(uid)


def set_password(uid, new):
    """Used by the owner's tool (tools/reset_password.py): a new password, everybody logged out."""
    pw = generate_password_hash(clean_password(new))
    _run(lambda s: s.execute(update(User).where(User.id == uid).values(pw=pw, sv=User.sv + 1)))


def session_version(uid):
    r = _run(lambda s: s.scalar(select(User.sv).where(User.id == uid)))
    return r if r is not None else 0


def is_blocked(uid):
    r = _run(lambda s: s.scalar(select(User.blocked).where(User.id == uid)))
    return bool(r)


def set_blocked(uid, flag):
    """The admin blocks or unblocks an account. Blocking logs the person out everywhere."""
    _run(lambda s: s.execute(update(User).where(User.id == uid).values(blocked=1 if flag else 0, sv=User.sv + 1)))


def password_ok(uid, password):
    r = _pw_of(uid)
    return bool(r and check_password_hash(r, str(password or "")[:PW_MAX]))


# what a person may download about themselves: every table that holds their rows, without passwords, keys and login tokens
_EXPORT_SKIP_TABLES = {"sent", "email_queue", "snoozes", "ad_sessions", "reveals", "rule_hits", "strategy_hits", "mock_trades"}
_EXPORT_SKIP_COLS = {"pw", "token", "auth", "p256dh", "endpoint", "state"}
_EXPORT_MAX_ROWS = 5000


def export_data(uid):
    """Everything kept about one person, as plain data (their own rows only). Secrets (password hash, keys, tokens) are left out."""
    def go(s):
        out = {}
        for table in sorted(Base.metadata.tables.values(), key=lambda t: t.name):
            if table.name in _EXPORT_SKIP_TABLES:
                continue
            key = "id" if table.name == "users" else "user_id"
            if key not in table.c:
                continue
            keep = [c.name for c in table.c if c.name not in _EXPORT_SKIP_COLS]
            if table.name == "users":
                keep = [x for x in keep if x not in ("sv", "blocked")]
            q = select(*[table.c[x] for x in keep]).where(table.c[key] == uid).order_by(*table.primary_key.columns).limit(_EXPORT_MAX_ROWS)
            rows = s.execute(q).all()
            if rows:
                out[table.name] = [dict(r._mapping) for r in rows]
        # pretend trades belong to a slot, not directly to the person
        q = (select(*MockTrade.__table__.c).join(MockSlot, MockSlot.id == MockTrade.slot_id)
             .where(MockSlot.user_id == uid).order_by(MockTrade.id).limit(_EXPORT_MAX_ROWS))
        trades = s.execute(q).all()
        if trades:
            out["mock_trades"] = [dict(r._mapping) for r in trades]
        return out
    return _run(go)


def delete_user(uid, password):
    """Removes the account and everything stored for it (push devices, Telegram link, alert log)."""
    r = _pw_of(uid)
    if not r or not check_password_hash(r, str(password or "")[:PW_MAX]):
        raise ValueError("the password is not right")

    def go(s):
        s.execute(delete(Sent).where(Sent.user_id == uid))
        s.execute(delete(User).where(User.id == uid))      # push_subs, tg_links and everything else with a user_id go with it
    _run(go)


# ---------------------------------------------------------------- what to scan, who to tell
def active_combos():
    """Every (pair, timeframe) at least one person asked for. Each one is scanned once, for everybody."""
    out = set()
    for u in all_users():
        for s in u["pairs"]:
            for t in u["tfs"]:
                if config.valid_pair(s) and t in config.ALLOWED_TIMEFRAMES:
                    out.add((s, t))
    return out


def recipients(symbol, tf):
    return [u for u in all_users() if symbol in u["pairs"] and tf in u["tfs"]]


# ---------------------------------------------------------------- push devices
def add_push(uid, endpoint, p256dh, auth):
    endpoint, p256dh, auth = str(endpoint or ""), str(p256dh or ""), str(auth or "")
    if not endpoint.startswith("https://") or len(endpoint) > 1000 or not p256dh or not auth \
            or len(p256dh) > 200 or len(auth) > 100:
        raise ValueError("that device could not be added")
    row = {"user_id": uid, "endpoint": endpoint, "p256dh": p256dh, "auth": auth, "created": int(time.time())}
    _run(lambda s: db.upsert(s, PushSub, row, keys=["endpoint"]))


def remove_push(endpoint, uid=None):
    q = delete(PushSub).where(PushSub.endpoint == endpoint)
    if uid is not None:
        q = q.where(PushSub.user_id == uid)
    _run(lambda s: s.execute(q))


FCM_PLATFORMS = ("android", "ios")


def add_fcm(uid, token, platform):
    token, platform = str(token or ""), str(platform or "")
    if not 20 <= len(token) <= 4096 or any(ch.isspace() or ord(ch) < 33 or ord(ch) > 126 for ch in token) or platform not in FCM_PLATFORMS:
        raise ValueError("that device could not be added")
    row = {"token": token, "user_id": uid, "platform": platform, "created": int(time.time())}
    _run(lambda s: db.upsert(s, FcmToken, row))


def remove_fcm(token, uid=None):
    q = delete(FcmToken).where(FcmToken.token == token)
    if uid is not None:
        q = q.where(FcmToken.user_id == uid)
    _run(lambda s: s.execute(q))


def fcm_tokens(uid):
    rows = _run(lambda s: s.execute(select(FcmToken.token, FcmToken.platform).where(FcmToken.user_id == uid)
                                    .order_by(FcmToken.created, FcmToken.token)).all())
    return [{"token": r[0], "platform": r[1]} for r in rows]


def push_subs(uid):
    rows = _run(lambda s: s.execute(select(PushSub.endpoint, PushSub.p256dh, PushSub.auth)
                                    .where(PushSub.user_id == uid).order_by(PushSub.id)).all())
    return [{"endpoint": e, "p256dh": p, "auth": a} for e, p, a in rows]


# ---------------------------------------------------------------- Telegram link
def new_tg_token(uid):
    tok = secrets.token_urlsafe(16)

    def go(s):
        s.execute(delete(TgLink).where(TgLink.user_id == uid))
        s.add(TgLink(token=tok, user_id=uid, created=int(time.time())))
    _run(go)
    return tok


def link_telegram(token, chat_id):
    """Called when someone sends /start <token> to the bot. Returns the email linked, or None."""
    def go(s):
        r = s.execute(select(TgLink.user_id, TgLink.created).where(TgLink.token == token)).first()
        if not r or time.time() - r[1] > TG_LINK_MINUTES * 60:
            return None
        s.execute(delete(TgLink).where(TgLink.token == token))
        s.execute(update(User).where(User.tg_chat == str(chat_id), User.id != r[0]).values(tg_chat=None))   # one chat, one account
        s.execute(update(User).where(User.id == r[0]).values(tg_chat=str(chat_id), tg_on=1))
        return s.scalar(select(User.email).where(User.id == r[0]))
    return _run(go)


def unlink_telegram(uid=None, chat_id=None):
    if uid is not None:
        _run(lambda s: s.execute(update(User).where(User.id == uid).values(tg_chat=None)))
    if chat_id is not None:
        _run(lambda s: s.execute(update(User).where(User.tg_chat == str(chat_id)).values(tg_chat=None)))


# ---------------------------------------------------------------- alert log (so one close is told once)
def claim_alert(uid, symbol, tf, close_t):
    """True the first time; False if this person was already told about this close."""
    row = {"user_id": uid, "symbol": symbol, "tf": tf, "close_t": int(close_t)}
    return _run(lambda s: db.insert_ignore(s, Sent, row)) == 1


# ---------------------------------------------------------------- snooze (the same alert again until the app is opened)
def add_snooze(uid, symbol, tf, close_t, msg, now=None):
    """Keep an alert that was just sent so it can be sent again. Does nothing if snooze is off."""
    if config.SNOOZE_TIMES <= 0:
        return
    now = now if now is not None else time.time()
    row = {"user_id": uid, "symbol": symbol, "tf": tf, "close_t": int(close_t), "msg": json.dumps(msg),
           "repeats": int(config.SNOOZE_TIMES), "next_at": now + config.SNOOZE_MINUTES * 60}
    _run(lambda s: db.upsert(s, Snooze, row))


def due_snoozes(now=None):
    now = now if now is not None else time.time()
    rows = _run(lambda s: s.execute(select(Snooze.user_id, Snooze.symbol, Snooze.tf, Snooze.close_t, Snooze.msg, Snooze.repeats)
                                    .where(Snooze.next_at <= now)).all())
    return [{"uid": r[0], "symbol": r[1], "tf": r[2], "close_t": r[3], "msg": json.loads(r[4]), "repeats": r[5]} for r in rows]


def snooze_sent(uid, symbol, tf, close_t, now=None):
    """One repeat went out: count it, and drop the alert after the last one."""
    now = now if now is not None else time.time()

    def go(s):
        s.execute(update(Snooze).where(Snooze.user_id == uid, Snooze.symbol == symbol, Snooze.tf == tf, Snooze.close_t == int(close_t))
                  .values(repeats=Snooze.repeats - 1, next_at=now + config.SNOOZE_MINUTES * 60))
        s.execute(delete(Snooze).where(Snooze.repeats <= 0))
    _run(go)


def ack_snooze(uid):
    """The person opened the app: nothing is sent again."""
    _run(lambda s: s.execute(delete(Snooze).where(Snooze.user_id == uid)))


def snooze_count(uid=None):
    q = select(func.count()).select_from(Snooze)
    if uid is not None:
        q = q.where(Snooze.user_id == uid)
    return _run(lambda s: s.scalar(q)) or 0


def prune_alert_log(older_than_days=30):
    cut = int((time.time() - older_than_days * 86400) * 1000)

    def go(s):
        s.execute(delete(Sent).where(Sent.close_t < cut))
        s.execute(delete(Reveal).where(Reveal.close_t < cut))
        s.execute(delete(AdSession).where(AdSession.started < cut / 1000))
        s.execute(delete(Snooze).where(Snooze.close_t < cut))
    _run(go)
