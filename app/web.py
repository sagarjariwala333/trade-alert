"""The phone / web app: accounts, each person's own watch list, alerts. Show only: no trading."""
import os
import json
import time
from collections import defaultdict, deque
from datetime import timedelta
from threading import Lock
from urllib.parse import urlparse

from flask import Flask, Response, jsonify, request, send_from_directory, session
from markupsafe import escape
from sqlalchemy.exc import DataError
from werkzeug.middleware.proxy_fix import ProxyFix

from . import access, ads, alert_extras, config, fcm, i18n, notify, plans, telegram, users, webpush
from . import billing as billing_mod, combos as combos_mod, econ as econ_mod, feedback, liquidations, market, market_tools as mt, news as news_mod, rules as rules_mod, strategies as strategies_mod, whales, chart as chart_mod, chart_ind as chart_ind_mod
from . import drawings as drawings_mod, legal, writeups
from . import edu as edu_mod, guide as guide_mod, affiliate as aff_mod, qr as qr_mod, pricing as pricing_mod
from . import backtest as backtest_mod
from . import mock_trade as mock_mod
from . import email_alerts as email_mod
from . import live as live_mod
from . import runner as runner_mod

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
MAX_DEVICES = 5
TEST_GAP_SECONDS = 30

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "manifest-src 'self'; worker-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


class Limiter:
    """Small in-memory brake: at most `limit` hits per `window` seconds for a (bucket, key)."""

    def __init__(self):
        self.hits = defaultdict(deque)
        self.lock = Lock()

    def count(self, bucket, key, window):
        now = time.time()
        with self.lock:
            q = self.hits[(bucket, key)]
            while q and now - q[0] > window:
                q.popleft()
            return len(q)

    def add(self, bucket, key):
        with self.lock:
            self.hits[(bucket, key)].append(time.time())

    def blocked(self, bucket, key, limit, window):
        return self.count(bucket, key, window) >= limit


