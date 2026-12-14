"""Live market numbers from Binance USDT-M futures public data (no key, no account). Prices here; more numbers are added
to the same file (futures data, big trades).

Every function takes an optional `session` (anything with .get) so tests can use a fake one.
"""
import math

from . import config


def _get(path, params=None, session=None):
    import requests
    s = session or requests
    r = s.get(config.BINANCE_FAPI + path, params=params, timeout=10)
    if r.status_code != 200:
        raise RuntimeError(f"Binance error {r.status_code}")
    return r.json()


def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def fetch_prices(session=None):
    """{symbol: last price} for every pair on the catalog, in one call."""
    rows = _get("/fapi/v1/ticker/price", None, session)
    out = {}
    for row in rows if isinstance(rows, list) else []:
        sym = row.get("symbol") if isinstance(row, dict) else None
        v = _num(row.get("price")) if isinstance(row, dict) else None
        if sym in config.PAIR_CATALOG and v is not None and v > 0:
            out[sym] = v
    return out


def fetch_ticker24(session=None):
    """The 24h numbers of every pair on the catalog, in one call: {symbol: {price, change (%), volume (USD), high, low}}."""
    rows = _get("/fapi/v1/ticker/24hr", None, session)
    out = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or row.get("symbol") not in config.PAIR_CATALOG:
            continue
        price, chg, vol = _num(row.get("lastPrice")), _num(row.get("priceChangePercent")), _num(row.get("quoteVolume"))
        hi, lo = _num(row.get("highPrice")), _num(row.get("lowPrice"))
        if None in (price, chg, vol, hi, lo) or price <= 0 or hi <= 0 or lo <= 0 or vol < 0:
            continue
        out[row["symbol"]] = {"price": price, "change": chg, "volume": vol, "high": hi, "low": lo}
    return out


def fetch_symbols(session=None):
    """Symbols Binance lists right now as trading USDT-M perpetuals (gold is a TradFi perpetual)."""
    info = _get("/fapi/v1/exchangeInfo", None, session)
    out = set()
    for row in info.get("symbols", []) if isinstance(info, dict) else []:
        if isinstance(row, dict) and row.get("status") == "TRADING" and row.get("contractType") in ("PERPETUAL", "TRADIFI_PERPETUAL") and row.get("quoteAsset") == "USDT":
            out.add(str(row.get("symbol")))
    return out


def _get_spot(path, params=None, session=None):
    import requests
    s = session or requests
    r = s.get(config.BINANCE_SPOT + path, params=params, timeout=10)
    if r.status_code != 200:
        raise RuntimeError(f"Binance error {r.status_code}")
    return r.json()


def fetch_spot_symbols(session=None):
    """Symbols Binance lists right now as trading on the SPOT market against USDT."""
    info = _get_spot("/api/v3/exchangeInfo", {"permissions": "SPOT"}, session)
    out = set()
    for row in info.get("symbols", []) if isinstance(info, dict) else []:
        if isinstance(row, dict) and row.get("status") == "TRADING" and row.get("quoteAsset") == "USDT":
            out.add(str(row.get("symbol")))
    return out


def fetch_spot_prices(session=None):
    """{"BTCUSDT.SPOT": last spot price} for every spot pair on the list, in one call."""
    rows = _get_spot("/api/v3/ticker/price", None, session)
    out = {}
    for row in rows if isinstance(rows, list) else []:
        sym = row.get("symbol") if isinstance(row, dict) else None
        v = _num(row.get("price")) if isinstance(row, dict) else None
        if sym in config.SPOT_CATALOG and sym in config.PAIR_CATALOG and v is not None and v > 0:
            out[sym + config.SPOT_TAG] = v
    return out


def fetch_agg_trades(symbol, from_id=None, session=None):
    """Recent trades of one pair, oldest first. With from_id: the trades from that id on (up to 1000).
    Without it: only the very last trade (so the caller learns where "now" is without being flooded)."""
    params = {"symbol": symbol, "limit": 1000} if from_id is not None else {"symbol": symbol, "limit": 1}
    if from_id is not None:
        params["fromId"] = int(from_id)
    rows = _get("/fapi/v1/aggTrades", params, session)
    return [r for r in rows if isinstance(r, dict) and "a" in r] if isinstance(rows, list) else []


# ---------------------------------------------------------------- futures numbers (Binance public data, no key)
import threading
import time

_futures = {}                 # symbol -> {"ts": seconds, "values": {metric: number}, "next_funding": ms or None}
_flock = threading.Lock()

FUTURES_METRICS = ("open_interest", "funding_rate", "long_short_ratio", "top_trader_ratio", "taker_ratio", "cvd_1h")


def _first(rows):
    return rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else None


def fetch_futures(symbol, session=None):
    """The futures numbers of one pair. Each number is asked for on its own; a number Binance does not give for this pair
    (new or small coins often have no ratios) is simply left out. Returns {"values": {...}, "next_funding": ms or None}.

      open_interest      open contracts, in USD (open interest x mark price)
      funding_rate       the latest funding rate, in % (0.01 = 0.01%)
      long_short_ratio   accounts long / accounts short, all traders
      top_trader_ratio   positions long / positions short, the biggest traders
      taker_ratio        market buys / market sells over the last 5 minutes
      cvd_1h             market buys minus market sells over the last hour (coin units; the sign is what matters)
    """
    vals, next_funding, mark = {}, None, None
    try:
        p = _get("/fapi/v1/premiumIndex", {"symbol": symbol}, session)
        mark = _num(p.get("markPrice"))
        fr = _num(p.get("lastFundingRate"))
        if fr is not None:
            vals["funding_rate"] = fr * 100
        nf = _num(p.get("nextFundingTime"))
        next_funding = int(nf) if nf else None
    except Exception:      # noqa: BLE001 - one number failing must not hide the others
        pass
    try:
        o = _num(_get("/fapi/v1/openInterest", {"symbol": symbol}, session).get("openInterest"))
        if o is not None and mark:
            vals["open_interest"] = o * mark
    except Exception:      # noqa: BLE001
        pass
    for metric, path in (("long_short_ratio", "/futures/data/globalLongShortAccountRatio"),
                         ("top_trader_ratio", "/futures/data/topLongShortPositionRatio")):
        try:
            r = _num((_first(_get(path, {"symbol": symbol, "period": "5m", "limit": 1}, session)) or {}).get("longShortRatio"))
            if r is not None and r > 0:
                vals[metric] = r
        except Exception:      # noqa: BLE001
            pass
    try:
        rows = _get("/futures/data/takerlongshortRatio", {"symbol": symbol, "period": "5m", "limit": 12}, session)
        rows = [x for x in rows if isinstance(x, dict)] if isinstance(rows, list) else []
        if rows:
            last = _num(rows[-1].get("buySellRatio"))
            if last is not None and last > 0:
                vals["taker_ratio"] = last
            cvd = 0.0
            for x in rows:
                b, s = _num(x.get("buyVol")), _num(x.get("sellVol"))
                if b is not None and s is not None:
                    cvd += b - s
            vals["cvd_1h"] = cvd
    except Exception:      # noqa: BLE001
        pass
    return {"values": vals, "next_funding": next_funding}


def futures_store(symbol, got, now=None):
    with _flock:
        _futures[symbol] = {"ts": now if now is not None else time.time(), "values": dict(got["values"]), "next_funding": got.get("next_funding")}


def futures_get(symbol):
    with _flock:
        d = _futures.get(symbol)
        return {"ts": d["ts"], "values": dict(d["values"]), "next_funding": d["next_funding"]} if d else None


def futures_reset():
    with _flock:
        _futures.clear()
