"""Plans. Everything that differs between Free, Basic and Max is in PLANS below. Change numbers here, nowhere else.

Until charging starts everybody is on 'free' (config.DEFAULT_PLAN).
THE NUMBERS BELOW FOR FREE AND BASIC ARE PLACEHOLDERS (made up to have a working framework). Max is "everything".
Change the numbers here when decided, nowhere else.

A "signal" is what a person picks for the Free Pack:
  - "Divergence" = every pattern whose name ends in Divergence (RSI, MACD hist, Stochastic, OBV, MFI, CCI; regular + hidden)
  - otherwise the pattern family (Candlestick, Chart Pattern, Harmonic, ...)
"""
from . import config

# max_tf       highest timeframe allowed (None = all)
# min_tf       lowest timeframe allowed (None / missing = all). Low timeframes cost the server the most work (1m closes 60 times an hour)
# edit_params  True = the person may change the numbers of indicators (Chart tab, Common Strategy, Backtest). False = the standard numbers only
# alert_slots  how many alerts a person may have at once; an alert = one signal (a type like Divergence, or one single pattern) on one timeframe.
#              None = no such limit: every signal on every timeframe the person watches (and then `signals` below may still limit)
# signals      (the older way, used only when alert_slots is None) None = every signal, else {"fixed": always on, "slots": how many more the person may choose}
# history_items  how many past signals the History tab shows (None = the normal list)
# ads          True = a result opens only after an ad has run (the alert only says "Signal Identified")
# futures      True = the Futures tab and alerts on futures numbers (open interest, funding, long/short, taker, CVD, liquidations)
# whales       True = the Whales tab and alerts (big trades, liquidations, top traders, on-chain moves)
# news         True = News Alert / Breaking News (with ads on a plan that has ads)
# calendar     True = Economic Calendar tab and alerts before big scheduled events (with ads on a plan that has ads)
# custom_rules how many rules of their own a person may make (this signal and that signal close together); 0 = none. 5 is a placeholder
# max_pairs    most pairs a person may watch on this plan (None = the server's own limit, config.MAX_PAIRS_PER_USER)
# max_tfs      most timeframes a person may watch on this plan (None = config.MAX_TFS_PER_USER)
# strategies   True = the Common Strategy tab works (the person switches well-known indicator strategies on and gets alerts)
# strategy_keys None = every strategy (also ones added later); a list = only these (the owner ticks them in the panel). Needs strategies True.
# chart        True = the Chart tab works (candles of the pairs and timeframes the person watches, with the signals marked on them)
# chart_types  which chart types the person may use (None = all: candles, bars, line, area, heikin, renko)
# chart_layouts how many saved chart layouts (pair + timeframe + type + indicators under a name) a person may keep; 0 = none. 10 is a placeholder
# backtest True = the Backtest tab; backtest_saved = set-ups a person may keep (10 is a placeholder); backtest_history = most candles tested, 0 = all
# replay True = the Replay button on the Chart tab (watch the chart candle by candle from an earlier point)
# chart_drawings most drawings (lines, shapes, notes) a person may keep on one pair; 0 = none. 50 is a placeholder
# chart_indicators which indicators the person may put on the chart (None = all 23 in chart_ind.py, or a list of their keys); [] = none
# chart_ind_max most indicators on one chart at once (None = the server's own limit, chart_ind.HARD_MAX); 0 = none
# market the Market tab (watchlist, top movers, screener) and its alerts
# watchlist_pairs how many pairs one person can star; market_alerts how many market alerts (screener alerts count too) at once;
# screeners how many saved screeners (all three are numbers; 0 = none)
# alert_extras the own note, the end time and the silent switch on Live and Market alerts (True/False)
# live_range the "enters / leaves a range" Live alert on the price (True/False)
# email_alerts True = alerts by email (needs the email provider set in config); email_per_day most emails one person gets a day (50 is a placeholder; a daily summary counts as one)
# mock_slots   how many Mock Trade slots (pretend trades that run live on the server) a person may run at once; 0 = none. 3 is the number asked for
# requests     True = the person may send a request (an indicator, an idea) with a picture
# live_alerts  how many live alerts (price level, % move, futures numbers) a person may have switched on; 0 = none
PLANS = {
    "free": {
        "label": "Free Pack",
        "edit_params": False,
        "max_pairs": 2,
        "max_tfs": 2,
        "max_tf": "1h",
        "signals": None,
        "alert_slots": 2,
        "history_items": 2,
        "ads": True,
        "live_alerts": 0,
        "futures": False,
        "whales": False,
        "news": True,
        "calendar": True,
        "custom_rules": 0,
        "strategies": False,
        "strategy_keys": None,
        "requests": False,
        "chart": True,
        "chart_types": None,
        "chart_layouts": 10,
        "chart_drawings": 50,
        "replay": True,
        "backtest": True,
        "backtest_saved": 10,
        "backtest_history": 0,
        "chart_indicators": None,
        "chart_ind_max": None,
        "market": True,
        "watchlist_pairs": 20,
        "market_alerts": 20,
        "screeners": 10,
        "alert_extras": True,
        "live_range": True,
        "email_alerts": False,
        "email_per_day": 0,
        "mock_slots": 0,
    },
    "basic": {                      # PLACEHOLDER numbers (made up): replace when Basic is defined
        "label": "Pro",
        "edit_params": False,
        "max_pairs": 8,
        "max_tfs": 4,
        "max_tf": "1d",
        "signals": None,
        "alert_slots": 6,
        "history_items": 50,
        "ads": False,
        "live_alerts": 5,
        "futures": True,
        "whales": True,
        "news": True,
        "calendar": True,
        "custom_rules": 2,
        "strategies": False,
        "strategy_keys": None,
        "requests": True,
        "chart": True,
        "chart_types": None,
        "chart_layouts": 10,
        "chart_drawings": 50,
        "replay": True,
        "backtest": True,
        "backtest_saved": 10,
        "backtest_history": 0,
        "chart_indicators": None,
        "chart_ind_max": None,
        "market": True,
        "watchlist_pairs": 20,
        "market_alerts": 20,
        "screeners": 10,
        "alert_extras": True,
        "live_range": True,
        "email_alerts": False,
        "email_per_day": 0,
        "mock_slots": 0,
    },
    "max": {
        "label": "Pro Max",
        "edit_params": True,
        "max_pairs": None,
        "max_tfs": None,
        "max_tf": None,
        "signals": None,
        "alert_slots": 24,
        "history_items": None,
        "ads": False,
        "live_alerts": 20,
        "futures": True,
        "whales": True,
        "news": True,
        "calendar": True,
        "custom_rules": 5,
        "strategies": True,
        "strategy_keys": None,
        "requests": True,
        "chart": True,
        "chart_types": None,
        "chart_layouts": 10,
        "chart_drawings": 50,
        "replay": True,
        "backtest": True,
        "backtest_saved": 10,
        "backtest_history": 0,
        "chart_indicators": None,
        "chart_ind_max": None,
        "market": True,
        "watchlist_pairs": 20,
        "market_alerts": 20,
        "screeners": 10,
        "alert_extras": True,
        "live_range": True,
        "email_alerts": True,
        "email_per_day": 50,
        "mock_slots": 3,
    },
}


