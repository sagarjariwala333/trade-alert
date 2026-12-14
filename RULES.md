> **Plan names (13 Dec 2026):** Basic is now called **Pro**, and Max is now called **Pro Max**. Inside the code, the database and the Railway settings the names stay `basic` and `max` (for example `DEFAULT_PLAN=max` means Pro Max). Where this document says Basic or Max, read Pro or Pro Max. Pro allows 8 pairs (was 5).


> **Referral ID and affiliate program (14 Dec 2026).** Every person has an ID (TA-XXXXXX, shown in Settings; not the email). A person may join or leave the affiliate program at any time (Settings). A friend signs up with the ID, the link or the QR code (`/?ref=TA-XXXXXX`; the QR is made inside the app, `app/qr.py`). Admin > Affiliate program: two percentages (new sign-up, fixed on the sign-up day; ongoing, for N payments or no end), promotions between two dates, an own deal per person, a payment form (until Stripe is connected) and a Mark paid button. Blank = not set, no bonus yet; "Work out again" fills those rows later. When a person leaves, they and everyone they brought get a notice (and an email if email is set up); bonus already earned stays owed; new payments earn no bonus until they join again. The app only records; it never sends money. Code: `app/affiliate.py`, `app/qr.py`, `tests/test_affiliate.py`. **Who may be an affiliate:** a paying customer (active subscription; a trial does not count) can join on their own; the admin can also choose any person for a free period (default 12 months, set per person). After the free period, or when the subscription ends, the person drops out, and they and the people they brought are told (dated at the end of the free period). **Prices and offers (admin):** the normal monthly price of Pro and Pro Max is fixed and set in admin; an offer is a lower price kept for N months for people who sign up between two dates; the owner makes one coupon in Stripe per offer and types its ID (without it, the offer is not shown once payments are on). The person's locked price and end date show in Settings. The affiliate bonus is worked out from what the person really paid. Code: `app/pricing.py`. **Money rules (admin, all optional, blank = off):** holding days (a bonus can be paid only that many days after the payment was recorded; fixed on that day), smallest payout (checked on the total), payout day of the month (shown to the person; the owner pays by hand). "Pay out" marks every bonus past its holding period as paid. "Refund": a bonus not yet paid is cancelled; a bonus already paid gets a minus row that is taken off the next payout. The person sees Waiting / Ready / Paid and these rules in Settings. **Gold (14 Dec 2026):** Binance gold `XAUUSDT` (a TradFi perpetual) is on the pair list (futures only, never spot). A new account starts with `BTCUSDT` and `XAUUSDT` (`config.DEFAULT_PAIRS`); every person, also on the Free plan, can change them. Gold has a short history on Binance (since Jan 2026), so past-pattern counts say "few" more often. Code: `app/config.py`, `app/market.py`, `tests/test_gold.py`. The guided start saves the chosen coin first, then BTC and gold (skipping a coin of the same base), as far as the plan's pair limit allows (Free = 2); the person can replace them in Settings. **Review fixes (14 Dec 2026):** deleting an account first leaves the referral program (the people brought are told, no bonus is worked out any more; the money ledger stays). An own deal's blank column now comes from the promotion or default, like a promotion's. "A day" for promotions and offers is a Singapore day. Notices are emailed only to the person's confirmed alert address. The normal price typed in the admin must equal what Stripe charges (checked when saved and at checkout), the Stripe coupon must match the offer's months and final price, the normal price of a plan cannot change while people are in an offer on it, and a locked offer shows only on the plan it was for. Locked months start at the first real payment, not in a free trial. Odd input (`inf`, wrong types, huge ids) gets a plain 400, not a server error. **Own deal "No limit":** a blank box in an own deal uses the default (or the running promotion); the tick box "No limit for this person" pays them for as long as their people keep paying, even if the default has a limit (stored as months = 0). **For the dev:** the app needs Python 3.10 or newer (not pinned in the repo); the tables are made by the app at start-up (`create_all` + added columns), the `migrations/` folder holds only the first baseline; set `PUBLIC_URL` on Railway so referral links and QR codes use the real address.


> **Guided start and Simple view (14 Dec 2026).** A new person is first shown a short guide: the plain "not advice, never predicts" statement, then three questions (invest or trade = Spot or Futures, how often = 1h / 4h / 1d, what to be told about = Candle shapes / Chart patterns / Indicators). The app sets up the pair, the timeframe and the first alert with the normal plan limits, and says it in plain words. "Skip" is always there and leaves the Full view. After the guide the Simple view is on (Now, History, Chart, Alerts, Settings); a switch in Settings (View) and "Show all tabs" in the Menu change it. Code: `app/guide.py`, `POST /api/guide`, `tests/test_guide.py`.

> **Spot and Futures per pair (13 Dec 2026):** a person follows each coin on Futures, Spot or both (Settings). A futures pair is written `BTCUSDT`; the same coin on the Binance SPOT market is `BTCUSDT.SPOT`. Each one is its own pair: its own candles (Binance spot klines `/api/v3/klines`), its own alerts (labelled "BTCUSDT (Spot)"; "(Futures)" is added only when the person follows both), and it counts against the plan's pair limit. Futures-only things (Futures tab, Whales, funding / open interest / liquidation numbers and live alerts on them) work for futures pairs only; a person who follows spot pairs only does not see those two tabs. Mock Trade on a spot pair uses 1x and long trades only. `BINANCE_SPOT` (default https://api.binance.com) sets the spot address; at start-up coins with no spot market are left out of the Spot choice. `python -m app.selfcheck` has a new `binance-spot` check.
> **Colours (13 Dec 2026):** dark is the default. Settings > Colours: Dark, Light, or Follow my phone. The choice is kept in the browser (`ta_theme`).

# Pattern Bot: what it looks for (exact rules)

SHOW ONLY. The bot never places an order and holds no exchange keys.

On every candle close of each chosen pair and timeframe, the bot reads the chart and lists every pattern that
COMPLETED on that candle. The bot only says that the pattern has formed. It makes no forecast and gives no target.
For each pattern it also shows what happened after the same pattern before (past data, measured):
every earlier time the same pattern completed on the same pair and timeframe, counted.
Outcome = the close of the candle 10 candles later vs the pattern candle's close:
more than 1 ATR(14) above = up, more than 1 ATR(14) below = down, else sideways.
"few" badge = the pair has less than 50% of BTC's candle count for that timeframe
(1h 62,000 / 4h 15,600 / 12h 5,200 / 1d 2,600; other timeframes scaled from 1h). Still shown.
The numbers are shown as plain facts, with no "most likely" and no highlight.

Defaults: timeframes 1h, 4h, 12h, 1d. Change any time in Settings (1m to 1d). Pairs: BTCUSDT; add more in Settings.

## Lookback (approved)
Candlestick patterns 20 candles, chart patterns 100, big patterns 300.

## Things added only so the counting works (not in your list)
- **Count once:** the same pattern name is counted only if it was not detected in the previous 10 candles.
  Without this, one formation would be counted many times and the percentages would be wrong.
- Past-data counting uses the same 10-candle window, so one pattern never overlaps itself.
- Trend before a candlestick pattern = the close moved 2 ATR or more over the previous 10 candles.
- Candles smaller than 0.5 ATR are ignored for single-candle patterns.
- Swing points: small = 3 candles each side; chart = zigzag 2.5 ATR; big = zigzag 4 ATR. A swing is only
  used after it is confirmed, so chart / Elliott / harmonic patterns arrive a few candles after the real turn.

## Candlestick (crypto candles open at the last close, so gap patterns cannot form and are not included)
Doji, Dragonfly, Gravestone, Long-legged (body <= 10% of range) / Hammer, Hanging Man, Inverted Hammer,
Shooting Star (wick >= 2x body, other wick <= 10% of range, needs the trend before) / Bullish and Bearish Marubozu
(body >= 95% of range, range >= 1 ATR) / Spinning Top / Engulfing, Harami, Harami Cross, Piercing Line,
Dark Cloud Cover, Tweezer Top and Bottom / Morning and Evening Star (and Doji Star) / Three White Soldiers,
Three Black Crows, Three Inside Up and Down, Three Outside Up and Down / Rising and Falling Three Methods.

## Chart patterns (complete on the first close through the neckline or boundary)
Double Top/Bottom (peaks within 1 ATR, at least 5 candles apart), Triple Top/Bottom (at least 15 candles across), Head and Shoulders and Inverse
(head 0.5 ATR beyond both shoulders, shoulders within 1.5 ATR), Ascending / Descending / Symmetrical Triangle,
Rising / Falling Wedge, Rising / Falling Channel, Rectangle (last 4 or 6 zigzag swings, 15+ candles; flat = drifts
under 1 ATR; converging = width ends under 75% of start), Bull/Bear Flag and Pennant (pole 4 ATR within 15 candles,
5 to 25 candles of consolidation, retrace at most half the pole). Breakout name says up or down.

## Big patterns
Rounding Bottom / Top and Cup and Handle (windows 300/200/120/60 candles; U shape R2 >= 0.8; depth >= 5 ATR;
lowest point in the middle 30% to 70%; handle 5 to 25 candles, 10% to 50% of cup depth; completes on the first
close through the left rim). Elliott 5-wave impulse (wave 2 not beyond the start, wave 4 not into wave 1,
wave 3 not the shortest) and ABC correction (B 38.2% to 88.6% of A, C 61.8% to 161.8% of A). Harmonic XABCD
Gartley, Bat, Butterfly, Crab (target ratio within 5%, ranges as in the common tables) and ABCD (CD = AB within 5%).

