"""Alerts. When a candle close finds patterns, everybody who watches that pair + timeframe gets ONE alert for that
close (phone push, Telegram and/or email). Each person is told about a given close only once."""
import json
import time
from concurrent.futures import ThreadPoolExecutor

from . import access, config, econ, email_alerts, fcm, i18n, news, plans, rules, strategies, telegram, users, webpush, whales

RETRY_SLEEP = 3.0          # seconds before the one retry of a push / Telegram message
PUSH_BODY_MAX = 170
_pool = ThreadPoolExecutor(max_workers=8)


def px(x):
    a = abs(x)
    return f"{x:,.2f}" if a >= 100 else f"{x:.4f}" if a >= 1 else f"{x:.6f}"


def _top(d):
    return max(("up", "down", "sideways"), key=lambda k: d[k])


def _split(d):
    return f"up {d['up']:.0f}% / down {d['down']:.0f}% / sideways {d['sideways']:.0f}%"


def target_text(t):
    if not t:
        return ""
    if len(t) == 1 and t[0][0] == "target":
        return f"Textbook target {px(t[0][1])}"
    return "Textbook targets " + ", ".join(f"{lab} {px(v)}" for lab, v in t)


def pattern_lines(p):
    head = p["name"] + (f": {p['detail']}" if p.get("detail") else "")
    lines = [head]
    tt = target_text(p.get("target"))
    if tt:
        lines.append(tt)
    past = p.get("past") or {}
    if past.get("n"):
        lines.append(f"Past data ({past['n']} cases{', few' if past.get('few') else ''}): {_split(past)}"
                     f" -> most likely {_top(past).upper()}")
    else:
        lines.append("Past data: no earlier cases of this pattern")
    web = p.get("web") or {}
    if web.get("status") == "ok":
        lines.append(f"AI web forecast: {_split(web)} -> most likely {_top(web).upper()}")
    return lines


def short_line(p):
    bits = []
    past = p.get("past") or {}
    if past.get("n"):
        bits.append(f"Past {_top(past).upper()} {past[_top(past)]:.0f}%")
    web = p.get("web") or {}
    if web.get("status") == "ok":
        bits.append(f"AI {_top(web).upper()} {web[_top(web)]:.0f}%")
    tt = p.get("target")
    if tt and len(tt) == 1:
        bits.append(f"target {px(tt[0][1])}")
    return " | ".join(bits)


def build(payload):
    """The same alert for every channel: {'title','push_body','text','tag','url'}."""
    sym, tf, pats = payload["symbol"], payload["tf"], payload["patterns"]
    if len(pats) == 1:
        title = f"{sym} {tf}: {pats[0]['name']}"
        body = short_line(pats[0]) or pats[0].get("detail", "")
    else:
        title = f"{sym} {tf}: {len(pats)} patterns formed"
        body = ", ".join(p["name"] for p in pats)
    if len(body) > PUSH_BODY_MAX:
        body = body[:PUSH_BODY_MAX - 1].rstrip() + "…"
    parts = [f"{title}\nCandle closed {payload['close_label']}, close {px(payload['price'])}"] if payload.get("price") is not None \
        else [f"{title}\nCandle closed {payload['close_label']}"]
    shown = 0
    for p in pats:
        block = "\n".join(pattern_lines(p))
        if len("\n\n".join(parts + [block])) > telegram.MAX_TEXT - 200:
            break
        parts.append(block)
        shown += 1
    if shown < len(pats):
        parts.append(f"... and {len(pats) - shown} more in the app")
    parts.append(config.NOTICE)
    return {"title": title, "push_body": body, "text": "\n\n".join(parts), "tag": f"{sym}-{tf}",
            "url": link(sym, tf, payload.get("close_t", 0))}


def link(sym, tf, close_t):
    """Where a tap on the alert goes: the list of signals found on this pair + timeframe at this close."""
    return f"/?s={sym}&tf={tf}&c={int(close_t)}"


