"""Trade Alert settings. Pattern defaults are the ones AskMe approved on 2026-10-30.

SHOW ONLY. This service never places orders and holds no exchange keys.
"""
import os

# ---- approved by AskMe -------------------------------------------------
DEFAULT_TIMEFRAMES = ["1h", "4h", "12h", "1d"]      # a new account starts with these; each person can change them
DEFAULT_PAIRS = ["BTCUSDT", "XAUUSDT"]       # a new account starts with BTC and gold (each person can change this, also on the Free plan)

LOOKBACK_CANDLES = 20          # candlestick patterns (trend before them)
LOOKBACK_CHART = 100           # normal chart patterns
LOOKBACK_BIG = 300             # big patterns

LOOK_AHEAD = 10                # candles after the pattern candle closes
ATR_PERIOD = 14                # yardstick: ATR(14) at the pattern candle close
MOVE_ATR = 1.0                 # up/down = more than 1 ATR from the pattern close

# "few" = past data has less than 50% of BTC's candles for that timeframe
FEW_FRACTION = 0.5
BTC_REFERENCE_CANDLES = {"1h": 62000, "4h": 15600, "12h": 5200, "1d": 2600}

# ---- technical (needed to count properly, listed in RULES.md) ----------
COOLDOWN_CANDLES = LOOK_AHEAD  # same pattern is counted once per 10 candles
CLOSE_DELAY_SECONDS = 5        # wait after candle close before reading

TF_MINUTES = {
    "1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30,
    "1h": 60, "2h": 120, "4h": 240, "6h": 360, "8h": 480,
    "12h": 720, "1d": 1440,
}

BINANCE_FAPI = os.environ.get("BINANCE_FAPI", "https://fapi.binance.com")
DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(os.path.dirname(__file__)), "data"))
DB_PATH = os.path.join(DATA_DIR, "pattern_bot.db")
DATABASE_URL = os.environ.get("DATABASE_URL", "")        # empty = SQLite file at DB_PATH; "postgresql://..." = PostgreSQL

PORT = int(os.environ.get("PORT", "8080"))

# ---- shared phone version (accounts, alerts) ------------------------------
def _env_list(name, default):
    raw = os.environ.get(name)
    if raw is None:
        return list(default)
    return [x.strip() for x in raw.split(",") if x.strip()]


def _env_flag(name, default):
    return os.environ.get(name, "1" if default else "0").strip().lower() not in ("0", "false", "no", "")


APP_NAME = os.environ.get("APP_NAME", "Trade Alert")
# the fixed list people can pick from: 50 big coins (USDT-M perpetuals). Set PAIR_CATALOG (comma list) on the server to add or remove coins; at start-up any coin Binance does not list is left out. New coins, memes and web3
# tokens are left out on purpose: their history is short and much of the market data does not exist. tools/check_pairs.py
# tells which of these Binance really lists right now.
TOP_PAIRS = 'BTCUSDT,XAUUSDT,ETHUSDT,BNBUSDT,SOLUSDT,XRPUSDT,DOGEUSDT,ADAUSDT,TRXUSDT,AVAXUSDT,LINKUSDT,DOTUSDT,LTCUSDT,BCHUSDT,TONUSDT,NEARUSDT,UNIUSDT,ATOMUSDT,ETCUSDT,XLMUSDT,SUIUSDT,HBARUSDT,APTUSDT,ARBUSDT,OPUSDT,INJUSDT,FILUSDT,AAVEUSDT,ICPUSDT,RENDERUSDT,IMXUSDT,STXUSDT,ALGOUSDT,VETUSDT,SEIUSDT,TIAUSDT,JUPUSDT,ENAUSDT,WLDUSDT,FETUSDT,ONDOUSDT,PENDLEUSDT,CRVUSDT,LDOUSDT,GRTUSDT,EGLDUSDT,SANDUSDT,AXSUSDT,POLUSDT,MKRUSDT,THETAUSDT'.split(",")
PAIR_CATALOG = [p.upper() for p in _env_list("PAIR_CATALOG", TOP_PAIRS)]
# Spot: a pair followed on the Binance SPOT market is written "BTCUSDT.SPOT"; a futures pair stays "BTCUSDT" exactly as before.
# SPOT_CATALOG = the coins of the list above that Binance also lists on spot (trimmed at start-up, like PAIR_CATALOG).
BINANCE_SPOT = os.environ.get("BINANCE_SPOT", "https://api.binance.com")
SPOT_TAG = ".SPOT"
FUTURES_ONLY = {"XAUUSDT"}            # gold is a Binance TradFi perpetual: no spot market, so never offered as a spot pair
SPOT_CATALOG = [p for p in PAIR_CATALOG if p not in FUTURES_ONLY]


def is_spot(sym):
    return isinstance(sym, str) and sym.endswith(SPOT_TAG)


