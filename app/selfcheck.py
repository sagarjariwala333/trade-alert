"""Self-check: asks every outside service the app depends on one real question and says OK, FAIL or SKIP (not set up).

Run it where the app runs (for example in Railway's shell):   python -m app.selfcheck
Add  --only binance,news  to run some of the checks. The exit code is 1 if anything FAILED, so it can be used in a script.
It sends no alerts and changes nothing. No check costs money.
"""
import sys
import time

from . import config, econ, fcm, market, news, telegram, webpush
from . import data as data_mod

OK, FAIL, SKIP = "OK", "FAIL", "SKIP"


def _binance_candles(s):
    now = int(time.time() * 1000)
    rows = data_mod.fetch_klines("BTCUSDT", "1h", now - 6 * 3600_000, session=s, limit=10)
    good = [r for r in rows if isinstance(r, list) and len(r) >= 6 and all(float(x) == float(x) for x in r[1:6])]
    if len(good) < 3:
        return FAIL, f"only {len(good)} usable candles came back"
    return OK, f"{len(good)} candles; the newest opened {time.strftime('%Y-%m-%d %H:%M', time.gmtime(good[-1][0] / 1000))} UTC"


def _binance_prices(s):
    p = market.fetch_prices(s)
    if not p.get("BTCUSDT"):                    # fetch_prices already leaves out anything that is not a positive number
        return FAIL, "no BTCUSDT price"
    return OK, f"{len(p)} prices; BTCUSDT {p['BTCUSDT']:,.2f}"


def _binance_pairs(s):
    listed = market.fetch_symbols(s)
    missing = [p for p in config.PAIR_CATALOG if p not in listed]
    if not listed:
        return FAIL, "Binance gave no list of pairs"
    if missing:
        return FAIL, "not listed by Binance: " + ", ".join(missing)
    return OK, f"all {len(config.PAIR_CATALOG)} pairs on our list are listed"


def _binance_spot(s):
    """The SPOT market: its candles, its prices and its list of coins (people can follow a pair on Spot)."""
    now = int(time.time() * 1000)
    rows = data_mod.fetch_klines("BTCUSDT" + config.SPOT_TAG, "1h", now - 6 * 3600_000, session=s, limit=10)
    good = [r for r in rows if isinstance(r, list) and len(r) >= 6 and all(float(x) == float(x) for x in r[1:6])]
    if len(good) < 3:
        return FAIL, f"only {len(good)} usable spot candles came back"
    prices = market.fetch_spot_prices(s)
    if not prices.get("BTCUSDT" + config.SPOT_TAG):
        return FAIL, "no BTCUSDT spot price"
    listed = market.fetch_spot_symbols(s)
    if not listed:
        return FAIL, "Binance gave no list of spot coins"
    nos = [p for p in config.PAIR_CATALOG if p not in listed]
    return OK, f"{len(good)} candles, {len(prices)} prices; " + (f"no spot market for: {', '.join(nos)}" if nos else "every coin on our list has a spot market")


def _binance_futures(s):
    got = market.fetch_futures("BTCUSDT", s)["values"]
    want = ("funding_rate", "open_interest", "long_short_ratio", "top_trader_ratio", "taker_ratio", "cvd_1h")
    miss = [k for k in want if k not in got]
    return (OK if not miss else FAIL), (f"all {len(want)} numbers read" if not miss else "missing: " + ", ".join(miss))


def _news(s):
    out, bad = [], []
    for name, url in config.NEWS_FEEDS:
        try:
            n = len(news.fetch_feed(name, url, s))
        except Exception as e:      # noqa: BLE001 - shown to the person
            bad.append(f"{name} ({str(e)[:60]})")
            continue
        (out if n else bad).append(f"{name} {n}" if n else f"{name} (0 headlines)")
    if bad:
        return FAIL, "problem with: " + ", ".join(bad) + (f"; fine: {', '.join(out)}" if out else "")
    return OK, ", ".join(out)


def _calendar(s):
    ev = econ.fetch(s)
    if not ev:
        return FAIL, "no events read: the address or the format may be different from what the app expects"
    high = sum(1 for e in ev if e["impact"] == "high")
    return OK, f"{len(ev)} events, {high} high impact"


def _vapid(s):
    return (OK, "set up") if webpush.ready() and config.VAPID_PRIVATE_KEY else (SKIP, "VAPID keys are not set")


def _firebase(s):
    if not fcm.ready():
        return SKIP, "FCM_PROJECT_ID / FCM_SERVICE_ACCOUNT not set"
    fcm.reset()
    fcm._access_token(s, time.time())
    return OK, "Google gave an access token for the service account"


def _telegram(s):
    if not telegram.ready():
        return SKIP, "no Telegram bot token"
    r = s.get(telegram._url("getMe"), timeout=10)
    j = r.json() if r.status_code == 200 else {}
    return (OK, "bot @" + str((j.get("result") or {}).get("username"))) if j.get("ok") else (FAIL, f"Telegram answered {r.status_code}")


def _stripe(s):
    from . import billing
    if not billing.enabled():
        return SKIP, "STRIPE_SECRET_KEY not set"
    bad = []
    for plan, pid in config.STRIPE_PRICES.items():
        r = s.get(billing.API + "/prices/" + pid, auth=(config.STRIPE_SECRET_KEY, ""), timeout=10)
        if r.status_code != 200:
            bad.append(f"{plan} price {pid} ({r.status_code})")
    if not billing.webhook_enabled():
        bad.append("STRIPE_WEBHOOK_SECRET not set")
    if not config.PUBLIC_URL:
        bad.append("PUBLIC_URL not set")
    return (FAIL, "; ".join(bad)) if bad else (OK, "key works, both prices exist, webhook secret and PUBLIC_URL are set")


def _whale(s):
    return (OK, "key is set") if config.WHALE_ALERT_KEY else (SKIP, "no WHALE_ALERT_KEY: on-chain moves are off")


CHECKS = (("binance-candles", _binance_candles), ("binance-prices", _binance_prices), ("binance-pairs", _binance_pairs),
          ("binance-futures", _binance_futures), ("binance-spot", _binance_spot), ("news", _news), ("calendar", _calendar), ("web-push", _vapid), ("firebase", _firebase),
          ("telegram", _telegram), ("stripe", _stripe), ("whale-alert", _whale))


def run(session=None, only=None):
    """[{name, status, text}] in order. A check that crashes is reported as FAIL with the reason; the others still run."""
    import requests
    s = session or requests
    out = []
    for name, fn in CHECKS:
        if only and not any(name == o or name.startswith(o + "-") for o in only):
            continue
        try:
            status, text = fn(s)
        except Exception as e:      # noqa: BLE001 - this is the point: tell what broke
            status, text = FAIL, f"{type(e).__name__}: {str(e)[:120]}"
        out.append({"name": name, "status": status, "text": text})
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    only = None
    if "--only" in argv:
        i = argv.index("--only")
        only = [x.strip() for x in (argv[i + 1] if i + 1 < len(argv) else "").split(",") if x.strip()]
    rows = run(only=only)
    for r in rows:
        print(f"{r['status']:<4} {r['name']:<16} {r['text']}")
    bad = [r for r in rows if r["status"] == FAIL]
    print(f"\n{len(rows) - len(bad)} fine or skipped, {len(bad)} failed.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