## The 14 tools
1 Supply & Demand: base of 1 to 3 small candles then an impulse of 1.5 ATR or more; reported on the first return into the zone.
2 ICT: Fair Value Gap formed and retest (middle candle 1 ATR or more), Equal Highs/Lows and Swing High/Low liquidity sweeps.
3 Fibonacci: bounce / rejection at 38.2, 50, 61.8, 78.6% of the last zigzag leg.
4 Market Structure: HH+HL, LH+LL, BOS, CHoCH.
5 Heikin Ashi: colour flip after 3, 3 candles with no wick on the trend side, indecision candle after a 3-candle run.
6 Elliott Waves: see above.
7 Break & Retest: close through a level, then a retest within 15 candles that holds.
8 Chart Patterns: see above.
9 SMC: Order Block retest, Breaker Block retest (valid 100 candles, first touch only).
10 Trendline & Channels: trendline through the last two zigzag lows / highs, bounce or break; channels above.
11 Indicators: RSI 14 (30/70) exits, divergence (see below), MACD 12/26/9 cross and zero cross, EMA 50/200 cross, ADX 14 crossing 25,
   Stochastic 14/3 cross after being below 20 / above 80, Bollinger 20/2 squeeze breakout and band rejection, volume 2x average breakout.
12 Support & Resistance: levels = 2+ swing points within 0.5 ATR; bounce, rejection, break.
13 Gann Theory: NOT BUILT (needs your start point and scale rule).
14 Harmonic: see above.

## More signals (added 1 Nov 2026): 80 new names (4 older MACD cross names were missing from the earlier count of 159). Every one reads candles up to the close only.
**Indicators** (family Indicators)
- Supertrend 10 / 3 flip up or down. Parabolic SAR (0.02 / 0.02 / 0.2) flip.
- Ichimoku 9 / 26 / 52: close through the cloud (the cloud used at a candle is the one drawn 26 candles earlier, so it is already known); Tenkan / Kijun cross.
- Squeeze Release: Bollinger 20 / 2 inside Keltner (EMA 20 +- 1.5 ATR 20) for at least 6 candles; the first candle that leaves the squeeze. Direction = momentum
  (close minus the average of the 20-candle mid-range and the Bollinger middle) above or below zero.
- Donchian 20: close beyond the highest high / lowest low of the 20 candles before.
- Stochastic RSI 14 / 14 / 3 / 3: fast line crosses the slow line while below 20 (bullish) or above 80 (bearish).
- Williams %R 14: leaves -80 upward / leaves -20 downward. Awesome Oscillator (5 and 34 average of the candle middle) crosses zero.
- RSI Trendline Break: line through the last two RSI swing highs (falling) or lows (rising), pivots 3 candles each side, at least 5 candles apart,
  line not touched by RSI since; RSI closes through it.
**VWAP & Volume Profile** (new family)
- Anchored VWAP from the last confirmed chart swing: from a swing low = Bounce (low touches it, green candle closes above) or Break down (close under);
  from a swing high = Rejection (high touches it, red candle closes under) or Break up (close above).
- Volume profile of the last 100 candles (40 price bins, refreshed every 10 candles, value area = 70% of the volume): POC cross up / down,
  Value Area Breakout up / down, Value Area Low Bounce, Value Area High Rejection.
**Market Structure / SMC / ICT**
- MSS = a CHoCH closed by a candle with a body of 1.5 ATR or more. Displacement = one candle with a body of 2 ATR or more that closes in its top (bottom) quarter.
- Inverse FVG: a fair value gap (as above, 50 candles) that a close goes through the wrong way. Balanced Price Range: an up gap and a down gap within 10 candles that overlap.
- Mitigation Block: at a CHoCH, the candle of the last swing (lower high before a bearish CHoCH, higher low before a bullish one) becomes a zone; first return within 100 candles. 
  Rejection Block: the long wick (60% or more of a candle of 1 ATR or more) of a confirmed swing candle; first return within 60 candles that closes in the right colour.
  A zone is dropped when a close goes through it.
- Premium / Discount: range = last confirmed chart swing high and low (at least 3 ATR). Equilibrium Cross = close across the middle; Premium Rejection = first touch of the top 25%
  that closes back under on a red candle; Discount Bounce = mirror. OTE: first touch of the 62% to 79% retrace zone of the last leg, candle closes in the right colour.
- Inducement: in an up trend (EMA 50 above 200) the last minor low is a higher low, and a candle goes under it and closes back above (mirror for a down trend).
- Turtle Soup: breaks the highest high / lowest low of the last 20 candles (that extreme at least 4 candles old) and closes back inside.
- Equal Highs / Lows formed: a new minor swing within 0.3 ATR of an earlier one (50 candles back) with nothing higher (lower) between. Direction: neutral.
- Propulsion Block: NOT BUILT (no clear rule).
**Wyckoff** (new family). Range = the 30 candles before, 2 to 8 ATR tall.
- Spring / Upthrust: pokes out by at most 1.5 ATR (the tested extreme at least 4 candles old) and closes back inside, in the upper (lower) half of the candle.
- Sign of Strength / Weakness: close outside the range, body 1 ATR or more, volume 1.5 times its 20-candle average or more.
- Accumulation (Distribution) Complete: a Sign of Strength (Weakness) within 30 candles after a Spring (Upthrust).
**Candles** (gap patterns still impossible)
- Belt Hold: range 1.2 ATR or more, body 60% to under 95% of the range, no wick (5% or less) on the opening side, after a trend the other way.
- Three Line Strike: three candles of one colour (bodies 0.5 ATR or more, closes rising / falling) then one of the other colour that closes beyond the open of the first. Bias = the three-candle direction.
- Advance Block: after an up trend, three green candles, closes rising, bodies shrinking, upper wicks growing, each opening inside the one before. Bearish.
- Stick Sandwich: three candles, first and third of the same colour closing within 0.1 ATR of each other, the middle one closing beyond the first open; after a trend the other way.
- Hikkake: an inside bar, then a candle that breaks one side and fails (lower high + lower low, or higher high + higher low), then within 3 candles a close back beyond the inside bar's other side.
**Chart and harmonic**
- Broadening Top: after an up trend, high-low-high-low-high with each high 0.5 ATR above the one before and the lows lower; first close under the last low. Bottom = mirror.
- Diamond: six swings, middle high highest and middle low lowest (0.5 ATR margins), at least 20 candles across; after an up trend it is a Top and breaks down through the rising line
  through the last two lows; after a down trend a Bottom that breaks up. Not shown once the two lines have met.
- Inverted Cup and Handle: the Rounding Top bowl with a handle (a bounce of 10% to 50% of the bowl depth, 5 to 25 candles); replaces "Rounding Top" when the handle is there.
- Cypher: AB = 38.2% to 61.8% of XA, XC = 127.2% to 141.4% of XA, D = 78.6% of XC (within 5%).
- 5-0: AB (beyond X) = 113% to 161.8% of XA, BC = 161.8% to 224% of AB, CD = 50% of BC (within 5%). It trades the direction of BC (D low = bullish).
- Three Drives: pullbacks 50% to 78.6% of the drive before, each drive 113% to 161.8% of the pullback before. Third drive down = bullish.
- Not built: Shark (ratios not certain), SMT divergence (needs a second pair), Volume Imbalance (candles open at the last close, so no gap), Open Interest / Funding / CVD divergence
  (these numbers are not stored per candle), Kicker, Abandoned Baby, Tri-Star (need gaps).

## Divergence (regular and hidden)
Indicators: RSI 14, MACD histogram (12/26/9), Stochastic %K 14, OBV, MFI 14, CCI 20. Each one is its own pattern name,
so several can arrive on the same candle. Two swings of the same kind (chart zigzag), 5 to 60 candles apart.
It arrives on the candle where the second swing is confirmed.
- Regular bullish: price lower low, indicator higher low (reversal).
- Regular bearish: price higher high, indicator lower high (reversal).
- Hidden bullish: price higher low, indicator lower low (continuation).
- Hidden bearish: price lower high, indicator higher high (continuation).

## Textbook targets (NOT SHOWN: Trade Alert makes no predictions; the numbers are still worked out inside the detectors)
Would be shown under the pattern as a price. Measured from the breakout level (neckline, line, rim).
- Double / Triple Bottom: pattern height (neckline minus lowest low) added above the neckline. Tops: same, below.
- Head and Shoulders: head to neckline distance (neckline measured under the head), projected down from the neckline. Inverse: up.
- Ascending / Descending / Symmetrical Triangle and Rectangle: height at the widest part, projected from the breakout.
- Rising / Falling Channel: channel width, projected from the breakout.
- Rising Wedge (break down) / Falling Wedge (break up): back to where the wedge started (its first swing in the set used).
  A wedge broken the other way has no target.
- Bull / Bear Flag and Pennant: pole length, projected from the flag line at the breakout.
- Rounding Bottom / Top, Cup and Handle, Inverted Cup and Handle: depth of the bowl, projected from the rim.
- Diamond Top / Bottom: height of the diamond (middle high minus middle low), projected from the breakout line.
- Harmonic (Gartley, Bat, Butterfly, Crab, ABCD, Cypher, 5-0, Three Drives): 38.2% and 61.8% retracement of the last leg, back from D (Gartley to ABCD: A to D; Cypher: A to D; 5-0: C to D; Three Drives: last pullback high / low to the third drive).
No target (none in the textbook): candlestick patterns, Market Structure, SMC, ICT, Support & Resistance, Break & Retest,
Supply & Demand, Fibonacci, Trendlines, indicator signals, Heikin Ashi, Elliott, Broadening, Wyckoff, VWAP & Volume Profile. No stop level is shown.

