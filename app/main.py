"""Start Trade Alert: python -m app.main"""
from . import affiliate, config, db, market
from .runner import Runner
from .telegram import Poller
from .web import create_app


def drop_unlisted_pairs(session=None, out=print):
    """Keep only the coins Binance really lists as trading USDT-M perpetuals, so nobody can pick a coin with no data.
    If Binance cannot be reached the list is left as it is."""
    try:
        have = market.fetch_symbols(session)
    except Exception as e:      # noqa: BLE001 - the app must still start
        out("coin list not checked against Binance: " + str(e)[:120])
        return []
    if not have:
        return []
    gone = [p for p in config.PAIR_CATALOG if p not in have]
    if gone and len(gone) < len(config.PAIR_CATALOG):
        config.PAIR_CATALOG[:] = [p for p in config.PAIR_CATALOG if p in have]
        out("coins Binance does not list (left out): " + ", ".join(gone))
    try:                                              # the spot list: coins that also trade on Binance spot (otherwise all stay, as before)
        spot = market.fetch_spot_symbols(session)
        if spot:
            config.SPOT_CATALOG[:] = [p for p in config.PAIR_CATALOG if p in spot and p not in config.FUTURES_ONLY]
            nos = [p for p in config.PAIR_CATALOG if p not in spot]
            if nos:
                out("coins with no Binance spot market (futures only): " + ", ".join(nos))
    except Exception as e:  # noqa: BLE001
        out("spot list not checked against Binance: " + str(e)[:120])
    return gone


def main():
    db.init()                        # the tables exist (and the database can be reached) before anything starts
    print("database:", db.describe(), flush=True)
    drop_unlisted_pairs()
    try:
        n = affiliate.assign_missing()
        if n:
            print("gave an ID to", n, "accounts", flush=True)
    except Exception as e:                      # never stop the start for this: an ID is also made when a person opens the app
        print("could not give IDs:", e, flush=True)
    rn = Runner()
    rn.start()
    Poller().start()                 # only starts if the Telegram bot token + name are set
    app = create_app(rn)
    from werkzeug.serving import run_simple
    run_simple("0.0.0.0", config.PORT, app, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