def build_locked(lang, n, sym, tf, close_t):
    """The alert for a plan with ads: how many signals, which pair and timeframe, and nothing about what they are."""
    title = i18n.t(lang, "server.signals_identified", n=n)
    body = i18n.t(lang, "server.open_app", sym=sym, tf=tf)
    where = link(sym, tf, close_t)
    url = f"\n{config.PUBLIC_URL}{where}" if config.PUBLIC_URL else ""
    return {"title": title, "push_body": body, "text": f"{title}\n{body}{url}\n{config.NOTICE}",
            "tag": f"{sym}-{tf}", "url": where}


def _push_user(u, msg, session):
    sent = 0
    if not u["push_on"]:
        return 0
    data = {"title": msg["title"], "body": msg["push_body"], "tag": msg["tag"], "url": msg["url"]}
    if msg.get("silent"):
        data["silent"] = True
    if webpush.ready():
        for sub in users.push_subs(u["id"]):
            res = webpush.send(sub, data, session)
            if res == "retry":
                time.sleep(RETRY_SLEEP)
                res = webpush.send(sub, data, session)
            if res == "gone":
                users.remove_push(sub["endpoint"])
            elif res == "ok":
                sent += 1
    if fcm.ready():
        for dev in users.fcm_tokens(u["id"]):
            res = fcm.send(dev["token"], data, session)
            if res == "retry":
                time.sleep(RETRY_SLEEP)
                res = fcm.send(dev["token"], data, session)
            if res == "gone":
                users.remove_fcm(dev["token"])
            elif res == "ok":
                sent += 1
    return sent


def _tg_user(u, msg, session):
    if not (u["tg_on"] and u["tg_chat"] and telegram.ready()):
        return 0
    quiet = {"silent": True} if msg.get("silent") else {}
    res = telegram.send(u["tg_chat"], msg["text"], session, **quiet)
    if res == "retry":
        time.sleep(RETRY_SLEEP)
        res = telegram.send(u["tg_chat"], msg["text"], session, **quiet)
    if res == "blocked":
        users.unlink_telegram(uid=u["id"])
    return 1 if res == "ok" else 0


def _mail_user(u, msg, kind, sym="", tf=""):
    """The email way of telling (sent now, or kept for the person's daily summary). Never raises and is never sent again by the snooze."""
    return email_alerts.deliver(u, msg, kind, sym, tf)


def _told(p, t, m):
    return bool(p or t or m in ("sent", "queued"))


def _one_user(args):
    u, msg, sym, tf, close_t, push_session, tg_session = args
    if not (u["push_on"] or (u["tg_on"] and u["tg_chat"]) or email_alerts.wants(u)):
        return (0, 0)
    if not users.claim_alert(u["id"], sym, tf, close_t):
        return (0, 0)
    try:
        p, t = _push_user(u, msg, push_session), _tg_user(u, msg, tg_session)
        if p or t:
            users.add_snooze(u["id"], sym, tf, close_t, msg)          # sent again a few times unless they open the app
        _mail_user(u, msg, "signal", sym, tf)
        return (p, t)
    except Exception:      # noqa: BLE001 - one person's failure must not stop the others
        return (0, 0)


def dispatch(payload, push_session=None, tg_session=None):
    """Tell everybody who watches this pair + timeframe. Returns {'people', 'push', 'telegram'}."""
    out = {"people": 0, "push": 0, "telegram": 0}
    if payload.get("status") != "ok" or not payload.get("patterns"):
        return out
    sym, tf, close_t = payload["symbol"], payload["tf"], payload["close_t"]
    jobs, full, locked = [], {}, {}
    for u in users.recipients(sym, tf):
        mine = access.alert_payload(u, payload)          # only the signals this person has
        if mine is None:
            continue
        if plans.of(u)["ads"]:
            lang = i18n.lang_of(u)
            k = (lang, len(mine["patterns"]))
            msg = locked.get(k) or locked.setdefault(k, build_locked(lang, k[1], sym, tf, close_t))
        else:
            key = tuple(p["name"] for p in mine["patterns"])
            msg = full.get(key) or full.setdefault(key, build(mine))
        jobs.append((u, msg, sym, tf, close_t, push_session, tg_session))
    for p, t in _pool.map(_one_user, jobs):
        out["people"] += 1 if (p or t) else 0
        out["push"] += p
        out["telegram"] += t
    return out