## Plans, notice and ads (framework, details can change)
All numbers are in `app/plans.py`. Until charging starts everybody is on the Free Pack (`DEFAULT_PLAN`).
- Notice: at sign-up the person ticks it. At every login, and again every 4 hours (`ACK_HOURS`) even if the app stays open,
  a full screen asks for "I understand and accept". The server refuses the data until it was accepted. Each acceptance is
  saved with its date, time and the text version. Alerts to the phone and Telegram keep coming; the screen only covers the app.
- Free Pack: timeframes up to 1h. Signal "Divergence" always on, plus 1 more signal the person picks. A picked signal counts
  only from the moment it was picked (switching or switching back never shows the past). History shows the last 2 signals.
- Ads: on the Free Pack the alert says only how many ("3 Signal Identified") plus the pair and timeframe, not what they are.
  The result opens after an ad has run (`AD_SECONDS`, 15 for now) and only that one result opens. Browser app: a placeholder countdown (no real ad network can show an ad in a browser app). Store app (`AD_PROVIDER=admob`): the app shows an AdMob rewarded ad; Google then calls `/api/ad/ssv` (signed, ECDSA/SHA-256, key list `AD_SSV_KEYS_URL`, kept 1 day) and the result opens only after that call arrived. The call is refused when the signature is wrong, older/newer than `AD_SSV_MAX_AGE` (3600 s), for another `AD_UNIT_ID`, for another person's ad, a browser-started ad, or a transaction already used. Written from Google's public documentation and tested with a made-up key; never run against Google.
- Tapping an alert: one alert per pair + timeframe + candle close. A tap opens the list of the signals found on THAT
  timeframe at THAT close (nothing from another timeframe). Tapping a signal in the list opens its own page (what it
  found and what happened before). Each person sees only their own signals, and a plan with a small
  history (Free) can only open its newest close of a timeframe or one in its list.
- Snooze: every alert that was sent (phone and Telegram) is sent again, the same message, 3 more times, 5 minutes apart
  (`SNOOZE_TIMES`, `SNOOZE_MINUTES`; 0 turns it off). It stops as soon as the person opens the app. Opening means the app
  loads the Now screen or a signal list; the notice screen does not count. A person who turned alerts off gets nothing more.
- Live alerts (Max; Basic is a copy of Max for now; Free has none): a person sets a price level ("crosses up" / "crosses down") or
  a % move in a time (5 min, 15 min, 1 hour, 4 hours, 24 hours). It is told the moment it happens, not at candle close.
  Prices are read from Binance every `LIVE_POLL_SECONDS` (5). A cross is real: the price must first be on the other side
  of the level (so it does not fire if it was already beyond it). One shot; it is then listed as fired. The alert is sent
  again 3 times (snooze) until the app is opened. A % move needs the full time seen first; the history is kept in memory,
  so after a restart a move alert waits until its time has been seen again. At most 20 live alerts at once (`plans.py`).
- Requests (Basic and Max; Free cannot): a paid person writes what they need (an indicator, an idea) and may add one picture.
  Before sending they must tick the full Terms and Conditions (shown on the same page). The sign-up and login notice also
  says what is sent is shared freely and the sender keeps no rights; its text version is `ACK_VERSION` (now 2). A picture is
  re-drawn as a fresh PNG (hidden data, metadata and glued-on files are gone), at most 3 MB, 25 million pixels, shown
  nowhere in the app. The team reads requests with `python tools/requests_tool.py list|show|export|done`. A link in a request
  is flagged LINK. A program cannot tell a scam: a person on the team reads each one. Deleting an account deletes its requests.
- Futures (Basic and Max; Free has none): Futures tab with open interest (USD), funding rate (%), long/short ratio (all accounts),
  top-trader long/short (positions), buyers/sellers ratio (last 5 min), net buying over the last hour (buy volume minus sell
  volume) and liquidations of the last 5 minutes (only when the stream is on). Each number is read on its own; one Binance does
  not give for a pair (new coins) is shown as "not available". Every number can be a Live alert ("crosses up/down"); open interest
  can also be a % move. Funding and net buying may be negative. Read every `FUTURES_POLL_SECONDS` (60).
- Whales (Basic and Max): four kinds, information only (we say what happened, never what to do). Big trade = one market order on
  Binance futures; Big liquidation = one forced close; Top traders turn = the top-trader long/short ratio crossed 1 since the last
  reading; On-chain move = a transfer reported by Whale Alert. The person picks on/off (default off), a minimum size (100K, 250K,
  500K, 1M, 5M, 10M USD; default 1M) and the kinds. Only the person's own pairs. "Top traders turn" has no dollar size, so it is
  always told. At most `WHALE_MAX_PER_HOUR` (30) alerts an hour per person; the list in the app still shows the rest. Snooze
  applies. Nothing older than 5 minutes (trades) or 15 minutes (on-chain) is told, so a restart or a pause does not flood anybody.
- News (all plans): the person switches News Alert on (default off) and may choose Breaking News only. Headlines come from RSS of
  CoinDesk, Cointelegraph, Decrypt and The Block (and CoinMarketCap with a key), read every `NEWS_POLL_SECONDS` (120). We keep
  only title, source, time and link. A new headline is told only if it is less than `NEWS_MAX_AGE_MIN` (180) minutes old, and the
  very first reading only fills the list. "Breaking News" = the title contains a word from `BREAKING_WORDS` (OUR OWN list: change
  it as you like), otherwise "News Alert". At most `NEWS_MAX_PER_HOUR` (10) alerts an hour per person. Free: the alert and the
  list show only "News Alert" / "Breaking News" and the time; the headline and link open after an ad, one headline per ad
  (same ad rule as signals). Feeds with entities or a DOCTYPE, over 2 MB, or links that are not http/https are refused.
- Max slider: on the Now tab, people who do not have Max see 7 sliding cards with a picture and 3 key words each (all timeframes,
  all signals, live alerts, futures data, whale moves, ask us, no ads). It moves by itself every 3.5 s and can be swiped.
- Pairs: 20 big coins by default (`config.TOP_PAIRS`); `PAIR_CATALOG` changes the list. `python tools/check_pairs.py` shows
  which ones Binance does not list right now. A person watches up to 5 pairs. New coins, memes and web3 tokens are not on the list.
