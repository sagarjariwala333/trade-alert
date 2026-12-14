"""Mock Trade: pretend trades that run live on the server. Show-only: no real money, no real order, nothing is sent to any exchange.

A person (Max for now) has up to `mock_slots` slots. A slot is:
  what gives the entries   the same three sources as the Backtest: a signal (family / direction / word), one Common Strategy with its own
                           numbers ("fixed" = its ready numbers, "tailored" = changed), or one of the person's own rules
  where                    one of the person's own pairs and timeframes
  the money                a start balance, a margin for each trade and a leverage (isolated margin)
  how a trade is run       side (follow / long only / short only / reverse / all long / all short), stop, target, trailing stop
                           (off, % or ATR; a target can also be a multiple R of the stop), a longest time in candles, "close on the
                           opposite entry", a fee on each side and a slippage on each market exit
  alerts                   a phone / Telegram / email alert when a trade opens and one when it closes (each can be switched off)
  sharing                  private by default. The person may share the set-up (others may copy it) and may also show its results.
                           The admin (config.ADMIN_EMAILS) sees every slot and its results.
A slot opens a trade on the candle close that gives an entry (at the live price then), one trade at a time. The trade is then followed on the
live Binance prices (read every few seconds) and by the high and low of every candle that closes, so a wick between two readings is not missed.
It closes on the first of: liquidation, stop, trailing stop, target, the opposite entry (if asked), the longest time, or "close now".
If one candle reaches both the stop and the target, the stop is taken (the careful choice), as in the Backtest.
A stop is a market order: it closes at the price seen when it is crossed (never better than the stop), with the slippage against the person.
A target is a limit order: it closes at the target. Liquidation closes at the liquidation price and the whole margin is lost.
Liquidation price = entry x (1 -/+ (1 / leverage - MMR)); MMR is config.MOCK_MMR_PCT, a placeholder (Binance's own changes with the size).
When the balance is below the margin the slot pauses itself (and says so) instead of opening a trade.
"""
import json
import math
import re
import threading
import time

import sqlalchemy as sa

from . import backtest as bt, combos, config, data, db, notify, plans, rules, scan, strategies, users
from .engine import Ctx, WARMUP
from .models import MockAck, MockSlot, MockTrade, User

LIVE_CANDLES = 1500
SHOW_TRADES = 30
SHARED_SHOW = 100
SHOW_RESULT_TRADES = 10
MAX_NAME = 40
NAME_OK = re.compile(r"^[\w .,'&()+/#%-]*$")
BALANCE_BOUNDS = (10.0, 100_000_000.0)
MARGIN_BOUNDS = (1.0, 10_000_000.0)
LEV_BOUNDS = (1, 125)
HOLD_MAX = 500
BOUNDS = {"sl": (0.1, 50.0), "tp": (0.1, 50.0), "trail": (0.1, 50.0), "fee_pct": (0.0, 2.0), "slip_pct": (0.0, 2.0)}
DEFAULT_BALANCE = 1000.0
DEFAULTS = {"side": "follow", "margin": 100.0, "lev": 10, "sl_mode": "none", "sl": 2.0, "tp_mode": "none", "tp": 3.0,
            "trail_mode": "none", "trail": 2.0, "hold": 0, "opposite": True, "fee_pct": 0.05, "slip_pct": 0.0,
            "alert_open": True, "alert_close": True}
REASONS = ("stop", "trail", "target", "liquidated", "time", "opposite", "manual")

_lock = threading.RLock()
_px = {}                                   # symbol -> (price, seen at)


# ---------------------------------------------------------------- plan
def slots_max(u):
    return int(plans.of(u).get("mock_slots") or 0)


def allowed(u):
    return slots_max(u) > 0


def accepted(u):
    """Has this person accepted the current Mock Trade terms (the admin can see every slot; a shared set-up can be copied)?"""
    r = users._run(lambda ses: ses.scalar(sa.select(MockAck.version).where(MockAck.user_id == u["id"])))
    return r == config.MOCK_TERMS_VERSION


def accept(u):
    """Keep that the person accepted the terms (time and version)."""
    if not allowed(u):
        raise ValueError("mock trade is not in your plan")
    from . import legal
    row = {"user_id": u["id"], "at": time.time(), "version": config.MOCK_TERMS_VERSION, "hash": legal.current_hash()}
    users._run(lambda ses: db.upsert(ses, MockAck, row))
    return state(u)


def _need_terms(u):
    if not accepted(u):
        raise ValueError("please read and accept the Mock Trade terms first")


def is_admin(u):
    return bool(u) and str(u.get("email", "")).lower() in config.ADMIN_EMAILS