def snooze_tick(now=None, push_session=None, tg_session=None):
    """Send again every alert that is due and whose person has not opened the app. Returns how many were sent again."""
    n = 0
    for s in users.due_snoozes(now):
        u = users.get_user(s["uid"])
        sent = 0
        if u:
            try:
                sent = _push_user(u, s["msg"], push_session) + _tg_user(u, s["msg"], tg_session)
            except Exception:      # noqa: BLE001 - one person's failure must not stop the others
                sent = 0
        users.snooze_sent(s["uid"], s["symbol"], s["tf"], s["close_t"], now)
        n += 1 if sent else 0
    return n


LIVE_TEXT = {"cross_up": "server.live.cross_up", "cross_down": "server.live.cross_down",
             "move_up": "server.live.move_up", "move_down": "server.live.move_down",
             "enter_range": "server.live.enter_range", "exit_range": "server.live.exit_range"}
LIVE_METRIC = {"price": "metric.price", "open_interest": "metric.open_interest", "funding_rate": "metric.funding_rate",
               "long_short_ratio": "metric.long_short_ratio", "top_trader_ratio": "metric.top_trader_ratio",
               "taker_ratio": "metric.taker_ratio", "cvd_1h": "metric.cvd_1h", "liq_long": "metric.liq_long", "liq_short": "metric.liq_short"}
LIVE_WINDOW = {5: "window.5", 15: "window.15", 60: "window.60", 240: "window.240", 1440: "window.1440"}


def fmt_num(x):
    a = abs(x)
    return f"{x:,.2f}" if a >= 100 else f"{x:.4f}" if a >= 1 else f"{x:.6f}"


def fmt_metric(metric, x):
    """A futures number as short text: money as 1.2M / 3.4B, funding with a % sign, ratios with 2 decimals."""
    if metric == "funding_rate":
        return f"{x:.4f}%"
    if metric in ("long_short_ratio", "top_trader_ratio", "taker_ratio"):
        return f"{x:.2f}"
    if metric in ("open_interest", "liq_long", "liq_short", "cvd_1h"):
        a = abs(x)
        s = f"{x / 1e9:.2f}B" if a >= 1e9 else f"{x / 1e6:.2f}M" if a >= 1e6 else f"{x / 1e3:.1f}K" if a >= 1e3 else f"{x:.2f}"
        return s
    return fmt_num(x)


def with_note(lang, msg, note, silent):
    """Put the person's own note (if any) under the alert text, and keep the silent switch with the message (the snooze sends it again the same way)."""
    if note:
        line = i18n.t(lang, "server.note", note=note)
        msg["push_body"] = f"{msg['push_body']}\n{line}"
        title, rest = msg["text"].split("\n", 1)
        msg["text"] = f"{title}\n{line}\n{rest}"
    if silent:
        msg["silent"] = True
    return msg


def build_live(lang, a, value, change):
    """The alert text for a live alert that just fired."""
    metric = i18n.t(lang, LIVE_METRIC.get(a["metric"], "metric.price"))
    window = i18n.t(lang, LIVE_WINDOW[a["window_min"]]) if a.get("window_min") in LIVE_WINDOW else ""
    shown = a["op"].startswith("cross") or a["op"] in ("enter_range", "exit_range")
    title = i18n.t(lang, LIVE_TEXT[a["op"]], sym=a["symbol"], metric=metric, level=fmt_metric(a["metric"], a["level"]) if shown else f"{a['level']:g}",
                   level2=fmt_metric(a["metric"], a["level2"]) if a.get("level2") is not None else "",
                   window=window, change=f"{abs(change):.2f}" if change is not None else "")
    body = i18n.t(lang, "server.live.now", metric=metric, value=fmt_metric(a["metric"], value))
    return with_note(lang, {"title": title, "push_body": body, "text": f"{title}\n{body}\n{config.NOTICE}",
                            "tag": f"live-{a['id']}", "url": "/?tab=live"}, a.get("note"), a.get("silent"))