def base_of(sym):
    """The Binance symbol of a followed pair: BTCUSDT.SPOT -> BTCUSDT."""
    return sym[:-len(SPOT_TAG)] if is_spot(sym) else sym


def valid_pair(sym):
    """Can a person follow this? A futures pair of the list, or a spot pair of a coin Binance also lists on spot."""
    if not isinstance(sym, str):
        return False
    return (base_of(sym) in PAIR_CATALOG and base_of(sym) in SPOT_CATALOG) if is_spot(sym) else sym in PAIR_CATALOG


def spot_pairs():
    """Every spot pair a person can follow: ["BTCUSDT.SPOT", ...]."""
    return [p + SPOT_TAG for p in PAIR_CATALOG if p in SPOT_CATALOG]


def pair_label(sym, mine=()):
    """What a person reads: BTCUSDT (Spot). A futures pair says (Futures) only when the same person also follows its spot twin."""
    if is_spot(sym):
        return base_of(sym) + " (Spot)"
    return sym + " (Futures)" if (sym + SPOT_TAG) in (mine or ()) else sym


ALLOWED_TIMEFRAMES = [t for t in _env_list("ALLOWED_TIMEFRAMES", list(TF_MINUTES)) if t in TF_MINUTES]
MAX_PAIRS_PER_USER = int(os.environ.get("MAX_PAIRS_PER_USER", "5"))
MAX_TFS_PER_USER = int(os.environ.get("MAX_TFS_PER_USER", "12"))
MAX_USERS = int(os.environ.get("MAX_USERS", "0"))                                # 0 = no limit on sign-ups

SECRET_KEY = os.environ.get("SECRET_KEY", "")                                    # empty = made once and kept in the database
COOKIE_SECURE = _env_flag("COOKIE_SECURE", True)                                 # set COOKIE_SECURE=0 only to test over plain http
TRUST_PROXY = _env_flag("TRUST_PROXY", True)                                     # Railway sits behind a proxy

# Phone push (web push). VAPID keys: leave empty and they are made once and kept in the database.
VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "")
VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "")
VAPID_SUBJECT = os.environ.get("VAPID_SUBJECT", "")                              # mailto:you@example.com  (needed for push)

# Telegram alerts
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_BOT_USERNAME = os.environ.get("TELEGRAM_BOT_USERNAME", "").lstrip("@")
TELEGRAM_API = os.environ.get("TELEGRAM_API", "https://api.telegram.org")

NOTICE = "Information only. Not financial advice. This service does not trade."