def cap(plan, key, server_limit):
    """The most pairs / timeframes this plan allows. The server's own limit is never passed."""
    v = plan.get(key)
    return server_limit if v is None else min(int(v), server_limit)


def default_name():
    return config.DEFAULT_PLAN if config.DEFAULT_PLAN in PLANS else "free"


def name_of(u):
    n = (u or {}).get("plan")
    return n if n in PLANS else default_name()


def switched_off():
    """The tabs the owner switched off in the settings (NEWS_ON, CALENDAR_ON, WHALES_ON)."""
    return [k for k, on in (("news", config.NEWS_ON), ("calendar", config.CALENDAR_ON), ("whales", config.WHALES_ON)) if not on]


def of(u):
    p = effective(name_of(u))
    off = switched_off()
    if not off:
        return p
    p = dict(p)
    for k in off:
        p[k] = False
    return p


def tf_ok(plan, tf):
    mx, mn = plan.get("max_tf"), plan.get("min_tf")
    return (mx is None or config.TF_MINUTES[tf] <= config.TF_MINUTES[mx]) and (mn is None or config.TF_MINUTES[tf] >= config.TF_MINUTES[mn])


def filter_tfs(plan, tfs):
    return [t for t in tfs if t in config.TF_MINUTES and tf_ok(plan, t)]


def can_edit_params(u):
    """May this person change the numbers (lengths, levels) of indicators? Free and Basic: the standard numbers only."""
    return bool(of(u).get("edit_params"))


def signal_of(pattern):
    """The signal a pattern belongs to. `pattern` is a detection dict with 'name' and 'family'."""
    name = str(pattern.get("name", ""))
    if name.endswith("Divergence"):
        return "Divergence"
    return str(pattern.get("family", ""))