def send_live(u, a, value, change, push_session=None, tg_session=None):
    """Tell one person that their live alert fired (phone and Telegram), and keep it for the snooze."""
    msg = build_live(i18n.lang_of(u), a, value, change)
    p, t = _push_user(u, msg, push_session), _tg_user(u, msg, tg_session)
    _mail_user(u, msg, "live", a["symbol"])
    if p or t:
        users.add_snooze(u["id"], a["symbol"], "live", int(a["fired_at"] * 1000), msg)
    return p, t


MARKET_TEXT = {"high24": "server.market.high24", "low24": "server.market.low24", "rsi_up": "server.market.rsi_up", "rsi_down": "server.market.rsi_down",
               "top_enter": "server.market.top_enter", "move_up": "server.market.move_up", "move_down": "server.market.move_down",
               "screener": "server.market.screener"}
MARKET_LIST = {"gainers": "server.market.list.gainers", "losers": "server.market.list.losers", "active": "server.market.list.active",
               "volatile": "server.market.list.volatile"}
MARKET_WINDOW = {"1h": "window.60", "4h": "window.240", "24h": "window.1440"}


def build_market(lang, ev):
    """The text for one market event (a coin hit a 24h high or low, RSI crossed, entered a top list, moved, or matched a screener)."""
    k = ev["kind"]
    title = i18n.t(lang, MARKET_TEXT[k], sym=ev["symbol"], tf=ev.get("tf", ""), level=f"{ev['level']:g}" if "level" in ev else "", n=ev.get("n", ""),
                   list=i18n.t(lang, MARKET_LIST[ev["list"]]) if ev.get("list") in MARKET_LIST else "",
                   window=i18n.t(lang, MARKET_WINDOW[ev["window"]]) if ev.get("window") in MARKET_WINDOW else "",
                   change=f"{abs(ev['change']):.2f}" if ev.get("change") is not None else "", name=ev.get("name", ""))
    if k in ("rsi_up", "rsi_down"):
        body = i18n.t(lang, "server.market.rsi", value=f"{ev['value']:.1f}")
    else:
        body = i18n.t(lang, "server.market.price", price=fmt_num(ev["price"]))
    return with_note(lang, {"title": title, "push_body": body, "text": f"{title}\n{body}\n{config.NOTICE}", "tag": f"market-{k}-{ev['symbol']}", "url": "/?tab=market"},
                     ev.get("note"), ev.get("silent"))


def send_market(u, ev, push_session=None, tg_session=None):
    msg = build_market(i18n.lang_of(u), ev)
    p, t = _push_user(u, msg, push_session), _tg_user(u, msg, tg_session)
    _mail_user(u, msg, "market", ev["symbol"])
    if p or t:
        users.add_snooze(u["id"], ev["symbol"], "market", int(ev["at"] * 1000), msg)
    return p, t


WHALE_TEXT = {"trade_buy": "server.whale.trade_buy", "trade_sell": "server.whale.trade_sell", "liq_long": "server.whale.liq_long",
              "liq_short": "server.whale.liq_short", "top_long": "server.whale.top_long", "top_short": "server.whale.top_short",
              "chain": "server.whale.chain"}


def whale_kind(ev):
    return "chain" if ev["kind"] == "chain" else f"{ev['kind']}_{ev['side']}"