# ---- plans, disclaimer, ads, languages (framework; the details of each plan are in plans.py) ----------
DEFAULT_PLAN = os.environ.get("DEFAULT_PLAN", "free").strip().lower()           # everybody starts here until charging starts
ACK_HOURS = float(os.environ.get("ACK_HOURS", "4"))                              # the disclaimer must be accepted again after this long
ACK_VERSION = os.environ.get("ACK_VERSION", "2")                                 # change when the disclaimer text changes (kept with each acceptance)
AD_SECONDS = int(os.environ.get("AD_SECONDS", "15"))                             # least time an ad must run before the result opens
AD_PROVIDER = os.environ.get("AD_PROVIDER", "placeholder")                       # "placeholder" (a countdown) or "admob" (store apps: Google confirms each ad)
AD_UNIT_ID = os.environ.get("AD_UNIT_ID", "").strip()                            # your AdMob rewarded ad unit id; empty = any unit is accepted
AD_SSV_KEYS_URL = os.environ.get("AD_SSV_KEYS_URL", "https://www.gstatic.com/admob/reward/verifier-keys.json")
AD_SSV_MAX_AGE = int(os.environ.get("AD_SSV_MAX_AGE", "3600"))                   # seconds a Google confirmation stays valid
AD_WEB_COUNTDOWN = os.environ.get("AD_WEB_COUNTDOWN", "1").strip().lower() in ("1", "true", "yes")   # the browser app keeps the placeholder countdown
AD_SESSION_MINUTES = 10                                                          # an ad that was started must be finished within this
LIVE_POLL_SECONDS = float(os.environ.get("LIVE_POLL_SECONDS", "5"))             # how often prices are read for live alerts
TERMS_VERSION = os.environ.get("TERMS_VERSION", "1")                         # change when the Terms and Conditions change (kept with each request)
OPERATOR_NAME = os.environ.get("OPERATOR_NAME", "").strip()[:200]                  # who runs the service (company name), shown in the notice and the email footer
OPERATOR_ADDRESS = os.environ.get("OPERATOR_ADDRESS", "").strip()[:300]            # its postal address, shown in the notice and the email footer
NEWS_ON = _env_flag("NEWS_ON", True)                                               # switch for the News tab (set 0 until the outlets' terms are cleared)
CALENDAR_ON = _env_flag("CALENDAR_ON", True)                                       # switch for the Calendar tab (set 0 until the source's terms are cleared)
WHALES_ON = _env_flag("WHALES_ON", True)                                           # switch for the Whale tab
TERMS_LAW = os.environ.get("TERMS_LAW", "").strip()[:500]                        # optional last clause: which law applies (your lawyers write it)
# Mock Trade: pretend trades that run live on the server (no real money, no real orders)
MOCK_POLL_SECONDS = float(os.environ.get("MOCK_POLL_SECONDS", "5"))               # how often the live prices are read for the pretend trades
MOCK_MMR_PCT = min(0.7, max(0.0, float(os.environ.get("MOCK_MMR_PCT", "0.5"))))   # maintenance margin (% of the position) used to place the liquidation price: a placeholder, Binance's own changes with size
MOCK_KEEP_TRADES = int(os.environ.get("MOCK_KEEP_TRADES", "500"))                 # closed pretend trades kept per slot
MOCK_PRICE_MAX_AGE = float(os.environ.get("MOCK_PRICE_MAX_AGE", "60"))            # a price older than this (seconds) is not used to open or close a trade
MOCK_TERMS_VERSION = os.environ.get("MOCK_TERMS_VERSION", "1")                    # change when the Mock Trade terms change: everybody must accept them again before making or sharing a set-up
ADMIN_EMAILS = [e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()]   # these logins may open the Admin view (all users' Mock Trade slots)
LIQ_STREAM = _env_flag("LIQ_STREAM", False)                                    # read forced closes from Binance live (needs websocket-client)
MARKET_TFS = [t for t in _env_list("MARKET_TFS", ["1h", "4h", "1d"]) if t in TF_MINUTES]   # timeframes of the Market tab (screener, watchlist RSI, chart of any coin)
MARKET_POLL_SECONDS = float(os.environ.get("MARKET_POLL_SECONDS", "10"))           # how often the 24h numbers of all coins are read and the market alerts checked
MARKET_SYNC_SECONDS = float(os.environ.get("MARKET_SYNC_SECONDS", "60"))           # how often it looks for newly closed candles of all coins
MARKET_CANDLES_KEEP = int(os.environ.get("MARKET_CANDLES_KEEP", "600"))            # candles kept per coin and timeframe for the Market tab
FUTURES_POLL_SECONDS = float(os.environ.get("FUTURES_POLL_SECONDS", "60"))       # how often the futures numbers are read
WHALE_ALERT_KEY = os.environ.get("WHALE_ALERT_KEY", "")                         # Whale Alert API key (paid service); empty = on-chain moves off
WHALE_ALERT_MIN = int(os.environ.get("WHALE_ALERT_MIN", "500000"))               # smallest transfer asked for, in USD (their cheapest plan allows 500000)
WHALE_POLL_SECONDS = float(os.environ.get("WHALE_POLL_SECONDS", "15"))           # how often big trades are looked for
WHALE_CHAIN_SECONDS = float(os.environ.get("WHALE_CHAIN_SECONDS", "60"))         # how often on-chain moves are looked for
WHALE_MAX_PER_HOUR = int(os.environ.get("WHALE_MAX_PER_HOUR", "30"))             # most whale alerts one person gets in an hour
# News: headlines from reliable outlets (RSS). "Name|url" pairs separated by commas; this default was checked from public lists, not run live.
NEWS_FEEDS = [x.split("|", 1) for x in os.environ.get("NEWS_FEEDS", "CoinDesk|https://www.coindesk.com/arc/outboundfeeds/rss/,"
              "Cointelegraph|https://cointelegraph.com/rss,Decrypt|https://decrypt.co/feed,The Block|https://www.theblock.co/rss.xml").split(",") if "|" in x]
CMC_API_KEY = os.environ.get("CMC_API_KEY", "")                                    # CoinMarketCap API key; empty = not used
NEWS_POLL_SECONDS = float(os.environ.get("NEWS_POLL_SECONDS", "120"))              # how often the outlets are read
NEWS_MAX_AGE_MIN = int(os.environ.get("NEWS_MAX_AGE_MIN", "180"))                  # older headlines are never alerted
NEWS_MAX_PER_HOUR = int(os.environ.get("NEWS_MAX_PER_HOUR", "10"))                 # most news alerts one person gets in an hour
# A headline with one of these words is "Breaking News". This list is our own pick: change it with BREAKING_WORDS (comma separated).
BREAKING_WORDS = [w.strip() for w in os.environ.get("BREAKING_WORDS", "hack,hacked,exploit,exploited,stolen,ban,bans,banned,bankrupt,bankruptcy,"
                  "collapse,collapses,halt,halts,halted,delist,delists,delisting,lawsuit,sues,arrested,etf approved,etf approval,rate cut,rate hike,"
                  "emergency,crash,crashes,all-time high,record high,depeg,depegs,shutdown,seized,sanctions").split(",") if w.strip()]