# ---------------------------------------------------------------- the choices, checked
def clean_opts(raw):
    """All the money and trade choices of a slot, from a (partial) dict: checked, filled with the defaults. Raises ValueError."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("options are not right")
    o = dict(DEFAULTS)
    for k, v in raw.items():
        if k not in DEFAULTS:
            raise ValueError("an option is not known")
        if k == "side":
            o[k] = bt._pick(v, bt.SIDES, "side")
        elif k == "sl_mode":
            o[k] = bt._pick(v, bt.SL_MODES, "stop")
        elif k == "tp_mode":
            o[k] = bt._pick(v, bt.TP_MODES, "target")
        elif k == "trail_mode":
            o[k] = bt._pick(v, bt.TR_MODES, "trailing stop")
        elif k in ("opposite", "alert_open", "alert_close"):
            o[k] = bt._flag(v, k)
        elif k == "hold":
            o[k] = bt._num(v, 0, HOLD_MAX, "longest time", whole=True)
        elif k == "lev":
            o[k] = bt._num(v, *LEV_BOUNDS, "leverage", whole=True)
        elif k == "margin":
            o[k] = bt._num(v, *MARGIN_BOUNDS, "margin")
        else:
            o[k] = bt._num(v, *BOUNDS[k], k)
    if o["sl_mode"] != "none":
        o["sl"] = bt._num(o["sl"], 0.1, bt.ATR_MAX if o["sl_mode"] == "atr" else 50.0, "stop")
    if o["trail_mode"] != "none":
        o["trail"] = bt._num(o["trail"], 0.1, bt.ATR_MAX if o["trail_mode"] == "atr" else 50.0, "trailing stop")
    if o["tp_mode"] != "none":
        if o["tp_mode"] == "r" and o["sl_mode"] == "none":
            raise ValueError("a target in R needs a stop")
        o["tp"] = bt._num(o["tp"], 0.1, bt.TP_R_MAX if o["tp_mode"] == "r" else (bt.ATR_MAX if o["tp_mode"] == "atr" else 50.0), "target")
    return o


def clean_name(v):
    if v is None:
        return ""
    if not isinstance(v, str):
        raise ValueError("the name is not right")
    v = " ".join(v.split())
    if len(v) > MAX_NAME or not NAME_OK.match(v):
        raise ValueError("the name: up to 40 letters, numbers and . , ' & ( ) + / # % -")
    return v


def clean_balance(v):
    return bt._num(v, *BALANCE_BOUNDS, "start balance")


def _whole(v, what):
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError(f"{what}: a whole number")
    return v


# ---------------------------------------------------------------- the numbers of one trade
def levels(o, side, entry, atr):
    """(stop, target, trail distance, first trailing level, liquidation) for a trade entered at `entry`. Raises ValueError when the ATR is needed and not there."""
    def dist(mode, x):
        if mode == "pct":
            return entry * x / 100
        if mode == "atr":
            if not isinstance(atr, (int, float)) or not math.isfinite(atr) or atr <= 0:
                raise ValueError("no ATR yet")
            return x * atr
        return None
    d_sl = dist(o["sl_mode"], o["sl"])
    d_tp = o["tp"] * d_sl if o["tp_mode"] == "r" and d_sl is not None else dist(o["tp_mode"], o["tp"])
    d_tr = dist(o["trail_mode"], o["trail"])
    stop = entry - side * d_sl if d_sl is not None else None
    tp = entry + side * d_tp if d_tp is not None else None
    trail = entry - side * d_tr if d_tr is not None else None
    liq = entry * (1 - side * (1.0 / o["lev"] - config.MOCK_MMR_PCT / 100))
    return stop, tp, d_tr, trail, liq


def calc_pnl(t, px):
    """(profit or loss, fees) if the trade closes at px. The loss is never more than the margin (isolated margin)."""
    gross = t["side"] * (px - t["entry"]) * t["qty"]
    fees = t["fee_pct"] / 100 * (t["entry"] * t["qty"] + px * t["qty"])
    return max(gross - fees, -t["margin"]), fees


def check(t, hi, lo):
    """Did the prices between lo and hi reach a level of this open trade? Returns (reason, level) or None.
    With no hit the best price and the trailing level of the trade (a dict) are moved on. A price reading has hi == lo."""
    side = t["side"]
    liq_hit = (lo <= t["liq"]) if side > 0 else (hi >= t["liq"])
    eff, why = t["stop"], "stop"
    if t["trail"] is not None and (eff is None or (t["trail"] - eff) * side > 0):
        eff, why = t["trail"], "trail"
    stop_hit = eff is not None and ((lo <= eff) if side > 0 else (hi >= eff))
    tp_hit = t["tp"] is not None and ((hi >= t["tp"]) if side > 0 else (lo <= t["tp"]))
    if liq_hit and (eff is None or (eff - t["liq"]) * side <= 0):       # the liquidation is nearer than the stop (or there is no stop)
        return "liquidated", t["liq"]
    if stop_hit:                                                        # stop and target in one candle: the stop (careful)
        return why, eff
    if tp_hit:
        return "target", t["tp"]
    if t["trail_dist"] is not None:
        t["best"] = max(t["best"], hi) if side > 0 else min(t["best"], lo)
        new = t["best"] - side * t["trail_dist"]
        if t["trail"] is None or (new - t["trail"]) * side > 0:
            t["trail"] = new
    return None


def exit_price(t, reason, level, seen=None):
    """The price a trade closes at. A stop or trailing stop is a market order: the price seen if that is worse than the level, then the slippage.
    A target and a liquidation close at their level. Other reasons give the market price in `level`."""
    side = t["side"]
    if reason in ("target", "liquidated"):
        return level
    px = level
    if reason in ("stop", "trail") and seen is not None and (seen - level) * side < 0:
        px = seen
    return px * (1 - side * t["slip"] / 100)


# ---------------------------------------------------------------- rows
_SLOT_COLS = "id,user_id,slot,name,symbol,tf,source,opts,start_balance,balance,active,share,show_results,copied_from,last_close,created,since"
_TRADE_COLS = ("id,slot_id,symbol,tf,side,label,status,t_in,entry_close_t,entry,margin,lev,qty,stop,tp,trail_dist,trail,best,liq,bars,hold,opp,slip,fee_pct,fee,"
               "t_out,exit,reason,pnl,balance_after")


def _scols():
    return [getattr(MockSlot, n) for n in _SLOT_COLS.split(",")]


def _tcols():
    return [getattr(MockTrade, n) for n in _TRADE_COLS.split(",")]


def _slot(r):
    return {"id": r[0], "user_id": r[1], "slot": r[2], "name": r[3], "symbol": r[4], "tf": r[5], "source": json.loads(r[6]),
            "opts": {**DEFAULTS, **json.loads(r[7])}, "start_balance": r[8], "balance": r[9], "active": bool(r[10]), "share": bool(r[11]),
            "show_results": bool(r[12]), "copied_from": r[13], "last_close": r[14], "created": r[15], "since": r[16]}


def _trade(r):
    keys = _TRADE_COLS.split(",")
    return dict(zip(keys, r))


def slots_of(uid):
    q = sa.select(*_scols()).where(MockSlot.user_id == uid).order_by(MockSlot.slot)
    rows = users._run(lambda ses: ses.execute(q).all())
    return [_slot(r) for r in rows]


def _slot_by_id(sid):
    r = users._run(lambda ses: ses.execute(sa.select(*_scols()).where(MockSlot.id == sid)).first())
    return _slot(r) if r else None


def _slot_no(uid, slot):
    r = users._run(lambda ses: ses.execute(sa.select(*_scols()).where(MockSlot.user_id == uid, MockSlot.slot == slot)).first())
    return _slot(r) if r else None


def _open_of(slot_id):
    q = sa.select(*_tcols()).where(MockTrade.slot_id == slot_id, MockTrade.status == "open").order_by(MockTrade.id).limit(1)
    r = users._run(lambda ses: ses.execute(q).first())
    return _trade(r) if r else None


def _copies(slot_id):
    """How many set-ups were copied from this one."""
    return users._run(lambda ses: db.count(ses, MockSlot, MockSlot.copied_from == slot_id))


def _all_open():
    q = sa.select(*_tcols()).where(MockTrade.status == "open").order_by(MockTrade.id)
    rows = users._run(lambda ses: ses.execute(q).all())
    return [_trade(r) for r in rows]


def _closed_of(slot_id, limit=None):
    q = sa.select(*_tcols()).where(MockTrade.slot_id == slot_id, MockTrade.status == "closed").order_by(MockTrade.id.desc())
    if limit:
        q = q.limit(int(limit))
    return [_trade(r) for r in users._run(lambda ses: ses.execute(q).all())]


# ---------------------------------------------------------------- live prices
def set_prices(prices, now):
    with _lock:
        for s, p in (prices or {}).items():
            if isinstance(p, (int, float)) and not isinstance(p, bool) and math.isfinite(p) and p > 0:
                _px[s] = (float(p), now)


def price_of(symbol, now=None):
    """The last live price of a pair if it is not old, else None."""
    now = now if now is not None else time.time()
    with _lock:
        v = _px.get(symbol)
    return v[0] if v and now - v[1] <= config.MOCK_PRICE_MAX_AGE else None


def reset_prices():
    with _lock:
        _px.clear()


def watching():
    """Is there anything that needs the live prices (an active slot or an open trade)?"""
    def any_work(ses):
        if ses.scalar(sa.select(MockSlot.id).where(MockSlot.active == 1).limit(1)) is not None:
            return True
        return ses.scalar(sa.select(MockTrade.id).where(MockTrade.status == "open").limit(1)) is not None
    return users._run(any_work)


def watching_spot():
    """Does a running slot or an open trade sit on a SPOT pair (so the spot prices are needed too)?"""
    tag = "%" + config.SPOT_TAG

    def any_spot(ses):
        if ses.scalar(sa.select(MockSlot.id).where(MockSlot.active == 1, MockSlot.symbol.like(tag)).limit(1)) is not None:
            return True
        return ses.scalar(sa.select(MockTrade.id).where(MockTrade.status == "open", MockTrade.symbol.like(tag)).limit(1)) is not None
    return users._run(any_spot)


# ---------------------------------------------------------------- what a source says
def source_text(uid, src):
    k = src.get("kind")
    if k == "strategy":
        name = strategies.NAME.get(src["key"], src["key"])
        try:
            d = strategies.describe(src["key"], src.get("params") or {})
        except Exception:      # noqa: BLE001
            d = ""
        return f"{name} {d}".strip()
    if k == "signal":
        bits = [src.get("family", "Any")]
        if src.get("bias", "any") != "any":
            bits.append(src["bias"])
        if src.get("word"):
            bits.append(f'"{src["word"]}"')
        return " ".join(bits)
    if k == "rule":
        r = next((r for r in rules.mine(uid) if r["id"] == src.get("id")), None)
        return r["name"] if r else "(rule removed)"
    return ""


def tailored(src):
    """True when a strategy source has numbers that are not the ready ones."""
    if src.get("kind") != "strategy":
        return False
    try:
        return strategies.canon(src["params"]) != strategies.canon(strategies.defaults(src["key"]))
    except Exception:      # noqa: BLE001
        return False


def entry_now(uid, source, ctx, i, dets=None):
    """[(direction +1 / -1 / 0, label)] the source gives on candle i, the way the Backtest finds them (checked against it in the tests).
    `dets` = the signals found on candle i (only for a signal source), or None to find them."""
    kind = source["kind"]
    if kind == "strategy":
        if not ctx.ok(i):
            return []
        key = source["key"]
        name = strategies.SPECS[key]["name"]
        return [(1 if b == "bullish" else -1, name) for b in strategies.fires(ctx, key, i, source["params"])]
    if kind == "signal":
        if i < WARMUP:
            return []
        if dets is None:
            dets = []
            for _, found in scan.scan_range(ctx, i, i):
                dets = found
        leg = combos.leg(None if source["family"] == "Any" else source["family"], None if source["bias"] == "any" else source["bias"],
                         (source["word"],) if source["word"] else ())
        return [(bt._side_of(d["bias"]), d["name"]) for d in dets if combos.leg_ok(leg, (d["family"], d["name"], d["bias"]))]
    rule = next((r for r in rules.mine(uid) if r["id"] == source.get("id")), None)
    if rule is None or i < WARMUP:
        return []
    legs, side = rules.to_legs(rule["parts"]), bt.rule_side(rule["parts"])
    if combos.fires(legs, lambda k: [(f, nm, b) for f, nm, b in scan.signals_at(ctx, i, k)], rule["window"]):
        return [(side, rule["name"])]
    return []


# ---------------------------------------------------------------- opening and closing (the database part)
def _event(kind, slot, t, **more):
    o = slot["opts"]
    ev = {"kind": kind, "uid": slot["user_id"], "slot_id": slot["id"], "slot": slot["slot"], "name": slot["name"] or f"Slot {slot['slot']}",
          "symbol": slot["symbol"], "tf": slot["tf"], "balance": slot["balance"], "margin": o["margin"], "lev": o["lev"],
          "send": bool(o["alert_open"]) if kind == "open" else bool(o["alert_close"]) if kind == "close" else True}
    if t:
        ev.update(trade_id=t["id"], side=t["side"], label=t["label"], entry=t["entry"], margin=t["margin"], lev=t["lev"],
                  stop=t["stop"], tp=t["tp"], liq=t["liq"], trail=t["trail"])
    ev.update(more)
    return ev


def _open(slot, side, label, price, atr, close_t, now):
    """Open a trade for the slot at `price`. Returns the event, or None when it cannot be (no ATR yet)."""
    o = slot["opts"]
    if config.is_spot(slot["symbol"]):                  # a SPOT pair: no leverage, and a spot buyer cannot go short
        if side < 0:
            return None
        o = dict(o, lev=1)
    entry = price * (1 + side * o["slip_pct"] / 100)
    try:
        stop, tp, d_tr, trail, liq = levels(o, side, entry, atr)
    except ValueError:
        return None
    qty = o["margin"] * o["lev"] / entry

    def go(ses):
        row = MockTrade(slot_id=slot["id"], symbol=slot["symbol"], tf=slot["tf"], side=side, label=label, status="open", t_in=now,
                        entry_close_t=int(close_t), entry=entry, margin=o["margin"], lev=int(o["lev"]), qty=qty, stop=stop, tp=tp,
                        trail_dist=d_tr, trail=trail, best=entry, liq=liq, bars=0, hold=int(o["hold"]), opp=1 if o["opposite"] else 0,
                        slip=o["slip_pct"], fee_pct=o["fee_pct"], fee=0.0)
        ses.add(row)
        ses.flush()
        return row.id
    tid = users._run(go)
    t = _open_of(slot["id"])
    assert t and t["id"] == tid
    return _event("open", slot, t)


def _close(slot, t, reason, px, now):
    """Close the open trade t at px: the result goes into the balance. Returns the event."""
    pnl, fees = calc_pnl(t, px)
    if reason == "liquidated":
        pnl = -t["margin"]

    def go(ses):
        bal = ses.scalar(sa.select(MockSlot.balance).where(MockSlot.id == slot["id"])) + pnl
        ses.execute(sa.update(MockTrade).where(MockTrade.id == t["id"]).values(
            status="closed", t_out=now, exit=px, reason=reason, pnl=pnl, fee=fees, balance_after=bal))
        ses.execute(sa.update(MockSlot).where(MockSlot.id == slot["id"]).values(balance=bal))
        keep = (sa.select(MockTrade.id).where(MockTrade.slot_id == slot["id"], MockTrade.status == "closed")
                .order_by(MockTrade.id.desc()).limit(config.MOCK_KEEP_TRADES))
        ses.execute(sa.delete(MockTrade).where(MockTrade.slot_id == slot["id"], MockTrade.status == "closed", MockTrade.id.not_in(keep)))
        return bal
    bal = users._run(go)
    slot = dict(slot, balance=bal)
    return _event("close", slot, dict(t, id=t["id"]), exit=px, pnl=pnl, pnl_pct=pnl / t["margin"] * 100, reason=reason, t_in=t["t_in"], t_out=now)


def _save_track(t):
    q = sa.update(MockTrade).where(MockTrade.id == t["id"]).values(best=t["best"], trail=t["trail"], bars=t["bars"])
    users._run(lambda ses: ses.execute(q))


def _pause(slot, why):
    users._run(lambda ses: ses.execute(sa.update(MockSlot).where(MockSlot.id == slot["id"]).values(active=0)))
    return _event("paused", dict(slot, active=False), None, why=why)


def _tell(events, sender=None):
    """Send the alerts of the events (each person's own choices decide). Never raises."""
    sent = 0
    for ev in events:
        if not ev.get("send"):
            continue
        try:
            u = users.get_user(ev["uid"])
            if u:
                (sender or notify.send_mock)(u, ev)
                sent += 1
        except Exception:      # noqa: BLE001 - an alert problem must never stop the trades
            pass
    return sent


# ---------------------------------------------------------------- the running of it
def tick(prices, now=None, sender=None):
    """Live prices came in ({symbol: price}): move every open trade on and close what was reached. Returns the events."""
    now = now if now is not None else time.time()
    set_prices(prices, now)
    events = []
    with _lock:
        for t in _all_open():
            p = (prices or {}).get(t["symbol"])
            if isinstance(p, bool) or not isinstance(p, (int, float)) or not math.isfinite(p) or p <= 0:
                continue
            slot = _slot_by_id(t["slot_id"])
            if slot is None:
                continue
            before = (t["best"], t["trail"])
            hit = check(t, p, p)
            if hit:
                reason, level = hit
                events.append(_close(slot, t, reason, exit_price(t, reason, level, seen=p), now))
            elif (t["best"], t["trail"]) != before:
                _save_track(t)
    _tell(events, sender)
    return events


def _entry_side(o, entries):
    for d, label in entries:
        sd = bt.trade_side(o["side"], d)
        if sd:
            return sd, label
    return 0, ""


def _apply(slot, entries, ctx, i, close_t, now):
    """One candle close for one slot (under the lock). Returns the events."""
    sid = slot["id"]
    cur = _slot_by_id(sid)
    if cur is None or cur["last_close"] >= close_t:
        return []
    users._run(lambda ses: ses.execute(sa.update(MockSlot).where(MockSlot.id == sid).values(last_close=int(close_t))))
    slot, o, step, ev = cur, cur["opts"], config.tf_ms(cur["tf"]), []
    t = _open_of(sid)
    price = price_of(slot["symbol"], now)
    market = price if price is not None else ctx.c[i]
    if t is not None and close_t - step >= t["entry_close_t"]:
        hit = check(t, ctx.h[i], ctx.l[i])             # the whole candle: a wick between two price readings
        if hit:
            reason, level = hit
            ev.append(_close(slot, t, reason, exit_price(t, reason, level), now))
            slot, t = dict(slot, balance=ev[-1]["balance"]), None
        else:
            t["bars"] += 1
            _save_track(t)
    side, label = _entry_side(o, entries) if slot["active"] else (0, "")
    if t is not None and side and t["opp"] and side == -t["side"]:
        ev.append(_close(slot, t, "opposite", exit_price(t, "opposite", market), now))
        slot, t = dict(slot, balance=ev[-1]["balance"]), None
    elif t is not None and t["hold"] and t["bars"] >= t["hold"]:
        ev.append(_close(slot, t, "time", exit_price(t, "time", market), now))
        slot, t = dict(slot, balance=ev[-1]["balance"]), None
    if t is None and side:
        if slot["balance"] < o["margin"]:
            ev.append(_pause(slot, "money"))
        else:
            e = _open(slot, side, label, market, ctx.atr[i], close_t, now)
            if e:
                ev.append(e)
    return ev


def on_close(symbol, tf, close_t, now=None, sender=None, candles=None):
    """A candle of (symbol, tf) closed: close what its high / low reached, count the candle, and open a trade where the source gives an entry.
    Returns the events. Called by the runner after each analysis."""
    now = now if now is not None else time.time()
    q = sa.select(*_scols()).where(MockSlot.symbol == symbol, MockSlot.tf == tf).order_by(MockSlot.id)
    rows = users._run(lambda ses: ses.execute(q).all())
    if not rows:
        return []
    slots = [_slot(r) for r in rows]
    cd = candles if candles is not None else data.load(symbol, tf, last_n=LIVE_CANDLES)
    if len(cd) == 0 or int(cd.t[-1]) != close_t - config.tf_ms(tf):
        return []
    ctx = Ctx(cd, tf)
    i = ctx.n - 1
    dets, found_dets, people, work = None, False, {}, []
    for s in slots:                                   # the heavy part (finding the entries) is done before the lock
        entries = []
        if s["active"]:
            u = people.get(s["user_id"]) or people.setdefault(s["user_id"], users.get_user(s["user_id"]))
            if u and allowed(u) and s["symbol"] in u["pairs"] and s["tf"] in u["tfs"]:
                try:
                    if s["source"]["kind"] == "signal" and not found_dets:
                        dets, found_dets = [], True
                        for _, found in scan.scan_range(ctx, i, i):
                            dets = found
                    entries = entry_now(s["user_id"], s["source"], ctx, i, dets)
                except Exception:      # noqa: BLE001 - one source's problem must not stop the others
                    entries = []
        work.append((s, entries))
    events = []
    with _lock:
        for s, entries in work:
            events += _apply(s, entries, ctx, i, close_t, now)
    _tell(events, sender)
    return events


def close_now(u, slot, now=None, sender=None):
    """The person closes the open trade of a slot at the live price. Raises ValueError."""
    now = now if now is not None else time.time()
    with _lock:
        s = _slot_no(u["id"], _whole(slot, "slot"))
        t = _open_of(s["id"]) if s else None
        if t is None:
            raise ValueError("there is no open trade")
        p = price_of(t["symbol"], now)
        if p is None:
            raise ValueError("no live price yet: try again in a few seconds")
        ev = _close(s, t, "manual", exit_price(t, "manual", p), now)
    _tell([ev], sender)
    return state(u)


# ---------------------------------------------------------------- the results
def stats(slot, trades):
    """The numbers of a slot from its closed trades (newest first)."""
    tr = list(reversed(trades))
    n = len(tr)
    wins = [t for t in tr if t["pnl"] > 0]
    losses = [t for t in tr if t["pnl"] < 0]
    gp, gl = sum(t["pnl"] for t in wins), -sum(t["pnl"] for t in losses)
    peak = eq = slot["start_balance"]
    dd = 0.0
    for t in tr:
        eq += t["pnl"]
        peak = max(peak, eq)
        dd = max(dd, (peak - eq) / peak * 100 if peak > 0 else 0.0)
    reasons = {}
    for t in tr:
        reasons[t["reason"]] = reasons.get(t["reason"], 0) + 1
    return {"trades": n, "wins": len(wins), "losses": len(losses), "win_rate": round(len(wins) / n * 100, 2) if n else None,
            "pnl": round(slot["balance"] - slot["start_balance"], 4), "return_pct": round((slot["balance"] - slot["start_balance"]) / slot["start_balance"] * 100, 4),
            "avg": round(sum(t["pnl"] for t in tr) / n, 4) if n else None, "best": round(max(t["pnl"] for t in tr), 4) if n else None,
            "worst": round(min(t["pnl"] for t in tr), 4) if n else None, "profit_factor": round(gp / gl, 4) if gl > 0 else None,
            "max_dd_pct": round(dd, 4), "longs": sum(1 for t in tr if t["side"] > 0), "shorts": sum(1 for t in tr if t["side"] < 0), "reasons": reasons}


def _r(v, nd=6):
    return None if v is None else round(float(v), nd)


def _trade_out(t, price=None):
    out = {"id": t["id"], "side": t["side"], "label": t["label"], "symbol": t["symbol"], "tf": t["tf"], "t_in": t["t_in"], "entry": _r(t["entry"]),
           "margin": _r(t["margin"]), "lev": t["lev"], "stop": _r(t["stop"]), "tp": _r(t["tp"]), "trail": _r(t["trail"]), "liq": _r(t["liq"]), "bars": t["bars"],
           "status": t["status"]}
    if t["status"] == "closed":
        out.update(t_out=t["t_out"], exit=_r(t["exit"]), reason=t["reason"], pnl=_r(t["pnl"], 4), pnl_pct=_r(t["pnl"] / t["margin"] * 100, 4),
                   fee=_r(t["fee"], 4), balance_after=_r(t["balance_after"], 4))
    else:
        out.update(price=_r(price))
        if price is not None:
            pnl, _ = calc_pnl(t, price)
            out.update(pnl=_r(pnl, 4), pnl_pct=_r(pnl / t["margin"] * 100, 4))
    return out


def _slot_out(u, s, with_trades=True):
    t = _open_of(s["id"])
    closed = _closed_of(s["id"])
    out = {"id": s["id"], "slot": s["slot"], "name": s["name"], "symbol": s["symbol"], "tf": s["tf"], "source": s["source"],
           "source_text": source_text(s["user_id"], s["source"]), "tailored": tailored(s["source"]), "opts": s["opts"],
           "start_balance": _r(s["start_balance"], 4), "balance": _r(s["balance"], 4), "active": s["active"], "share": s["share"],
           "show_results": s["show_results"], "copied_from": s["copied_from"], "since": s["since"],
           "on_list": bool(u and s["symbol"] in u["pairs"] and s["tf"] in u["tfs"]), "stats": stats(s, closed),
           "open": _trade_out(t, price_of(t["symbol"])) if t else None}
    if with_trades:
        out["trades"] = [_trade_out(x) for x in closed[:SHOW_TRADES]]
    return out


def state(u):
    """What the Mock Trade screen shows for one person."""
    return {"max": slots_max(u), "slots": [_slot_out(u, s) for s in slots_of(u["id"])], "mmr_pct": config.MOCK_MMR_PCT, "accepted": accepted(u) if allowed(u) else False}


def catalog(u):
    """The choices of the form: sources, own pairs and timeframes, every option with its limits and default."""
    ok = strategies.allowed(u)
    return {"families": rules.families(), "bias": list(rules.BIAS), "word_max": rules.MAX_WORD,
            "strategies": strategies.catalog(strategies.available(u)) if ok else [], "rules": [{"id": r["id"], "name": r["name"]} for r in rules.mine(u["id"])],
            "own_pairs": list(u["pairs"]), "own_tfs": list(u["tfs"]), "sides": list(bt.SIDES), "sl_modes": list(bt.SL_MODES),
            "tp_modes": list(bt.TP_MODES), "tr_modes": list(bt.TR_MODES), "tp_r_max": bt.TP_R_MAX, "atr_max": bt.ATR_MAX,
            "defaults": dict(DEFAULTS), "bounds": {**{k: list(v) for k, v in BOUNDS.items()}, "margin": list(MARGIN_BOUNDS), "lev": list(LEV_BOUNDS),
                                                    "hold": [0, HOLD_MAX], "balance": list(BALANCE_BOUNDS)},
            "default_balance": DEFAULT_BALANCE, "max": slots_max(u), "mmr_pct": config.MOCK_MMR_PCT, "name_max": MAX_NAME, "reasons": list(REASONS)}


# ---------------------------------------------------------------- making, changing, removing a slot
def _check_pair(u, symbol, tf):
    if not (isinstance(symbol, str) and isinstance(tf, str) and symbol in u["pairs"] and tf in u["tfs"]):
        raise ValueError("pick one of your own pairs and timeframes")


def _check_share(share, shw, source):
    if share and source["kind"] == "rule":
        raise ValueError("a set-up built on one of your own rules cannot be shared")
    if shw and not share:
        raise ValueError("to show the results, share the set-up first")


def create(u, slot, name, symbol, tf, source, opts, balance, copied_from=None):
    """A new slot. Raises ValueError."""
    if not allowed(u):
        raise ValueError("mock trade is not in your plan")
    _need_terms(u)
    slot = _whole(slot, "slot")
    if not 1 <= slot <= slots_max(u):
        raise ValueError(f"slot: 1 to {slots_max(u)}")
    name, o, bal = clean_name(name), clean_opts(opts), clean_balance(DEFAULT_BALANCE if balance is None else balance)
    _check_pair(u, symbol, tf)
    src = bt.clean_source(u, source)
    if o["margin"] > bal:
        raise ValueError("the margin is more than the start balance")
    now = time.time()

    def go(ses):
        if ses.scalar(sa.select(MockSlot.id).where(MockSlot.user_id == u["id"], MockSlot.slot == slot)) is not None:
            raise ValueError("that slot is already used")
        ses.add(MockSlot(user_id=u["id"], slot=slot, name=name, symbol=symbol, tf=tf, source=json.dumps(src), opts=json.dumps(o),
                         start_balance=bal, balance=bal, active=1, share=0, show_results=0, copied_from=copied_from, last_close=0,
                         created=now, since=now))
    with _lock:
        users._run(go)
    return state(u)


def update(u, slot, f):
    """Change a slot: any of name, symbol, tf, source, opts (only what is given), active, share, show_results. Raises ValueError."""
    if not isinstance(f, dict):
        raise ValueError("the change is not right")
    known = ("name", "symbol", "tf", "source", "opts", "active", "share", "show_results")
    if any(k not in known for k in f):
        raise ValueError("a field is not known")
    with _lock:
        s = _slot_no(u["id"], _whole(slot, "slot"))
        if s is None:
            raise ValueError("no such slot")
        if not allowed(u) and (any(k in f for k in ("symbol", "tf", "source", "opts", "share", "show_results")) or f.get("active") is True):
            raise ValueError("mock trade is not in your plan")
        if f.get("share") is True:
            _need_terms(u)
        name = clean_name(f["name"]) if "name" in f else s["name"]
        symbol, tf = f.get("symbol", s["symbol"]), f.get("tf", s["tf"])
        src = bt.clean_source(u, f["source"]) if "source" in f else s["source"]
        if "opts" in f and not isinstance(f["opts"], dict):
            raise ValueError("options are not right")
        o = clean_opts({**s["opts"], **f["opts"]}) if "opts" in f else s["opts"]
        active = bt._flag(f["active"], "active") if "active" in f else s["active"]
        share = bt._flag(f["share"], "share") if "share" in f else s["share"]
        shw = bt._flag(f["show_results"], "show results") if "show_results" in f else s["show_results"]
        if "share" in f and not share:
            shw = False if "show_results" not in f else shw
        if (symbol, tf) != (s["symbol"], s["tf"]) or "source" in f:
            _check_pair(u, symbol, tf)
            if _open_of(s["id"]):
                raise ValueError("close the open trade first")
        _check_share(share, shw, src)
        if o["margin"] > s["start_balance"]:
            raise ValueError("the margin is more than the start balance")
        q = sa.update(MockSlot).where(MockSlot.id == s["id"]).values(
            name=name, symbol=symbol, tf=tf, source=json.dumps(src), opts=json.dumps(o),
            active=1 if active else 0, share=1 if share else 0, show_results=1 if shw else 0)
        users._run(lambda ses: ses.execute(q))
    return state(u)


def reset(u, slot, balance=None):
    """Clear the trades and start the balance again (the open trade, if any, is thrown away: it is pretend)."""
    with _lock:
        s = _slot_no(u["id"], _whole(slot, "slot"))
        if s is None:
            raise ValueError("no such slot")
        bal = s["start_balance"] if balance is None else clean_balance(balance)
        if s["opts"]["margin"] > bal:
            raise ValueError("the margin is more than the start balance")
        now = time.time()

        def go(ses):
            ses.execute(sa.delete(MockTrade).where(MockTrade.slot_id == s["id"]))
            ses.execute(sa.update(MockSlot).where(MockSlot.id == s["id"]).values(start_balance=bal, balance=bal, since=now, active=1))
        users._run(go)
    return state(u)


def delete(u, slot):
    with _lock:
        s = _slot_no(u["id"], _whole(slot, "slot"))
        if s is None:
            raise ValueError("no such slot")
        users._run(lambda ses: ses.execute(sa.delete(MockSlot).where(MockSlot.id == s["id"])))
    return state(u)


# ---------------------------------------------------------------- sharing and copying
def alias(uid):
    return f"Trader {(uid * 7919 + 1234) % 10000:04d}"


def shared_list(u):
    """The set-ups people shared (and, for those who chose to, their results). Needs a plan with Mock Trade."""
    if not allowed(u):
        raise ValueError("mock trade is not in your plan")
    _need_terms(u)
    q = sa.select(*_scols()).where(MockSlot.share == 1).order_by(MockSlot.id.desc()).limit(SHARED_SHOW)
    rows = users._run(lambda ses: ses.execute(q).all())
    out = []
    for s in (_slot(r) for r in rows):
        copies = _copies(s["id"])
        item = {"id": s["id"], "mine": s["user_id"] == u["id"], "trader": alias(s["user_id"]), "name": s["name"], "symbol": s["symbol"], "tf": s["tf"],
                "source": s["source"], "source_text": source_text(s["user_id"], s["source"]), "tailored": tailored(s["source"]),
                "opts": {k: v for k, v in s["opts"].items() if not k.startswith("alert_")}, "start_balance": _r(s["start_balance"], 4),
                "copies": copies, "since": s["since"], "results": None}
        if s["show_results"]:
            closed = _closed_of(s["id"])
            item["results"] = {"stats": stats(s, closed), "balance": _r(s["balance"], 4), "open": _open_of(s["id"]) is not None,
                               "trades": [_trade_out(x) for x in closed[:SHOW_RESULT_TRADES]]}
        out.append(item)
    return out


def copy_shared(u, shared_id, slot, name=None):
    """Copy a shared set-up into one of the person's free slots (settings, money and all: the person can change them after). Raises ValueError."""
    if not allowed(u):
        raise ValueError("mock trade is not in your plan")
    _need_terms(u)
    src_slot = _slot_by_id(shared_id) if isinstance(shared_id, int) and not isinstance(shared_id, bool) else None
    if src_slot is None or not src_slot["share"]:
        raise ValueError("that set-up is not shared")
    if src_slot["source"]["kind"] == "rule":
        raise ValueError("that set-up cannot be copied")
    if not (src_slot["symbol"] in u["pairs"] and src_slot["tf"] in u["tfs"]):
        raise ValueError(f"add {src_slot['symbol']} {src_slot['tf']} to your pairs and timeframes first")
    opts = {k: v for k, v in src_slot["opts"].items()}
    return create(u, slot, name if name is not None else src_slot["name"], src_slot["symbol"], src_slot["tf"], src_slot["source"], opts,
                  src_slot["start_balance"], copied_from=src_slot["id"])


# ---------------------------------------------------------------- the admin view
def admin_overview(now=None):
    """Every slot of every person with the results (for the admin only)."""
    q = (sa.select(*_scols(), User.email, User.plan).join(User, User.id == MockSlot.user_id).order_by(User.email, MockSlot.slot))
    rows = users._run(lambda ses: ses.execute(q).all())
    out, n_cols = [], len(_SLOT_COLS.split(","))
    for r in rows:
        s = _slot(tuple(r)[:n_cols])
        owner = users.get_user(s["user_id"])
        item = _slot_out(owner, s, with_trades=False)
        item.update(email=r[n_cols], plan=r[n_cols + 1], trader=alias(s["user_id"]), user_id=s["user_id"], blocked=users.is_blocked(s["user_id"]), is_admin=is_admin(owner),
                    copies=_copies(s["id"]),
                    recent=[_trade_out(x) for x in _closed_of(s["id"], SHOW_RESULT_TRADES)])
        out.append(item)
    return {"slots": out, "people": len({s["email"] for s in out}), "active": sum(1 for s in out if s["active"]),
            "open_trades": sum(1 for s in out if s["open"]), "shared": sum(1 for s in out if s["share"])}


def admin_unshare(slot_id):
    """The admin stops a set-up being shared (nobody can see or copy it any more). Copies that were already made stay with their owners."""
    s = _slot_by_id(slot_id) if isinstance(slot_id, int) and not isinstance(slot_id, bool) else None
    if s is None:
        raise ValueError("no such set-up")
    with _lock:
        users._run(lambda ses: ses.execute(sa.update(MockSlot).where(MockSlot.id == slot_id).values(share=0, show_results=0)))
    return {"ok": True}


def admin_block(admin_u, user_id, flag):
    """The admin blocks (or unblocks) a person: they are logged out everywhere, cannot log in, their slots stop taking new trades and
    nothing of theirs is shown to others. The admin cannot block themselves or another admin."""
    if not (isinstance(user_id, int) and not isinstance(user_id, bool)):
        raise ValueError("no such person")
    target = users.get_user(user_id)
    if target is None:
        raise ValueError("no such person")
    if target["id"] == admin_u["id"] or is_admin(target):
        raise ValueError("you cannot block an admin")
    flag = bool(flag)
    users.set_blocked(user_id, flag)
    if flag:
        with _lock:
            users._run(lambda ses: ses.execute(sa.update(MockSlot).where(MockSlot.user_id == user_id).values(active=0, share=0, show_results=0)))
    return {"ok": True, "blocked": flag}

