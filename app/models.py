"""Every table of the database, as SQLAlchemy models (SQLAlchemy 2.0 style).

One place describes the whole database. The same models run on SQLite (the default) and on PostgreSQL (set DATABASE_URL).
Time stamps in milliseconds and in seconds are BigInteger (PostgreSQL's plain INTEGER stops at 2,147,483,647);
REAL columns are Double (64 bit) so numbers read back exactly as they were saved.
"""
from sqlalchemy import BigInteger, Double, ForeignKey, Index, Integer, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _fk(target="users.id"):
    return ForeignKey(target, ondelete="CASCADE")


def _pk_auto():
    return mapped_column(Integer, primary_key=True, autoincrement=True)


def _text(default=None, nullable=False):
    return mapped_column(Text, nullable=nullable, server_default=default)


def _int(default=None, nullable=False, big=False):
    return mapped_column(BigInteger if big else Integer, nullable=nullable, server_default=default)


def _real(default=None, nullable=False):
    return mapped_column(Double, nullable=nullable, server_default=default)


# --------------------------------------------------------------------------------------------- people
class User(Base):
    __tablename__ = "users"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = _pk_auto()
    email: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    pw: Mapped[str] = _text()
    created: Mapped[int] = _int(big=True)
    pairs: Mapped[str] = _text()
    tfs: Mapped[str] = _text()
    push_on: Mapped[int] = _int("1")
    tg_on: Mapped[int] = _int("1")
    tg_chat: Mapped[str | None] = _text(nullable=True)
    accepted: Mapped[int] = _int("0")
    plan: Mapped[str] = _text("free")
    lang: Mapped[str] = _text("")
    sv: Mapped[int] = _int("0")           # session number: a new number logs the person out everywhere
    blocked: Mapped[int] = _int("0")      # set by the admin
    ref_id: Mapped[str] = _text("")       # the person's own ID (TA-XXXXXX), made once; used to refer friends


class Ack(Base):
    __tablename__ = "acks"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = _pk_auto()
    user_id: Mapped[int] = mapped_column(Integer, _fk(), nullable=False)
    at: Mapped[int] = _int(big=True)
    kind: Mapped[str] = _text()
    version: Mapped[str] = _text()
    hash: Mapped[str] = _text("")


class TermsText(Base):
    __tablename__ = "terms_text"
    hash: Mapped[str] = mapped_column(Text, primary_key=True)
    version: Mapped[str] = _text()
    at: Mapped[int] = _int(big=True)
    text: Mapped[str] = _text()


class PushSub(Base):
    __tablename__ = "push_subs"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = _pk_auto()
    user_id: Mapped[int] = mapped_column(Integer, _fk(), nullable=False)
    endpoint: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    p256dh: Mapped[str] = _text()
    auth: Mapped[str] = _text()
    created: Mapped[int] = _int(big=True)


class FcmToken(Base):
    __tablename__ = "fcm_tokens"
    token: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, _fk(), nullable=False)
    platform: Mapped[str] = _text()
    created: Mapped[int] = _int(big=True)


class TgLink(Base):
    __tablename__ = "tg_links"
    token: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, _fk(), nullable=False)
    created: Mapped[int] = _int(big=True)


class Kv(Base):
    __tablename__ = "kv"
    k: Mapped[str] = mapped_column(Text, primary_key=True)
    v: Mapped[str | None] = _text(nullable=True)


# --------------------------------------------------------------------------------------------- market data
class Candle(Base):
    __tablename__ = "candles"
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    tf: Mapped[str] = mapped_column(Text, primary_key=True)
    t: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    o: Mapped[float | None] = _real(nullable=True)
    h: Mapped[float | None] = _real(nullable=True)
    l: Mapped[float | None] = _real(nullable=True)
    c: Mapped[float | None] = _real(nullable=True)
    v: Mapped[float | None] = _real(nullable=True)


class ScanMeta(Base):
    __tablename__ = "scan_meta"
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    tf: Mapped[str] = mapped_column(Text, primary_key=True)
    scanned_t: Mapped[int | None] = _int(nullable=True, big=True)
    n_candles: Mapped[int | None] = _int(nullable=True, big=True)


class Event(Base):
    __tablename__ = "events"
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    tf: Mapped[str] = mapped_column(Text, primary_key=True)
    pattern: Mapped[str] = mapped_column(Text, primary_key=True)
    family: Mapped[str | None] = _text(nullable=True)
    t: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    outcome: Mapped[str | None] = _text(nullable=True)


