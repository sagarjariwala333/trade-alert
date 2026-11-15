"""Second probability source: an AI forecast sourced from the web.

This is NOT measured data. It asks Claude (with web search) for its best
estimate from what traders and sources say about the pattern. Shown next to
the past-data count, never mixed with it. Needs ANTHROPIC_API_KEY on the server.
"""
import json
import re
import time

from . import config, db
from .models import WebCache

PROMPT = """A "{pattern}" pattern has just completed on the {tf} chart of {symbol} (Binance USDT perpetual), at the candle close of {close}. {detail}

Search the web (technical-analysis sources, studies, trader commentary) for how this pattern usually plays out.
Give your best estimate of the probability that, 10 candles of this timeframe after the pattern candle, price has moved:
- "up": more than 1 ATR(14) above the pattern candle close
- "down": more than 1 ATR(14) below it
- "sideways": anything in between

Reply with ONLY one JSON object, nothing else:
{{"up": <integer>, "down": <integer>, "sideways": <integer>, "basis": "<one short sentence on what the estimate rests on>"}}
The three integers must add up to 100."""


def build_prompt(symbol, tf, pattern, detail, close_label):
    return PROMPT.format(pattern=pattern, tf=tf, symbol=symbol, close=close_label,
                         detail=(f"Detail: {detail}." if detail else ""))


def parse_reply(text):
    """Pull the JSON object out of the reply. Returns dict or raises ValueError."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON in reply")
    obj = json.loads(m.group(0))
    vals = {}
    for k in ("up", "down", "sideways"):
        v = obj.get(k)
        if not isinstance(v, (int, float)) or v < 0:
            raise ValueError(f"bad value for {k}")
        vals[k] = float(v)
    total = sum(vals.values())
    if total <= 0:
        raise ValueError("all zero")
    if abs(total - 100) > 3:
        raise ValueError(f"probabilities add to {total:g}, not 100")
    scaled = {k: round(100.0 * v / total, 1) for k, v in vals.items()}
    scaled["basis"] = str(obj.get("basis", ""))[:240]
    return scaled


def _cache_get(key, ttl):
    if ttl <= 0:
        return None
    r = db.run(lambda s: s.get(WebCache, key))
    if r and r.ts is not None and time.time() - r.ts <= ttl:
        out = json.loads(r.payload)
        out["cached"] = True
        return out
    return None


def _cache_put(key, res):
    row = {"k": key, "ts": int(time.time()), "payload": json.dumps(res)}
    db.run(lambda s: db.upsert(s, WebCache, row))


def forecast(symbol, tf, pattern, detail, close_label, session=None):
    """Returns {'status': 'ok'|'off'|'no_key'|'error', up, down, sideways, basis, error}."""
    if not config.ANTHROPIC_API_KEY:
        return {"status": "no_key"}
    ckey = f"{symbol}|{tf}|{pattern}"
    hit = _cache_get(ckey, config.WEB_CACHE_HOURS * 3600)
    if hit:
        return hit
    import requests
    s = session or requests
    body = {
        "model": config.WEB_MODEL,
        "max_tokens": 1500,
        "tools": [{"type": config.WEB_SEARCH_TOOL, "name": "web_search", "max_uses": 4}],
        "messages": [{"role": "user", "content": build_prompt(symbol, tf, pattern, detail, close_label)}],
    }
    headers = {"x-api-key": config.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01",
               "content-type": "application/json"}
    try:
        r = s.post("https://api.anthropic.com/v1/messages", headers=headers, json=body, timeout=120)
        if r.status_code != 200:
            return {"status": "error", "error": f"HTTP {r.status_code}: {r.text[:160]}"}
        blocks = r.json().get("content", [])
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        res = parse_reply(text)
        res["status"] = "ok"
        if config.WEB_CACHE_HOURS > 0:
            _cache_put(ckey, res)
        return res
    except (OSError, ValueError, KeyError) as e:
        return {"status": "error", "error": str(e)[:200]}