def catalog():
    """Every signal a person can pick from, from the detectors that exist."""
    from .patterns import load_all
    fams = sorted({f for f, _s, _fn in load_all()})
    return ["Divergence"] + [f for f in fams]


def choosable(plan):
    """Signals a person may pick for themselves on this plan (empty if the plan has no choice)."""
    s = plan.get("signals")
    if not s:
        return []
    return [x for x in catalog() if x not in s["fixed"]]



# ================================================================================================ the owner's admin panel
# PLANS above is the starting point. The owner may change the numbers from the Admin panel; what he changes is kept in the
# kv table ("plans:v1") and laid over PLANS when a plan is read. Nothing in PLANS is ever rewritten. "Reset" = remove his changes.
# A promotion lets one plan have the features of another between two dates (SGT). It ends by itself.
import json
import threading
import time
from datetime import date, datetime, timedelta, timezone

KV_KEY = "plans:v1"
MAX_PROMOS = 20
MAX_LOG = 40
SGT = timezone(timedelta(hours=8))

COUNT_OR_NONE = ("alert_slots", "max_pairs", "max_tfs", "history_items", "chart_ind_max")        # None = no limit of the plan (the server's own limit still holds)
COUNTS = ("live_alerts", "custom_rules", "chart_layouts", "chart_drawings", "backtest_saved", "watchlist_pairs", "market_alerts",
          "screeners", "mock_slots", "email_per_day")
BOOLS = ("edit_params", "ads", "futures", "whales", "news", "calendar", "strategies", "requests", "chart", "replay", "backtest", "market",
         "alert_extras", "live_range", "email_alerts")
# what the panel shows, in this order: (group, key, kind). kind: text, tf, count_or_none, count, bool
FIELDS = (
    ("alerts", "label", "text"),
    ("alerts", "alert_slots", "count_or_none"),
    ("alerts", "max_pairs", "count_or_none"), ("alerts", "max_tfs", "count_or_none"),
    ("alerts", "min_tf", "tf"), ("alerts", "max_tf", "tf"),
    ("alerts", "live_alerts", "count"), ("alerts", "custom_rules", "count"), ("alerts", "market_alerts", "count"),
    ("alerts", "email_alerts", "bool"), ("alerts", "email_per_day", "count"),
    ("alerts", "edit_params", "bool"), ("tabs", "strategies", "bool"), ("tabs", "strategy_keys", "keys"), ("tabs", "chart", "bool"), ("tabs", "backtest", "bool"), ("tabs", "replay", "bool"),
    ("tabs", "market", "bool"), ("tabs", "futures", "bool"), ("tabs", "whales", "bool"), ("tabs", "news", "bool"),
    ("tabs", "calendar", "bool"), ("tabs", "requests", "bool"), ("tabs", "alert_extras", "bool"), ("tabs", "live_range", "bool"),
    ("extras", "chart_ind_max", "count_or_none"), ("extras", "chart_layouts", "count"), ("extras", "chart_drawings", "count"),
    ("extras", "backtest_saved", "count"), ("extras", "watchlist_pairs", "count"), ("extras", "screeners", "count"),
    ("extras", "mock_slots", "count"), ("extras", "history_items", "count_or_none"), ("extras", "ads", "bool"),
)
KINDS = {k: kind for _g, k, kind in FIELDS}
_cache = {}
_cache_lock = threading.Lock()
CACHE_SECONDS = 5


def today(now=None):
    """Today's date in Singapore (the owner's day). `now` = seconds since 1970, for tests."""
    return datetime.fromtimestamp(time.time() if now is None else now, SGT).date()


def _load():
    from . import db, users
    key = db.url()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1]
    try:
        raw = users.kv_get(KV_KEY)
        d = json.loads(raw) if raw else {}
    except Exception:                                   # a broken or unreachable store never stops the app: the plans as written above are used
        d = {}
    if not isinstance(d, dict):
        d = {}
    d = {"overrides": d.get("overrides") if isinstance(d.get("overrides"), dict) else {},
         "promos": d.get("promos") if isinstance(d.get("promos"), list) else [],
         "log": d.get("log") if isinstance(d.get("log"), list) else []}
    with _cache_lock:
        _cache[key] = (time.time(), d)
    return d


def _save(d):
    from . import db, users
    users.kv_set(KV_KEY, json.dumps(d, separators=(",", ":")))
    with _cache_lock:
        _cache.pop(db.url(), None)


