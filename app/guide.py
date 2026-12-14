"""The guided start. A new person is asked three plain questions (invest or trade, how often, what to be told about) and the
app sets up the first alert for them. It only uses the normal rules: the same checks as Settings, the same plan limits."""
from . import config, plans, users

KINDS = ("Candlestick", "Chart Pattern", "Indicators")        # what the person picks: candle shapes, chart patterns, indicators
MARKETS = ("spot", "futures")


def _key(uid):
    return f"guide:{uid}"


def done(uid):
    return users.kv_get(_key(uid)) == "1"


def mark(uid):
    users.kv_set(_key(uid), "1")


def is_open(u):
    """Show the guide to a person who has not seen it and has no alert of their own yet (people already set up are left alone)."""
    if done(u["id"]):
        return False
    return not users.alerts_of(u)


def finish(u, coin, market, tf, kind):
    """Set up the pairs (the chosen coin plus the default coins, as far as the plan allows), the timeframe and the first alert from the answers. Raises ValueError with a plain message."""
    if not isinstance(coin, str) or coin not in config.PAIR_CATALOG:
        raise ValueError("choose a coin from the list")
    if market not in MARKETS:
        raise ValueError("choose spot or futures")
    pair = coin + config.SPOT_TAG if market == "spot" else coin
    if not config.valid_pair(pair):
        raise ValueError("that coin has no spot market, choose futures or another coin")
    if kind not in KINDS:
        raise ValueError("choose what you want to be told about")
    if not isinstance(tf, str) or tf not in config.ALLOWED_TIMEFRAMES:
        raise ValueError("choose how often you look at the chart")
    plan = plans.of(u)
    if not plans.tf_ok(plan, tf):
        raise ValueError(f"'{tf}' is not in the {plan['label']}")
    pairs = [pair]                                         # the coin they chose first, then the default coins (BTC, gold) while their plan has room
    room = plans.cap(plan, "max_pairs", config.MAX_PAIRS_PER_USER)
    for d in users.default_pairs():
        if len(pairs) < room and config.base_of(d) != config.base_of(pair) and d not in pairs:
            pairs.append(d)
    users.save_prefs(u["id"], pairs, [tf], u["push_on"], u["tg_on"])
    if users.alert_slots(plan) is not None:
        users.save_alerts(u["id"], [{"kind": "family", "name": kind, "tf": tf}])
    mark(u["id"])
    return {"pair": pair, "tf": tf, "kind": kind, "pairs": pairs}