- Plan limits (ALL NUMBERS ARE PLACEHOLDERS, change in `app/plans.py`): pairs / timeframes watched: Free 2 / 2, Basic 5 / 4, Max = the server limit (`MAX_PAIRS_PER_USER` 5, `MAX_TFS_PER_USER` 12). Note: with the default server limit Max has the same 5 pairs as Basic; raise `MAX_PAIRS_PER_USER` to make Max bigger. Basic: up to 1d, 50 history items, 5 live alerts, futures / whales / news / calendar / requests on. Own rules: Free 0, Basic 2, Max 5. A move to a smaller plan cuts the lists shown (the saved choice is kept).
- Own rules (Basic 2, Max 5, Free none): a person builds 2 or 3 parts (a family or Any, bullish / bearish / any, optional word in the name, up to 60 characters) and a window of 1 to 5 candles. When all parts have a different signal inside the window, the person gets its own alert (separate from the normal alert), once per candle. The last 100 hits are kept.
- Economic calendar (all plans; the feed is a placeholder, `CALENDAR_URL`, Forex Factory style weekly JSON, not checked against the live source): alert 5 / 15 / 30 / 60 minutes before an event (person picks), impact High or Medium, currencies chosen or all. Once per event. Free sees the event label only until an ad runs. Snooze applies. At most `CALENDAR_MAX_PER_HOUR` (10) an hour.
- Payments (Stripe, framework only): Checkout for Basic and Max, customer portal, webhook `/api/stripe/webhook` (signature checked, 5 minute tolerance, each event once). Needs `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICES` (now placeholders). Shown prices `PRICE_TEXT` ($9 / $19) are bogus. A person whose payment is late keeps the plan until Stripe cancels it.
- Trial periods (off: `TRIAL_ENABLED=1` turns on): first trial `TRIAL1_DAYS` 14 days of `TRIAL_PLAN` (max), a second `TRIAL2_DAYS` 30 days. Then the person goes back to Free. The numbers are placeholders.
- Phone-app push (Firebase, framework only): the store app registers a device code at `/api/push/device`; alerts go to web push and phone-app devices. Needs `FCM_PROJECT_ID` and `FCM_SERVICE_ACCOUNT`. A dead device code is removed. Never run against Google.
- `/terms` shows the person's language if a translation file exists, else English with a short note. The translation must be done by a person.
- Real-source check: `python -m app.selfcheck` on Railway tries each real source (Binance, news, calendar, push, Firebase, Telegram, Stripe, Whale Alert) and prints OK / FAILED / NOT SET for each.
- Common Strategy tab (Max only; every person switches on the ones they want, all start off; Basic and Free see the list and the Request button): 44 single and 17 mixes (61 in all) of the well-known indicator strategies, checked at every candle close on the person's pairs and timeframes. Each says bullish or bearish and gets its own small alert (separate from the normal signal alert), once per strategy and close; the last 100 are kept and shown. They are NOT part of the 255 signal names, the signal count, the history or the signal pages. A mix needs its first event within the last `window` candles (default 3) and the second event or state to hold now; it fires once, on the candle where it first holds. VWAP and VWAP mixes do nothing on a candle as long as the VWAP's own period (default 1d). EDITABLE: under each strategy Max has Settings (the numbers: lengths, levels, window), Save and Reset to default. Only numbers can be changed, not the rule; a new idea goes to the Request tab. Every number has a smallest and largest value (listed below); a whole-number setting takes whole numbers; a fast length must stay below its slow length and a low level below its high level; a bad value is refused with a message and nothing is saved. Numbers are saved per person (only what differs from the default), so one person's numbers never change another person's alerts; the server calculates once for each different set of numbers. The alert uses the person's own numbers and says which ones when they differ from the default. A move to a smaller plan hides but keeps the numbers. Two mixes use the app's own signals (RSI Divergence + Support / Resistance; OBV Cross + Trendline Break), so for them only the window (and the OBV length) can be changed. All default numbers are the usual textbook ones, used as placeholders; the limits are placeholders too. Defaults and limits live in `app/strategies.py`. The 13 that follow the app's own signals (Golden / Death Cross, Stochastic RSI, Bollinger Bounce and Squeeze, Donchian, Ichimoku, Supertrend, Parabolic SAR, Williams %R, Awesome, Anchored VWAP, Volume Profile, TTM Squeeze) give the same answer as the app's signal at the default numbers (tested). The owner can switch each strategy on or off per plan in the admin panel (a tick list on every plan card; the plan field is `strategy_keys`: none = every strategy, or only the ticked ones; it counts only when the plan's Common Strategy tab is On). A strategy that is switched off for a plan cannot be turned on, tested in the Backtest, used in a Mock Trade slot, scanned or alerted for that plan; a person's own saved choices stay and come back if the owner ticks it again. A promotion brings the other plan's ticks with it.
  - EMA 20: Price Cross: Price closes above (bullish) or below (bearish) the EMA 20. Numbers: EMA length 20 (2 to 500).
  - EMA Cross 9/21: EMA 9 crosses above (bullish) or below (bearish) EMA 21. Numbers: Fast 9 (2 to 400); Slow 21 (3 to 500).
  - EMA Cross 20/50: EMA 20 crosses above (bullish) or below (bearish) EMA 50. Numbers: Fast 20 (2 to 400); Slow 50 (3 to 500).
  - Golden / Death Cross (50/200): EMA 50 crosses above (Golden Cross) or below (Death Cross) EMA 200. Numbers: Fast 50 (2 to 400); Slow 200 (3 to 500).
  - MACD Signal Cross: The MACD line (12/26/9) crosses above or below its signal line. Numbers: MACD fast 12 (2 to 200); MACD slow 26 (3 to 400); MACD signal 9 (2 to 100).
  - MACD Zero Cross: The MACD line crosses above or below zero. Numbers: MACD fast 12 (2 to 200); MACD slow 26 (3 to 400).
  - RSI 30 / 70: RSI 14 climbs back above 30 (bullish) or falls back below 70 (bearish). Numbers: RSI length 14 (2 to 200); Low level 30 (1 to 98); High level 70 (2 to 99).
  - Stochastic Cross: Stochastic %K crosses %D below 20 (bullish) or above 80 (bearish). Numbers: %K length 14 (2 to 200); %D length 3 (1 to 50); Low level 20 (1 to 98); High level 80 (2 to 99).
  - Stochastic RSI Cross: Stochastic RSI (14/14/3/3) crosses up from below 20 (bullish) or down from above 80 (bearish). Numbers: RSI length 14 (2 to 200); Stochastic length 14 (2 to 200); %K smoothing 3 (1 to 50); %D smoothing 3 (1 to 50); Low level 20 (1 to 98); High level 80 (2 to 99).
  - Bollinger Band Bounce: Price pokes outside the lower band and closes back inside on a green candle (bullish), or the upper band on a red candle (bearish). Numbers: Length 20 (2 to 500); Width (x deviation) 2.0 (0.5 to 5.0).
  - Bollinger Squeeze Breakout: The bands were tight (narrowest 20% of the last 100 candles), then price closes outside them: up (bullish) or down (bearish). Numbers: Length 20 (2 to 500); Width (x deviation) 2.0 (0.5 to 5.0); Tight = lowest % of 100 candles 20 (1 to 50).
  - Keltner Channel Breakout: Price closes outside the Keltner channel (EMA 20, 2 x ATR 10): above (bullish) or below (bearish). Numbers: EMA length 20 (2 to 300); ATR length 10 (2 to 100); Width (x ATR) 2.0 (0.5 to 6.0).
  - Donchian 20 Breakout: Price closes above the 20-candle high (bullish) or below the 20-candle low (bearish). Numbers: Length 20 (2 to 300).
  - ADX +DI / -DI Cross: +DI crosses above -DI (bullish) or below it (bearish), ADX 14. Numbers: ADX length 14 (2 to 100).
  - Ichimoku Cloud and TK Cross: Price closes through the cloud, or the Tenkan crosses the Kijun (9/26/52). Numbers: Tenkan 9 (2 to 100); Kijun 26 (3 to 200); Senkou B 52 (4 to 400).
  - Supertrend Flip: The Supertrend (10/3) flips to up (bullish) or to down (bearish). Numbers: ATR length 10 (2 to 100); Factor (x ATR) 3.0 (0.5 to 10.0).
  - Parabolic SAR Flip: The Parabolic SAR dots flip below price (bullish) or above price (bearish). Numbers: Start 0.02 (0.001 to 0.5); Step 0.02 (0.001 to 0.5); Maximum 0.2 (0.01 to 1.0).
  - Williams %R: Williams %R 14 leaves oversold (-80, bullish) or overbought (-20, bearish). Numbers: Length 14 (2 to 200); Oversold level -80 (-99 to -2); Overbought level -20 (-98 to -1).
  - Awesome Oscillator Zero Cross: The Awesome Oscillator (5/34) crosses above or below zero. Numbers: Fast 5 (2 to 100); Slow 34 (3 to 300).
  - CCI 100: CCI 20 climbs back above -100 (bullish) or falls back below +100 (bearish). Numbers: Length 20 (2 to 200); Level 100 (20 to 400).
  - MFI 20 / 80: Money Flow Index 14 climbs back above 20 (bullish) or falls back below 80 (bearish). Numbers: Length 14 (2 to 200); Low level 20 (1 to 98); High level 80 (2 to 99).
  - Aroon Cross: Aroon Up (25) crosses above (bullish) or below (bearish) Aroon Down. Numbers: Length 25 (2 to 300).
  - Hull MA Turn: The Hull Moving Average (21) turns up (bullish) or down (bearish). Numbers: Length 21 (4 to 400).
  - KAMA Price Cross: Price closes above (bullish) or below (bearish) KAMA (10/2/30). Numbers: Length 10 (2 to 200); Fast 2 (1 to 50); Slow 30 (2 to 200).
  - Moving Average Ribbon: EMA 8, 13, 21, 34, 55, 89 line up and fan out: upward (bullish) or downward (bearish). Numbers: EMA 1 8 (2 to 500); EMA 2 13 (2 to 500); EMA 3 21 (2 to 500); EMA 4 34 (2 to 500); EMA 5 55 (2 to 500); EMA 6 89 (2 to 500).
  - Williams Alligator: The Alligator wakes up: lips above teeth above jaw (bullish), or the reverse (bearish). Lengths 13/8/5. Numbers: Jaw 13 (3 to 200); Teeth 8 (2 to 200); Lips 5 (2 to 200).
  - Chandelier Exit Flip: The Chandelier Exit (22, 3 x ATR) flips direction: up (bullish) or down (bearish). Numbers: Length 22 (2 to 300); Factor (x ATR) 3.0 (0.5 to 10.0).
  - Fisher Transform Turn: Fisher (9) crosses its trigger from an extreme low (bullish) or high (bearish). Numbers: Length 9 (2 to 200); Extreme level 1.0 (0.1 to 3.0).
  - Schaff Trend Cycle: STC (23/50/10) climbs above 25 (bullish) or falls below 75 (bearish). Numbers: Fast 23 (2 to 200); Slow 50 (3 to 400); Cycle 10 (2 to 100); Low level 25 (1 to 98); High level 75 (2 to 99).
  - Connors RSI: Connors RSI (3/2/100) rebounds from below 10 (bullish) or falls back from above 90 (bearish). Numbers: RSI length 3 (2 to 50); Streak length 2 (2 to 50); Rank length 100 (10 to 400); Low level 10 (1 to 98); High level 90 (2 to 99).
  - WaveTrend Cross: WaveTrend (10/21) crosses up below -53 (bullish) or crosses down above +53 (bearish). Numbers: Channel length 10 (2 to 100); Average length 21 (2 to 200); Level 53 (10 to 150).
  - QQE Flip: The smoothed RSI crosses the QQE line: up (bullish) or down (bearish). Numbers: RSI length 14 (2 to 100); Smoothing 5 (1 to 50); Factor 4.236 (1.0 to 10.0).
  - OBV Cross: On-Balance Volume crosses above (bullish) or below (bearish) its 20-candle average. Numbers: Average length 20 (2 to 300).
  - Pivot Point Reclaim: Price closes above (bullish) or below (bearish) the pivot of the previous UTC day. Numbers: Days used 1 (1 to 7).
  - VWAP Reclaim: Price closes above (bullish) or below (bearish) the VWAP of the day (UTC). Not for candles as long as the VWAP's day. Numbers: Restart every (hours) 24 (1 to 168).
  - Anchored VWAP: Price bounces from, or breaks through, the VWAP anchored at the last swing. Numbers: Swing size (x ATR) 2.5 (1.0 to 8.0).
  - Volume Profile Breakout: Price closes out of the value area (70%) of the volume profile of the last 100 candles: above (bullish) or below (bearish). Numbers: Candles in the profile 100 (20 to 500); Price steps 40 (10 to 200); Value area % 70 (50 to 95).
  - ATR Trailing Stop Flip: Price closes through the ATR trailing stop (14, 3 x ATR): up (bullish) or down (bearish). Numbers: ATR length 14 (2 to 100); Factor (x ATR) 3.0 (0.5 to 10.0).
  - Renko Reversal: Renko bricks (size = ATR 14) turn: the first up brick after down bricks (bullish), or the reverse (bearish). Numbers: ATR length 14 (2 to 100); Brick (x ATR) 1.0 (0.2 to 5.0).
  - TTM Squeeze Release: The squeeze (Bollinger inside Keltner) lasts 6 candles or more, then ends: price pushes up (bullish) or down (bearish). Numbers: Bollinger length 20 (2 to 200); Bollinger width 2.0 (0.5 to 5.0); Keltner length 20 (2 to 200); Keltner width 1.5 (0.5 to 5.0); Least squeeze candles 6 (1 to 50).
  - Squeeze Momentum Zero Cross: The squeeze momentum (20) crosses above (bullish) or below (bearish) zero. Numbers: Length 20 (2 to 200).
  - CRT (Candle Range Theory): A big range candle; the next candle goes past its low and closes back inside (bullish), or goes past its high and closes back inside (bearish). A candle that takes both sides says nothing. Numbers: Range candle at least (x ATR) 1.5 (0.0 to 10.0); Candles to close back (1 = the next one) 1 (1 to 3).
  - Silver Bullet (New York): A fair value gap forms (all 3 candles) inside the New York window, 10:00 to 11:00 by default (daylight saving time is followed); the first return into the gap inside the same window says bullish (gap up) or bearish (gap down). A gap is dropped when a candle closes through it. Only for 1m to 30m candles. Numbers: Window starts (New York hour) 10 (0 to 23); Window length (hours) 1 (1 to 4); the window must end by midnight.
  - Power of 3 (Accumulate, Manipulate, Distribute): On the UTC day the first 8 hours (from 00:00) make a range (at least 3 candles). Price then sweeps ONE side and closes back inside, and the alert comes when it closes past the middle of the range, away from the sweep: bullish after a low sweep, bearish after a high sweep. Once a day; if both sides are swept the day gives nothing. Only for candles under 4h. Numbers: Range hours 8 (1 to 12).
  - EMA Cross + RSI: EMA 9/21 cross, and RSI 14 is on the same side of 50. Numbers: Fast 9 (2 to 400); Slow 21 (3 to 500); Window (candles) 3 (1 to 10); RSI length 14 (2 to 200); RSI level 50 (1 to 99).
  - EMA Cross + ADX: EMA 9/21 cross, and ADX 14 is above 25 (a real trend). Numbers: Fast 9 (2 to 400); Slow 21 (3 to 500); Window (candles) 3 (1 to 10); ADX length 14 (2 to 100); ADX level 25 (1 to 99).
  - MACD Cross + RSI: MACD signal cross, and RSI 14 is on the same side of 50. Numbers: MACD fast 12 (2 to 200); MACD slow 26 (3 to 400); MACD signal 9 (2 to 100); Window (candles) 3 (1 to 10); RSI length 14 (2 to 200); RSI level 50 (1 to 99).
  - MACD Cross + EMA 200: MACD signal cross in the direction of the EMA 200 (price above it for bullish, below for bearish). Numbers: MACD fast 12 (2 to 200); MACD slow 26 (3 to 400); MACD signal 9 (2 to 100); Window (candles) 3 (1 to 10); EMA length 200 (2 to 500).
  - Bollinger + RSI: A Bollinger band bounce, and RSI 14 was at 30 or lower (bullish) or 70 or higher (bearish) in the last 3 candles. Numbers: Bollinger length 20 (2 to 500); Bollinger width 2.0 (0.5 to 5.0); Window (candles) 3 (1 to 10); RSI length 14 (2 to 200); RSI low level 30 (1 to 98); RSI high level 70 (2 to 99).
  - Bollinger Squeeze + Volume: A Bollinger squeeze breakout and a volume breakout (2 x the average volume, beyond the 20-candle high or low) in the same direction. Numbers: Bollinger length 20 (2 to 500); Bollinger width 2.0 (0.5 to 5.0); Tight = lowest % of 100 candles 20 (1 to 50); Window (candles) 3 (1 to 10); Volume average length 20 (2 to 200); Volume x average 2.0 (1.0 to 10.0); Breakout candles 20 (2 to 200).
  - Stochastic + MACD: Stochastic cross, and the MACD histogram is on the same side of zero. Numbers: %K length 14 (2 to 200); %D length 3 (1 to 50); Low level 20 (1 to 98); High level 80 (2 to 99); Window (candles) 3 (1 to 10); MACD fast 12 (2 to 200); MACD slow 26 (3 to 400); MACD signal 9 (2 to 100).
  - Ichimoku + RSI: Ichimoku cloud break or TK cross, and RSI 14 is on the same side of 50. Numbers: Tenkan 9 (2 to 100); Kijun 26 (3 to 200); Senkou B 52 (4 to 400); Window (candles) 3 (1 to 10); RSI length 14 (2 to 200); RSI level 50 (1 to 99).
  - VWAP + EMA 50: VWAP reclaim, and price is on the same side of the EMA 50. Not for candles as long as the VWAP's day. Numbers: VWAP restarts every (hours) 24 (1 to 168); Window (candles) 3 (1 to 10); EMA length 50 (2 to 500).
  - VWAP + RSI: VWAP reclaim, and RSI 14 is on the same side of 50. Not for candles as long as the VWAP's day. Numbers: VWAP restarts every (hours) 24 (1 to 168); Window (candles) 3 (1 to 10); RSI length 14 (2 to 200); RSI level 50 (1 to 99).
  - Squeeze Release + Momentum: The squeeze ends, and the squeeze momentum points the same way. Numbers: Bollinger length 20 (2 to 200); Bollinger width 2.0 (0.5 to 5.0); Keltner length 20 (2 to 200); Keltner width 1.5 (0.5 to 5.0); Least squeeze candles 6 (1 to 50); Window (candles) 3 (1 to 10).
  - Parabolic SAR + ADX: Parabolic SAR flip, and ADX 14 is above 25. Numbers: SAR start 0.02 (0.001 to 0.5); SAR step 0.02 (0.001 to 0.5); SAR maximum 0.2 (0.01 to 1.0); Window (candles) 3 (1 to 10); ADX length 14 (2 to 100); ADX level 25 (1 to 99).
  - MA Ribbon + MACD: The EMA ribbon fans out, and the MACD histogram is on the same side of zero. Numbers: EMA 1 8 (2 to 500); EMA 2 13 (2 to 500); EMA 3 21 (2 to 500); EMA 4 34 (2 to 500); EMA 5 55 (2 to 500); EMA 6 89 (2 to 500); Window (candles) 3 (1 to 10); MACD fast 12 (2 to 200); MACD slow 26 (3 to 400); MACD signal 9 (2 to 100).
  - RSI Divergence + Support / Resistance: An RSI divergence and a support or resistance signal in the same direction (the app's own signals; only the window can be changed). Numbers: Window (candles) 3 (1 to 10).
  - Donchian Breakout + ATR Stop: A Donchian 20 breakout and an ATR trailing stop flip in the same direction. Numbers: Donchian length 20 (2 to 300); ATR length 14 (2 to 100); Factor (x ATR) 3.0 (0.5 to 10.0); Window (candles) 3 (1 to 10).
  - OBV Cross + Trendline Break: OBV crosses its average, and a trendline is broken in the same direction (the app's own trendline signal; the OBV length and window can be changed). Numbers: OBV average length 20 (2 to 300); Window (candles) 3 (1 to 10).
  - Liquidity Sweep + FVG: A liquidity sweep and a new fair value gap in the same direction within the window (the app's own ICT signals; only the window can be changed). Numbers: Window (candles) 3 (1 to 10).
- Accounts (after the audit). Sign-up shows "You must be 18 years old or older". Changing the password logs out every other device (session number). The admin may block a person: logged out everywhere, cannot log in, their Mock Trade slots pause and are unshared; unblocking lets them log in again (slots stay paused). Deleting an account first ends the paid subscription at Stripe; if Stripe cannot be reached or refuses, the account is NOT deleted and the person is told to try again. "Download my data" (password asked, 5 an hour) gives the person's own rows without password hash, keys or tokens. Each acceptance saves a fingerprint of the exact texts in force; the texts are kept in `terms_text`. The notice, the data list, who handles data, rights, retention, paid plans and the liability wording are in `terms.html` and need a lawyer's review.
- Outside data switches: `NEWS_ON`, `CALENDAR_ON`, `WHALES_ON` (default on). Off = the tab disappears, the route answers 403 and nothing is fetched.
- Mock Trade (Mock Trade tab; Max for now: plan key `mock_slots`, 3). Pretend trades on live prices; the code is `mock_trade.py`. Information only: nothing is ever sent to an exchange.
  - A slot has a pair and timeframe (both must be on the person's own list), a source (one signal choice, a Common Strategy with its ready or changed numbers, or one of the person's rules; a rule cannot be shared or copied), a start balance (10 to 100,000,000, default 1,000) and these numbers: way to trade (follow, long only, short only, reverse, all long, all short: the same choices as the Backtest), margin 1 to 10,000,000, leverage 1 to 125, stop and trailing stop (none, percent or ATR), target (none, percent, ATR or R), longest time 0 to 500 candles, close on the opposite entry, fee % and slippage %, and whether to alert on open and on close.
  - An entry is looked for when a candle closes, the same way the Backtest finds it. The trade opens at the live Binance price if it is not older than 60 seconds, otherwise at the candle close. One trade at a time per slot. If the balance is less than the margin the slot pauses itself and says so.
  - Size = margin x leverage / entry price. Liquidation price = entry x (1 - side x (1/leverage - maintenance margin)); the maintenance margin is 0.5% (a placeholder). A liquidation loses the whole margin.
  - A trade closes on the first of: liquidation, stop, trailing stop, target, the opposite entry, the longest time, or Close now. Prices are checked every 5 seconds and the whole candle (its high and low) is checked at each close, so a wick between two readings is not missed. If one candle reaches both the stop and the target, the stop counts. A stop or trailing stop is a market order (it exits at the price seen if that is worse than the level), a target is a limit order at its level.
  - Sharing: the person may share a set-up so others can copy it, and may also show the results; the email is never shown, only a trader name. The owner (`ADMIN_EMAILS`) can see every slot and its results. The person must accept the Mock Trade terms in the tab before making, sharing or copying a slot.
- Chart tab (show-only; for now every plan has all of it: plan keys `chart`, `chart_types`, `chart_layouts` in `plans.py` are the switches to limit it later): the candles of a pair and timeframe the person watches (last 300 by default, up to 1000), drawn as Candles, Bars, Line, Area, Heikin Ashi or Renko, with volume, a price and a time axis, a last-price line and a read-out of the tapped candle. Drag to move, pinch or wheel to zoom. The signals found are marked on the candle they formed on: triangle up = bullish, triangle down = bearish, diamond = mixed, grey circle = locked (a plan with ads sees only a count until the ad has run); only the signals that person may see are marked (same rule as the History tab). Tap a mark to read the signal under the chart. Tapping an alert opens the chart on that pair and timeframe with the signal candle in the middle and its text under the chart (a plan without the chart still gets the signal page). Every signal page has an Open on chart button. Heikin Ashi is worked out from the candles (the first open is (open+close)/2, then the usual rule). Renko brick size = the latest ATR 14 (so the whole Renko chart is redrawn when the ATR changes); a new brick needs a whole brick beyond the last close, a reversal needs two. Saved layouts: a name plus pair, timeframe, type and indicators (with their numbers), at most `chart_layouts` per person (10 is a placeholder); the same name (any case) replaces the old one. Under every chart: "Information only. What you do with it is your own responsibility." The chart is drawn by the app itself (`app/static/chart.js`, no outside code); data comes from the candles already stored. Not on a chart yet: drawing tools, several charts on one screen.
- Not built: a real store app (needs developer accounts, see `mobile/README.md`).

## Not built (say if you want them, with the rule)
Gann; Diamond top/bottom, broadening (megaphone); Inverted Cup and Handle; Elliott triangles, flats, diagonals;
harmonic Shark, Cypher, 5-0; ICT time-based ideas other than the Silver Bullet window (kill zones); gap candlestick patterns.

- Indicators on the chart (show-only; for now every plan has all 23; plan keys `chart_indicators` (None = all, or a list of keys) and `chart_ind_max` (None = the server limit of 12 at once) in `plans.py` are the switches to limit it later): an Indicators button on the Chart tab. The person adds as many as wanted (the same one may be added twice, for example two EMAs), each with its own numbers (Settings: a smallest and largest value for every number, Apply, Reset to default). Indicators are only drawn: they never change a signal or an alert. They are worked out on the real candles by the server (same calculations as the signals, every value uses candles up to that candle only), so on Heikin Ashi the lines are those of the real candles; they are not drawn on Renko (a note says so). Saved layouts remember the indicators and their numbers. Donchian Channel draws the high and low of the n candles BEFORE each candle (what the Donchian alert looks at). Ichimoku draws Tenkan, Kijun and the cloud (Span A and B drawn k candles forward as worked out k candles earlier); the lagging line is not drawn. The default numbers and limits are placeholders:
  On the price chart:
  - EMA: Length 20 (2 to 500)
  - SMA: Length 20 (2 to 500)
  - WMA: Length 20 (2 to 500)
  - Hull MA: Length 21 (2 to 500)
  - Bollinger Bands: Length 20 (2 to 500); Width (x deviation) 2.0 (0.5 to 5.0)
  - Keltner Channel: EMA length 20 (2 to 300); ATR length 10 (2 to 100); Width (x ATR) 2.0 (0.5 to 6.0)
  - Donchian Channel: Length 20 (2 to 300)
  - Supertrend: ATR length 10 (2 to 100); Factor (x ATR) 3.0 (0.5 to 10.0)
  - Parabolic SAR: Start 0.02 (0.001 to 0.5); Step 0.02 (0.001 to 0.5); Maximum 0.2 (0.01 to 1.0)
  - Ichimoku: Tenkan 9 (2 to 100); Kijun 26 (3 to 200); Senkou B 52 (4 to 400)
  - VWAP: Restart every (hours) 24 (1 to 168)
  - Pivot Points: Days used 1 (1 to 7)
  In a panel under the chart:
  - RSI: Length 14 (2 to 200); Low level 30 (1 to 98); High level 70 (2 to 99)
  - MACD: Fast 12 (2 to 200); Slow 26 (3 to 400); Signal 9 (2 to 100)
  - Stochastic: %K length 14 (2 to 200); %D length 3 (1 to 50); Low level 20 (1 to 98); High level 80 (2 to 99)
  - Stochastic RSI: RSI length 14 (2 to 200); Stochastic length 14 (2 to 200); %K smoothing 3 (1 to 50); %D smoothing 3 (1 to 50); Low level 20 (1 to 98); High level 80 (2 to 99)
  - ADX +DI -DI: Length 14 (2 to 100); Level 25 (1 to 99)
  - ATR: Length 14 (2 to 200)
  - CCI: Length 20 (2 to 200); Level 100 (20 to 400)
  - MFI: Length 14 (2 to 200); Low level 20 (1 to 98); High level 80 (2 to 99)
  - OBV: no numbers
  - Williams %R: Length 14 (2 to 200); Oversold level -80 (-99 to -2); Overbought level -20 (-98 to -1)
  - Awesome Oscillator: Fast 5 (2 to 100); Slow 34 (3 to 300)

  Added later (the standard ones of TradingView; same rules: only drawn, not on Renko, never change a signal or alert; up to 12 on one chart). On the price chart:
  - DEMA: Length 20 (2 to 500)
  - TEMA: Length 20 (2 to 500)
  - VWMA: Length 20 (2 to 500)
  - Linear Regression: Length 100 (2 to 500)
  - Moving Average Envelope: Length 20 (2 to 500); Percent 10.0 (0.1 to 50.0)
  - Zig Zag: Smallest swing (%) 5.0 (0.1 to 50.0)
  - Williams Fractals: Candles each side 2 (1 to 10)
  - Anchored VWAP: Look back (candles) 200 (10 to 1000); Anchor (0 = lowest low, 1 = highest high) 0 (0 to 1)
  In a panel under the chart:
  - Aroon: Length 14 (2 to 200)
  - Aroon Oscillator: Length 14 (2 to 200)
  - Vortex: Length 14 (2 to 200)
  - TRIX: Length 18 (2 to 200)
  - Choppiness Index: Length 14 (2 to 200)
  - Rate of Change: Length 9 (1 to 400)
  - Momentum: Length 10 (1 to 400)
  - Ultimate Oscillator: Fast 7 (2 to 100); Middle 14 (3 to 200); Slow 28 (4 to 400)
  - Coppock Curve: ROC long 14 (2 to 200); ROC short 11 (1 to 200); WMA length 10 (2 to 100)
  - Know Sure Thing: ROC 1 10 (1 to 200); ROC 2 15 (1 to 300); ROC 3 20 (1 to 400); ROC 4 30 (1 to 500); Smoothing 1 10 (1 to 100); Smoothing 2 10 (1 to 100); Smoothing 3 10 (1 to 100); Smoothing 4 15 (1 to 100); Signal 9 (1 to 100)
  - Fisher Transform: Length 9 (2 to 200)
  - Percentage Price Oscillator: Fast 12 (2 to 200); Slow 26 (3 to 400); Signal 9 (2 to 100)
  - Chaikin Money Flow: Length 20 (2 to 200)
  - Accumulation/Distribution: no numbers
  - Chaikin Oscillator: Fast 3 (1 to 100); Slow 10 (2 to 300)
  - Force Index: Length 13 (1 to 200)
  - Volume Oscillator: Fast 5 (1 to 100); Slow 10 (2 to 300)
  - Bollinger %B: Length 20 (2 to 500); Width (x deviation) 2.0 (0.5 to 5.0)
  - Bollinger Bandwidth: Length 20 (2 to 500); Width (x deviation) 2.0 (0.5 to 5.0)
  - Standard Deviation: Length 20 (2 to 300)
  - Historical Volatility: Length 10 (2 to 300)
  Notes on the added ones:
  - Zig Zag, Williams Fractals and Anchored VWAP are worked out looking back from the newest candle, so the newest part can change as new candles come (the other 49 never change after a candle closes).
  - Zig Zag: straight pieces between swings that moved at least the chosen percent; a swing is confirmed by a candle AFTER its high or low; the last piece goes to the newest extreme and is not final.
  - Williams Fractals: a high above the chosen number of highs on each side (a low below the lows); ties do not count; known only that many candles later, so the newest candles show none yet.
  - Anchored VWAP: starts at the lowest low (or the highest high) of the last N candles and runs to the newest candle. The anchor is chosen by these numbers, not by tapping a candle.
  - Aroon Oscillator is Aroon Up minus Aroon Down. DMI (+DI / -DI) is already inside "ADX +DI -DI". Historical Volatility is the standard deviation of the candle-to-candle log change, scaled to a year of the candle length, in percent. Bollinger Bandwidth is (upper - lower) / middle (not times 100).
  - Volume Profile is not built (it needs a different kind of chart).

- Market tab (show-only; for now every plan has it; plan keys `market` (True/False), `watchlist_pairs` (20), `market_alerts` (20) and `screeners` (10) in `plans.py` are the switches to limit it later). Four parts: Watchlist, Top movers, Screener, Alerts. It looks at ALL coins on the list (not only the ones a person watches), so the numbers are read for every coin, whoever has it.
  Where the numbers come from:
  - 24h numbers (price, 24h change %, 24h volume in USD, 24h high, 24h low) are Binance's own, read for every coin in one call every 10 seconds (`MARKET_POLL_SECONDS`). Real streaming prices are not built (KIV).
  - Candles: the last 600 closed candles of every coin on 1h, 4h and 1d (`MARKET_TFS`, `MARKET_CANDLES_KEEP`), kept in their own table (`market_candles`) apart from the candles the signals use. New candles are looked for every 60 seconds (`MARKET_SYNC_SECONDS`), only after a candle has closed. Every number worked out from candles uses the last CLOSED candle and the ones before it, never the open one.
  - 1h and 4h change: the price now against the stored price nearest to that moment (1 hour or 4 hours back); if the nearest stored price is more than 30 minutes away from that moment, the change shows a dash. Prices are kept 25 hours and, after a restart, are started again from the hourly candles (so for a short time the 1h and 4h change can be up to 30 minutes off). The 24h change is Binance's own number.
  Watchlist: the person stars coins (up to `watchlist_pairs`, never more than the coins on the list). Columns: Pair, Price, 24h change, 24h volume, RSI 14 and Trend, for the timeframe chosen (1h, 4h or 1d). RSI is of the last closed candle. Trend is Up when the price is above the EMA 50 of the last closed candle, else Down (a dash when there are not enough candles). Tap a column name to sort (tap again to turn it round); tap a pair to open its chart. The chart tab opens for ANY coin on the list on 1h, 4h and 1d, not only the person's own pairs.
  Top movers (windows 1h, 4h, 24h; top 10 of each):
  - Gainers: biggest rise in the window. Losers: biggest fall. Equal numbers are listed by pair name.
  - Most active: 24h = 24h volume (Binance). 1h or 4h = the money traded in the last 1 or 4 closed hourly candles (close x volume added up).
  - Most volatile: 24h = (24h high - 24h low) / 24h low. 1h or 4h = (highest high - lowest low) / lowest low of the last 1 or 4 closed hourly candles.
  - A coin whose number cannot be told yet (for example no price stored for that moment) is left out of that list.
  Screener: the person picks a timeframe and adds up to 10 filters; a coin must pass ALL of them (AND). Each filter has numbers the person can change (a smallest and largest value for each). The list shows the coins that pass, biggest 24h volume first, with price, 24h change, volume and RSI. A coin with no 24h numbers, or (for a candle filter) no candles, never passes. Saved screeners (up to `screeners`) keep the name, timeframe and filters; the same name (any capital letters) replaces the old one. The 19 filters:
  - 24h change above: The coin is up more than this many % in 24 hours. Numbers: 24h change above (%) 5.0 (-100.0 to 1000.0)
  - 24h change below: The coin is down more than this many % (or up less) in 24 hours. Numbers: 24h change below (%) -5.0 (-100.0 to 1000.0)
  - 24h volume above: The coin traded more than this much in 24 hours (million USD). Numbers: 24h volume above (million USD) 100.0 (0.0 to 1000000.0)
  - Near the 24h high: The price is within this many % of the 24h high. Numbers: Within (% of the 24h high) 1.0 (0.01 to 50.0)
  - Near the 24h low: The price is within this many % of the 24h low. Numbers: Within (% of the 24h low) 1.0 (0.01 to 50.0)
  - RSI above: RSI of the last closed candle is above the level. Numbers: RSI length 14 (2 to 200); Level 70 (1 to 99)
  - RSI below: RSI of the last closed candle is below the level. Numbers: RSI length 14 (2 to 200); Level 30 (1 to 99)
  - Price above EMA: The last close is above the EMA. Numbers: EMA length 50 (2 to 500)
  - Price below EMA: The last close is below the EMA. Numbers: EMA length 50 (2 to 500)
  - Fast EMA above slow EMA: The fast EMA is above the slow EMA (an up trend). Numbers: Fast EMA 50 (2 to 400); Slow EMA 200 (3 to 500)
  - Fast EMA below slow EMA: The fast EMA is below the slow EMA (a down trend). Numbers: Fast EMA 50 (2 to 400); Slow EMA 200 (3 to 500)
  - MACD above its signal: The MACD line is above its signal line. Numbers: MACD fast 12 (2 to 200); MACD slow 26 (3 to 400); MACD signal 9 (2 to 100)
  - MACD below its signal: The MACD line is below its signal line. Numbers: MACD fast 12 (2 to 200); MACD slow 26 (3 to 400); MACD signal 9 (2 to 100)
  - ADX above: ADX of the last closed candle is above the level (a strong trend). Numbers: ADX length 14 (2 to 100); Level 25 (1 to 99)
  - Close above the Bollinger band: The last close is above the upper Bollinger band. Numbers: Length 20 (2 to 300); Width (x deviation) 2.0 (0.5 to 5.0)
  - Close below the Bollinger band: The last close is below the lower Bollinger band. Numbers: Length 20 (2 to 300); Width (x deviation) 2.0 (0.5 to 5.0)
  - New high: The last closed candle made a higher high than the candles before it. Numbers: Candles 20 (2 to 300)
  - New low: The last closed candle made a lower low than the candles before it. Numbers: Candles 20 (2 to 300)
  - A signal was found: The app found a signal for this coin in the last candles (only coins somebody watches have signals). Numbers: Last candles 3 (1 to 50)
  Alerts (use the same phone and Telegram channels, snooze and repeat rule as the others; the text says what happened; the tap opens the Market tab). Each person can have `market_alerts` active at once; a screener alert counts as one:
  - New 24h high / New 24h low (a pair): fires once, when the price reaches the 24h high (or low) after it was at least 0.1% away from it. If the price is already at the high when the alert is made, it waits until the price has been away from it first. One time only.
  - RSI crosses up / down (a pair, a timeframe, RSI length and a level): looks at each newly closed candle once; fires once when RSI of that candle is above the level while the candle before was at or below it (down: below the level while the one before was at or above). One time only. The candle that was last when the alert was made never fires it.
  - A pair enters a top list (window, list and N, default 10): tells when a coin comes into the top N of the chosen list (it was not in it at the check before). The first check only records the list. It keeps watching (it is not one-time).
  - Any pair moves more than X% (window, default 5%): tells for each coin whose move in the window is X% or more up or down; each coin once per window length (a coin that moved is not told again for 1 hour, 4 hours or 24 hours). It keeps watching. At most 5 coins are told per check; the rest at the next check.
  - A new pair starts to match a saved screener: tells once when a coin that did not match at the last check matches now. When the alert is switched on, the coins that already match are not told. It keeps watching until switched off. At most 5 coins per check.
  Price crossing a level and a move of X% within N minutes on one coin are the Live tab's alerts (5 minutes to 24 hours); the Market tab does not repeat them. The Free Pack has no Live alerts for now (`live_alerts` 0), so Free has the Market tab but not those two until limits are decided.
  The 'a signal was found' filter counts a signal found for that coin on that timeframe in the last N candles; only coins somebody watches have signals, so it can only find those.
  Not built: streaming prices, more than 50 coins, more than these 19 filters, several watchlists (all KIV).

- Alert extras (for Live alerts and Market alerts; for now every plan has them; plan keys `alert_extras` (own note, end time, silent) and `live_range` (the range alert) in `plans.py` are the switches to limit it later). They do not apply to the signal alerts (those are automatic) and not to the "new pair matches a screener" alert. Nothing here trades or sends an order: the app only tells the person, who decides what to do and where.
  - Own note: up to 100 letters of plain text (extra spaces are squeezed to one; no control characters). It is shown in the alert on the phone and in Telegram, under the first line: "Note: ...".
  - Ends by itself: the person picks 1 hour, 4 hours, 24 hours, 7 days, 30 days or no end. When the time is reached (at that second) the alert stops WITHOUT telling, even if its level is reached at the same moment, and is listed as "Ended without firing". An ended alert gives its place back (it no longer counts in the limit). It is checked at every reading, about every 5 seconds for Live alerts and every 10 seconds for Market alerts.
  - Silent: per alert, on or off. Telegram: the message arrives without a sound (Telegram's own silent message). Phone push (web or app): the notification is marked silent. The phone decides the final behaviour; the Android app version asks for a low priority notification without the default sound. The silent mark is also kept when the alert is sent again by the snooze. Silent has not been tested on a real phone (only checked in the messages we send).
  - Range alert (Live tab, price only): the person gives a low and a high (low above 0, below the high, at most 1,000,000,000,000). The edges count as inside.
    - Enters a range: fires when the price goes from outside the range to inside it. If the price is already inside when the alert is made (or when no price has been read yet), it first waits until the price has been outside.
    - Leaves a range: fires when the price goes from inside the range to outside it (either side). If the price is outside when the alert is made, it first waits until the price has been inside.
    - One time only, like the other Live alerts. The text says "BTCUSDT Price entered 68,000.00 to 70,000.00" or "left".
  - Not built (by decision): webhook and any link that makes a trade on another platform; email and SMS alerts are left for later.

- Chart drawings (Chart tab, Draw button; for now every plan has them; plan key `chart_drawings` in `plans.py` = how many drawings a person may keep on one pair, 0 = none, 50 is a placeholder). They are only drawn: they never send an alert and never trade (`app/drawings.py`).
  - Tools: Trend line, Ray (goes on to the right), Horizontal line (at a price), Vertical line (at a time), Rectangle, Fib retracement (0, 0.236, 0.382, 0.5, 0.618, 0.786, 1; 0 at the second point, 1 at the first), Note (up to 60 letters) and Measure.
  - How to draw: pick a tool, then drag from the first point to the second, or tap the first point and tap the second. A horizontal line, a vertical line and a note take one tap. After a drawing is placed the tool switches off and the new drawing is selected.
  - Select and change: tap a drawing to select it. Drag its dots to move one point, or drag its body to move all of it. Choose a colour (blue, green, red, orange, purple, grey) to change it. "Delete selected" removes it; "Clear all on this pair" removes every drawing on the pair. Tap an empty place to unselect.
  - A drawing belongs to one person and one pair and shows on every timeframe of that pair (its points are a time and a price). People cannot see or change each other's drawings. The pair must be on the person's list (or on the catalog, when the plan has the Market tab).
  - Measure is not saved: it shows the price change, the percent and the number of candles between two points, and goes away when another tool is chosen or the Draw box is closed.
  - Drawings are not shown on Renko (its bricks are not one per candle); they come back on the other chart types.
  - Numbers are checked by the server: a time between the year 2000 and 2100, a price above 0 and at most 1,000,000,000,000, the right number of points for the tool, a note with words, a colour from the list.
  - Not built: more tools (arrows, channels, pitchfork), line width or style, magnet, undo, drawings shared between people, an alert when the price touches a drawing.

- Replay (Chart tab, Replay button; for now every plan has it; plan key `replay` in `plans.py`). Watch the chart candle by candle from an earlier point. Show-only: nothing is sent and nothing trades.
  - Start: tap "Tap a candle to start" and then tap a candle (the chart can be dragged first to find it), or choose "50 / 100 / 200 candles ago". Candles shown = the candles up to and including the chosen one.
  - Controls: Back 1, Play / Pause, Forward 1, speed 1x, 2x, 5x or 10x (candles per second), Exit replay. Play stops at the latest candle and says so. Back 1 stops at the first candle.
  - What is shown at a point: only the candles up to it, the signals marked on those candles, and the indicator lines up to it (they only look back, so the numbers are the same as they were at that point). Drawings stay as they are.
  - Left out in replay: Zig Zag, Williams Fractals and Anchored VWAP. They look back from the newest candle, so up to a point they would show what came later. The box says so when one of them is on.
  - Replay works on the candles the chart already has (the same number the chart shows). Changing the pair, timeframe, chart type or indicators ends the replay. Not available on Renko.
  - Not built: replay on a chosen date and time, replay of several candles at once, practice orders in replay (the app does not trade).

- Backtest (Backtest tab; for now every plan has it; plan keys `backtest` (on/off), `backtest_saved` (how many set-ups a person may keep, 10 is a placeholder) and `backtest_history` (how many of the newest candles are used, 0 = all) in `plans.py`). It shows what would have happened on the past candles if a trade had been taken every time something showed up. A study of the past: show-only, nothing is sent and nothing trades.
  - What to test (one of three): Signals (family, direction and word, the same three choices as a part of My Rules; "Any / any / empty" = every signal, found with the same count-once rule as live), one Common Strategy with its own numbers (needs the Strategies in the plan), or one of the person's own rules.
  - Pair and timeframe: the person's own list, and with the Market tab any pair on the catalog on the Market timeframes (then only the shorter Market history exists and the result says so). At least WARMUP + 60 candles are needed.
  - Way to trade (every choice is the person's): Follow the signal (bullish = long, bearish = short), Long only, Short only, Reverse, Every signal long, Every signal short. A signal with no direction is skipped, except in the two "every signal" choices. A rule's direction is the one its parts ask for when they agree; mixed or none = no direction.
  - A trade: in at the close of the signal candle. Out at the first of: stop, target, trailing stop, the opposite signal (only if chosen), `hold` candles later (1 to 500), or the last candle. Only candles after the entry are used for the exit and only candles up to the entry for the entry, so nothing looks ahead.
  - Stop, target and trailing stop: each is off, or a number of ATR(14) at entry (up to 20), or a percent (0.1 to 50). A target can also be a multiple of the stop (R, up to 20; needs a stop). A candle that only touches a level counts as reaching it. If one candle reaches both the stop and the target, the stop is taken (the careful choice). The trailing distance is fixed at entry and follows the best price after each candle.
  - Money: size of each trade 1 to 100 percent; one at a time (optionally growing with the wins) or every signal (fixed size, trades may overlap). A fee on each side (0 to 2 percent). Slippage (0 to 2 percent) against the person on each market exit; a target is a limit order, so no slippage. Start money is 10,000 and a person cannot lose more than all of it.
  - Dates: optional From and To (UTC, whole days). "Keep the last part aside" (10 to 90 percent) shows the first part (in-sample) and the rest (out-of-sample) separately. "Also try other hold times" shows holds 1, 2, 3, 5, 10, 20, 30, 50 and 100.
  - Result: trades, win rate, average trade, total return, just holding, worst drop, profit factor, average R, best and worst, average win and loss, longest win and loss runs, average candles held, time in a trade, signals found, skipped (no direction, already in a trade) and candles tested; money-over-time, drop-from-high and result-spread charts; breakdowns by side, year, month, weekday, hour (UTC), why it ended and (for signals) which signal; the latest 300 trades; a CSV of up to 20,000 trades (a cell that a spreadsheet would read as a formula gets a quote in front). A result with fewer than 30 trades carries a warning.
  - A run is a background job (a person may have 4 at once, results are kept 30 minutes, only their owner can read them). A bad choice is refused at once. At most 20 runs a minute.
  - Saved set-ups: a name (up to 40 letters), pair, timeframe, what to test and every number. Load puts them back in the form; they do not run by themselves.
  - Not built: leverage and liquidation, a sweep of stop or target values, funding costs, several pairs at once, testing a chosen date in Replay, shared results.

- Email alerts (Alerts tab, "Email alerts" box; Max for now: plan keys `email_alerts` (True/False) and `email_per_day` (most emails one person gets a day, 50 is a placeholder; a daily summary counts as one) in `plans.py`). A third way to be told, next to the phone push and Telegram. Information only, like every alert. The code is `email_alerts.py`; it is hooked into every alert path in `notify.py`.
  - The provider is a setting, not a decision made in the code: `EMAIL_PROVIDER` = resend, sendgrid, mailgun or smtp (Amazon SES works through smtp), with `EMAIL_FROM` (an address on a domain verified with the provider), `PUBLIC_URL` (the links in the emails), and the provider's own keys (`EMAIL_API_KEY`; `MAILGUN_DOMAIN` and `MAILGUN_API`; `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_SECURITY` = starttls, ssl or none). Optional `EMAIL_FROM_NAME` (default the app name) and `EMAIL_REPLY_TO`. With none set, email is off: the box says "Email alerts are not set up yet" and nothing is sent. Nothing was tested against a real provider.
  - Address: the person types an address and we send one email with a link. Nothing is emailed until they open the link and press the confirm button; then email alerts switch on. The link works once and for 48 hours. A new link can be asked for after one minute. The same address gets a confirm email at most once an hour, from any account (so nobody can use us to spam an address). The confirm email also has a "this was not me" link: it blocks the address for good (any capital letters) and removes it from the accounts that added it. At most 6 address tries an hour per person. Changing the address starts again (not confirmed, email off); the choices are kept, what waited for the old address is dropped.
  - What comes by email (the person ticks; all are ticked at first): Signals, Live alerts, Market alerts, My Rules, Common Strategy, News, Whale moves, Calendar. Plus optional pair and timeframe ticks, which apply to Signals, My Rules and Common Strategy only (nothing ticked = all of their own pairs / timeframes).
  - How: "One email for each alert, at once" (a signal close is one email with the same text as the phone alert; a plan with ads still sees only "Signal Identified"), or "One summary email a day" at an hour the person picks (shown in UTC with their own time). The summary lists the alerts since the last one (the first 200, then "and N more"), is sent once a day at that hour (a failed send is tried again each minute of that hour), and what waits is dropped after 3 days. Switching email off drops what waits.
  - The limit: at most `email_per_day` emails a person gets per UTC day. After that, alerts are not emailed (the phone push and Telegram go on as before), and the next email says how many were left out. A failed send does not use up the limit.
  - Every email has the disclaimer line, a one-click unsubscribe (a link and the List-Unsubscribe headers, so mail apps show an Unsubscribe button). Unsubscribe switches email off and keeps the address and choices. The pages for the links ask for a button press (a mail scanner that opens links changes nothing). The Test button in the Alerts tab also sends a test email when email is on.
  - Email is never sent again by the snooze (push and Telegram repeat up to 3 times; email goes once). A problem with email never stops push or Telegram.
  - Not built: webhook and any link that makes a trade (by decision), SMS (skipped), HTML design beyond a plain layout, email in other languages until their language files exist, a bounce or complaint feed from the provider.
