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
# signals      None = every signal, else {"fixed": always on, "slots": how many more the person may choose}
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
        "max_pairs": 2,
        "max_tfs": 2,
        "max_tf": "1h",
        "signals": {"fixed": ["Divergence"], "slots": 1},
        "history_items": 2,
        "ads": True,
        "live_alerts": 0,
        "futures": False,
        "whales": False,
        "news": True,
        "calendar": True,
        "custom_rules": 0,
        "strategies": False,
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
        "label": "Basic",
        "max_pairs": 5,
        "max_tfs": 4,
        "max_tf": "1d",
        "signals": None,
        "history_items": 50,
        "ads": False,
        "live_alerts": 5,
        "futures": True,
        "whales": True,
        "news": True,
        "calendar": True,
        "custom_rules": 2,
        "strategies": False,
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
        "label": "Max",
        "max_pairs": None,
        "max_tfs": None,
        "max_tf": None,
        "signals": None,
        "history_items": None,
        "ads": False,
        "live_alerts": 20,
        "futures": True,
        "whales": True,
        "news": True,
        "calendar": True,
        "custom_rules": 5,
        "strategies": True,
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
    p = PLANS[name_of(u)]
    off = switched_off()
    if not off:
        return p
    p = dict(p)
    for k in off:
        p[k] = False
    return p


def tf_ok(plan, tf):
    mx = plan.get("max_tf")
    return mx is None or config.TF_MINUTES[tf] <= config.TF_MINUTES[mx]


def filter_tfs(plan, tfs):
    return [t for t in tfs if t in config.TF_MINUTES and tf_ok(plan, t)]


def signal_of(pattern):
    """The signal a pattern belongs to. `pattern` is a detection dict with 'name' and 'family'."""
    name = str(pattern.get("name", ""))
    if name.endswith("Divergence"):
        return "Divergence"
    return str(pattern.get("family", ""))


def catalog():
    """Every signal a person can pick from, from the detectors that exist."""
    from .patterns import load_all
    from .combos import FAMILY as combo_family
    fams = sorted({f for f, _s, _fn in load_all()} | {combo_family})
    return ["Divergence"] + [f for f in fams]


def choosable(plan):
    """Signals a person may pick for themselves on this plan (empty if the plan has no choice)."""
    s = plan.get("signals")
    if not s:
        return []
    return [x for x in catalog() if x not in s["fixed"]]