class Sent(Base):
    __tablename__ = "sent"
    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    tf: Mapped[str] = mapped_column(Text, primary_key=True)
    close_t: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)


class Snooze(Base):
    __tablename__ = "snoozes"
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    tf: Mapped[str] = mapped_column(Text, primary_key=True)
    close_t: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    msg: Mapped[str] = _text()
    repeats: Mapped[int] = _int()
    next_at: Mapped[float] = _real()


class Reveal(Base):
    __tablename__ = "reveals"
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    tf: Mapped[str] = mapped_column(Text, primary_key=True)
    close_t: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    at: Mapped[int] = _int(big=True)


# --------------------------------------------------------------------------------------------- what people make
class UserSignal(Base):
    __tablename__ = "user_signals"
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    signal: Mapped[str] = mapped_column(Text, primary_key=True)
    since_ms: Mapped[int] = _int(big=True)


class UserAlert(Base):
    """One alert of a person: a signal (a signal type such as Divergence, or one single pattern) on one timeframe."""
    __tablename__ = "user_alerts"
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    kind: Mapped[str] = mapped_column(Text, primary_key=True)          # "family" or "pattern"
    name: Mapped[str] = mapped_column(Text, primary_key=True)
    tf: Mapped[str] = mapped_column(Text, primary_key=True)
    since_ms: Mapped[int] = _int(big=True)


class UserStrategy(Base):
    __tablename__ = "user_strategies"
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    key: Mapped[str] = mapped_column(Text, primary_key=True)


class UserStrategyParams(Base):
    __tablename__ = "user_strategy_params"
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    params: Mapped[str] = _text()


class StrategyHit(Base):
    __tablename__ = "strategy_hits"
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    tf: Mapped[str] = mapped_column(Text, primary_key=True)
    close_t: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    bias: Mapped[str] = _text()
    created: Mapped[float] = _real()


class UserRule(Base):
    __tablename__ = "user_rules"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = _pk_auto()
    user_id: Mapped[int] = mapped_column(Integer, _fk(), nullable=False)
    name: Mapped[str] = _text()
    parts: Mapped[str] = _text()
    window: Mapped[int] = _int()
    enabled: Mapped[int] = _int("1")
    created: Mapped[int] = _int(big=True)


class RuleHit(Base):
    __tablename__ = "rule_hits"
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    rule_id: Mapped[int] = mapped_column(Integer, _fk("user_rules.id"), primary_key=True, autoincrement=False)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    tf: Mapped[str] = mapped_column(Text, primary_key=True)
    close_t: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    detail: Mapped[str] = _text()
    created: Mapped[float] = _real()


class LiveAlert(Base):
    __tablename__ = "live_alerts"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = _pk_auto()
    user_id: Mapped[int] = mapped_column(Integer, _fk(), nullable=False)
    symbol: Mapped[str] = _text()
    metric: Mapped[str] = _text()
    op: Mapped[str] = _text()
    level: Mapped[float] = _real()
    window_min: Mapped[int] = _int("0")
    armed: Mapped[int] = _int("0")
    active: Mapped[int] = _int("1")
    created: Mapped[int] = _int(big=True)
    fired_at: Mapped[int | None] = _int(nullable=True, big=True)
    fired_value: Mapped[float | None] = _real(nullable=True)
    level2: Mapped[float | None] = _real(nullable=True)
    note: Mapped[str] = _text("")
    expires: Mapped[int] = _int("0", big=True)
    silent: Mapped[int] = _int("0")


class MarketAlert(Base):
    __tablename__ = "market_alerts"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = _pk_auto()
    user_id: Mapped[int] = mapped_column(Integer, _fk(), nullable=False)
    kind: Mapped[str] = _text()
    symbol: Mapped[str] = _text("")
    tf: Mapped[str] = _text("")
    params: Mapped[str] = _text()
    state: Mapped[str] = _text("{}")
    active: Mapped[int] = _int("1")
    created: Mapped[int] = _int(big=True)
    fired_at: Mapped[int | None] = _int(nullable=True, big=True)
    fired_value: Mapped[float | None] = _real(nullable=True)
    note: Mapped[str] = _text("")
    expires: Mapped[int] = _int("0", big=True)
    silent: Mapped[int] = _int("0")


class UserWatchlist(Base):
    __tablename__ = "user_watchlist"
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    added: Mapped[float] = _real("0")          # when it was starred: keeps the list in the order the person made it