# Economic calendar: a weekly JSON list of scheduled events. The default address and format are from public descriptions, not run live.
CALENDAR_URL = os.environ.get("CALENDAR_URL", "https://nfs.faireconomy.media/ff_calendar_thisweek.json")
CALENDAR_FETCH_SECONDS = float(os.environ.get("CALENDAR_FETCH_SECONDS", "3600"))   # how often the list is read (the source is rate limited)
CALENDAR_CHECK_SECONDS = float(os.environ.get("CALENDAR_CHECK_SECONDS", "30"))     # how often we look for events that are about to start
CALENDAR_LEADS = [int(x) for x in os.environ.get("CALENDAR_LEADS", "5,15,30,60").split(",") if x.strip()]   # minutes before the event
CALENDAR_CURRENCIES = [x.strip().upper() for x in os.environ.get("CALENDAR_CURRENCIES", "USD,EUR,GBP,JPY,CNY,CAD,AUD,CHF,NZD").split(",") if x.strip()]
CALENDAR_MAX_PER_HOUR = int(os.environ.get("CALENDAR_MAX_PER_HOUR", "10"))
# Payments (Stripe) and trials. All of these are placeholders: payments stay off until the keys are set, trials stay off until TRIAL_ENABLED=1.
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "").strip()                 # empty = payments off
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "").strip()         # empty = the webhook refuses everything
STRIPE_PRICES = {"basic": os.environ.get("STRIPE_PRICE_BASIC", "price_basic_placeholder").strip(),     # Stripe price ids (placeholders)
                 "max": os.environ.get("STRIPE_PRICE_MAX", "price_max_placeholder").strip()}
PRICE_TEXT = {"basic": os.environ.get("PRICE_TEXT_BASIC", "$9 / month"), "max": os.environ.get("PRICE_TEXT_MAX", "$19 / month")}   # shown only; bogus numbers
TRIAL_ENABLED = os.environ.get("TRIAL_ENABLED", "0").strip().lower() in ("1", "true", "yes")
TRIAL1_DAYS = int(os.environ.get("TRIAL1_DAYS", "14"))                              # free, no payment details
TRIAL2_DAYS = int(os.environ.get("TRIAL2_DAYS", "30"))                              # free, payment details on file (first charge comes after)
TRIAL_PLAN = os.environ.get("TRIAL_PLAN", "max").strip().lower()                    # what the first trial gives
# Phone push for the store apps (Firebase Cloud Messaging). Both empty = off. The apps themselves are not part of this server.
FCM_PROJECT_ID = os.environ.get("FCM_PROJECT_ID", "").strip()
FCM_SERVICE_ACCOUNT = os.environ.get("FCM_SERVICE_ACCOUNT", "").strip()               # the service-account JSON itself, or the path to the file
SNOOZE_TIMES = int(os.environ.get("SNOOZE_TIMES", "3"))                         # an alert is sent again this many times if the app was not opened
SNOOZE_MINUTES = float(os.environ.get("SNOOZE_MINUTES", "5"))                    # ... this many minutes apart
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").strip().rstrip("/")                # shown in Telegram alerts (optional)
DEFAULT_LANG = os.environ.get("DEFAULT_LANG", "en").strip().lower()
# Email alerts. EMAIL_PROVIDER empty = email is off ("email not set up"). Set one of: resend, sendgrid, mailgun, smtp (Amazon SES works as smtp).
# Every provider needs EMAIL_FROM (the sender address, on a domain you have verified with the provider) and PUBLIC_URL (links in the emails).
EMAIL_PROVIDER = os.environ.get("EMAIL_PROVIDER", "").strip().lower()
EMAIL_API_KEY = os.environ.get("EMAIL_API_KEY", "").strip()                      # resend, sendgrid and mailgun
EMAIL_FROM = os.environ.get("EMAIL_FROM", "").strip()                            # alerts@yourdomain.com
EMAIL_FROM_NAME = os.environ.get("EMAIL_FROM_NAME", "").strip()                  # empty = APP_NAME
EMAIL_REPLY_TO = os.environ.get("EMAIL_REPLY_TO", "").strip()                    # optional
MAILGUN_DOMAIN = os.environ.get("MAILGUN_DOMAIN", "").strip()
MAILGUN_API = os.environ.get("MAILGUN_API", "https://api.mailgun.net").strip().rstrip("/")     # EU accounts: https://api.eu.mailgun.net
SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "").strip()
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_SECURITY = os.environ.get("SMTP_SECURITY", "starttls").strip().lower()      # starttls, ssl or none


def tf_ms(tf: str) -> int:
    return TF_MINUTES[tf] * 60_000