def _apply(p, ov):
    """Lay the owner's changes (already checked) over the plan dict p."""
    p.update(ov or {})
    return p


def _plain(name, d):
    p = dict(PLANS[name])
    if isinstance(p.get("signals"), dict):
        p["signals"] = {"fixed": list(p["signals"]["fixed"]), "slots": p["signals"]["slots"]}
    return _apply(p, d["overrides"].get(name))


def active_promo(d, name, now=None):
    t = today(now)
    for pr in d["promos"]:
        try:
            if pr["target"] == name and date.fromisoformat(pr["start"]) <= t <= date.fromisoformat(pr["end"]) and pr["gets"] in PLANS:
                return pr
        except (KeyError, ValueError, TypeError):
            continue
    return None


def effective(name, now=None):
    """The plan as people get it today: PLANS + the owner's changes + any promotion running now. A copy: change it freely."""
    d = _load()
    p = _plain(name, d)
    pr = active_promo(d, name, now)
    if pr:
        label = p["label"]
        p = _plain(pr["gets"], d)
        p["label"] = label
        p["promo"] = {"gets": pr["gets"], "start": pr["start"], "end": pr["end"], "note": pr.get("note", "")}
    return p


def get_effective(name):
    return effective(name if name in PLANS else default_name())


# ---------------------------------------------------------------- checking what the owner types
def _count(v, key, none_ok):
    if v is None or v == "":
        if none_ok:
            return None
        raise ValueError(f"{key}: a number is needed")
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise ValueError(f"{key}: a whole number is needed")
    try:
        n = int(float(v))
        if float(v) != n:
            raise ValueError
    except ValueError:
        raise ValueError(f"{key}: a whole number is needed") from None
    if not 0 <= n <= 1000:
        raise ValueError(f"{key}: between 0 and 1000")
    return n


def _strategy_keys(v):
    """None (= every strategy) or the ticked strategies, in the list's order. Ticking all of them is the same as None."""
    from . import strategies
    if v is None:
        return None
    if not isinstance(v, (list, tuple)) or not all(isinstance(x, str) for x in v):
        raise ValueError("strategies: a list of strategies")
    bad = [x for x in v if x not in strategies.NAME]
    if bad:
        raise ValueError("strategies: no such strategy " + bad[0][:40])
    keep = [k for k in strategies.KEYS if k in set(v)]
    return None if len(keep) == len(strategies.KEYS) else keep


def clean_values(raw):
    """The owner's changes for ONE plan, checked. Only the keys in FIELDS are accepted. Raises ValueError with a plain sentence."""
    if not isinstance(raw, dict):
        raise ValueError("nothing to save")
    out = {}
    for k, v in raw.items():
        kind = KINDS.get(k)
        if kind is None:
            raise ValueError(f"'{k}' cannot be changed here")
        if kind == "text":
            t = " ".join(str(v or "").split())
            if not 1 <= len(t) <= 24:
                raise ValueError("name: 1 to 24 letters")
            out[k] = t
        elif kind == "tf":
            if v in (None, ""):
                out[k] = None
            elif v in config.TF_MINUTES:
                out[k] = v
            else:
                raise ValueError(f"{k}: not a timeframe")
        elif kind == "count_or_none":
            out[k] = _count(v, k, True)
        elif kind == "count":
            out[k] = _count(v, k, False)
        elif kind == "bool":
            if not isinstance(v, bool):
                raise ValueError(f"{k}: on or off")
            out[k] = v
        elif kind == "keys":
            out[k] = _strategy_keys(v)
    lo, hi = out.get("min_tf"), out.get("max_tf")
    if lo and hi and config.TF_MINUTES[lo] > config.TF_MINUTES[hi]:
        raise ValueError("the lowest timeframe is higher than the highest one")
    return out


def _clean_date(v, what):
    try:
        return date.fromisoformat(str(v)).isoformat()
    except ValueError:
        raise ValueError(f"{what}: a date like 2026-12-31") from None


def clean_promo(raw, now=None):
    if not isinstance(raw, dict):
        raise ValueError("nothing to save")
    target, gets = raw.get("target"), raw.get("gets")
    if not isinstance(target, str) or not isinstance(gets, str) or target not in PLANS or gets not in PLANS:
        raise ValueError("choose the two plans")
    if target == gets:
        raise ValueError("a plan cannot get its own features")
    start, end = _clean_date(raw.get("start"), "start"), _clean_date(raw.get("end"), "end")
    if end < start:
        raise ValueError("the end is before the start")
    if (date.fromisoformat(end) - date.fromisoformat(start)).days > 366:
        raise ValueError("a promotion can run for one year at most")
    if end < today(now).isoformat():
        raise ValueError("the end date has already passed")
    note = " ".join(str(raw.get("note") or "").split())[:80]
    return {"target": target, "gets": gets, "start": start, "end": end, "note": note}