class UserScreener(Base):
    __tablename__ = "user_screeners"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = _pk_auto()
    user_id: Mapped[int] = mapped_column(Integer, _fk(), nullable=False)
    name: Mapped[str] = _text()
    tf: Mapped[str] = _text()
    filters: Mapped[str] = _text()
    alert: Mapped[int] = _int("0")
    state: Mapped[str] = _text("")


class UserBacktest(Base):
    __tablename__ = "user_backtests"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = _pk_auto()
    user_id: Mapped[int] = mapped_column(Integer, _fk(), nullable=False)
    name: Mapped[str] = _text()
    setup: Mapped[str] = _text()
    created: Mapped[int] = _int(big=True)


class UserChartLayout(Base):
    __tablename__ = "user_chart_layouts"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = _pk_auto()
    user_id: Mapped[int] = mapped_column(Integer, _fk(), nullable=False)
    name: Mapped[str] = _text()
    symbol: Mapped[str] = _text()
    tf: Mapped[str] = _text()
    type: Mapped[str] = _text()
    ind: Mapped[str] = _text("[]")


class UserDrawing(Base):
    __tablename__ = "user_drawings"
    __table_args__ = (Index("user_drawings_u", "user_id", "symbol"), {"sqlite_autoincrement": True})
    id: Mapped[int] = _pk_auto()
    user_id: Mapped[int] = mapped_column(Integer, _fk(), nullable=False)
    symbol: Mapped[str] = _text()
    kind: Mapped[str] = _text()
    pts: Mapped[str] = _text()
    text: Mapped[str] = _text("")
    color: Mapped[str] = _text("blue")


# --------------------------------------------------------------------------------------------- Mock Trade
class MockAck(Base):
    __tablename__ = "mock_ack"
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    at: Mapped[float] = _real()
    version: Mapped[str] = _text()
    hash: Mapped[str] = _text("")


class MockSlot(Base):
    __tablename__ = "mock_slots"
    __table_args__ = (UniqueConstraint("user_id", "slot"), {"sqlite_autoincrement": True})
    id: Mapped[int] = _pk_auto()
    user_id: Mapped[int] = mapped_column(Integer, _fk(), nullable=False)
    slot: Mapped[int] = _int()
    name: Mapped[str] = _text("")
    symbol: Mapped[str] = _text()
    tf: Mapped[str] = _text()
    source: Mapped[str] = _text()
    opts: Mapped[str] = _text()
    start_balance: Mapped[float] = _real()
    balance: Mapped[float] = _real()
    active: Mapped[int] = _int("1")
    share: Mapped[int] = _int("0")
    show_results: Mapped[int] = _int("0")
    copied_from: Mapped[int | None] = _int(nullable=True)
    last_close: Mapped[int] = _int("0", big=True)
    created: Mapped[float] = _real()
    since: Mapped[float] = _real()


class MockTrade(Base):
    __tablename__ = "mock_trades"
    __table_args__ = (Index("mock_trades_slot", "slot_id", "status"), {"sqlite_autoincrement": True})
    id: Mapped[int] = _pk_auto()
    slot_id: Mapped[int] = mapped_column(Integer, _fk("mock_slots.id"), nullable=False)
    symbol: Mapped[str] = _text()
    tf: Mapped[str] = _text()
    side: Mapped[int] = _int()
    label: Mapped[str] = _text()
    status: Mapped[str] = _text()
    t_in: Mapped[float] = _real()
    entry_close_t: Mapped[int] = _int(big=True)
    entry: Mapped[float] = _real()
    margin: Mapped[float] = _real()
    lev: Mapped[int] = _int()
    qty: Mapped[float] = _real()
    stop: Mapped[float | None] = _real(nullable=True)
    tp: Mapped[float | None] = _real(nullable=True)
    trail_dist: Mapped[float | None] = _real(nullable=True)
    trail: Mapped[float | None] = _real(nullable=True)
    best: Mapped[float] = _real()
    liq: Mapped[float] = _real()
    bars: Mapped[int] = _int("0")
    hold: Mapped[int] = _int("0")
    opp: Mapped[int] = _int("0")
    slip: Mapped[float] = _real("0")
    fee_pct: Mapped[float] = _real("0")
    fee: Mapped[float] = _real("0")
    t_out: Mapped[float | None] = _real(nullable=True)
    exit: Mapped[float | None] = _real(nullable=True)
    reason: Mapped[str | None] = _text(nullable=True)
    pnl: Mapped[float | None] = _real(nullable=True)
    balance_after: Mapped[float | None] = _real(nullable=True)


