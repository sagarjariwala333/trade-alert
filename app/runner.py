"""Candle-close runner. On every candle close of every pair + timeframe that at least one person watches:
read the chart, find the patterns that just completed, write one analysis, and tell the people who watch it."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

from sqlalchemy import select

from . import affiliate, billing, combos, config, data, econ, email_alerts, live, liquidations, market, market_tools, mock_trade, notify, news, plans, scan, stats, strategies, users, whales
from . import db
from .engine import Ctx
from .models import Analysis, Processed

SGT = timezone(timedelta(hours=8))
LIVE_CANDLES = 1500          # candles read at each close


_dblock = threading.Lock()


def label(ms):
    return datetime.fromtimestamp(ms / 1000, tz=SGT).strftime("%Y-%m-%d %H:%M SGT")


def save_analysis(symbol, tf, close_t, payload):
    def go(ses):
        db.upsert(ses, Analysis, {"symbol": symbol, "tf": tf, "close_t": int(close_t), "created": int(time.time()),
                                  "payload": json.dumps(payload)})
        db.upsert(ses, Processed, {"symbol": symbol, "tf": tf, "close_t": int(close_t)})
    with _dblock:
        db.run(go)


def last_processed(symbol, tf):
    with _dblock:
        return db.run(lambda s: s.scalar(select(Processed.close_t).where(Processed.symbol == symbol, Processed.tf == tf)))


def latest(symbol, tf):
    q = select(Analysis.payload).where(Analysis.symbol == symbol, Analysis.tf == tf).order_by(Analysis.close_t.desc()).limit(1)
    with _dblock:
        r = db.run(lambda s: s.scalar(q))
    return json.loads(r) if r is not None else None


def get_analysis(symbol, tf, close_t):
    q = select(Analysis.payload).where(Analysis.symbol == symbol, Analysis.tf == tf, Analysis.close_t == int(close_t))
    with _dblock:
        r = db.run(lambda s: s.scalar(q))
    return json.loads(r) if r is not None else None


def history(limit=100, symbol=None):
    if symbol:
        q = select(Analysis.payload).where(Analysis.symbol == symbol).order_by(Analysis.close_t.desc(), Analysis.tf).limit(limit)
    else:
        q = select(Analysis.payload).order_by(Analysis.created.desc(), Analysis.close_t.desc(), Analysis.symbol, Analysis.tf).limit(limit)
    with _dblock:
        rows = db.run(lambda s: s.scalars(q).all())
    return [json.loads(r) for r in rows]


def analyse(symbol, tf, close_t):
    """Build the analysis for the candle that closed at close_t (ms). Pure of scheduling."""
    step = config.tf_ms(tf)
    candles = data.load(symbol, tf, last_n=LIVE_CANDLES)
    base = {"symbol": symbol, "tf": tf, "close_t": close_t, "close_label": label(close_t),
            "next_close_label": label(close_t + step)}
    if len(candles) == 0 or int(candles.t[-1]) != close_t - step:
        base.update(status="error", message="candle data for this close is not available yet", patterns=[])
        return base
    ctx = Ctx(candles, tf)
    i = ctx.n - 1
    dets = []
    for _, d in scan.scan_range(ctx, i, i):
        dets = d
    base.update(price=ctx.c[i], atr=round(ctx.atr[i], 4) if ctx.atr[i] == ctx.atr[i] else None,
                candles_read=ctx.n)
    # the signals of the last candles, for people's own rules. Taken out again before the analysis is saved or shown (process).
    base["recent"] = [[list(s) for s in scan.signals_at(ctx, i, k)] for k in range(combos.RECENT + 1)]
    # the Common Strategies that fired on this close, for the people who switched them on. Taken out again in process, like "recent".
    try:
        base["strategies"] = [list(f) for f in strategies.at_for(ctx, i, want)] if (want := strategies.wanted(symbol, tf)) else []
    except Exception:      # noqa: BLE001 - a strategy problem must never stop the analysis
        base["strategies"] = []
    if not dets:
        base.update(status="no_pattern", patterns=[])
        return base
    pats = []
    for d in dets:
        item = dict(d)
        item["past"] = stats.past_probabilities(symbol, tf, d["name"])
        pats.append(item)
    base.update(status="ok", patterns=pats)
    return base


class Runner:
    def __init__(self, session=None, notifier=None):
        self.session = session
        self.notifier = notifier or notify.dispatch      # called with each finished analysis
        self.status = {}                    # (symbol, tf) -> dict(state, msg)
        self.stop_flag = threading.Event()
        self.pool = ThreadPoolExecutor(max_workers=8)
        self.inflight = set()
        self.lock = threading.Lock()
        self.thread = None
        self.now_ms = lambda: int(time.time() * 1000)     # replaceable clock (tests)
        self.retries = 8
        self.retry_sleep = 5
        self.snooze_every = 10.0                  # seconds between looks for alerts to send again
        self._snooze_at = 0.0
        self._mail_at = 0.0
        self._mock_at = 0.0
        self._live_at = 0.0
        self._fut_at = 0.0
        self._mkt_at = 0.0
        self._mkt_sync_at = 0.0
        self._mkt_busy = False
        self._mkt_seeded = False
        self._whale_at = 0.0
        self._news_at = 0.0
        self._cal_at = 0.0
        self._bill_at = 0.0
        self._cal_fetch_at = 0.0
        self._chain_at = 0.0
        self._chain_since = None
        self._agg_last = {}                       # pair -> id of the last trade seen
        self.liq = None                           # (thread, stop event) of the liquidation stream, if on

    # ---- history download + first scan (background) ----
    def bootstrap(self, symbol, tf):
        key = (symbol, tf)
        with self.lock:
            st = self.status.get(key, {}).get("state")
            if st in ("loading", "ready"):
                return
            self.status[key] = {"state": "loading", "msg": "downloading candles"}
        try:
            data.sync(symbol, tf, session=self.session, now_ms=self.now_ms())
            self.status[key] = {"state": "loading", "msg": "counting past patterns"}

            def prog(done, total):
                self.status[key] = {"state": "loading", "msg": f"counting past patterns {done}/{total}"}
            stats.update(symbol, tf, progress=prog)
            n = stats.candle_count(symbol, tf)
            self.status[key] = {"state": "ready", "msg": f"{n} candles", "candles": n,
                                "few": data.is_few(tf, n)}
        except Exception as e:      # noqa: BLE001 - shown on the dashboard
            self.status[key] = {"state": "error", "msg": str(e)[:200]}

    def bootstrap_all(self):
        for s, tf in sorted(users.active_combos()):
            self.pool.submit(self.bootstrap, s, tf)

    # ---- one close ----
    def _error_payload(self, symbol, tf, close_t, msg):
        step = config.tf_ms(tf)
        return {"symbol": symbol, "tf": tf, "close_t": close_t, "close_label": label(close_t),
                "next_close_label": label(close_t + step), "status": "error",
                "message": msg, "patterns": []}

    def process(self, symbol, tf, close_t):
        step = config.tf_ms(tf)
        err, ready = "candle data for this close did not arrive", False
        for attempt in range(self.retries):
            try:
                data.sync(symbol, tf, session=self.session, now_ms=self.now_ms())
                c = data.load(symbol, tf, last_n=3)
                if len(c) and int(c.t[-1]) == close_t - step:
                    ready = True
                    break
                err = "candle data for this close did not arrive"
            except Exception as e:  # noqa: BLE001
                err = str(e)[:200]
            if attempt < self.retries - 1:
                time.sleep(self.retry_sleep)
        if ready:
            try:
                stats.update(symbol, tf)              # count candles that now have their outcome
                payload = analyse(symbol, tf, close_t)
            except Exception as e:  # noqa: BLE001
                payload = self._error_payload(symbol, tf, close_t, str(e)[:200])
        else:
            payload = self._error_payload(symbol, tf, close_t, err)
        recent = payload.pop("recent", None)
        fired = payload.pop("strategies", None)
        save_analysis(symbol, tf, close_t, payload)
        if fired:
            try:
                notify.strategies_dispatch(fired, symbol, tf, close_t)
            except Exception:      # noqa: BLE001 - a strategy problem must never lose the analysis or the normal alert
                pass
        if recent:
            try:
                notify.rules_dispatch(recent, symbol, tf, close_t)
            except Exception:      # noqa: BLE001 - a rule problem must never lose the analysis or the normal alert
                pass
        try:
            mock_trade.on_close(symbol, tf, close_t)
        except Exception:      # noqa: BLE001 - a Mock Trade problem must never lose the analysis or the normal alert
            pass
        if payload.get("status") == "ok" and payload.get("patterns"):
            try:
                self.notifier(payload)
            except Exception:      # noqa: BLE001 - an alert problem must never lose the analysis
                pass
        return payload

    def _run(self, symbol, tf, close_t):
        key = (symbol, tf)
        try:
            self.process(symbol, tf, close_t)
        finally:
            with self.lock:
                self.inflight.discard(key)

    def tick(self, now_ms=None):
        """Start work for every (pair, timeframe) whose candle has just closed."""
        now_ms = now_ms or self.now_ms()
        for symbol, tf in sorted(users.active_combos()):
            step = config.tf_ms(tf)
            close_t = (now_ms // step) * step            # the boundary that just passed
            key = (symbol, tf)
            if now_ms < close_t + config.CLOSE_DELAY_SECONDS * 1000:
                continue
            done = last_processed(symbol, tf)
            if done is None:
                # first time anybody watches this one: do not backfill old closes, begin with the next one
                save_analysis(symbol, tf, close_t, {
                    "symbol": symbol, "tf": tf, "close_t": close_t, "close_label": label(close_t),
                    "next_close_label": label(close_t + step), "status": "started",
                    "message": "started, the first analysis comes at the next candle close", "patterns": []})
                continue
            if done >= close_t:
                continue
            if self.status.get(key, {}).get("state") != "ready":
                continue                                   # history not loaded yet
            with self.lock:
                if key in self.inflight:
                    continue
                self.inflight.add(key)
            self.pool.submit(self._run, symbol, tf, close_t)

    def _prices(self, with_spot):
        """The futures prices, plus the spot prices when somebody follows a spot pair that needs one. A spot feed that fails
        leaves the futures prices alone."""
        prices = dict(market.fetch_prices(self.session))
        if with_spot:
            try:
                prices.update(market.fetch_spot_prices(self.session))
            except Exception:       # noqa: BLE001
                pass
        return prices

    def live_tick(self, now=None):
        """Read the prices of the pairs somebody has a live alert on, and fire what was reached."""
        want = live.symbols_wanted()
        if not want:
            return []
        prices = self._prices(any(config.is_spot(s) for s in want))
        values = {s: {"price": p} for s, p in prices.items() if s in want}
        if liquidations.connected():
            for s in want:
                lg, sh = liquidations.totals(s, now)
                values.setdefault(s, {}).update(liq_long=lg, liq_short=sh)
        return live.step(values, now, sender=lambda u, a, v, ch: notify.send_live(u, a, v, ch))

    def mock_tick(self, now=None):
        """Read the live prices for the Mock Trade slots: move the open pretend trades on and close what was reached."""
        if not mock_trade.watching():
            return []
        return mock_trade.tick(self._prices(mock_trade.watching_spot()), now)

    def market_sync(self):
        """Download the candles of every coin on the catalog (Market tab). One at a time; never two runs at once."""
        try:
            market_tools.sync_all(self.session)
            if not self._mkt_seeded:
                self._mkt_seeded = True
                market_tools.seed_history()
        finally:
            self._mkt_busy = False

    def market_tick(self, now=None):
        """Read the 24h numbers of every coin on the catalog, keep them for the Market tab, and fire the market alerts that were reached."""
        now = now if now is not None else time.time()
        market_tools.record(market.fetch_ticker24(self.session), now)
        if not self._mkt_busy and now - self._mkt_sync_at >= config.MARKET_SYNC_SECONDS:
            self._mkt_sync_at, self._mkt_busy = now, True
            self.pool.submit(self.market_sync)
        return market_tools.step(now, sender=lambda u, ev: notify.send_market(u, ev))

    def futures_symbols(self):
        """Pairs whose futures numbers are read: the pairs of people who have the Futures tab, and any pair with a futures alert."""
        out = set(live.symbols_wanted(futures_only=True))
        for u in users.all_users():
            if plans.of(u).get("futures"):
                out |= set(u["pairs"])
        return {s for s in out if s in config.PAIR_CATALOG}

    def futures_tick(self, now=None):
        """Read the futures numbers of those pairs, keep them for the Futures tab, and fire the alerts that were reached."""
        now = now if now is not None else time.time()
        values = {}
        for sym in sorted(self.futures_symbols()):
            try:
                got = market.fetch_futures(sym, self.session)
            except Exception:       # noqa: BLE001 - one pair failing must not stop the others
                continue
            if got["values"]:
                market.futures_store(sym, got, now)
                values[sym] = dict(got["values"])
        for sym, v in values.items():
            ev = whales.top_cross(sym, v.get("top_trader_ratio"), now)
            if ev and whales.add_event(ev):
                notify.whale_dispatch(ev, now)
        return live.step(values, now, sender=lambda u, a, v, ch: notify.send_live(u, a, v, ch)) if values else []

    def news_tick(self, now=None):
        """Read the news outlets, keep new headlines, and tell the people who want them. The very first reading only fills
        the list (nobody is told about what was already there)."""
        now = now if now is not None else time.time()
        if not config.NEWS_ON:
            return []
        first = news.count() == 0
        items = []
        for name, url in config.NEWS_FEEDS:
            try:
                items += news.fetch_feed(name, url, self.session)
            except Exception:       # noqa: BLE001 - one outlet being down must not stop the others
                continue
        if config.CMC_API_KEY:
            try:
                items += news.fetch_cmc(self.session)
            except Exception:       # noqa: BLE001
                pass
        fresh = news.store_new(items, now)
        if first:
            return []
        notify.news_dispatch(fresh, now)
        return fresh

    def calendar_tick(self, now=None):
        """Read the weekly calendar now and then, and tell people about events that are about to start."""
        now = now if now is not None else time.time()
        if not config.CALENDAR_ON:
            return []
        if now - self._cal_fetch_at >= config.CALENDAR_FETCH_SECONDS:
            self._cal_fetch_at = now
            try:
                econ.store(econ.fetch(self.session), now)
            except Exception:       # noqa: BLE001 - the source being down must not stop the alerts for what we already have
                pass
        return notify.calendar_dispatch(now)

    def billing_tick(self, now=None):
        """Move people whose first free trial has ended back to the Free Pack."""
        n = billing.expire_trials(now)
        try:
            affiliate.expire_lapsed(now)           # a free referral period that ended, or a subscription that stopped
        except Exception:                          # noqa: BLE001 - never stop the other work for this
            pass
        return n

    def on_liquidation(self, ev):
        """A forced close arrived from the stream: if it is big it is a whale event."""
        if not config.WHALES_ON:
            return
        w = whales.parse_liq(ev)
        if w and whales.add_event(w):
            notify.whale_dispatch(w)

    def whale_tick(self, now=None):
        """Look for big trades on the pairs people follow, and big on-chain moves; tell the people who want them."""
        now = now if now is not None else time.time()
        if not config.WHALES_ON:
            return []
        new = []
        wanted = whales.symbols_for("trade")
        for s in [s for s in self._agg_last if s not in wanted]:
            del self._agg_last[s]                              # nobody follows it now: start fresh if they come back
        for sym in sorted(wanted):
            try:
                last = self._agg_last.get(sym)
                if last is None:
                    rows = market.fetch_agg_trades(sym, None, self.session)
                    if rows:
                        self._agg_last[sym] = int(rows[-1]["a"])           # this is "now": only later trades count
                    continue
                for _ in range(3):
                    rows = market.fetch_agg_trades(sym, last + 1, self.session)
                    for r in rows:
                        ev = whales.parse_agg_trade(sym, r)
                        if ev and ev["ts"] >= now - 300 and whales.add_event(ev):
                            new.append(ev)
                    if rows:
                        last = self._agg_last[sym] = int(rows[-1]["a"])
                    if len(rows) < 1000:
                        break
            except Exception:       # noqa: BLE001 - one pair failing must not stop the others
                continue
        if config.WHALE_ALERT_KEY and now - self._chain_at >= config.WHALE_CHAIN_SECONDS and whales.symbols_for("chain"):
            self._chain_at = now
            try:
                since = self._chain_since or now - 120
                txs = whales.fetch_chain(since, self.session)
                for tx in txs:
                    ev = whales.parse_chain(tx)
                    if ev and ev["ts"] >= now - 900 and whales.add_event(ev):
                        new.append(ev)
                stamps = [t["timestamp"] for t in txs if isinstance(t, dict) and isinstance(t.get("timestamp"), (int, float))]
                self._chain_since = max(stamps) if stamps else since
            except Exception:       # noqa: BLE001
                pass
        for ev in new:
            notify.whale_dispatch(ev, now)
        return new

    def loop(self):
        while not self.stop_flag.is_set():
            try:
                self.tick()
            except Exception:       # noqa: BLE001 - keep the loop alive
                pass
            try:
                if time.time() - self._live_at >= config.LIVE_POLL_SECONDS:
                    self._live_at = time.time()
                    self.live_tick()
            except Exception:       # noqa: BLE001
                pass
            try:
                if time.time() - self._mock_at >= config.MOCK_POLL_SECONDS:
                    self._mock_at = time.time()
                    self.mock_tick()
            except Exception:       # noqa: BLE001
                pass
            try:
                if time.time() - self._mkt_at >= config.MARKET_POLL_SECONDS:
                    self._mkt_at = time.time()
                    self.market_tick()
            except Exception:       # noqa: BLE001
                pass
            try:
                if time.time() - self._fut_at >= config.FUTURES_POLL_SECONDS:
                    self._fut_at = time.time()
                    self.futures_tick()
            except Exception:       # noqa: BLE001
                pass
            try:
                if time.time() - self._news_at >= config.NEWS_POLL_SECONDS:
                    self._news_at = time.time()
                    self.news_tick()
            except Exception:       # noqa: BLE001
                pass
            try:
                if time.time() - self._cal_at >= config.CALENDAR_CHECK_SECONDS:
                    self._cal_at = time.time()
                    self.calendar_tick()
            except Exception:       # noqa: BLE001
                pass
            try:
                if time.time() - self._bill_at >= 600:
                    self._bill_at = time.time()
                    self.billing_tick()
            except Exception:       # noqa: BLE001
                pass
            try:
                if time.time() - self._whale_at >= config.WHALE_POLL_SECONDS:
                    self._whale_at = time.time()
                    self.whale_tick()
            except Exception:       # noqa: BLE001
                pass
            try:
                if time.time() - self._mail_at >= 60:
                    self._mail_at = time.time()
                    email_alerts.summary_tick()
            except Exception:       # noqa: BLE001
                pass
            try:
                if time.time() - self._snooze_at >= self.snooze_every:
                    self._snooze_at = time.time()
                    notify.snooze_tick()
            except Exception:       # noqa: BLE001
                pass
            self.stop_flag.wait(1.0)

    def start(self):
        self.liq = liquidations.start(self.on_liquidation)
        self.bootstrap_all()
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_flag.set()
        if self.liq:
            self.liq[1].set()