def create_app(rn, push_session=None, tg_session=None, payments_session=None, ads_session=None):
    app = Flask(__name__, static_folder=None)
    app.config.update(
        SECRET_KEY=users.secret_key(),
        SESSION_COOKIE_NAME="ta_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=config.COOKIE_SECURE,
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        MAX_CONTENT_LENGTH=32 * 1024,
        JSON_SORT_KEYS=False,
    )
    legal.archive()                       # keep the text of the notice that is in force (what people accept is saved with its fingerprint)
    for admin_email in config.ADMIN_EMAILS:
        if users.user_by_email(admin_email) is None:
            print(f"WARNING: {admin_email} is an admin address but has no account yet. Sign up with it first, "
                  "or someone else could register it and see every user's Mock Trade slots.", flush=True)
    if config.TRUST_PROXY:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
    lim = Limiter()
    app.limiter = lim

    # ------------------------------------------------------------ guards
    @app.before_request
    def guard():
        if request.path == "/api/request":
            request.max_content_length = 5 * 1024 * 1024          # only this one takes a picture; everything else stays at 32 KB
        if request.path == "/api/stripe/webhook":
            request.max_content_length = 512 * 1024              # Stripe events can be bigger than our own calls
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            origin = request.headers.get("Origin")
            if origin and urlparse(origin).netloc != request.host:
                return jsonify({"error": "not allowed"}), 403
            if not request.is_json and not request.path.startswith("/email/"):          # the /email/ pages are form posts made with a secret link (also one-click unsubscribe by mail apps)
                return jsonify({"error": "bad request"}), 415
        return None

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Content-Security-Policy"] = CSP
        if config.COOKIE_SECURE:         # the site is only ever opened over https
            resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    def me():
        uid = session.get("uid")
        return users.get_user(uid) if uid else None

    def need_user():
        u = me()
        # a changed password or a block logs every other device out: the number kept in the cookie must still be the current one
        if u and (session.get("sv", 0) != users.session_version(u["id"]) or users.is_blocked(u["id"])):
            u = None
        if not u:
            session.clear()
        return u

    def body():
        j = request.get_json(silent=True)
        return j if isinstance(j, dict) else {}

    def ack_info():
        """Has THIS login accepted the notice within the last config.ACK_HOURS? (kept in the signed session cookie)"""
        at = session.get("ack_at")
        left = 0
        if isinstance(at, (int, float)) and not isinstance(at, bool):
            now = time.time()
            if at <= now + 60:
                left = config.ACK_HOURS * 3600 - (now - at)
        left = max(0, int(left))
        return {"needed": left <= 0, "seconds_left": left}

    def need_ack_user():
        """(user, None) when logged in and the notice is accepted, else (None, error response)."""
        u = need_user()
        if not u:
            return None, (jsonify({"error": "log in first"}), 401)
        if ack_info()["needed"]:
            return None, (jsonify({"error": "please accept the notice first", "ack_needed": True}), 403)
        return u, None

    def ip():
        return request.remote_addr or "?"

    def public(u):
        subs = users.push_subs(u["id"])
        plan = plans.of(u)
        sig = plan.get("signals")
        return {
            "email": u["email"], "admin": mock_mod.is_admin(u), "pairs": u["pairs"], "tfs": u["tfs"], "push_on": u["push_on"], "tg_on": u["tg_on"],
            "guide": guide_mod.is_open(u), "ref_id": aff_mod.ref_id_of(u["id"]), "notices": aff_mod.notices_of(u["id"]), "tg_linked": bool(u["tg_chat"]), "devices": len(subs), "app_devices": len(users.fcm_tokens(u["id"])), "lang": u["lang"], "ack": ack_info(),
            "plan": {
                "name": plans.name_of(u), "label": plan["label"], "max_tf": plan.get("max_tf"), "min_tf": plan.get("min_tf"), "ads": plan["ads"],
                "history_items": plan.get("history_items"), "live_alerts": plan.get("live_alerts", 0),
                "requests": bool(plan.get("requests")), "futures": bool(plan.get("futures")), "whales": bool(plan.get("whales")), "news": bool(plan.get("news")), "calendar": bool(plan.get("calendar")), "custom_rules": int(plan.get("custom_rules") or 0), "strategies": bool(plan.get("strategies")), "edit_params": bool(plan.get("edit_params")), "chart": bool(plan.get("chart")), "chart_types": chart_mod.types_of(u) if plan.get("chart") else [], "chart_layouts": chart_mod.max_layouts(u), "chart_drawings": drawings_mod.per_pair(u) if drawings_mod.allowed(u) else 0, "replay": chart_mod.chart_allowed_replay(u), "email": bool(email_mod.allowed(u)), "mock": mock_mod.slots_max(u), "backtest": bool(backtest_mod.allowed(u)), "backtest_saved": backtest_mod.saved_max(u), "chart_ind": bool(chart_ind_mod.allowed(u)), "market": bool(mt.allowed(u)), "alert_extras": bool(plan.get("alert_extras")), "live_range": bool(plan.get("live_range")), "market_tfs": list(config.MARKET_TFS) if mt.allowed(u) else [], "watchlist_pairs": mt.watch_max(u), "market_alerts": mt.alerts_max(u), "screeners": mt.screeners_max(u),
                "alerts": None if users.alert_slots(plan) is None else {"slots": users.alert_slots(plan), "count": len(users.alerts_of(u))},
                "signals": None if not sig or users.alert_slots(plan) is not None else {"fixed": sig["fixed"], "slots": sig["slots"],
                                                 "choosable": plans.choosable(plan),
                                                 "chosen": sorted(users.chosen_signals(u["id"]))},
            },
            "config": {
                "app_name": config.APP_NAME, "notice": config.NOTICE, "catalog": config.PAIR_CATALOG, "spot": [p for p in config.PAIR_CATALOG if p in config.SPOT_CATALOG],
                "timeframes": plans.filter_tfs(plan, config.ALLOWED_TIMEFRAMES), "max_pairs": plans.cap(plan, "max_pairs", config.MAX_PAIRS_PER_USER),
                "max_tfs": plans.cap(plan, "max_tfs", config.MAX_TFS_PER_USER), "push_ready": webpush.ready(),
                "vapid_public": webpush.public_key() if webpush.ready() else "",
                "telegram_ready": telegram.link_ready(), "terms_law": config.TERMS_LAW,
            },
        }

    def login(u):
        session.clear()
        session["uid"] = u["id"]
        session["sv"] = users.session_version(u["id"])
        session.permanent = True

    # ------------------------------------------------------------ pages and files
    def static(name, mimetype=None, cache="no-cache", extra=None):
        resp = send_from_directory(STATIC_DIR, name, mimetype=mimetype)
        resp.headers["Cache-Control"] = cache
        for k, v in (extra or {}).items():
            resp.headers[k] = v
        return resp

    @app.get("/")
    def index():
        return static("index.html", "text/html")

    @app.get("/app.js")
    def app_js():
        return static("app.js", "text/javascript")

    @app.get("/chart.js")
    def chart_js():
        return static("chart.js", "text/javascript")

    @app.get("/app.css")
    def app_css():
        return static("app.css", "text/css")

    @app.get("/sw.js")
    def sw():
        return static("sw.js", "text/javascript", extra={"Service-Worker-Allowed": "/"})

    @app.get("/manifest.webmanifest")
    def manifest():
        return static("manifest.webmanifest", "application/manifest+json")

    @app.get("/icons/<name>")
    def icons(name):
        if not name.endswith(".png"):
            return Response("not found", 404)
        return static("icons/" + name, "image/png", cache="public, max-age=86400")

    @app.get("/i18n/<code>.json")
    def i18n_file(code):
        if not i18n.CODE_RE.match(code) or code not in i18n.available():
            return Response("not found", 404)
        return static("i18n/" + code + ".json", "application/json")

    @app.get("/terms")
    def terms():
        """The notice, in the person's language if a file terms.<lang>.html exists (a person must translate it: it is a legal text),
        else in English with a line saying so."""
        lang = request.args.get("lang")
        if not (isinstance(lang, str) and i18n.CODE_RE.match(lang)):
            u = me()
            lang = i18n.lang_of(u) if u else config.DEFAULT_LANG
        if not i18n.CODE_RE.match(str(lang)):
            lang = "en"
        path = os.path.join(STATIC_DIR, f"terms.{lang}.html")
        translated = lang != "en" and os.path.isfile(path)
        with open(path if translated else os.path.join(STATIC_DIR, "terms.html"), encoding="utf-8") as f:
            html = f.read()
        contact = os.environ.get("CONTACT_EMAIL", "").strip()
        html = html.replace("{{app_name}}", config.APP_NAME)
        html = html.replace("{{operator}}", f"<p>Run by: {escape(config.OPERATOR_NAME)}{', ' + escape(config.OPERATOR_ADDRESS) if config.OPERATOR_ADDRESS else ''}</p>" if config.OPERATOR_NAME else "")
        html = html.replace("{{contact}}", f"<p>Contact: {contact}</p>" if contact and "<" not in contact else "")
        if lang != "en" and not translated:
            note = i18n.t(lang if lang in i18n.available() else "en", "server.terms.fallback")
            html = html.replace('<div class="card">', '<div class="card"><p class="note">' + escape(note) + '</p>', 1)
        return Response(html, mimetype="text/html")

    @app.get("/healthz")
    def healthz():
        return jsonify({"ok": True})

    # ------------------------------------------------------------ accounts
    @app.get("/api/public")
    def api_public():
        return jsonify({"app_name": config.APP_NAME, "notice": config.NOTICE, "logged_in": me() is not None,
                        "languages": i18n.named(), "default_lang": config.DEFAULT_LANG})

    @app.post("/api/signup")
    def api_signup():
        if lim.blocked("signup", ip(), 5, 3600):
            return jsonify({"error": "too many sign-ups from this network, try again later"}), 429
        lim.add("signup", ip())
        b = body()
        try:
            referrer = aff_mod.check_code(b.get("ref"))              # a wrong ID stops the sign-up with a clear message
            u = users.create_user(b.get("email"), b.get("password"), b.get("accept") is True)
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        aff_mod.ref_id_of(u["id"])
        if referrer:
            aff_mod.attach(u["id"], referrer, b.get("ref"))
        login(u)
        now = time.time()
        session["ack_at"] = now                       # they just accepted the notice to sign up
        users.record_ack(u["id"], "signup", now)
        rn.bootstrap_all()
        return jsonify({"ok": True})

    @app.post("/api/login")
    def api_login():
        b = body()
        em = str(b.get("email") or "").strip().lower()[:254]
        if lim.blocked("login-ip", ip(), 20, 900) or lim.blocked("login-email", em, 8, 900):
            return jsonify({"error": "too many tries, wait 15 minutes"}), 429
        u = users.authenticate(em, b.get("password"))
        if not u:
            lim.add("login-ip", ip())
            lim.add("login-email", em)
            return jsonify({"error": "email or password is not right"}), 401
        login(u)
        return jsonify({"ok": True})

    @app.post("/api/logout")
    def api_logout():
        session.clear()
        return jsonify({"ok": True})

    @app.get("/api/me")
    def api_me():
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        return jsonify(public(u))

    @app.post("/api/password")
    def api_password():
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        if lim.blocked("pw", str(u["id"]), 8, 900):
            return jsonify({"error": "too many tries, wait 15 minutes"}), 429
        b = body()
        try:
            session["sv"] = users.change_password(u["id"], b.get("old"), b.get("new"))     # this device stays in, the others are logged out
        except ValueError as e:
            lim.add("pw", str(u["id"]))
            return jsonify({"error": str(e)}), 400
        return jsonify({"ok": True})

    @app.post("/api/account/delete")
    def api_delete():
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        if lim.blocked("pw", str(u["id"]), 8, 900):
            return jsonify({"error": "too many tries, wait 15 minutes"}), 429
        try:
            pw = body().get("password")
            if not users.password_ok(u["id"], pw):
                raise ValueError("the password is not right")
            billing_mod.cancel_for_delete(u["id"], payments_session)      # the subscription ends first; if that fails the account stays
            aff_mod.forget(u["id"])                                       # leaves the referral program first: the people they brought are told, no more bonus is worked out
            shas = feedback.images_of(u["id"])
            users.delete_user(u["id"], pw)
            feedback.drop_files(shas)
        except ValueError as e:
            lim.add("pw", str(u["id"]))
            return jsonify({"error": str(e)}), 400
        session.clear()
        return jsonify({"ok": True})

    @app.post("/api/account/export")
    def api_export():
        """Download everything kept about the person (their own rows; no password hash, keys or tokens). Password asked."""
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        if lim.blocked("export", str(u["id"]), 5, 3600) or lim.blocked("pw", str(u["id"]), 8, 900):
            return jsonify({"error": "too many tries, wait a while"}), 429
        if not users.password_ok(u["id"], body().get("password")):
            lim.add("pw", str(u["id"]))
            return jsonify({"error": "the password is not right"}), 400
        lim.add("export", str(u["id"]))
        data = {"exported_at": int(time.time()), "app": config.APP_NAME, "data": users.export_data(u["id"])}
        resp = Response(json.dumps(data, ensure_ascii=False, indent=1, default=str), mimetype="application/json")
        resp.headers["Content-Disposition"] = "attachment; filename=my-data.json"
        return resp

    # ------------------------------------------------------------ watch list
    @app.post("/api/prefs")
    def api_prefs():
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        b = body()
        try:
            users.save_prefs(u["id"], b.get("pairs"), b.get("tfs"), b.get("push_on", True), b.get("tg_on", True),
                             lang=b.get("lang"))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        rn.bootstrap_all()
        return jsonify({"ok": True})

    @app.post("/api/guide")
    def api_guide():
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        b = body()
        try:
            if b.get("skip") is True:
                guide_mod.mark(u["id"])
                return jsonify({"ok": True})
            out = guide_mod.finish(u, b.get("coin"), b.get("market"), b.get("tf"), b.get("kind"))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        rn.bootstrap_all()
        return jsonify({"ok": True, **out})

    @app.get("/api/latest")
    def api_latest():
        u, bad = need_ack_user()
        if bad:
            return bad
        users.ack_snooze(u["id"])                              # the app is open: nothing is sent again
        rev = {p: ads.revealed(u["id"], p) for p in u["pairs"]}
        items = {p: {tf: access.view(u, runner_mod.latest(p, tf), rev[p], texts=True) for tf in u["tfs"]} for p in u["pairs"]}
        status = {p: {tf: rn.status.get((p, tf), {"state": "waiting"}) for tf in u["tfs"]} for p in u["pairs"]}
        return jsonify({"pairs": u["pairs"], "timeframes": u["tfs"], "items": items, "status": status,
                        "now_label": runner_mod.label(int(time.time() * 1000))})

    @app.get("/api/edu")
    def api_edu():
        u, bad = need_ack_user()
        if bad:
            return bad
        out = edu_mod.current()
        if request.args.get("archive"):
            out["past"] = edu_mod.archive()
        return jsonify(out)

    @app.get("/api/analysis")
    def api_analysis():
        """One close of one pair + timeframe, as this person may see it (where an alert tap goes)."""
        u, bad = need_ack_user()
        if bad:
            return bad
        sym, tf = request.args.get("symbol", ""), request.args.get("tf", "")
        try:
            ct = int(request.args.get("close_t", ""))
        except ValueError:
            return jsonify({"error": "that signal is not on your list"}), 400
        if sym not in u["pairs"] or tf not in u["tfs"]:
            return jsonify({"error": "that signal is not on your list"}), 400
        users.ack_snooze(u["id"])                              # opened from an alert: nothing is sent again
        a = runner_mod.get_analysis(sym, tf, ct)
        if a is None:
            return jsonify({"error": "that signal is not there"}), 404
        rev = ads.revealed(u["id"], sym)
        if plans.of(u).get("history_items") is not None:        # a plan with a small history: the newest close, or one in its list
            newest = (runner_mod.latest(sym, tf) or {}).get("close_t")
            rows = [x for x in runner_mod.history(300, sym) if x.get("tf") in u["tfs"]]
            allowed = {(x.get("tf"), x.get("close_t")) for x in access.history(u, rows, rev)}
            if ct != newest and (tf, ct) not in allowed:
                return jsonify({"error": "that signal is not there"}), 404
        return jsonify(access.view(u, a, rev, texts=True))

    # ------------------------------------------------------------ live alerts (a level or a % move, told at once)
    @app.get("/api/live")
    def api_live():
        u, bad = need_ack_user()
        if bad:
            return bad
        mx = live_mod.limit_for(u)
        if mx <= 0:
            return jsonify({"error": "your plan does not have live alerts"}), 403
        users.ack_snooze(u["id"])                              # opened from a live alert: nothing is sent again
        return jsonify({"alerts": live_mod.listing(u["id"]), "max": mx, "symbols": list(config.PAIR_CATALOG) + config.spot_pairs(),
                        "metrics": {m: {"signed": i["signed"], "moves": i["moves"]} for m, i in live_mod.metrics_for(u).items()},
                        "windows": list(live_mod.WINDOWS), "expiries": list(alert_extras.EXPIRIES), "note_max": alert_extras.NOTE_MAX,
                        "range_metrics": [m for m, i in live_mod.METRICS.items() if i.get("range")],
                        "prices": {s: live_mod.last(s, "price") for s in list(config.PAIR_CATALOG) + config.spot_pairs() if live_mod.last(s, "price") is not None}})

    # ------------------------------------------------------------ futures numbers (open interest, funding, long/short, ...)
    @app.get("/api/futures")
    def api_futures():
        u, bad = need_ack_user()
        if bad:
            return bad
        if not plans.of(u).get("futures"):
            return jsonify({"error": "your plan does not have futures data"}), 403
        out = {}
        for sym in u["pairs"]:
            if config.is_spot(sym):               # futures numbers exist only for futures pairs
                continue
            d = market.futures_get(sym)
            row = {"values": d["values"] if d else {}, "ts": int(d["ts"]) if d else None, "next_funding": d["next_funding"] if d else None}
            if liquidations.connected():
                lg, sh = liquidations.totals(sym)
                row["liq"] = {"long": lg, "short": sh}
            out[sym] = row
        return jsonify({"pairs": out, "liq_on": liquidations.connected()})

    # ------------------------------------------------------------ whale moves (information only)
    @app.get("/api/whales")
    def api_whales():
        u, bad = need_ack_user()
        if bad:
            return bad
        if not plans.of(u).get("whales"):
            return jsonify({"error": "your plan does not have whale moves"}), 403
        users.ack_snooze(u["id"])                              # opened from a whale alert: nothing is sent again
        prefs = whales.get_prefs(u["id"])
        lang = i18n.lang_of(u)
        feed = []
        for e in whales.feed_for(u, prefs):
            m = notify.build_whale(lang, e)
            feed.append({"kind": e["kind"], "symbol": e["symbol"], "ts": int(e["ts"]), "title": m["title"], "body": m["push_body"]})
        return jsonify({"prefs": prefs, "options": list(whales.MIN_OPTIONS), "kinds": list(whales.KINDS), "feed": feed,
                        "chain_on": bool(config.WHALE_ALERT_KEY), "liq_on": liquidations.connected()})

    @app.post("/api/whales")
    def api_whales_set():
        u, bad = need_ack_user()
        if bad:
            return bad
        if lim.blocked("whales", str(u["id"]), 30, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("whales", str(u["id"]))
        try:
            return jsonify(whales.set_prefs(u, body()))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    # ------------------------------------------------------------ news (a headline and its link; Free opens each after an ad)
    @app.get("/api/news")
    def api_news():
        u, bad = need_ack_user()
        if bad:
            return bad
        if not plans.of(u).get("news"):
            return jsonify({"error": "your plan does not have news"}), 403
        users.ack_snooze(u["id"])                              # opened from a news alert: nothing is sent again
        ads_on = bool(plans.of(u).get("ads"))
        seen = ads.revealed(u["id"], news_mod.SYMBOL)
        items = []
        for it in news_mod.latest():
            locked = ads_on and (news_mod.TF, it["id"]) not in seen
            row = {"id": it["id"], "breaking": it["breaking"], "ts": int(it["ts"]), "locked": locked}
            if not locked:
                row.update(title=it["title"], source=it["source"], link=it["link"])
            items.append(row)
        return jsonify({"prefs": news_mod.get_prefs(u["id"]), "items": items})

    @app.post("/api/news")
    def api_news_set():
        u, bad = need_ack_user()
        if bad:
            return bad
        if lim.blocked("news", str(u["id"]), 30, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("news", str(u["id"]))
        try:
            return jsonify(news_mod.set_prefs(u, body()))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    # ------------------------------------------------------------ economic calendar (Free opens each event after an ad)
    @app.get("/api/calendar")
    def api_calendar():
        u, bad = need_ack_user()
        if bad:
            return bad
        if not plans.of(u).get("calendar"):
            return jsonify({"error": "your plan does not have the calendar"}), 403
        users.ack_snooze(u["id"])                              # opened from a calendar alert: nothing is sent again
        ads_on = bool(plans.of(u).get("ads"))
        seen = ads.revealed(u["id"], econ_mod.SYMBOL)
        items = []
        for ev in econ_mod.upcoming():
            locked = ads_on and (econ_mod.TF, ev["id"]) not in seen
            row = {"id": ev["id"], "impact": ev["impact"], "ts": int(ev["ts"]), "locked": locked}
            if not locked:
                row.update(title=ev["title"], country=ev["country"], forecast=ev["forecast"], previous=ev["previous"])
            items.append(row)
        return jsonify({"prefs": econ_mod.get_prefs(u["id"]), "items": items, "leads": config.CALENDAR_LEADS,
                        "currencies": config.CALENDAR_CURRENCIES})

    @app.post("/api/calendar")
    def api_calendar_set():
        u, bad = need_ack_user()
        if bad:
            return bad
        if lim.blocked("calendar", str(u["id"]), 30, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("calendar", str(u["id"]))
        try:
            return jsonify(econ_mod.set_prefs(u, body()))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    # ------------------------------------------------------------ a person's own rules
    def rules_answer(u):
        return {"rules": rules_mod.mine(u["id"]), "hits": rules_mod.hits(u["id"]), "families": rules_mod.families(),
                "max": rules_mod.limit(u), "window_max": combos_mod.RECENT, "parts": [rules_mod.MIN_PARTS, rules_mod.MAX_PARTS]}

    @app.get("/api/rules")
    def api_rules():
        u, bad = need_ack_user()
        if bad:
            return bad
        if rules_mod.limit(u) <= 0:
            return jsonify({"error": "your plan does not have your own rules"}), 403
        return jsonify(rules_answer(u))

    def rules_change(fn):
        u, bad = need_ack_user()
        if bad:
            return bad
        if lim.blocked("rules", str(u["id"]), 30, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("rules", str(u["id"]))
        try:
            fn(u, body())
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        return jsonify(rules_answer(u))

    @app.post("/api/rules")
    def api_rules_create():
        return rules_change(lambda u, b: rules_mod.create(u, b))

    @app.post("/api/rules/toggle")
    def api_rules_toggle():
        return rules_change(lambda u, b: rules_mod.set_enabled(u, b.get("id"), b.get("enabled")))

    @app.post("/api/rules/delete")
    def api_rules_delete():
        return rules_change(lambda u, b: rules_mod.delete(u, b.get("id")))

    # ------------------------------------------------------------ Common Strategy (everybody sees the list; Max switches them on)
    def strategies_answer(u):
        ok = strategies_mod.allowed(u)
        can = set(strategies_mod.available(u))
        return {"allowed": ok, "items": strategies_mod.catalog(strategies_mod.shown_to(u)), "on": [k for k in strategies_mod.enabled(u["id"]) if k in can] if ok else [],
                "mine": strategies_mod.saved(u["id"]) if ok else {},
                "hits": strategies_mod.hits(u["id"]) if ok else []}

    @app.get("/api/strategies")
    def api_strategies():
        u, bad = need_ack_user()
        if bad:
            return bad
        return jsonify(strategies_answer(u))

    @app.post("/api/strategies")
    def api_strategies_set():
        u, bad = need_ack_user()
        if bad:
            return bad
        if lim.blocked("strategies", str(u["id"]), 60, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("strategies", str(u["id"]))
        b = body()
        try:
            if "all" in b:
                strategies_mod.set_all(u, b.get("all"))
            elif b.get("reset") is True:
                strategies_mod.reset_params(u, b.get("key"))
            elif "params" in b:
                strategies_mod.set_params(u, b.get("key"), b.get("params"))
            else:
                strategies_mod.set_enabled(u, b.get("key"), b.get("enabled"))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        return jsonify(strategies_answer(u))

    # ------------------------------------------------------------ Chart tab (show-only: the candles, the signals marked on them, saved layouts)
    @app.get("/api/chart")
    def api_chart():
        u, bad = need_ack_user()
        if bad:
            return bad
        if lim.blocked("chart", str(u["id"]), 120, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("chart", str(u["id"]))
        try:
            ind = chart_ind_mod.parse(u, request.args.get("ind"))
            return jsonify(chart_mod.build(u, request.args.get("symbol", ""), request.args.get("tf", ""), request.args.get("type", "candles"), request.args.get("n"), ind))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.post("/api/chart/indicators")
    def api_chart_indicators():
        """Checks the indicators (and their numbers) a person wants on the chart and gives them back complete. Nothing is stored."""
        u, bad = need_ack_user()
        if bad:
            return bad
        if lim.blocked("chart", str(u["id"]), 120, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("chart", str(u["id"]))
        try:
            return jsonify({"ind": chart_ind_mod.clean_list(u, body().get("ind"))})
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    # ------------------------------------------------------------ Market tab (show-only: a watchlist, top movers, a screener, and alerts on them)
    def market_gate():
        u, bad = need_ack_user()
        if bad:
            return None, bad
        if not mt.allowed(u):
            return None, (jsonify({"error": "the market tools are not in your plan"}), 403)
        if lim.blocked("market", str(u["id"]), 240, 60):
            return None, (jsonify({"error": "slow down a little"}), 429)
        lim.add("market", str(u["id"]))
        return u, None

    def market_try(fn):
        try:
            return jsonify(fn())
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.get("/api/market/watchlist")
    def api_market_watch():
        u, bad = market_gate()
        if bad:
            return bad
        return market_try(lambda: {**mt.watch_rows(u, mt.clean_tf(request.args.get("tf", config.MARKET_TFS[0] if config.MARKET_TFS else ""))),
                                   "max": mt.watch_max(u), "pairs": list(config.PAIR_CATALOG), "tfs": list(config.MARKET_TFS)})

    @app.post("/api/market/watchlist")
    def api_market_watch_set():
        u, bad = market_gate()
        if bad:
            return bad
        b = body()
        return market_try(lambda: {"watchlist": mt.set_watch(u, b.get("symbol"), b.get("on"))})

    @app.get("/api/market/all")
    def api_market_all():
        """Every coin on the list with its numbers, for picking what to star."""
        u, bad = market_gate()
        if bad:
            return bad
        snap, ts = mt.snapshot()
        return jsonify({"ts": ts, "rows": [{"symbol": s, **{k: snap[s][k] for k in ("price", "change", "volume")}} for s in config.PAIR_CATALOG if s in snap],
                        "watchlist": mt.watchlist(u["id"])})

    @app.get("/api/market/movers")
    def api_market_movers():
        u, bad = market_gate()
        if bad:
            return bad
        return market_try(lambda: mt.movers(request.args.get("window", "24h")))

    @app.get("/api/market/screener")
    def api_market_screener():
        u, bad = market_gate()
        if bad:
            return bad
        return jsonify({"filters": mt.catalog(), "saved": mt.screeners(u["id"]), "max": mt.screeners_max(u), "max_filters": mt.MAX_FILTERS, "tfs": list(config.MARKET_TFS)})

    @app.post("/api/market/screener/run")
    def api_market_screener_run():
        u, bad = market_gate()
        if bad:
            return bad
        b = body()
        return market_try(lambda: mt.run_screener(mt.clean_tf(b.get("tf")), mt.clean_filters(b.get("filters"))))

    @app.post("/api/market/screener/save")
    def api_market_screener_save():
        u, bad = market_gate()
        if bad:
            return bad
        b = body()
        return market_try(lambda: {"saved": mt.save_screener(u, b.get("name"), b.get("tf"), b.get("filters"))})

    @app.post("/api/market/screener/delete")
    def api_market_screener_delete():
        u, bad = market_gate()
        if bad:
            return bad
        return market_try(lambda: {"saved": mt.delete_screener(u, body().get("id"))})

    @app.post("/api/market/screener/alert")
    def api_market_screener_alert():
        u, bad = market_gate()
        if bad:
            return bad
        b = body()
        return market_try(lambda: {"saved": mt.set_screener_alert(u, b.get("id"), b.get("on"))})

    @app.get("/api/market/alerts")
    def api_market_alerts():
        u, bad = market_gate()
        if bad:
            return bad
        return jsonify({"alerts": mt.alerts(u["id"]), "kinds": mt.kinds_info(), "max": mt.alerts_max(u), "used": mt.alert_count(u),
                        "tfs": list(config.MARKET_TFS), "windows": list(mt.WINDOWS), "lists": list(mt.LISTS), "pairs": list(config.PAIR_CATALOG),
                        "expiries": list(alert_extras.EXPIRIES), "note_max": alert_extras.NOTE_MAX})

    @app.post("/api/market/alerts")
    def api_market_alerts_add():
        u, bad = market_gate()
        if bad:
            return bad
        return market_try(lambda: {"alert": mt.create_alert(u, body())})

    @app.post("/api/market/alerts/delete")
    def api_market_alerts_delete():
        u, bad = market_gate()
        if bad:
            return bad

        def go():
            mt.delete_alert(u["id"], body().get("id"))
            return {"alerts": mt.alerts(u["id"])}
        return market_try(go)

    @app.post("/api/chart/layout")
    def api_chart_layout():
        u, bad = need_ack_user()
        if bad:
            return bad
        if lim.blocked("chartlayout", str(u["id"]), 30, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("chartlayout", str(u["id"]))
        b = body()
        try:
            return jsonify({"layouts": chart_mod.save_layout(u, b.get("name"), b.get("symbol"), b.get("tf"), b.get("type"), b.get("ind"))})
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.post("/api/chart/drawing")
    def api_chart_drawing():
        u, bad = need_ack_user()
        if bad:
            return bad
        if lim.blocked("chartdraw", str(u["id"]), 120, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("chartdraw", str(u["id"]))
        b = body()
        try:
            return jsonify({"drawings": drawings_mod.save(u, b.get("symbol"), b.get("kind"), b.get("pts"), b.get("text"), b.get("color"), b.get("id"))})
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.post("/api/chart/drawing/delete")
    def api_chart_drawing_delete():
        u, bad = need_ack_user()
        if bad:
            return bad
        if lim.blocked("chartdraw", str(u["id"]), 120, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("chartdraw", str(u["id"]))
        b = body()
        try:
            if b.get("all") is True:
                return jsonify({"drawings": drawings_mod.clear(u, b.get("symbol"))})
            return jsonify({"drawings": drawings_mod.delete(u, b.get("symbol"), b.get("id"))})
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.post("/api/chart/layout/delete")
    def api_chart_layout_delete():
        u, bad = need_ack_user()
        if bad:
            return bad
        if lim.blocked("chartlayout", str(u["id"]), 30, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("chartlayout", str(u["id"]))
        try:
            return jsonify({"layouts": chart_mod.delete_layout(u, body().get("id"))})
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    # ------------------------------------------------------------ Backtest tab (show-only: what would have happened on the past candles)
    def bt_gate(key, n, secs=60):
        u, bad = need_ack_user()
        if bad:
            return None, bad
        if not backtest_mod.allowed(u):
            return None, (jsonify({"error": "backtest is not in your plan"}), 403)
        if lim.blocked(key, str(u["id"]), n, secs):
            return None, (jsonify({"error": "slow down a little"}), 429)
        lim.add(key, str(u["id"]))
        return u, None

    @app.get("/api/backtest/catalog")
    def api_backtest_catalog():
        u, bad = bt_gate("btcat", 60)
        if bad:
            return bad
        return jsonify(backtest_mod.catalog(u))

    @app.post("/api/backtest/run")
    def api_backtest_run():
        u, bad = bt_gate("btrun", 20)
        if bad:
            return bad
        b = body()
        try:
            return jsonify({"job": backtest_mod.submit(u, b.get("symbol"), b.get("tf"), b.get("source"), b.get("options"))})
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.get("/api/backtest/job")
    def api_backtest_job():
        u, bad = bt_gate("btjob", 600)
        if bad:
            return bad
        j = backtest_mod.job_of(u, request.args.get("id"))
        if j is None:
            return jsonify({"error": "that test is gone: run it again"}), 404
        return jsonify(backtest_mod.job_public(j))

    @app.get("/api/backtest/csv")
    def api_backtest_csv():
        u, bad = bt_gate("btcsv", 20)
        if bad:
            return bad
        j = backtest_mod.job_of(u, request.args.get("id"))
        if j is None or j["status"] != "done":
            return jsonify({"error": "that test is gone: run it again"}), 404
        resp = Response(backtest_mod.csv_of(j), mimetype="text/csv")
        resp.headers["Content-Disposition"] = "attachment; filename=backtest.csv"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/backtest/save")
    def api_backtest_save():
        u, bad = bt_gate("btsave", 30)
        if bad:
            return bad
        b = body()
        try:
            return jsonify({"saved": backtest_mod.save(u, b.get("name"), b.get("symbol"), b.get("tf"), b.get("source"), b.get("options"))})
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.post("/api/backtest/delete")
    def api_backtest_delete():
        u, bad = bt_gate("btsave", 30)
        if bad:
            return bad
        try:
            return jsonify({"saved": backtest_mod.delete_saved(u, body().get("id"))})
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    # ------------------------------------------------------------ Mock Trade (pretend trades that run live; show-only) and the admin view of them
    def mock_gate(key, n, secs=60):
        u, bad = need_ack_user()
        if bad:
            return None, bad
        if not mock_mod.allowed(u):
            return None, (jsonify({"error": "mock trade is not in your plan"}), 403)
        if lim.blocked(key, str(u["id"]), n, secs):
            return None, (jsonify({"error": "slow down a little"}), 429)
        lim.add(key, str(u["id"]))
        return u, None

    def mock_do(key, n, fn, secs=60):
        u, bad = mock_gate(key, n, secs)
        if bad:
            return bad
        try:
            return jsonify(fn(u, body()))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.get("/api/mock/catalog")
    def api_mock_catalog():
        u, bad = mock_gate("mockcat", 60)
        return bad or jsonify(mock_mod.catalog(u))

    @app.get("/api/mock/state")
    def api_mock_state():
        u, bad = mock_gate("mockget", 120)
        return bad or jsonify(mock_mod.state(u))

    @app.get("/api/mock/shared")
    def api_mock_shared():
        u, bad = mock_gate("mockshared", 60)
        if bad:
            return bad
        try:
            return jsonify({"shared": mock_mod.shared_list(u)})
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.post("/api/mock/accept")
    def api_mock_accept():
        return mock_do("mockset", 30, lambda u, b: mock_mod.accept(u))

    @app.post("/api/mock/create")
    def api_mock_create():
        return mock_do("mockset", 30, lambda u, b: mock_mod.create(u, b.get("slot"), b.get("name"), b.get("symbol"), b.get("tf"), b.get("source"), b.get("opts"), b.get("balance")))

    @app.post("/api/mock/update")
    def api_mock_update():
        return mock_do("mockset", 30, lambda u, b: mock_mod.update(u, b.get("slot"), b.get("fields")))

    @app.post("/api/mock/close")
    def api_mock_close():
        return mock_do("mockact", 30, lambda u, b: mock_mod.close_now(u, b.get("slot")))

    @app.post("/api/mock/reset")
    def api_mock_reset():
        return mock_do("mockact", 30, lambda u, b: mock_mod.reset(u, b.get("slot"), b.get("balance")))

    @app.post("/api/mock/delete")
    def api_mock_delete():
        return mock_do("mockact", 30, lambda u, b: mock_mod.delete(u, b.get("slot")))

    @app.post("/api/mock/copy")
    def api_mock_copy():
        return mock_do("mockset", 30, lambda u, b: mock_mod.copy_shared(u, b.get("id"), b.get("slot"), b.get("name")))

    @app.get("/api/admin/mock")
    def api_admin_mock():
        u, bad = need_ack_user()
        if bad:
            return bad
        if not mock_mod.is_admin(u):
            return jsonify({"error": "not allowed"}), 403
        if lim.blocked("adminmock", str(u["id"]), 60, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("adminmock", str(u["id"]))
        return jsonify(mock_mod.admin_overview())

    def admin_do(key, fn):
        u, bad = need_ack_user()
        if bad:
            return bad
        if not mock_mod.is_admin(u):
            return jsonify({"error": "not allowed"}), 403
        if lim.blocked(key, str(u["id"]), 30, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add(key, str(u["id"]))
        try:
            return jsonify(fn(u, body()))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.post("/api/admin/mock/unshare")
    def api_admin_unshare():
        return admin_do("adminunshare", lambda u, b: mock_mod.admin_unshare(b.get("id")))

    @app.post("/api/admin/block")
    def api_admin_block():
        return admin_do("adminblock", lambda u, b: mock_mod.admin_block(u, b.get("user_id"), b.get("blocked")))

    # ------------------------------------------------------------ Admin panel: the numbers of each plan, promotions, who is on which plan
    def admin_get(key, fn):
        u, bad = need_ack_user()
        if bad:
            return bad
        if not mock_mod.is_admin(u):
            return jsonify({"error": "not allowed"}), 403
        if lim.blocked(key, str(u["id"]), 60, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add(key, str(u["id"]))
        return jsonify(fn(u))

    @app.get("/api/admin/plans")
    def api_admin_plans():
        return admin_get("adminplans", lambda u: plans.admin_view())

    @app.post("/api/admin/plans/set")
    def api_admin_plans_set():
        return admin_do("adminplanset", lambda u, b: plans.admin_set(u["email"], b.get("plan"), b.get("values")))

    @app.post("/api/admin/plans/reset")
    def api_admin_plans_reset():
        return admin_do("adminplanreset", lambda u, b: plans.admin_reset(u["email"], b.get("plan")))

    @app.post("/api/admin/promo")
    def api_admin_promo():
        return admin_do("adminpromo", lambda u, b: plans.admin_promo_add(u["email"], b))

    @app.post("/api/admin/promo/delete")
    def api_admin_promo_delete():
        return admin_do("adminpromodel", lambda u, b: plans.admin_promo_delete(u["email"], b.get("id")))

    @app.get("/api/admin/people")
    def api_admin_people():
        return admin_get("adminpeople", lambda u: {"people": [{"id": p["id"], "email": p["email"], "plan": p["plan"]} for p in users.all_users()[-300:]],
                                                    "plans": list(plans.PLANS), "labels": {n: plans.effective(n)["label"] for n in plans.PLANS}})

    @app.post("/api/admin/person-plan")
    def api_admin_person_plan():
        def go(u, b):
            uid = b.get("user_id")
            if not isinstance(uid, int) or isinstance(uid, bool) or not users.get_user(uid):
                raise ValueError("no such account")
            users.set_plan(uid, b.get("plan"))
            return {"ok": True}
        return admin_do("adminpersonplan", go)

    # ------------------------------------------------------------ Affiliate: a person's own ID, joining and leaving, notices
    def link_base():
        return config.PUBLIC_URL or request.url_root.rstrip("/")

    def person_do(key, fn):
        u, bad = need_ack_user()
        if bad:
            return bad
        if lim.blocked(key, str(u["id"]), 30, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add(key, str(u["id"]))
        try:
            return jsonify(fn(u, body()))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.get("/api/affiliate")
    def api_affiliate():
        return person_do("affview", lambda u, b: aff_mod.member_view(u["id"], link_base()))

    @app.post("/api/affiliate/join")
    def api_affiliate_join():
        def go(u, b):
            aff_mod.self_join(u["id"])
            return aff_mod.member_view(u["id"], link_base())
        return person_do("affjoin", go)

    @app.post("/api/affiliate/leave")
    def api_affiliate_leave():
        def go(u, b):
            aff_mod.leave(u["id"])
            return aff_mod.member_view(u["id"], link_base())
        return person_do("affleave", go)

    @app.get("/api/affiliate/qr.svg")
    def api_affiliate_qr():
        u, bad = need_ack_user()
        if bad:
            return bad
        if not aff_mod.is_member(u["id"]):
            return jsonify({"error": "join the program first"}), 403
        return Response(qr_mod.svg(f"{link_base()}/?ref={aff_mod.ref_id_of(u['id'])}"), mimetype="image/svg+xml", headers={"Cache-Control": "no-store"})

    @app.post("/api/notices/dismiss")
    def api_notice_dismiss():
        def go(u, b):
            nid = b.get("id")
            if not isinstance(nid, int) or isinstance(nid, bool):
                raise ValueError("no such notice")
            aff_mod.dismiss(u["id"], nid)
            return {"ok": True}
        return person_do("noticedismiss", go)

    # ------------------------------------------------------------ Admin: affiliate rules, people, payments
    @app.get("/api/admin/affiliate")
    def api_admin_aff():
        return admin_get("adminaff", lambda u: aff_mod.admin_view())

    @app.post("/api/admin/affiliate/default")
    def api_admin_aff_default():
        return admin_do("adminaffdef", lambda u, b: aff_mod.set_default(u["email"], b))

    @app.post("/api/admin/affiliate/promo")
    def api_admin_aff_promo():
        return admin_do("adminaffpromo", lambda u, b: aff_mod.add_promo(u["email"], b))

    @app.post("/api/admin/affiliate/promo/delete")
    def api_admin_aff_promo_del():
        return admin_do("adminaffpromodel", lambda u, b: aff_mod.del_promo(u["email"], b.get("id")))

    @app.get("/api/admin/pricing")
    def api_admin_pricing():
        return admin_get("adminpricing", lambda u: pricing_mod.admin_view())

    @app.post("/api/admin/pricing/list")
    def api_admin_pricing_list():
        return admin_do("adminpricelist", lambda u, b: pricing_mod.set_list(u["email"], b))

    @app.post("/api/admin/pricing/promo")
    def api_admin_pricing_promo():
        return admin_do("adminpricepromo", lambda u, b: pricing_mod.add_promo(u["email"], b))

    @app.post("/api/admin/pricing/promo/delete")
    def api_admin_pricing_promo_del():
        return admin_do("adminpricepromodel", lambda u, b: pricing_mod.del_promo(u["email"], b.get("id")))

    @app.post("/api/admin/affiliate/money")
    def api_admin_aff_money():
        return admin_do("adminaffmoney", lambda u, b: aff_mod.set_money(u["email"], b))

    @app.post("/api/admin/affiliate/refund")
    def api_admin_aff_refund():
        return admin_do("adminaffrefund", lambda u, b: aff_mod.refund(u["email"], b.get("id")))

    @app.post("/api/admin/affiliate/payout")
    def api_admin_aff_payout():
        def go(u, b):
            uid = b.get("user_id")
            if not isinstance(uid, int) or isinstance(uid, bool):
                raise ValueError("no such account")
            return aff_mod.payout(u["email"], uid)
        return admin_do("adminaffpayout", go)

    @app.post("/api/admin/affiliate/appoint")
    def api_admin_aff_appoint():
        return admin_do("adminaffappoint", lambda u, b: aff_mod.appoint(u["email"], b))

    @app.post("/api/admin/affiliate/remove")
    def api_admin_aff_remove():
        def go(u, b):
            uid = b.get("user_id")
            if not isinstance(uid, int) or isinstance(uid, bool):
                raise ValueError("no such account")
            return aff_mod.remove(u["email"], uid)
        return admin_do("adminaffremove", go)

    @app.post("/api/admin/affiliate/own")
    def api_admin_aff_own():
        return admin_do("adminaffown", lambda u, b: aff_mod.set_override(u["email"], b))

    @app.post("/api/admin/affiliate/payment")
    def api_admin_aff_pay():
        def go(u, b):
            aff_mod.record_payment(u["email"], b)
            return aff_mod.admin_view()
        return admin_do("adminaffpay", go)

    @app.post("/api/admin/affiliate/paid")
    def api_admin_aff_paid():
        return admin_do("adminaffpaid", lambda u, b: aff_mod.mark_paid(u["email"], b.get("id")))

    @app.post("/api/admin/affiliate/recalc")
    def api_admin_aff_recalc():
        def go(u, b):
            aff_mod.recalc(u["email"])
            return aff_mod.admin_view()
        return admin_do("adminaffrecalc", go)

    # ------------------------------------------------------------ Email alerts (an address confirmed by a link, what to send and how)
    def email_gate(key, n, secs=60):
        u, bad = need_ack_user()
        if bad:
            return None, bad
        if not email_mod.allowed(u):
            return None, (jsonify({"error": "email alerts are not in your plan"}), 403)
        if lim.blocked(key, str(u["id"]), n, secs):
            return None, (jsonify({"error": "slow down a little"}), 429)
        lim.add(key, str(u["id"]))
        return u, None

    @app.get("/api/email")
    def api_email():
        u, bad = email_gate("emailget", 60)
        if bad:
            return bad
        return jsonify(email_mod.status(u))

    @app.post("/api/email/address")
    def api_email_address():
        u, bad = email_gate("emailaddr", 6, 3600)
        if bad:
            return bad
        try:
            return jsonify(email_mod.set_address(u, body().get("address")))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.post("/api/email/resend")
    def api_email_resend():
        u, bad = email_gate("emailaddr", 6, 3600)
        if bad:
            return bad
        try:
            return jsonify(email_mod.resend(u))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.post("/api/email/settings")
    def api_email_settings():
        u, bad = email_gate("emailset", 60)
        if bad:
            return bad
        b = body()
        try:
            return jsonify(email_mod.save_settings(u, b.get("enabled"), b.get("mode"), b.get("hour"), b.get("kinds"), b.get("pairs"), b.get("tfs")))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.post("/api/email/remove")
    def api_email_remove():
        u, bad = email_gate("emailset", 60)
        if bad:
            return bad
        return jsonify(email_mod.remove(u))

    def email_page(kind, token, done=False, ok=True):
        """A small page for the links in the emails. The change is made by the button (a POST), never by just opening the link,
        so a mail scanner that opens links cannot confirm, block or unsubscribe anybody."""
        lang = request.args.get("lang")
        if not (isinstance(lang, str) and i18n.valid(lang)):
            u = me()
            lang = i18n.lang_of(u) if u else config.DEFAULT_LANG
            lang = lang if i18n.valid(lang) else "en"
        t = lambda k, **v: str(escape(i18n.t(lang, "server.email.page." + k, **v)))
        address = ""
        if kind in ("confirm", "notme") and not done:
            address = email_mod.peek(token)
            ok = ok and bool(address)
        if not ok:
            main = f"<h1>{t(kind + '.title')}</h1><p>{t('bad')}</p>"
        elif done:
            main = f"<h1>{t(kind + '.title')}</h1><p>{t(kind + '.done')}</p>"
        else:
            text = t(kind + ".text", address=str(escape(address)), app=str(escape(config.APP_NAME)))
            main = (f"<h1>{t(kind + '.title')}</h1><p>{text}</p><form method=\"post\" action=\"/email/{kind}?t={escape(token)}&amp;lang={escape(lang)}\">"
                    f"<button class=\"btn\" type=\"submit\">{t(kind + '.button')}</button></form>")
        html = (f"<!doctype html><html lang=\"{escape(lang)}\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
                f"<meta name=\"robots\" content=\"noindex\"><title>{escape(config.APP_NAME)}</title><link rel=\"stylesheet\" href=\"/app.css\"></head>"
                f"<body><main class=\"narrow\"><div class=\"card\">{main}</div>"
                f"<p class=\"note\"><a href=\"/\">{t('back', app=str(escape(config.APP_NAME)))}</a></p><div class=\"notice\">{escape(config.NOTICE)}</div></main></body></html>")
        resp = Response(html, mimetype="text/html")
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Referrer-Policy"] = "no-referrer"
        return resp

    def email_token():
        t = request.args.get("t") or request.form.get("t") or ""
        return t if isinstance(t, str) else ""

    for _kind, _fn in (("confirm", email_mod.confirm), ("notme", email_mod.not_me), ("unsub", email_mod.unsubscribe)):
        def _view(kind=_kind):
            return email_page(kind, email_token())

        def _act(kind=_kind, fn=_fn):
            if lim.blocked("emaillink", ip(), 30, 60):
                return Response("slow down a little", status=429)
            lim.add("emaillink", ip())
            return email_page(kind, email_token(), done=True, ok=bool(fn(email_token())))
        app.add_url_rule(f"/email/{_kind}", f"email_{_kind}_page", _view, methods=["GET"])
        app.add_url_rule(f"/email/{_kind}", f"email_{_kind}_do", _act, methods=["POST"])

    # ------------------------------------------------------------ payments and trials (off until the Stripe keys are set)
    @app.get("/api/billing")
    def api_billing():
        u, bad = need_ack_user()
        if bad:
            return bad
        return jsonify(billing_mod.status(u))

    def billing_do(fn):
        u, bad = need_ack_user()
        if bad:
            return bad
        if lim.blocked("billing", str(u["id"]), 10, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("billing", str(u["id"]))
        try:
            return jsonify(fn(u))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.post("/api/billing/trial")
    def api_billing_trial():
        return billing_do(lambda u: {"trial": billing_mod.start_trial(u), "plan": plans.name_of(users.get_user(u["id"]))})

    @app.post("/api/billing/checkout")
    def api_billing_checkout():
        return billing_do(lambda u: {"url": billing_mod.checkout(u, body().get("plan"), payments_session)})

    @app.post("/api/billing/portal")
    def api_billing_portal():
        return billing_do(lambda u: {"url": billing_mod.portal(u, payments_session)})

    @app.post("/api/stripe/webhook")
    def api_stripe_webhook():
        code, text = billing_mod.receive(request.get_data(), request.headers.get("Stripe-Signature", ""))
        return Response(text, status=code, mimetype="text/plain")

    @app.post("/api/live")
    def api_live_create():
        u, bad = need_ack_user()
        if bad:
            return bad
        if lim.blocked("live", str(u["id"]), 30, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("live", str(u["id"]))
        try:
            a = live_mod.create(u, body())
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        return jsonify(a)

    @app.post("/api/live/delete")
    def api_live_delete():
        u, bad = need_ack_user()
        if bad:
            return bad
        try:
            live_mod.delete(u["id"], body().get("id"))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        return jsonify({"ok": True})

    # ------------------------------------------------------------ requests from paid people
    @app.errorhandler(OverflowError)
    def too_big(e):
        return jsonify({"error": "that number is too big"}), 400

    @app.errorhandler(DataError)
    def bad_data(e):
        return jsonify({"error": "that did not look right"}), 400

    @app.errorhandler(413)
    def too_big(_e):
        return jsonify({"error": "that is too big"}), 413

    @app.post("/api/request")
    def api_request():
        u, bad = need_ack_user()
        if bad:
            return bad
        if not feedback.can_send(u):
            return jsonify({"error": "your plan cannot send requests"}), 403
        if lim.blocked("request", str(u["id"]), 10, 3600):
            return jsonify({"error": "you sent a lot of requests, try again later"}), 429
        b = body()
        try:
            rid = feedback.create(u, b.get("text"), b.get("image"), b.get("terms"))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        lim.add("request", str(u["id"]))
        return jsonify({"ok": True, "id": rid})

    @app.get("/api/history")
    def api_history():
        u, bad = need_ack_user()
        if bad:
            return bad
        sym = request.args.get("symbol", "")
        if sym not in u["pairs"]:
            return jsonify({"error": "that pair is not on your list"}), 400
        rows = [a for a in runner_mod.history(300, sym) if a.get("tf") in u["tfs"]]
        rows = access.history(u, rows, ads.revealed(u["id"], sym))
        return jsonify(rows[:150])

    # ------------------------------------------------------------ the notice (every login, then every few hours)
    @app.post("/api/ack")
    def api_ack():
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        kind = "periodic" if session.get("ack_at") is not None else "login"
        now = time.time()
        session["ack_at"] = now
        users.record_ack(u["id"], kind, now)
        return jsonify(ack_info())

    # ------------------------------------------------------------ plan: the signals a person picks
    @app.post("/api/signals")
    def api_signals():
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        choose = body().get("choose")
        if not isinstance(choose, list):
            return jsonify({"error": "choose a list of signals"}), 400
        try:
            users.save_chosen_signals(u["id"], choose)
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        return jsonify({"ok": True})

    # ------------------------------------------------------------ plan: the alerts a person has (a signal + a timeframe each)
    @app.get("/api/my-alerts")
    def api_my_alerts():
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        plan = plans.of(u)
        n = users.alert_slots(plan)
        return jsonify({"slots": n, "items": [{"kind": a["kind"], "name": a["name"], "tf": a["tf"]} for a in users.alerts_of(u)],
                        "families": plans.catalog(), "patterns": writeups.names(),
                        "timeframes": plans.filter_tfs(plan, config.ALLOWED_TIMEFRAMES)})

    @app.post("/api/my-alerts")
    def api_my_alerts_save():
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        if lim.blocked("myalerts", str(u["id"]), 30, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("myalerts", str(u["id"]))
        try:
            users.save_alerts(u["id"], body().get("items"))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        return jsonify({"ok": True})

    # ------------------------------------------------------------ ads: a locked result opens after an ad has run
    @app.post("/api/ad/start")
    def api_ad_start():
        u, bad = need_ack_user()
        if bad:
            return bad
        if not plans.of(u)["ads"]:
            return jsonify({"error": "your plan has no ads"}), 400
        if lim.blocked("ad", str(u["id"]), 30, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("ad", str(u["id"]))
        b = body()
        sym, tf, ct = str(b.get("symbol") or ""), str(b.get("tf") or ""), b.get("close_t")
        if sym == news_mod.SYMBOL and tf == news_mod.TF:                  # a news headline, not a signal
            if not isinstance(ct, int) or isinstance(ct, bool) or news_mod.get(ct) is None or ads.is_revealed(u["id"], sym, tf, ct):
                return jsonify({"error": "there is nothing to open there"}), 400
            try:
                return jsonify(ads.start(u["id"], sym, tf, ct, native=b.get("native") is True))
            except ValueError as e:
                return jsonify({"error": str(e)}), 400
        if sym == econ_mod.SYMBOL and tf == econ_mod.TF:                  # a coming economic event, not a signal
            if not isinstance(ct, int) or isinstance(ct, bool) or econ_mod.get(ct) is None or ads.is_revealed(u["id"], sym, tf, ct):
                return jsonify({"error": "there is nothing to open there"}), 400
            try:
                return jsonify(ads.start(u["id"], sym, tf, ct, native=b.get("native") is True))
            except ValueError as e:
                return jsonify({"error": str(e)}), 400
        if sym not in u["pairs"] or tf not in u["tfs"] or not isinstance(ct, int) or isinstance(ct, bool):
            return jsonify({"error": "that signal is not on your list"}), 400
        a = runner_mod.get_analysis(sym, tf, ct)
        if a is None or access.view(u, a, ads.revealed(u["id"], sym)).get("status") != "locked":
            return jsonify({"error": "there is nothing to open there"}), 400
        try:
            return jsonify(ads.start(u["id"], sym, tf, ct, native=b.get("native") is True))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.get("/api/ad/ssv")
    def api_ad_ssv():
        """Google's call that says a phone-app ad was watched. No login: it is checked by Google's signature."""
        try:
            ads.confirm_ssv(request.query_string.decode("latin-1"), ads_session)
        except ValueError:
            return Response("not accepted", status=400, mimetype="text/plain")
        return Response("ok", status=200, mimetype="text/plain")

    @app.post("/api/ad/complete")
    def api_ad_complete():
        u, bad = need_ack_user()
        if bad:
            return bad
        try:
            ads.complete(u["id"], body().get("token"))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        return jsonify({"ok": True})

    # ------------------------------------------------------------ alerts
    @app.post("/api/push/subscribe")
    def api_push_subscribe():
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        if not webpush.ready():
            return jsonify({"error": "phone alerts are not switched on at the server"}), 400
        b = body()
        keys = b.get("keys") or {}
        if not isinstance(keys, dict):
            return jsonify({"error": "the device details did not look right"}), 400
        have = users.push_subs(u["id"])
        if len(have) >= MAX_DEVICES and b.get("endpoint") not in [h["endpoint"] for h in have]:
            return jsonify({"error": f"at most {MAX_DEVICES} devices"}), 400
        try:
            users.add_push(u["id"], b.get("endpoint"), keys.get("p256dh"), keys.get("auth"))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        return jsonify({"ok": True})

    @app.post("/api/push/unsubscribe")
    def api_push_unsubscribe():
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        users.remove_push(str(body().get("endpoint") or ""), uid=u["id"])
        return jsonify({"ok": True})

    @app.post("/api/push/device")
    def api_push_device():
        """The phone app registers its Firebase token here (the store apps; the web app uses /api/push/subscribe)."""
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        if not fcm.ready():
            return jsonify({"error": "phone app alerts are not switched on at the server"}), 400
        if lim.blocked("device", str(u["id"]), 20, 60):
            return jsonify({"error": "slow down a little"}), 429
        lim.add("device", str(u["id"]))
        b = body()
        have = [d["token"] for d in users.fcm_tokens(u["id"])]
        if len(have) >= MAX_DEVICES and b.get("token") not in have:
            return jsonify({"error": f"at most {MAX_DEVICES} devices"}), 400
        try:
            users.add_fcm(u["id"], b.get("token"), b.get("platform"))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        return jsonify({"ok": True})

    @app.post("/api/push/device/remove")
    def api_push_device_remove():
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        users.remove_fcm(str(body().get("token") or ""), uid=u["id"])
        return jsonify({"ok": True})

    @app.post("/api/telegram/link")
    def api_tg_link():
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        if not telegram.link_ready():
            return jsonify({"error": "Telegram alerts are not switched on at the server"}), 400
        return jsonify({"url": telegram.link_url(users.new_tg_token(u["id"]))})

    @app.post("/api/telegram/unlink")
    def api_tg_unlink():
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        users.unlink_telegram(uid=u["id"])
        return jsonify({"ok": True})

    @app.post("/api/test-alert")
    def api_test_alert():
        u = need_user()
        if not u:
            return jsonify({"error": "log in first"}), 401
        if lim.blocked("test", str(u["id"]), 1, TEST_GAP_SECONDS):
            return jsonify({"error": f"wait {TEST_GAP_SECONDS} seconds between tests"}), 429
        lim.add("test", str(u["id"]))
        out = notify.send_test(u, push_session, tg_session)
        if email_mod.wants(u):
            out["email"] = email_mod.send_test(u)
        return jsonify(out)

    return app