# --------------------------------------------------------------------------------------------- email
class UserEmail(Base):
    __tablename__ = "user_email"
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    address: Mapped[str] = _text()
    confirmed: Mapped[int] = _int("0")
    enabled: Mapped[int] = _int("0")
    token: Mapped[str] = _text("")
    token_at: Mapped[float] = _real("0")
    unsub: Mapped[str] = _text()
    mode: Mapped[str] = _text("now")
    hour: Mapped[int] = _int("8")
    kinds: Mapped[str] = _text("[]")
    pairs: Mapped[str | None] = _text(nullable=True)
    tfs: Mapped[str | None] = _text(nullable=True)
    summary_day: Mapped[str] = _text("")
    created: Mapped[float] = _real()


class EmailBlock(Base):
    __tablename__ = "email_block"
    address: Mapped[str] = mapped_column(Text, primary_key=True)
    at: Mapped[float] = _real()


class EmailConf(Base):
    __tablename__ = "email_conf"
    address: Mapped[str] = mapped_column(Text, primary_key=True)
    at: Mapped[float] = _real()


class EmailDay(Base):
    __tablename__ = "email_day"
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    day: Mapped[str] = mapped_column(Text, primary_key=True)
    sent: Mapped[int] = _int("0")
    dropped: Mapped[int] = _int("0")
    noted: Mapped[int] = _int("0")


class EmailQueue(Base):
    __tablename__ = "email_queue"
    __table_args__ = (Index("email_queue_u", "user_id"), {"sqlite_autoincrement": True})
    id: Mapped[int] = _pk_auto()
    user_id: Mapped[int] = mapped_column(Integer, _fk(), nullable=False)
    kind: Mapped[str] = _text()
    title: Mapped[str] = _text()
    body: Mapped[str] = _text()
    url: Mapped[str] = _text()
    at: Mapped[float] = _real()


# --------------------------------------------------------------------------------------------- news, calendar, whales, money, ads, requests
class News(Base):
    __tablename__ = "news"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    source: Mapped[str] = _text()
    title: Mapped[str] = _text()
    link: Mapped[str] = _text()
    ts: Mapped[float] = _real()
    breaking: Mapped[int] = _int("0")
    created: Mapped[float] = _real()


class NewsPrefs(Base):
    __tablename__ = "news_prefs"
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    enabled: Mapped[int] = _int("0")
    breaking_only: Mapped[int] = _int("0")


class EconEvent(Base):
    __tablename__ = "econ_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    title: Mapped[str] = _text()
    country: Mapped[str] = _text()
    ts: Mapped[float] = _real()
    impact: Mapped[str] = _text()
    forecast: Mapped[str] = _text("")
    previous: Mapped[str] = _text("")


class EconPrefs(Base):
    __tablename__ = "econ_prefs"
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    enabled: Mapped[int] = _int("0")
    lead_min: Mapped[int] = _int()
    impact: Mapped[str] = _text()
    currency: Mapped[str] = _text()


class EconSent(Base):
    __tablename__ = "econ_sent"
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    event_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)


class WhalePrefs(Base):
    __tablename__ = "whale_prefs"
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    enabled: Mapped[int] = _int("0")
    min_usd: Mapped[int] = _int(big=True)
    kinds: Mapped[str] = _text()


class Billing(Base):
    __tablename__ = "billing"
    __table_args__ = (Index("billing_customer", "customer"), Index("billing_sub", "sub"))
    user_id: Mapped[int] = mapped_column(Integer, _fk(), primary_key=True, autoincrement=False)
    customer: Mapped[str] = _text("")
    sub: Mapped[str] = _text("")
    status: Mapped[str] = _text("")
    plan: Mapped[str] = _text("")
    period_end: Mapped[float | None] = _real(nullable=True)
    trial1_started: Mapped[float | None] = _real(nullable=True)
    trial2_used: Mapped[int] = _int("0")


class BillingEvent(Base):
    __tablename__ = "billing_events"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    created: Mapped[float] = _real()


class AdSession(Base):
    __tablename__ = "ad_sessions"
    token: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, _fk(), nullable=False)
    symbol: Mapped[str] = _text()
    tf: Mapped[str] = _text()
    close_t: Mapped[int] = _int(big=True)
    started: Mapped[float] = _real()
    used: Mapped[int] = _int("0")


class AdConfirmed(Base):
    __tablename__ = "ad_confirmed"
    token: Mapped[str] = mapped_column(Text, primary_key=True)
    transaction_id: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    created: Mapped[float] = _real()


