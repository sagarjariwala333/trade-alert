"""Check the pair list against Binance. Run it where the server runs (needs internet):

    python tools/check_pairs.py

Prints each pair of PAIR_CATALOG that Binance does not list as a trading USDT-M perpetual right now. Take those out of
PAIR_CATALOG (or fix the name) so nobody picks a pair that has no data.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main(argv, out=print, session=None):
    from app import config, market
    try:
        have = market.fetch_symbols(session)
    except Exception as e:      # noqa: BLE001 - shown to the person running it
        out("could not read Binance: " + str(e)[:200])
        return 1
    if not have:
        out("Binance returned no symbols, so nothing was checked")
        return 1
    missing = [p for p in config.PAIR_CATALOG if p not in have]
    for p in missing:
        out("NOT LISTED: " + p)
    out(f"{len(config.PAIR_CATALOG) - len(missing)} of {len(config.PAIR_CATALOG)} pairs are listed")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