def build_whale(lang, ev):
    """The text for one whale event. Information only."""
    usd = "$" + fmt_metric("open_interest", ev["usd"]) if ev.get("usd") is not None else ""
    title = i18n.t(lang, WHALE_TEXT[whale_kind(ev)], sym=ev["symbol"], usd=usd, coin=ev.get("coin", ""))
    if ev["kind"] == "chain":
        unk = i18n.t(lang, "server.whale.unknown")
        body = i18n.t(lang, "server.whale.route", src=ev.get("src") or unk, dst=ev.get("dst") or unk)
    elif ev["kind"] == "top":
        body = i18n.t(lang, "server.whale.ratio", ratio=f"{ev['ratio']:.2f}")
    else:
        body = i18n.t(lang, "server.whale.at", price=fmt_num(ev["price"])) if ev.get("price") else ""
    return {"title": title, "push_body": body, "text": "\n".join(x for x in (title, body, config.NOTICE) if x),
            "tag": f"whale-{ev['seq']}", "url": "/?tab=whales"}


def send_whale(u, ev, push_session=None, tg_session=None):
    msg = build_whale(i18n.lang_of(u), ev)
    p, t = _push_user(u, msg, push_session), _tg_user(u, msg, tg_session)
    _mail_user(u, msg, "whale", ev["symbol"])
    if p or t:
        users.add_snooze(u["id"], ev["symbol"], "whale", whales.seq_key(ev), msg)
    return p, t


def whale_dispatch(ev, now=None, push_session=None, tg_session=None):
    """Tell everyone who follows this pair and kind, at this size or bigger (and is under the hourly cap)."""
    now = now if now is not None else time.time()
    told = 0
    for u, prefs in whales.subscribers():
        if whales.wants(u, prefs, ev) and whales.may_tell(u["id"], now):
            try:
                send_whale(u, ev, push_session, tg_session)
                told += 1
            except Exception:      # noqa: BLE001 - one person's failure must not stop the others
                pass
    return told


def build_news(lang, it, locked):
    """One headline as an alert. When the plan has ads, only the label is shown: the headline opens after an ad."""
    title = i18n.t(lang, "server.news.breaking" if it["breaking"] else "server.news.alert")
    body = i18n.t(lang, "server.news.open") if locked else f"{it['title']} ({it['source']})"
    return {"title": title, "push_body": body, "text": f"{title}\n{body}\n{config.NOTICE}",
            "tag": f"news-{it['id']}", "url": "/?tab=news"}


def send_news(u, it, push_session=None, tg_session=None):
    msg = build_news(i18n.lang_of(u), it, bool(plans.of(u).get("ads")))
    p, t = _push_user(u, msg, push_session), _tg_user(u, msg, tg_session)
    _mail_user(u, msg, "news")
    if p or t:
        users.add_snooze(u["id"], news.SYMBOL, news.TF, it["id"], msg)
    return p, t


def news_dispatch(items, now=None, push_session=None, tg_session=None):
    """Tell everyone who switched news on about each new headline (Breaking only for those who asked)."""
    now = now if now is not None else time.time()
    told = 0
    subs = news.subscribers()
    for it in items:
        for u, breaking_only in subs:
            if (breaking_only and not it["breaking"]) or not news.may_tell(u["id"], now):
                continue
            try:
                send_news(u, it, push_session, tg_session)
                told += 1
            except Exception:      # noqa: BLE001 - one person's failure must not stop the others
                pass
    return told


def build_calendar(lang, ev, minutes, locked):
    """One coming event as an alert. On a plan with ads only the label is shown: the event opens after an ad."""
    title = i18n.t(lang, "server.calendar.alert")
    if locked:
        body = i18n.t(lang, "server.calendar.open")
    else:
        body = i18n.t(lang, "server.calendar.soon", title=ev["title"], country=ev["country"], n=minutes)
        if ev.get("forecast") or ev.get("previous"):
            body += " " + i18n.t(lang, "server.calendar.numbers", forecast=ev.get("forecast") or "-", previous=ev.get("previous") or "-")
    return {"title": title, "push_body": body, "text": f"{title}\n{body}\n{config.NOTICE}",
            "tag": f"cal-{ev['id']}", "url": "/?tab=calendar"}