class AdNative(Base):
    __tablename__ = "ad_native"
    token: Mapped[str] = mapped_column(Text, primary_key=True)


class Request(Base):
    __tablename__ = "requests"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = _pk_auto()
    user_id: Mapped[int] = mapped_column(Integer, _fk(), nullable=False)
    created: Mapped[int] = _int(big=True)
    text: Mapped[str] = _text()
    image: Mapped[str | None] = _text(nullable=True)
    link: Mapped[int] = _int("0")
    terms_version: Mapped[str] = _text()
    status: Mapped[str] = _text("new")


# --------------------------------------------------------------------------------------------- analyses, market candles, caches
class MarketCandle(Base):
    __tablename__ = "market_candles"
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    tf: Mapped[str] = mapped_column(Text, primary_key=True)
    t: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    o: Mapped[float | None] = _real(nullable=True)
    h: Mapped[float | None] = _real(nullable=True)
    l: Mapped[float | None] = _real(nullable=True)
    c: Mapped[float | None] = _real(nullable=True)
    v: Mapped[float | None] = _real(nullable=True)


class Analysis(Base):
    __tablename__ = "analyses"
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    tf: Mapped[str] = mapped_column(Text, primary_key=True)
    close_t: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    created: Mapped[int | None] = _int(nullable=True, big=True)
    payload: Mapped[str | None] = _text(nullable=True)


class Processed(Base):
    __tablename__ = "processed"
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    tf: Mapped[str] = mapped_column(Text, primary_key=True)
    close_t: Mapped[int | None] = _int(nullable=True, big=True)


class WebCache(Base):
    __tablename__ = "web_cache"
    k: Mapped[str] = mapped_column(Text, primary_key=True)
    ts: Mapped[int | None] = _int(nullable=True, big=True)
    payload: Mapped[str | None] = _text(nullable=True)


# --------------------------------------------------------------------------------------------- affiliate (people who refer friends)
# The records below carry no foreign key on purpose: a payment or a notice must stay as proof even if an account is later removed.
class AffMember(Base):
    """A person who joined the affiliate program. active = 1 while they are in; left_at is the time of the last leave."""
    __tablename__ = "aff_members"
    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    active: Mapped[int] = _int("1")
    since: Mapped[int] = _int("0", big=True)
    left_at: Mapped[int] = _int("0", big=True)
    granted_until: Mapped[int] = _int("0", big=True)    # chosen by the admin: free access until this time (0 = not chosen)
    via: Mapped[str] = _text("self")                    # "self" (joined on their own) or "admin" (chosen)


class AffEvent(Base):
    """Every join and leave, with the time (the proof if there is ever a question)."""
    __tablename__ = "aff_events"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = _pk_auto()
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    at: Mapped[int] = _int(big=True)
    kind: Mapped[str] = _text()                       # "join" or "leave"


class Referral(Base):
    """Who brought whom. One row per referred person, made at sign-up and never changed."""
    __tablename__ = "referrals"
    referred_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    referrer_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    at: Mapped[int] = _int(big=True)
    code: Mapped[str] = _text("")                     # the ID that was used
    signup_bp: Mapped[int | None] = mapped_column(Integer, nullable=True)      # new-sign-up share in hundredths of a percent, fixed on the sign-up day


class AffPayment(Base):
    """One payment of a referred person, as entered by the admin, and the bonus it earns."""
    __tablename__ = "aff_payments"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = _pk_auto()
    referred_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    referrer_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    at: Mapped[int] = _int(big=True)
    amount: Mapped[int] = _int("0", big=True)         # cents
    kind: Mapped[str] = _text()                       # "signup" (the first payment) or "ongoing"
    pct_bp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    commission: Mapped[int] = _int("0", big=True)     # cents
    status: Mapped[str] = _text("owed")               # owed, paid, none (no bonus), norate (no percentage was set yet)
    paid_at: Mapped[int] = _int("0", big=True)
    note: Mapped[str] = _text("")
    hold_until: Mapped[int] = _int("0", big=True)    # the bonus can be paid out only from this time (0 = no holding period)
    refund_of: Mapped[int] = _int("0")               # for a refund row: the number of the payment it takes back


class Notice(Base):
    """A short message shown to a person in the app until they dismiss it."""
    __tablename__ = "notices"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = _pk_auto()
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    at: Mapped[int] = _int(big=True)
    kind: Mapped[str] = _text()
    data: Mapped[str] = _text("{}")
    seen: Mapped[int] = _int("0")