# ---------------------------------------------------------------- what the panel reads and does
def _log(d, who, what, now=None):
    d["log"] = ([{"t": int((time.time() if now is None else now)), "who": str(who)[:80], "what": str(what)[:160]}] + d["log"])[:MAX_LOG]


def admin_view(now=None):
    d = _load()
    plans_out = {}
    for name in PLANS:
        base = _plain_no_ov(name)
        eff = _plain(name, d)
        plans_out[name] = {"base": _flat(base), "now": _flat(eff), "changed": sorted((d["overrides"].get(name) or {}).keys()),
                           "promo": active_promo(d, name, now) and dict(active_promo(d, name, now))}
    return {"fields": [{"group": g, "key": k, "kind": kind} for g, k, kind in FIELDS],
            "plans": plans_out, "order": list(PLANS), "timeframes": list(config.TF_MINUTES), "signals": catalog(),
            "promos": [dict(pr, id=i, running=bool(active_promo({"promos": [pr]}, pr.get("target"), now))) for i, pr in enumerate(d["promos"])],
            "log": d["log"], "today": today(now).isoformat(), "strategies": _strategy_list(),
            "server": {"max_pairs": config.MAX_PAIRS_PER_USER, "max_tfs": config.MAX_TFS_PER_USER}}


def _strategy_list():
    from . import strategies
    return [{"key": k, "name": strategies.NAME[k], "group": strategies.SPECS[k]["group"]} for k in strategies.KEYS]


def _plain_no_ov(name):
    return _plain(name, {"overrides": {}})


def _flat(p):
    """A plan as the panel shows it."""
    return {k: p.get(k) for k in KINDS}


def _what(k, v):
    if KINDS.get(k) == "keys":
        return f"{k}=" + ("all" if v is None else f"{len(v)} ticked")
    return f"{k}={v}"


def admin_set(who, plan, values, now=None):
    if not isinstance(plan, str) or plan not in PLANS:
        raise ValueError("no such plan")
    clean = clean_values(values)
    d = json.loads(json.dumps(_load()))
    ov = dict(d["overrides"].get(plan) or {})
    start = _flat(_plain(plan, d))                    # what people get now
    base = _flat(_plain_no_ov(plan))                  # the starting numbers
    changed = [k for k, v in clean.items() if start.get(k) != v]
    for k, v in clean.items():
        if base.get(k) == v:
            ov.pop(k, None)                           # the same as the starting point: nothing to keep
        else:
            ov[k] = v
    if ov:
        d["overrides"][plan] = ov
    else:
        d["overrides"].pop(plan, None)
    if changed:
        _log(d, who, f"{plan}: " + ", ".join(_what(k, clean[k]) for k in changed), now)
    _save(d)
    return admin_view(now)


def admin_reset(who, plan, now=None):
    if not isinstance(plan, str) or plan not in PLANS:
        raise ValueError("no such plan")
    d = json.loads(json.dumps(_load()))
    if d["overrides"].pop(plan, None) is not None:
        _log(d, who, f"{plan}: back to the starting numbers", now)
    _save(d)
    return admin_view(now)


def admin_promo_add(who, raw, now=None):
    pr = clean_promo(raw, now)
    d = json.loads(json.dumps(_load()))
    if len(d["promos"]) >= MAX_PROMOS:
        raise ValueError(f"at most {MAX_PROMOS} promotions are kept: delete an old one")
    for o in d["promos"]:
        if o["target"] == pr["target"] and not (pr["end"] < o["start"] or pr["start"] > o["end"]):
            raise ValueError("this plan already has a promotion on those dates")
    d["promos"].append(pr)
    _log(d, who, f"promotion: {pr['target']} gets {pr['gets']} {pr['start']} to {pr['end']}", now)
    _save(d)
    return admin_view(now)


def admin_promo_delete(who, idx, now=None):
    d = json.loads(json.dumps(_load()))
    try:
        i = int(idx)
        pr = d["promos"].pop(i)
    except (TypeError, ValueError, IndexError):
        raise ValueError("no such promotion") from None
    _log(d, who, f"promotion removed: {pr['target']} {pr['start']} to {pr['end']}", now)
    _save(d)
    return admin_view(now)