def send_calendar(u, ev, minutes, push_session=None, tg_session=None):
    msg = build_calendar(i18n.lang_of(u), ev, minutes, bool(plans.of(u).get("ads")))
    p, t = _push_user(u, msg, push_session), _tg_user(u, msg, tg_session)
    _mail_user(u, msg, "calendar")
    if p or t:
        users.add_snooze(u["id"], econ.SYMBOL, econ.TF, ev["id"], msg)
    return p, t


def calendar_dispatch(now=None, push_session=None, tg_session=None):
    """Tell each person about events that are about to start (once per event, under the hourly cap)."""
    now = now if now is not None else time.time()
    told = 0
    for u, ev, minutes in econ.pending(now):
        if not econ.may_tell(u["id"], now):
            continue
        try:
            send_calendar(u, ev, minutes, push_session, tg_session)
            econ.mark_sent(u["id"], ev["id"])
            told += 1
        except Exception:      # noqa: BLE001 - one person's failure must not stop the others
            pass
    return told


def build_rule(lang, rule, sym, tf, rid, detail):
    """The small alert for one of a person's own rules."""
    title = i18n.t(lang, "server.rule.title", name=rule)
    body = i18n.t(lang, "server.rule.body", sym=sym, tf=tf, detail=detail)
    return {"title": title, "push_body": body, "text": f"{title}\n{body}\n{config.NOTICE}",
            "tag": f"rule-{rid}-{sym}-{tf}", "url": "/?tab=rules"}


def rules_dispatch(recent, sym, tf, close_t, push_session=None, tg_session=None):
    """Tell each person whose own rule this close completes (once per rule and close). Returns how many were told."""
    told = 0
    for u in users.recipients(sym, tf):
        if rules.limit(u) <= 0:
            continue
        try:
            for r, detail in rules.fired(u["id"], recent):
                if not rules.record_hit(u["id"], r["id"], sym, tf, close_t, detail):
                    continue
                msg = build_rule(i18n.lang_of(u), r["name"], sym, tf, r["id"], detail)
                p, t = _push_user(u, msg, push_session), _tg_user(u, msg, tg_session)
                m = _mail_user(u, msg, "rule", sym, tf)
                told += 1 if _told(p, t, m) else 0
        except Exception:      # noqa: BLE001 - one person's failure must not stop the others
            continue
    return told


def build_strategy(lang, key, sym, tf, bias, numbers=""):
    """The small alert for one Common Strategy that fired."""
    word = i18n.t(lang, "server.strategy.bullish") if bias == "bullish" else i18n.t(lang, "server.strategy.bearish")
    title = i18n.t(lang, "server.strategy.title", name=strategies.NAME.get(key, key))
    body = i18n.t(lang, "server.strategy.body", sym=sym, tf=tf, bias=word)
    if numbers:
        body += " " + i18n.t(lang, "server.strategy.numbers", numbers=numbers)
    return {"title": title, "push_body": body, "text": f"{title}\n{body}\n{config.NOTICE}",
            "tag": f"strategy-{key}-{sym}-{tf}", "url": "/?tab=strategy"}


def strategies_dispatch(fired, sym, tf, close_t, push_session=None, tg_session=None):
    """Tell each Max person who switched a strategy on that it fired on this close (once per strategy and close). Returns how many were told."""
    fired = strategies.clean_fired(fired)
    if not fired:
        return 0
    told = 0
    for u in users.recipients(sym, tf):
        if not strategies.allowed(u):
            continue
        try:
            mine = dict(strategies.needs(u))          # {key: this person's own numbers}
            for key, bias, cn in fired:
                if mine.get(key) != cn or not strategies.record_hit(u["id"], key, sym, tf, close_t, bias):
                    continue
                msg = build_strategy(i18n.lang_of(u), key, sym, tf, bias, strategies.describe(key, json.loads(cn)))
                p, t = _push_user(u, msg, push_session), _tg_user(u, msg, tg_session)
                m = _mail_user(u, msg, "strategy", sym, tf)
                told += 1 if _told(p, t, m) else 0
        except Exception:      # noqa: BLE001 - one person's failure must not stop the others
            continue
    return told


