# Trade Alert (show only)

A phone-friendly app. At every candle close it reads the chart for each pair and timeframe that people watch, finds the
patterns that just formed, and sends an alert: the pattern, its textbook target (where the textbook has one), the
past-data probabilities and an AI web forecast. It does not trade and holds no exchange keys.

- Pattern rules: see RULES.md. 255 named patterns in 19 signal families (Candlestick, Chart Pattern, Big Pattern, Elliott Waves, Harmonic,
  Divergence, Indicators, Heikin Ashi, Support & Resistance, Break & Retest, Supply & Demand, Fibonacci, Trendline & Channels,
  Market Structure, SMC, ICT, Wyckoff, VWAP & Volume Profile, Combos). The family list in the app comes from the code, so a new family appears by itself.
- Each person has an account with their own pairs, timeframes and alert choices. Everything is scanned once and shared.
- Alerts: phone push (Android, and iPhone for an app added to the Home Screen) and Telegram.
- Open it from a link, then "Install app" / "Add to Home Screen". For an Android APK file see "APK" below.

## Run on Railway
1. New project, upload this folder (or the zip contents). Start command is in the Procfile (`python -m app.main`).
2. Pick where the data lives (one of these):
   - **PostgreSQL (recommended):** add a Postgres database in Railway. It sets `DATABASE_URL` for you. Nothing else to do: the tables are
     made at start. No volume needed for the data.
   - **SQLite file:** add a **volume** and set `DATA_DIR` to its path (for example `/data`). Without it, history, accounts and push
     devices are lost at every redeploy.
   Moving a SQLite file into Postgres: `python tools/copy_sqlite_to_postgres.py /data/pattern_bot.db "$DATABASE_URL"` (empty target only;
   it checks the row counts of every table). The database code is SQLAlchemy (`app/models.py` = all tables, `app/db.py` = the one door).
   Changes to a table after launch: `alembic revision --autogenerate -m "what"` then `alembic upgrade head` (first time on an existing
   database: `alembic stamp 0001`).
3. Variables:

| Variable | What for |
|---|---|
| `DATABASE_URL` | set by Railway Postgres. Empty = SQLite file in `DATA_DIR`. |
| `DATA_DIR` | volume path, for example `/data` (needed for the SQLite file, and for saved pictures) |
| `ANTHROPIC_API_KEY` | AI web forecast. Leave out and that side shows "not available". |
| `VAPID_SUBJECT` | `mailto:you@yourmail.com`. Needed for phone alerts. Phone alerts stay off without it. |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_USERNAME` | from @BotFather. Needed for Telegram alerts. |
| `PAIR_CATALOG` | the fixed list people can pick from, comma separated. Default `BTCUSDT`. |
| `APP_NAME` | default `Trade Alert` |
| `CONTACT_EMAIL` | shown on the notice page (optional) |
| `ALLOWED_TIMEFRAMES` | default all of 1m to 1d. 1m, 3m and 5m download a lot of history when first used. |
| `MAX_PAIRS_PER_USER`, `MAX_TFS_PER_USER` | default 5 and 7 (7 = 15m, 30m, 1h, 4h, 8h, 12h, 1d all at once) |
| `MAX_USERS` | cap on sign-ups, default 0 = no cap |
| `WEB_FORECAST_ON` | `0` turns the AI forecast off for everybody |
| `WEB_CACHE_HOURS` | AI forecast is reused for this long per pair, timeframe and pattern (default 24) |
| `SECRET_KEY`, `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` | optional. If left out they are made once and kept in the database. |
| `COOKIE_SECURE` | default 1. Use 0 only to test over plain http. |
| `DEFAULT_PLAN` | plan every new account gets: `free` (default), `basic` or `max`. Details of each plan: `app/plans.py`. |
| `ACK_HOURS` | the notice must be accepted again after this many hours (default 4) |
| `SNOOZE_TIMES` / `SNOOZE_MINUTES` | an alert is sent again this many times (default 3), this many minutes apart (default 5), until the app is opened; 0 = off |
| `ACK_VERSION` | change it when you change the notice text; it is saved with every acceptance |
| `AD_SECONDS` | least time an ad must run before a result opens (default 15; the browser app runs a placeholder countdown) |
| `AD_PROVIDER`, `AD_UNIT_ID`, `AD_SSV_KEYS_URL`, `AD_SSV_MAX_AGE`, `AD_WEB_COUNTDOWN` | store-app ads: `AD_PROVIDER=admob` makes Google confirm each ad at `/api/ad/ssv`. Your AdMob unit id goes in `AD_UNIT_ID`. |
| `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICES`, `PRICE_TEXT` | payments (prices are placeholders). Webhook address: `/api/stripe/webhook` |
| `TRIAL_ENABLED`, `TRIAL1_DAYS`, `TRIAL2_DAYS`, `TRIAL_PLAN` | free trials (off by default; 14 and 30 days are placeholders) |
| `FCM_PROJECT_ID`, `FCM_SERVICE_ACCOUNT` | Firebase push for the store app |
| `CALENDAR_URL`, `CALENDAR_MAX_PER_HOUR`, `COMBO_WINDOW` | economic calendar feed and its alert cap; how many candles a combo may span (3) |
| `PUBLIC_URL` | your site address; added to Telegram alerts (optional) |
| `DEFAULT_LANG` | language when the person has not chosen one (default `en`) |

4. Use the Railway https address. Phone alerts and "Install app" need https.
5. First start: it downloads candles from Binance (public price data only) and counts past patterns. The first analysis
   for a pair + timeframe comes at its next candle close. Old closes are not back-filled.

## Plans, notice, ads, languages (framework)
- Everybody is on the Free Pack until charging starts. To give someone Max (yourself, a tester): on the server run
  `python tools/set_plan.py someone@example.com max` (same `DATA_DIR`).
- The notice screen, the Free Pack rules and the ad rule are described in RULES.md ("Plans, notice and ads").
- Languages: one file per language in `app/static/i18n/` (copy `en.json`, translate the values, keep the `{blanks}`, save as
  `<code>.json`, for example `ko.json`). It appears in Settings by itself. Pattern names and details are still English.
  The notice text must be translated by a person, not by machine. The `/terms` page shows English with a short note when there is no translation file for the person's language.
- Snooze: an alert is sent again 3 times, 5 minutes apart, until the person opens the app (`SNOOZE_TIMES`, `SNOOZE_MINUTES`).
- Live alerts (Max): price level and % move, told at once, in the Live tab. `LIVE_POLL_SECONDS` (default 5). Needs Binance reachable.
- Futures (Basic and Max): the Futures tab shows open interest, funding, long/short, top traders, buyers/sellers, net buying and (if on) liquidations
  for the person's pairs, read from Binance every `FUTURES_POLL_SECONDS` (60). The same numbers can be used in Live alerts.
  Liquidations come from a live Binance stream: switch on with `LIQ_STREAM=1` (needs `websocket-client`, in requirements.txt).
- Whales (Basic and Max): big trades, big liquidations, top traders turning, and on-chain moves. The person picks the size and kinds.
  On-chain moves need a Whale Alert key: `WHALE_ALERT_KEY` (paid service); without it they are simply off.
- News (everyone; Free opens each headline after an ad): headlines from CoinDesk, Cointelegraph, Decrypt and The Block (`NEWS_FEEDS` to change),
  and CoinMarketCap if `CMC_API_KEY` is set. "Breaking News" = a headline with a word from `BREAKING_WORDS`.
- Max slider: people without Max see a sliding strip of pictures and key words on the Now tab.
- Requests: paid people send a request plus one picture; the team reads them with `python tools/requests_tool.py list` (see RULES.md). Needs Pillow (in requirements.txt).
- Pairs: 20 by default; `python tools/check_pairs.py` checks them against Binance. Set `PAIR_CATALOG` (comma list) to change them.
- Alerts: the alert says how many signals formed ("3 Signal Identified"). A tap opens the list for that pair, timeframe and
  close; a tap on a signal opens its page. Link format: `/?s=BTCUSDT&tf=1h&c=<close time in ms>`.
- Combos and own rules: 12 ready-made combo signals (a pair of signals close together, each with an opposite twin) and, for Basic and Max, rules a person builds (2 or 3 parts). See RULES.md.
- Common Strategy tab (Max): 63 strategies (44 single, 19 mixes; they include CRT, Silver Bullet, Power of 3 and Liquidity Sweep + FVG: EMA cross, MACD cross, RSI, Bollinger, Supertrend, Ichimoku, VWAP, Renko and more). Max switches on the ones wanted and gets an alert on each; others see the list and the Request button. Max can change the numbers of every strategy (lengths, levels, window) under its Settings, with Save and Reset to default; each number has a smallest and largest value. The default numbers and the limits are placeholders (RULES.md lists them).
- Chart tab (all plans for now): candles, bars, line, area, Heikin Ashi and Renko of the pairs and timeframes watched, with the signals marked on the candles. Tapping an alert opens the chart on that signal. Saved layouts (they remember the indicators too). 52 indicators on the chart (20 on the price chart, 32 in panels under it; the standard ones of TradingView), each with numbers the person can change (smallest and largest value for each) and Reset to default; only drawn, never change a signal or alert; not drawn on Renko. Show-only, with the line "what you do with it is your own responsibility" under every chart. Drawn by the app itself (`app/static/chart.js`).
- Market tab (all plans for now): Watchlist (price, 24h change, 24h volume, RSI 14, trend; sort by any column; tap a pair for its chart), Top movers (gainers, losers, most active, most volatile; 1h, 4h, 24h), Screener (19 filters with numbers the person can change, AND-joined, saved screeners) and Alerts (new 24h high or low, RSI crosses a level, a pair enters a top list, any pair moves more than X%, a new pair matches a saved screener). Looks at all coins on the list, 24h numbers read every 10 seconds, candles of every coin on 1h, 4h and 1d kept apart from the signal candles (`app/market_tools.py`). The Chart tab opens for any coin on the list. Show-only. Plan switches: `market`, `watchlist_pairs`, `market_alerts`, `screeners`; settings `MARKET_TFS`, `MARKET_POLL_SECONDS`, `MARKET_SYNC_SECONDS`, `MARKET_CANDLES_KEEP`.
- Chart drawings (all plans for now): Trend line, Ray, Horizontal and Vertical line, Rectangle, Fib retracement, Note and Measure on the Chart tab; tap to select, drag to move, change colour, delete. Saved per person and pair, shown on every timeframe. Show-only (`app/drawings.py`, `app/static/chart.js`). Plan switch: `chart_drawings`.
- Replay (all plans for now): on the Chart tab, watch the chart candle by candle from a candle you tap or from 50/100/200 candles ago; play, pause, step, speed 1x-10x. Signals and indicator lines are cut at the same point; Zig Zag, Fractals and Anchored VWAP are left out (they look ahead). Show-only. Plan switch: `replay`.
- Backtest (all plans for now): a Backtest tab. Pick signals, a Common Strategy or one of your rules, a pair and timeframe, and how a trade works (way to trade, hold time, stop, target, trailing stop, fees, slippage, size, dates, in-sample/out-of-sample, other hold times). Shows the numbers, three charts, breakdowns, the latest trades and a CSV; set-ups can be saved. Show-only: a study of the past, it never trades. Plan switches: `backtest`, `backtest_saved`, `backtest_history`.
- Email alerts (Max for now): in the Alerts tab, add an address and confirm it by a link; tick which alerts come (signals, Live, Market, My Rules, Common Strategy, news, whales, calendar), optionally only some pairs and timeframes; get one email for each alert or one summary a day at an hour you pick; daily limit; one-click unsubscribe in every email. The sender is a setting (`EMAIL_PROVIDER`: resend, sendgrid, mailgun or smtp) and email stays off until it is set. Plan switches: `email_alerts`, `email_per_day`.
- Launch settings (added after the audit): `OPERATOR_NAME` and `OPERATOR_ADDRESS` (who runs the service; shown in the notice and the email footer), `NEWS_ON`, `CALENDAR_ON`, `WHALES_ON` (set to 0 to switch a tab off for everybody until the data source's terms are cleared), `SECRET_KEY` (set it: otherwise the key that signs logins is kept in the database), `ADMIN_EMAILS` (sign up with that address FIRST; the app prints a warning at start-up if an admin address has no account).
- Owner tools (run where the database is): `python tools/reset_password.py email` (a person forgot the password; logs them out everywhere), `python tools/set_plan.py email plan`.
- Account safety: changing a password logs out the other devices; the admin can block a person (logged out, cannot log in, slots stop and are unshared) and stop a set-up being shared; a person can download their data (Settings) and deleting an account first ends the Stripe subscription (if Stripe refuses, the account is kept and the person is told). Every acceptance of the notice or the Mock Trade terms is saved with a fingerprint of the exact text (`terms_text` keeps the text).
- Mock Trade (Max for now, 3 slots): a Mock Trade tab. Each slot follows one signal, Common Strategy (ready or with the person's own numbers) or own rule, and opens a pretend trade at the live Binance price when that gives an entry (margin, leverage, stop, target, trailing stop, hold time, fees, slippage are the person's). Trades are followed live on the server and alerts go out when a trade opens, closes or a slot pauses. A person may share a set-up (others can copy it) and choose to show the results; the owner (`ADMIN_EMAILS`) sees every slot and result. The person accepts the Mock Trade terms in the tab first. Pretend only: no real order, never trades. Plan switch: `mock_slots`. Settings: `ADMIN_EMAILS` (login emails of the owner, comma separated), `MOCK_POLL_SECONDS` (5), `MOCK_MMR_PCT` (0.5, a placeholder for the liquidation price; Binance's real one differs), `MOCK_KEEP_TRADES` (500), `MOCK_PRICE_MAX_AGE` (60), `MOCK_TERMS_VERSION` (change it when the terms change).
- Alert extras (all plans for now, Live and Market alerts): the person's own note (100 letters), an end time (1 hour to 30 days; an ended alert stops without telling), a silent switch (Telegram and push), and a range alert on the price (enters / leaves a low to high range). Plan switches `alert_extras`, `live_range`. No webhook and nothing that trades (by decision).
- Economic calendar: alert before high / medium impact events. Feed address is a placeholder (`CALENDAR_URL`).
- Payments and trials (Stripe), phone-app push (Firebase), store-app ads (AdMob): the code is written and tested with fakes only. Add the keys, then run `python -m app.selfcheck` on Railway to test each real source. All prices, trial lengths and plan limits are placeholders in `app/config.py` and `app/plans.py`: change them when the real numbers are known.
- Store apps: see `mobile/README.md`.

## Telegram
Create a bot with @BotFather, set the two Telegram variables. In the app: Alerts, Link Telegram, press Start.

## APK (Android)
This app is a web app that installs to the home screen. To get an `.apk` file, use a free tool that wraps a web address
into an Android package (for example pwabuilder.com): give it the Railway address once the app is online. The app already
has the manifest, icons and service worker such tools ask for. iPhone cannot install an APK: use Add to Home Screen.

## Run on your computer
    pip install -r requirements.txt
    COOKIE_SECURE=0 python -m app.main      # http://localhost:8080

## Tests
    cd tests && python -m pytest -q

## Tests
`python -m pytest tests -q` runs on SQLite (each test its own file). On PostgreSQL: make an empty database that may be wiped, then
`TEST_DATABASE_URL=postgresql://user:pass@localhost/pa_test python -m pytest tests -q` (3 tests that build an old SQLite file by hand are skipped).