MOCK_REASON = {"stop": "server.mock.reason.stop", "trail": "server.mock.reason.trail", "target": "server.mock.reason.target",
               "liquidated": "server.mock.reason.liquidated", "time": "server.mock.reason.time", "opposite": "server.mock.reason.opposite",
               "manual": "server.mock.reason.manual"}


def _money(x):
    return f"{x:+,.2f}"


def build_mock(lang, ev):
    """The small alert for one Mock Trade event: a pretend trade opened, closed, or a slot paused itself."""
    kind, none = ev["kind"], i18n.t(lang, "server.mock.none")
    if kind == "paused":
        title = i18n.t(lang, "server.mock.paused.title", name=ev["name"])
        body = i18n.t(lang, "server.mock.paused.body", margin=f"{ev['margin']:,.2f}", balance=f"{ev['balance']:,.2f}")
        tag = f"mock-{ev['slot_id']}-paused"
    else:
        side = i18n.t(lang, "server.mock.long") if ev["side"] > 0 else i18n.t(lang, "server.mock.short")
        if kind == "open":
            title = i18n.t(lang, "server.mock.open.title", side=side, sym=ev["symbol"])
            body = i18n.t(lang, "server.mock.open.body", name=ev["name"], tf=ev["tf"], side=side, entry=px(ev["entry"]), lev=ev["lev"],
                          margin=f"{ev['margin']:,.2f}", stop=px(ev["stop"]) if ev.get("stop") is not None else none,
                          tp=px(ev["tp"]) if ev.get("tp") is not None else none, liq=px(ev["liq"]))
            tag = f"mock-{ev['trade_id']}-open"
        else:
            title = i18n.t(lang, "server.mock.close.title", sym=ev["symbol"], result=f"{_money(ev['pnl'])} USDT")
            body = i18n.t(lang, "server.mock.close.body", name=ev["name"], tf=ev["tf"], side=side, reason=i18n.t(lang, MOCK_REASON.get(ev["reason"], "server.mock.reason.manual")),
                          exit=px(ev["exit"]), pnl=_money(ev["pnl"]), pct=f"{ev['pnl_pct']:+.1f}", balance=f"{ev['balance']:,.2f}")
            tag = f"mock-{ev['trade_id']}-close"
    pretend = i18n.t(lang, "server.mock.pretend")
    return {"title": title, "push_body": body, "text": f"{title}\n{body}\n{pretend}\n{config.NOTICE}", "tag": tag, "url": "/?tab=mock"}


def send_mock(u, ev, push_session=None, tg_session=None):
    """Tell one person about a Mock Trade event (phone, Telegram and email). Not repeated by the snooze: it is a record, not a call to act."""
    msg = build_mock(i18n.lang_of(u), ev)
    p, t = _push_user(u, msg, push_session), _tg_user(u, msg, tg_session)
    _mail_user(u, msg, "mock", ev["symbol"] if ev.get("symbol") else "", ev.get("tf", ""))
    return p, t


def send_test(u, push_session=None, tg_session=None):
    """A test alert to one person's own devices (the Test button in the app)."""
    msg = {"title": f"{config.APP_NAME}: test alert", "push_body": "Your alerts work. " + config.NOTICE,
           "text": f"{config.APP_NAME}: test alert\nYour alerts work.\n{config.NOTICE}", "tag": "test", "url": "/"}
    return {"push": _push_user(u, msg, push_session), "telegram": _tg_user(u, msg, tg_session)}
