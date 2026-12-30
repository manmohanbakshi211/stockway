# Stockway

> **New to this code (a developer or another AI)?** Read `CLAUDE.md` (the owner's rules), then
> `docs/CODEX_HANDOVER.md` (owner, standing orders, how code reaches the Mac, what was measured, open problems, the
> release routine), then `docs/SYSTEM.md` (how the whole system works).
>
> **11 Dec 2026 (3.48):** the exchange's timings are dated data: closing auction 15:30-15:40, F&O to 15:45 (recorded after
> the 15:30 close), settlement on the 15:00-15:30 VWAP, GIFT Nifty from 05:15.
>
> **11 Dec 2026 (3.47):** research runs on the live recorded days only; the 5-year code is cut; every setup is tested
> again in fresh paper accounts (the old trades are in `data/archive/before_3.47`).
>
> **15 Nov 2026:** Stockway is the only app. The trial rebuild ("Tanu") was removed in 2.78 after its useful pieces
> were copied in (gap fill 2.74, light / dark theme 2.75, replay 2.76, Strict track 2.77). Start it as always with
> **Start Radar.command**.

A Mac app (runs in your browser, on your own computer) with two parts:

- **Live market** – streams Nifty, Bank Nifty, Fin Nifty, Midcap Select and every F&O stock with
  their options (CE and PE) from Upstox, checks everything every second, and alerts you the moment
  something big happens. Includes a scanner, option chains, AI explanations, Telegram alerts and
  automatic paper trading.
- **Daily radar** – learns from 10+ years of Bank Nifty prices, India VIX, global markets, events
  and news, and tells you every evening whether **tomorrow is likely to be a big-move day**.

Not financial advice. Paper trade the signals before using real money.

---

> **Alerts and paper trading only.** Stockway never places real orders or touches money in a trading account;
> Upstox is used for market data only.

## Install (once)

Needs git (type `git --version` in Terminal; if it isn't installed, macOS offers to install it) and Python 3.10+.

```bash
git clone https://github.com/manmohanbakshi211/stockway.git ~/Documents/banknifty_radar
```

Then double-click **Start Radar.command** in that folder. The first start installs everything
(a few minutes). Your browser opens **http://127.0.0.1:8765**. Keep the Terminal window open while
you use the app; close it to stop the app.

Tip: drag **Start Radar.command** to the right side of your Dock for one-click launch.

## Updates

Automatic. Every time you start the app, it pulls the latest version from GitHub and installs any
new packages. Your data, trained models, results and settings stay on your Mac and are never
uploaded (see `.gitignore`). The version and date show at the bottom of the sidebar.

## First use

Go to **Data & settings** and click:

- **Train model** – prices, VIX, global markets, events, plus any news already downloaded. A few minutes.
- **Download news** (optional) – GDELT news since 2017, saved as it goes. The free server often limits
  requests, so it may take a few tries. Retrain once it's complete.
- **Train on demo data** – fake prices, just to explore the app offline.

Then open **Tomorrow** and click **Update forecast**.

## Live market (Upstox)

Setup once, in the app under **Live setup**:

1. Open https://account.upstox.com/developer/apps, click **New app**, name it Stockway.
2. Redirect URL: `http://127.0.0.1:8765/upstox/callback` (exactly).
3. Paste the app's API key and secret into Live setup and save.
4. Click **Log in with Upstox**. Upstox ends every login at 3:30 AM, so log in once each morning.
   The scanner then starts by itself at 9:00 AM and stops after 3:30 PM.

No Upstox account yet? Click **Run simulator** on the Live page: a made-up trading day with the
same screens, to learn the app. Simulator results are kept separate and mean nothing for real trading.

What it watches (about 2,300 instruments on one Upstox connection):

| Signal | Meaning |
|---|---|
| Sharp move | 5-minute move far bigger than what option prices expect |
| Opening-range breakout | Price clears the first 15 minutes' high or low, with volume |
| New day high / low, VWAP cross | Key intraday levels taken out |
| Volume surge | Volume running 3×+ its normal pace with a real move |
| Futures OI buildup | Long buildup, short buildup, short covering, long unwinding |
| Unusual options | One strike trading 5×+ its pace with big money (₹ lakh), buying vs writing |
| OI wall shift | Biggest call OI (resistance) or put OI (support) moved |
| PCR shift, IV spike, VIX jump | Positioning and fear changing fast |
| Bigger than priced | Day's move exceeds what options priced for the whole day |
| News | Headlines that name an F&O stock |

Also: order flow (buyer vs seller initiated volume, absorption, ₹5 cr+ single trades), dealer gamma flip
for indices, and live NSE company filings (results, order wins, M&A, pledges, resignations).

Every alert carries:
- a **signal score** (how many independent facts agree, the alert type's track record, today's market type,
  and a learned model once it has enough history)
- its **track record**: "worked 58% of 41 times"
- a **target** and the level where the **idea is wrong**, from real chart and option levels
- the **trade structure**: buy the option, use a debit spread (when options are expensive), or skip
- related alerts on the same stock grouped into one **story**

Every alert is followed for 60 minutes and graded (**Scorecard** page). Alert types that work under 35% of
the time are demoted automatically. Everything streamed is recorded on your Mac (compressed daily), and a
model retrains every evening on graded alerts.

**Market context** page: FII / DII / Pro / Client positioning in index futures and options (NSE, daily),
FII/DII cash flows, F&O ban and near-ban stocks, bulk and block deals, live company filings, global markets.
**Briefs**: a pre-market plan at 8:45 AM and a post-market review at close, on screen and on Telegram.
**Paper trading risk guard**: lots sized to 1% risk of your capital, stops for the day after a 3% loss or
12 trades.

Each alert suggests the at-the-money option in its direction. Strong alerts are paper-traded
automatically (real charges). Since 3.09 they exit on the chart of the stock or index: stop 1.5 × its 5-minute ATR,
then a stop trailing 2.5 ATR behind the best price, no fixed % target, all out by 3:15 PM (rules/paper_exit.json); the
old +30% / −20% / 60 min exit runs on the "Main · old exit (%)" account to compare. The **Paper trades**
page shows which alert types actually make money. Use that before risking real money.

**AI (optional): your Claude Pro plan works here.** Live setup → 4. AI → "Claude: my Pro / Max plan". Stockway
asks Claude Code on your Mac, which is logged in with your Claude account, so there is no API key and no extra bill:
it uses your plan's normal limits (shared with your Claude chats). One-time setup: in Terminal run
`curl -fsSL https://claude.ai/install.sh | bash`, then type `claude` and log in. Claude Code runs with every tool
switched off (it cannot read files, run commands or browse), in an empty folder; it only answers. Automatic notes are
capped per day (12 by default) and spread out; questions you ask are not capped by that.
It powers **Ask Stockway** (chat in English or Hinglish, answered from the app's live data), **Claude's research
reviews** on the Time Machine, Strategy desk and Scorecard (a sceptical read: what the numbers say, how far to trust
them, what to test next), the "Why?" answer on alerts, the AI chart read, briefs and the market brain. The menu shows
which AI is connected ("Powered by Claude Opus · your Pro plan"). Other choices: a free Google Gemini key, or a Claude API key.
Only prices and public headlines are sent.

Costs: Upstox data is free with an account. Claude uses the plan you already have. Gemini free tier is free. Telegram is free.

## 3.76: QA fixes: frozen quotes, void fills, restarts (16 Dec 2026)

Mandeep, 16 Dec 11:06 (AUBANK 960 CE bought at 10:57, -22% at once) and 11:11: "pura app achhe se dekho A+ grade level
par ki koi bhi dikat na rhe. work as a QA on it now." Checked on copies of the Mac's data: all 165 paper trades since
11 Dec (arithmetic, quantities, duplicates, open days, every fill against the recorded market), 10,568 alerts, the
app log, the self-check, the code paths that price a fill, the test suite. Nothing here changes a rule or a default.

- **Frozen quote (the AUBANK trade).** AUBANK 960 CE kept the bid / ask of 09:01 (21.05 / 21.20) all day while it
  traded at 16.50 (the 10:40 chain had 15.65 / 15.85): live/state.py kept the last bid / ask whenever a tick carried
  none, and paper buys pay "the ask, else the price". Conviction and zones bought it at 21.20 and showed -Rs9,400 each,
  a loss the market never made. 19 options had a frozen quote that day. Now a bid / ask that has not come again for
  120 s while the price moved is dropped (rules/quotes.json, from the 17 Dec session; earlier days replay as traded):
  paper fills use the price, and an account that needs a live spread (conviction, zones: "no live bid / ask") skips.
- **Trades a frozen quote filled are void** (live/badfill.py, like live/voidday.py): checked once per recorded day
  from 11 Dec, at every start and after the close: a fill made while the option's bid / ask had not changed for 30+
  minutes and its price had moved 5+ times, 10%+ away from the price then, gets status "void" with a note. Kept,
  not counted. On the data checked: the two AUBANK trades of 16 Dec; no other.
- **Restarts re-ran the evening.** The once-a-day job markers lived in memory, so each evening restart re-ran every
  after-close job (15 Dec: three times, three Multiverse runs and three AI analyst calls until the AI plan's limit).
  They are kept in the store now (live/jobsdone.py). The daily summary is sent once a day, and after a restart it
  reports the saved recording instead of "the live scanner did not run today".
- **Test suite:** tests/test_lab_pause.py waited a fixed 2.5 s for a pause and failed on a busy machine; it waits for
  the pause now.
- **Checked and fine:** P&L arithmetic, quantities and lots, no duplicate or stuck trades; 159 of 165 fills inside the
  recorded market, 4 more inside fast minutes; alerts' days and hours; repeats within a minute are severity
  escalations (104 of 105), as designed.
- **Open:** the Chart page took 2.6 s at 10:38 (speed guard, budget 1.5 s): to be profiled during a session; Telegram
  still has no valid bot token (the old fields held autofill copies).
- tests/test_qa_376.py; self-checks `qa_376` (wiring) and `quotes` (frozen quotes dropped this session).

## 4.08 · Dhan is no longer asked to renew a token it never renews (30 Dec 2026)

Mandeep, 30 Dec 2026, 18:59, with a picture of the Terminal: "are these errors and why dhan token creation fails ... what if it may lead to block
the account".

- **Dhan renews only tokens made by hand on Dhan Web.** The app's come from the automatic login (PIN + TOTP). For the token's last three hours it asked for a renewal every
  10 minutes, was refused each time ("Renewal of token not allowed for this token type"), then logged in again with less than an hour left. No PIN or code goes with those
  requests, so they were no failed logins; they were useless calls.
- **Now:** such a token is never sent for renewal. One new login a day, after the close (15:50), early enough to last through the next session. The old way came an hour earlier every
  day and would have reached market hours in the first week of January. In the market a token is replaced only in its last 15 minutes. "Renew now" makes a new token.
- Unchanged: a refused PIN or code stops the automatic login at once, and there are never two logins within five minutes.
- **"Session review held (ValueError)"** now says the reason: the app was restarted that day, so the review of a whole session leaves it out.
- **"MallocStackLogging: can't turn off ..."** is a line from macOS, not an error; the app no longer passes the switch behind it to the programs it starts.

## 4.07 · Swing: every share's analysis on one page, and calls held for days on paper (30 Dec 2026)

Mandeep, 30 Dec 2026, 16:15: "we are now planing for swing trading also ... for equity and cash it will only give the analysis ... ek page par har
stock ka analysis ... is se kuch trade nahi lena abhi. but swing fno ka system banao aur pura funnel analysis se lekar trade tak", with seven
transcripts. (4.06 is the "Console look", which waits for his yes in another chat.)

**The transcripts, sorted.** Gun: daily candles of every share, week and month candles, delivery, sectors, a book that holds overnight, one look a
day. Bullets (`rules/swing.json`): pull-back to the 44 average (Siddharth), month and week RSI strong with a dip on the day (Vishal), strong shares at the 21 average,
52-week high on 4x volume, the tight base (Harsh), five times the delivery (Chandan), week Heikin Ashi with the 55 band. The seventh (pivot R1 with VWAP on 5 minutes)
is intraday and was not taken here.

**Tested on NSE's daily files, June 2020 to December 2026** (outside the app; the lock of 11 Dec is open for daily candles only, see CLAUDE.md):
- No setup alone beat the average share of the same day by more than luck can: -0.2% to +0.2% in 10 sessions, t under 1.5.
- **A share's place in four facts did:** delivery share rising, delivery share high, near the 52-week high, strong over 12 months. The best 20 of the shares that trade
  ₹10 crore a day, renewed every 20 sessions: +24.6% a year after 0.3% cost a change; twenty picked blind +9.5%, Nifty 500 +10.5%. Worst fall 26%, 2025 -10%. Among F&O shares only it is
  worth far less (+10.9% against +6.6%).
- **Buying options for days:** every call bought blind lost 1 to 5% a trade, every put 3 to 5%, puts on a new low 28%. Neither a learned model nor call spreads were better.
  The only lead: calls on strong shares after a pull-back, 14 to 24 sessions before the expiry.
- **The account's own code on five years of official option closes:** 597 trades, 36% won, +₹2,655 a trade, +₹3.15 lakh a year on ₹5 lakh, about ₹1,260 a market day. By year in
  thousands: -343, +1,436, -140, +285, +346. Calls picked blind on the same days did better in 1 of 100 tries, but about 60 versions were tried first. Without the best 10 trades it lost ₹3.9 lakh; the worst fall was ₹4.96 lakh, the whole account. A lead, not a proof.
- Found on the way: NSE serves the day before under a holiday's name (77 days since June 2020). Counted twice they made every setup look 0.1 to 0.4% better.
  The app reads the date inside the file.

**Built:** `lab/swingdata.py` (files, candles, facts, setups as data, score, frozen lists and their grade), `live/swing.py` (funnel, account, exits, luck test), pages `#/swing` and
`#/swingfo` (`webapp/static/swing.js`). The app's facts and setups equal the research table on six days of five years (every setup, every share).

**The account, "S · Swing calls":** from 31 Dec 2026, paper, once a day at 15:18. At most 2 new and 6 open calls, about 5% of the capital each. Out at -40%, when half of a gain above
40% is gone, after 15 sessions, or 3 sessions before the expiry. Judged after 40, 80 and 120 closed trades against calls picked blind on the same days. The numbers stay until then.

Nothing of the intraday side changed: no other account, alert, model or replay reads any of it.

## 4.05 · Every paper trade a second time, at the quantity that was really there (30 Dec 2026)

Mandeep, 30 Dec 2026, 02:57 ("banao"), after ChatGPT's data plan: the paper accounts never look at how many lots stand at a price.
Its table looked at the best price only. Dhan's packets carry five prices with quantities for every option; the app read the first and
dropped the rest.

**Measured on the raw recordings of 23 and 24 Dec** (40 stocks with unusual opening volume, 4,383 minutes with a spread under 2%):
| Lots | At the best price | Within five prices | Dearer to buy, average (1 in 10) | Worse to sell |
|---|---|---|---|---|
| 1 | 100% | 100% | 0 | 0 |
| 3 | 19% | 100% | 0.19% (0.47%) | 0.19% (0.47%) |
| 4 | 10% | 100% | 0.28% (0.63%) | 0.29% (0.64%) |
| 5 | 6% | 100% | 0.37% (0.80%) | 0.38% (0.80%) |
| 10 | 3% | 50% | 0.69% (1.31%) | 0.73% (1.40%) |

"At the best price": tick record of 22 to 24 Dec. V's 18 days with these prices: about +7,860 a day instead of +9,387 (an estimate: two
days' quantities on 18 days).

**Gun** (`live/fillcheck.py`): keeps the last five prices of each option (100 bytes, no parsing until a trade), takes a trade's lots through
them at every paper buy and sale, writes `data/real_quantity/<day>.jsonl`. The Paper page shows the account's result and each closed trade's
both ways, how many sales were measured, and how many needed more lots than the five prices held.
**Bullet** (`rules/real_quantity.json`): how old the five prices may be (120 s), what lots beyond them cost (1% worse than the fifth), and
which account is judged on both results: V, on 22 Jan. V had no trade when this was fixed.
**Next-expiry record (4.04):** keeps the five prices of both sides too, and compares both expiries for 4 lots (`lots_pct`).

Record only: no account buys, sells, skips or sizes by it; a test runs V's day with and without it and compares every row. The simulator and
a replay record nothing.

## 4.04 · The next expiry recorded next to the nearest, before a monthly expiry (30 Dec 2026)

Mandeep, 30 Dec 2026, 01:18 ("okay go ahead"), after ChatGPT's finding that stock options were not tradable on the expiry day.

**Spread of the stocks' at-the-money options, expiry 29 Dec (219 stocks, 09:45 to 14:45, own recording):**
| Days left | 32 | 18 | 11 | 8 | 7 | 6 | 5 | 1 | 0 |
|---|---|---|---|---|---|---|---|---|---|
| Median spread | 1.2% | 1.3% | 1.6% | 1.7% | 2.1% | 2.2% | 2.8% | 4.4% | 21% |
| Stocks usually under 2% | 185 | 177 | 149 | 141 | 102 | 91 | 54 | 10 | 0 |

Account V had no trade on 28 and 29 Dec for this reason. The next expiry is in no recording, so nobody can say whether it is the better contract
in the last week.

**Gun** (`live/nextexp.py`): once a minute one Dhan quote call for the at-the-money call and put of both expiries of every F&O stock (about 870
options, a batch may have 1,000), to `data/nextexp/<day>.parquet`; after the close the comparison in `data/nextexp.json`: the spread in % of the
option, and the stock's move that pays it (the fair one: the next expiry's option costs more and moves less in %).
**Bullet** (`rules/next_expiry.json`): from 10 days before the monthly expiry (15 Jan for 25 Jan), one test call at 10:00 on other days, so a fault
shows before the days that matter.

Record only: no price, alert, account or replay reads it. At most 375 of Dhan's 98,000 calls a day. Shown on System & logins, with its errors.

## 4.03 · Four faults ChatGPT found; a trade closed by hand no longer fails the replay; the "10 EMA" video tested and not added (30 Dec 2026)

**Four faults from ChatGPT's audit of 28 / 29 Dec, each reproduced first:**
- **Headline tone:** words were found inside other words, so "HDFC Bank to hold board meeting" was bad news ("ban"), "Adani Enterprises" and
  "Tata Group" good news ("rise", "up"). A word now counts only where a word starts (`notify.tone`). News alerts and the Nazar List use it
  from now on; Proof reads the recorded headlines again with it. A replay keeps the tone the day was recorded with.
- **Lot size:** two expiries of a stock can have different lots (35 of 224 names on 29 Dec), and a stock's lot was the one listed first.
  Paper trades use the contract's own lot and were right; Proof and the replay of an expired contract were wrong for seven stocks. The
  recording now holds the nearest contract's lot, and `rules/lots.json` "contracts" has the seven for 29 Dec. V's 18-day test: +9,387 a day
  becomes +9,373 (one trade).
- **GPT account:** its setup "daily sweep" never fired, it was not given yesterday's high and low. From 30 Dec it is (`prev_from`).
- **"Taken today: 0" after a restart:** counted from the trades now; the page says since when it counts the alerts it looked at.

**Tick replay of 29 Dec:** 99.8% of the alerts and 4 of 4 trades again, yet "not yet": a P&L gap of 60%. All of it was one trade Mandeep had closed
with his own click (Bank Nifty put, +17,400), which no replay can know; the other three came to -11,391 on both sides. A trade closed by hand still counts
in the match, its result is no longer compared (`replaylab.fidelity`, `by_hand`; also for trades open at a restart).

**The video (transcript from Mandeep, 29 Dec, 14:00): tested, failed on real option prices, not built in.** High-volume stocks, 5 minutes, 10 EMA:
a first move, small candles above the EMA, buy the break of a Doji or inside bar, stop under the EMA, 3 times the risk. Rules written before
the first look.
| | Trades | Per trade |
|---|---|---|
| The stock alone, no costs, 25 days: any candle above the EMA | 64,891 | +0.02R |
| ... first move and rest, neither Doji nor inside bar | 5,108 | +0.12R |
| ... the video's whole pattern | 3,754 | +0.18R (t 3.8) |
| **The option, ask to bid, all charges, 16 days (27 Nov to 28 Dec): the 20 stocks with the most volume** | 89 | **-2.0% (4 of 16 days green)** |
| **... all stocks** | 921 | **-1.7% (t -2.4)** |
| ... all stocks, only above a rising EMA, no pattern | 1,972 | -2.6% (t -4.2) |
| ... the four indices, 11 days | 17 | -8.2% |

- **Why:** the stock went +0.05% the trade's way. The option gained +0.1% between the middle prices; the spread took 1.3% and the charges 0.6%.
- The pattern is real on the chart and about 1% better than no pattern, but far too small to pay for an option. Most of the chart's gain came
  before 27 Nov. Letting winners run, or no stop on the chart, did not help (-1.6%, -2.5%).
- 3R was reached in 21% of the trades on the chart, not "very quickly".

## 4.02 · Nazar List checked on five years of daily candles; a bond's price is never taken for the share (28 Dec 2026)

Mandeep, 28 Dec 2026, 09:34 ("karo"), to a test of the Nazar List only on NSE's five years of daily candles. The data stayed outside the app;
everything else keeps to the recorded days.

**1,220 days, Jan 2022 to Dec 2026, up to 217 of today's F&O stocks. The questions and the formula were fixed before the data was read.**
| The app's chart score | Among the day's 20 big moves | Any stock | 2022 / 23 / 24 / 25 / 26 |
|---|---|---|---|
| Best 10 | 25.4% | 9.9% | 28 / 31 / 25 / 23 / 21% |
| Best 25 | 19.9% (5.0 of the 20 caught, chance 2.5) | 9.9% | 21 / 23 / 20 / 18 / 18% |

- **Where a move comes: confirmed** in every one of the five years, about 2 times chance (best 10: 2.5 times).
- **Which way: no.** The day after, the stock went on the same way in 48% of 30,500 cases (-0.02% against the market).
- **Buying the break of yesterday's high, or selling the break of the low:** +0.05% of the stock's price on average to the close, before
  costs. An option needs about +0.20%. So the levels on the list are for looking, not a setup.
- **Better weights?** Learned on 2022 to 2024 and tested on 2025 and 2026: 4.57 caught instead of 4.45. Not worth a change; the formula stays.
- Limits: today's F&O list looked at backwards, daily candles only, chart part only (no old news or filings).

**Corrected:** NSE's server keeps one price per name and day, and for Britannia that was a bond's price (29 instead of about 4,900) on hundreds of
days. For Divi's Lab on 24 Dec it was the block-deal window's. A price far from the app's own recording or from the last close, or a volume
far too small, is no longer taken (`nextday.checked`).

## 4.01 · Nazar List: made for the next session, from the close on (28 Dec 2026)

Mandeep, 28 Dec 2026, 08:49: "nazar list humein session close hone ke baad se next session ke liye ... vo banti hi nahi ... chart or price
action agar last session mein bana toh next session mein agar move aa sakta ye bhi dekhna hai". He was right. That morning the list had two
stocks, ANNU and SIRCA, and neither is in F&O.

**Why it was empty**
- NSE's filings page gives only its newest 20 filings when it is asked without dates. Christmas and the weekend had hundreds. It is
  now asked by date after every pause, also at night and on weekends.
- Headlines read before the scanner started carried no stock names, because the F&O names were loaded only at the start.
- Some names were wrong: any headline with "bank" was about Bank of India, "oil" about Oil India, "federal" (the US central bank) about
  Federal Bank. SBI, Dr Reddy's, Sun Pharma, HCL Tech and Bank of Baroda were never recognised. Corrected in `rules/names.json`. **This also
  corrects the news alerts and the news facts from now on.**
- The last session's chart was not a reason at all.

**What it does now** (`live/nextday.py`, `rules/nazar.json` "next")
- After the close it ranks every F&O stock by the last session's volume and range against its own usual, and a 20-day break; adds the
  headlines and filings since the close, results due, and how many media "stocks to watch" lists a stock is on. Up to 25 names, 10 of them
  always the best charts. Refreshed every 30 minutes, every 10 before the open.
- Each name shows the last session's high and low. The list is kept as it stood before 09:15 and graded after the close.
- Daily candles: the app's own recording, then NSE's official end-of-day file (public server, no login).

**Tested on the recorded days** (28 days, 13 Nov to 23 Dec; 220 stocks; "big" = one of the day's 20 largest ranges against the stock's usual)
| List | Names a day | Of the day's 20 big moves caught | Chance |
|---|---|---|---|
| Chart only | 25 | 4.5 | 2.3 |
| Chart, news and filings, 10 best charts always in | 25 | 5.7 | 2.3 |

- Both halves of the days agree (23% and 21% of the names, chance 9%). The weights were chosen on the same days, so the grade from
  29 Dec on is the real test. Media lists were not recorded before; they count little until graded.
- **Which way** a stock goes is not known: after a big volume or a break it went on the same way in 45% of the cases; the tone of the news
  was right in 68% of 143 cases but made nothing when each day counts once.
- Stocks with results: 75% were among the big moves (8 cases).

**Also**
- Proof has a fifth card: buy the break of the first 15 minutes on Nazar List stocks, counted from 29 Dec.
- The 20-level order book now really includes the Nazar List (its names never matched); recording only.
- NSE's live server is 1 to 5 minutes late, so live prices stay with Dhan and Upstox. The app's own daily candles equal NSE's (median
  difference 0.00% on 4,141 stock days).
- The GPT account's "is it on the watch list" keeps asking the old list. No account's rules changed.
- tests/test_nextday_401.py, self-check `nazar_next`.

## 4.00 · Proof: few setups, each judged only on the days after it was written (27 Dec 2026)

Mandeep, 27 Dec 2026, 23:03: "Chahe set-up kam hon but proven bane har din se hisab se, sectors ke hisab se, index ke hisab se, news ke
hisab se or Stocks ke hisab se", with the app's Claude looking for new ideas, on the live recorded days only (no 5-year data).

**Why.** The Fusion Lab tried 1.6 million combinations of the app's own alerts and none passed. Those alerts have nothing to filter:
34,009 of them with a spread under 2% (11 to 24 Dec) made -3.2% of the premium in an hour after costs, no sector was positive, and
what did well on the days before (a stock, a sector, a side, an alert type, a news state) did no better on the next day.

- **A card** (`rules/proof.json`) is one setup in words the app can run: which stocks, when to buy, under which condition, how to get
  out. New entries need no code. It is judged on market days from its date on; the days before are shown and never counted.
- **The trade:** the at-the-money option of the day's own contract list, bought at the ask of the next minute, 1 lot, spread under 2%,
  sold at the bid (option -30% or 15:15 unless the card says otherwise), every charge taken.
- **Proven** needs all of: a look after 20, 40 or 60 market days (nothing in between counts), 40 trades, money after costs, still money
  without its best three trades, better than the same setup without its condition, and luck under 5% after counting every look and
  every card written so far. **Dropped:** clearly losing after 25 trades, or not proven after 60 days.
- **How strict that is** (150 made-up runs each, built from the setup's real trades): with no edge 0% were called proven; with 10% a
  trade 66% within 60 days; with 15% a trade 99%.
- **First four cards, counted from 28 Dec:** the opening-volume entry of V, and the same with Nifty, its sector, or its own news the same
  way. Seen before on 11 to 24 Dec, 1 lot: +7.9% (55 trades), +11.4% (35), +14.0% (35), +73% (3 trades: far too few). Leads, not proof.
- **Claude once a week** looks for at most three new entries with published evidence, with web search and no other tool: no files, no
  commands. It is sent average results only. Its cards must fit the same grammar and face the same test. It no longer proposes new
  joins of old alerts every evening (`ai.fusion_combos`); the Fusion Lab itself runs as before.
- **Checked** against the study of the same days by another script: 54 of 54 trades the same to the paisa, and one trade that script had
  missed (see the correction under 3.99).
- Research page, tab Proof: the cards, and the first setup's trades by Nifty, market, sector, news, time, weekday and stock.
  Nothing trades from it, and account V and its rules are unchanged.
- lab/proof.py, tests/test_proof_400.py, self-check `proof`.

## 3.99 · V · Opening Volume: a paper account that sells its four lots in parts (25 Dec 2026)

Mandeep, 25 Dec 2026, 20:26: at least 4 lots; the most a trade may lose is 60% of the profit it aims at; sell 1 lot when the rest can no
longer lose; after a very good move, when the momentum slows, sell 2 near the peak and trail the last; once the day is Rs 20,000 up,
book that much and then trade only very strong setups. Paper test from 28 Dec 2026 to 22 Jan 2027, rules fixed
(`rules/opening_volume.json`). The entry is the lead of 23 Dec: the 20 stocks with the most unusual volume in the first 30 minutes,
bought on the break of that range.

**The account's own code on the 18 recorded days** (18 Nov to 24 Dec 2026; one price a minute, ask in, bid out, all charges, Rs 5 lakh):

| | A day | Middle day | Green days | Best day | Worst day |
|---|---|---|---|---|---|
| V as built | +Rs 9,387 | +Rs 17,613 | 11 of 18 | +100,679 | -39,579 |
| Same buys, 4 lots held to 15:15, option stop -30% (research script) | about +27,300 | | | +229,266 | about -58,600 |

- **Corrected on 27 Dec 2026** (first written: +12,641 a day, middle day +18,746, 12 green, worst -35,099). On 14 Dec the research script looked
  for BOSCHLTD's option in the strikes that came after its split and bonus of 23 Dec, found no price and left the trade out. With the option of
  that day (57000 PE) it was a loss of 33,228, and 14 Dec went from +18,984 to -39,579. Found by lab/proof.py (4.00), which reads the
  day's own contract list. The live account always uses the list of the day.
- Luck test by day with the corrected days: 13% (chance alone does as well about once in eight tries).

- Selling in parts and booking Rs 20,000 makes the usual day better and the average smaller: the big days are cut.
- Not proven. The entry was found on the first 16 of these days, and more than 30 variations were looked at before it. The two days after
  it: -34,963 and +19,894. The booking alone also gives many days near +20,000 on stocks with no edge: the same account on
  ranks 21-60 ended 10 of 18 days green and lost 12,935 a day (worst day -107,427).
- The research script and the account's code differ by up to a few thousand rupees a day on the same rules (+15,449 against +12,641, both without the missing trade): one
  exit a minute earlier changes a day. Prices 0.5% worse on each side gave +16,488, 1% worse +8,329. The true number is that uncertain.
- The 60% holds for each trade's stop. Prices that jump over a stop broke it on 7 of 82 trades (76% at worst), and it is not a limit for
  the day: five days lost more than 12,000. A day limit of 12,000 was tried: 6 green days instead of 11, and +4,636 a day.
  It is there as `day_loss`, off.
- "Free of loss" is a stop, not a promise: 12 of 40 trades that had sold their first lot ended a little under zero (824 on average).

**On every recorded price** (25 Dec, 22:17: "bas V account ke hisab se check karna"): the two days with a tick recording of the whole
morning, V alone, its exits looked at at live's own moments (about 105,000 looks a day). Every fill equals the recorded bid or ask.

| Day | One price a minute | Every price |
|---|---|---|
| 23 Dec | -34,963 | **-31,949** (4 trades: 3 stops, 1 won) |
| 24 Dec, as if the login had been before 09:00 | +19,894 | **+20,007** (3 trades, the day booked at 10:16) |
| 24 Dec as it was, login at 09:25 | | **-26,372** (list ready at 09:57: the two early trades were missed) |

- The two methods agree within about 3,000 a day here. Two days prove nothing about the profit.
- It found a fault in the account: on 24 Dec the opening candles were filled in stock by stock until 09:56, and at 09:45 the list
  was made with half-filled stocks (UNITDSPR 4.2x instead of 12.8x). The list now waits for them. That change left the 18 days the same to the rupee.
- PAYTM and MUTHOOTFIN of the part below came out with the same times and prices in this shorter replay and in the whole app.

**In the engine.** 29 recorded minutes of 24 Dec (11:01 to 11:30) with the account switched on: it bought PAYTM and MUTHOOTFIN as the
rules say; the other accounts' 681 answers, 3 trades and 282 of 284 alerts were the same as without it.

- live/openvol.py, `PartsBook` (a part that is sold is a closed row of its own), the Paper page's list and rules, tests/test_openvol_399.py.
- A replay part that starts after a restart puts parts sold later back into their trade.
- 1,542 tests pass (one test of 3.92 could not pass after 21:00 and is corrected). All 3,862 saved Lab rules give the same results with 3.98
  and 3.99.

## 3.98 · The first live day against its replay; a night that ends before the next session (25 Dec 2026)

**24 Dec 2026, the first live day recorded by 3.96, replayed on the Mac the same night** (three parts, 09:25 to the close):

| | Live | The same in the replay |
|---|---|---|
| Alerts, from the sixth minute after a restart | 3,128 | 3,119 (99.7%), 3,115 of them in the same second |
| With the same option | 2,688 | 2,688 |
| A / F trades | 11 | 11, net -Rs 30,183 on both sides |
| Trades open at a restart | 2 | 2, sold at the same time and price |
| The accounts' answers | 8,343 | 8,331 (99.9%) |

The older nightly method gave 0 of 11 trades that same night. The day is no PASS because of its recording: the Upstox login came at 09:25
(96.98% of the session, the bar is 99%) and 39 batches are missing. Six of the nine missing alerts came from outside the feed
(filings, world events), which 3.97 records.

**The conviction of the same alert was not the same.** 24 Dec, 09:25 to 10:31: 53 of 611 equal, up to 22 points apart; no trade changed.
Three facts it reads were not in the recording: Dhan's market movers, the world's event calendar and the official news. The
index futures' order book was there and not read. All are recorded and read now (`tape.OUTSIDE`). With that morning's lists put into a
copy of the recording: 497 of 611 convictions equal, 1,430 of 1,431 answers the same, and in each of the 138 graded alerts whose facts are
all equal the conviction is equal too. What was left came from that copy (mover lists of 20 names instead of up to 50).

**39 batches were missing at 10:32:51.** The recorder's writer was behind (a 1 GB copy was being taken off the Mac at that moment) and its
waiting line was full. One missing batch costs the day its pass, and nothing said so. The line now holds about three minutes instead
of 40 seconds; the evidence beside the prices may use 70% of it, so what a replay needs is skipped last; only that counts against
the replay; and the log says it at once.

**The evening of 24 Dec ended at 10:43 the next morning.** The tick replay took 8 hours and the packing 9, because every Lab job runs in macOS
background mode. On a day before a session that is too late. The Replay Lab and the packing now run at normal speed
(rules/night_jobs.json), still at nice 10, so whatever Mandeep does on the Mac goes first. The packing of 23 Dec, started by hand,
took 86 minutes for 28 GB; in the night 21 GB took 8 h 52 min.

- tests/test_tick_396.py. All 3,862 saved Lab rules give the same results with 3.97 and 3.98.

## 3.97 · The replay test, longer and stricter; the upload on a slow line; NSE holidays of 2027 (24 Dec 2026)

Mandeep, 23 Dec: "toh replay match karo". Until a day is recorded by 3.96 on the Mac, the nearest test is a closed one: the app
runs on the recorded ticks of 23 Dec as if live, prices move at random inside every look, it writes its own recording, and the
replay plays that recording.

- **3.96:** the opening (09:00 to 09:34) 492 of 492 alerts, 915 of 915 answers; 09:35 to 11:25 983 of 983 alerts, 2,505 of
  2,505 answers and every trade the same. One alert had a stop and a target 0.3 points apart.
- **The one difference** came from the 5-minute bar scan. Live runs it in its own thread while prices come in, and the recording
  did not say at which moment each stock was scanned. Now it does (`bar:` steps), and the replay scans each stock at that moment.
  With it: 09:35 to 11:25 983 of 983 alerts with every fact the same; 11:27 to the close 2,127 of 2,127 alerts, 5,811 of 5,811
  answers and 13 of 13 trades to the rupee. In that part five alerts differ in a detail: four in a text ("47 min ago" or
  "48 min ago"), one in a stop and target by 0.01 and 0.04.
- **Alerts from outside the feed** (world markets, an event ahead, filings, insider trades; seven on 23 Dec) never came in a
  replay: nothing in the recording said they were there. They are written into the recording now (`outside`).
- **The first real upload failed** (23 Dec, 23:55, "Backblaze not reachable"). Packing was fine: 28 GB became 5.7 GB in 86 minutes on
  the Mac. A piece of 64 MB had to leave within 20 seconds, which needs 26 Mbit/s upwards. It goes out in small blocks now, each with
  its own 20 seconds, in pieces of 16 MB, and the log says every five minutes how far the day is and how fast.
- **NSE holidays of 2027** are in rules/health.json (circular NSE/FAOP/78112 of 22 Dec 2026: 10 weekdays). Without them the System
  page shows a fault from 24 Dec.
- What this test cannot show: how the app's threads and the brokers' feeds behave on the Mac on a live day. That is what the
  recording of the first full live day is for.
- tests/test_tick_396.py

## 3.96 · Tick replay part by part, packed ticks, cloud copy (23 Dec 2026)

Mandeep, 23 Dec: "dekho pehli priority humari replay ko match karna hai", then "okay go with it" for the plan: the Mac
records every tick, the tests run after the close, the day is packed and copied to his own private Backblaze B2 bucket.

**The replay now plays the ticks the app received, also on a day with restarts** (`lab/tickreplay.py`, `lab/tapeparts.py`):
- Until 3.95 a day counted only when recorded in one part from open to close, so no day ever qualified. Now each part is
  played by itself, starting with what the app had saved by that minute.
- What made a replay decide differently, found on the 22 Dec afternoon recording: no conviction model (its file is named after
  the source), an empty record (so no alert type was ever demoted and no account had earlier trades), the evening's clock
  for "is this headline fresh", headlines refused for a missing link, and no candles from before the restart.
- First result, 22 Dec 14:06 to 15:46, from its sixth minute on: 739 of 767 live alerts came again (96.3%) and 739 of 751
  replay alerts were live ones (98.4%); 681 of 687 with the same option; 98.4% of the accounts' answers the same. All seven
  trades open at the restart were sold in the same second at the same price. The older method gave 7.1% on that day's trades.
- 23 Dec, played in its three long parts: 09:15 to 09:35 97.8% of the live alerts again, 09:35 to 11:25 about 94%, 11:27 to 15:46
  98.1%. Of the nine A / F trades seven came again; both trades open at the 11:27 restart were sold in the same second at the
  same price. The replay also bought ten times when live did not: five of those were the refused quotes below (they lost
  Rs 12,763 in the replay), four came from the first minutes after a restart or an edge of a few seconds, one was GPT's book.
- One look at the market takes 1 to 3 seconds and prices keep coming in meanwhile. From this version the recording notes how
  far a look had come (`step`), and the replay takes in the prices up to the same step. In a closed test (a recorded part with
  prices moving inside every look) the replay then gave all 129 alerts with every fact the same, all 360 answers and all 14
  trades. Recordings from before 3.96 do not have these steps.

**False "sharp move" alerts after each restart are gone.** After a restart the candle "5 minutes ago" could be hours old until
the gap fill was done. That gave 114 such alerts at 14:06 and 91 at 13:25 on 22 Dec, 80 at 13:16 on 18 Dec, 74 at 12:24 on
15 Dec. `Bars.closes` no longer reaches across a hole. The gap fill itself took 5 to 14 minutes because it asked Upstox for
hours of candles: the first save after a restart had wiped the morning from the recording. A save no longer removes
minutes it does not know, and the candles are saved every 2 minutes.

**A restart now goes on with the day.**
- The app forgot which alerts it had given, so an alert meant for once a day came again after every restart: on 23 Dec (three
  restarts) 320 alerts repeated inside their own limit, on days without one 54 to 92. It reads today's alerts first now.
- Alerts still being graded were left without a result (274 on 23 Dec, 286 on 22 Dec, 796 on 18 Dec), or, when the scanner was
  stopped in the app, called "flat" at once (119 at 09:35 on 23 Dec). Both feed the hit rates and the conviction model. After
  a break of at most 3 minutes their grading goes on; after a longer one they stay without a result.

**The freshest quotes were refused.** Since this morning (3.94.4) accounts A and F buy only on an ask received in the last 10
seconds. The age was counted from the start of the look, so an ask that came in while the look was running had a negative age
and was "not fresh". Six buys were refused on 23 Dec: SRF, INDIGO (A and F), BANKNIFTY and VMM (F). Found because the
replay bought them.

**Packing** (`lab/tapepack.py`): 222 MB of ticks became 52 MB, every line the same after reading the pack back. The same 38
minutes of 22 Dec played once from the recorded file and once from its pack: 450 of 450 alerts with every fact the same,
1,245 of 1,245 answers, 5 of 5 trades to the rupee. For that, only the analysis loop keeps the shared market context now: the
next-candle thread used to refresh it at random moments, which moved a conviction by a point from one replay to the next. A full day is
about 23 GB as recorded. **Cloud copy** (`lab/cloudcopy.py`, `tools/cloud_setup.py`): locked on the Mac before it leaves,
one private bucket, never a delete, off until Mandeep runs the setup in Terminal. The System page shows both.

New package: `cryptography`. Rules: `tick_replay.json`, `tape_cloud.json`. Tests: tests/test_tick_396.py. Mandeep, 23 Dec: "go with B":
the unpacked files of the last 2 recorded days stay next to their packs, older ones go. What the accounts trade changes only
through the repairs above: no false or repeated alerts after a restart, and no refusal of a quote for being too new.

## 3.95 · Dhan errors at the source (23 Dec 2026)

Mandeep, 23 Dec 10:55, with the Dhan card showing 401 errors: "resolve the dhan error things". Measured on that morning's
1,465 recorded Dhan answers (09:00 to 10:58): only 8 were real refusals (HTTP 429), each the fifth or later call inside one
second; four in a second passed all 103 times. What made 8 into 401:

- **Workers running twice.** `LiveEngine._reset` forgot the last run's Dhan workers without stopping them, so with the app
  open overnight there were two movers and two technical workers from 09:00 and three movers workers after the 09:35
  restart (first quotes, company info and the closing auction recorder leaked the same way). Each new start now stops all
  of the last run's Dhan workers first; the movers worker belongs to its own client. Self-check `dhan_one_worker_set`.
- **Pace.** 4.6 calls a second for everything together is 3.3 (rules/market_limits.json), so five never land in a second.
- **One refusal stopped everything.** A refused data call paused charts, technical, news and movers for 2 to 15 minutes.
  The limit is per second: the rest is now 15 s, doubling to 5 min only while refusals repeat. Quotes, chains and sockets
  keep their longer rests.
- **Errors that were not errors.** During a pause every remaining stock was tried and counted (160 for technical). The
  technical round now waits the pause out and goes on with the same stock; news and movers wait for their next minute. A call
  the app holds back itself is not an error. Real refusals still are, and a refused chart call, which was never shown, now is.
- **Mover list `opt_volume`.** Dhan has answered it with HTTP 400 "no data present" since 22 Dec (last good answer
  10:59) with the same request that worked before; the other four lists work. It is asked again after 10 minutes, then up to
  an hour apart, and the card names it while it is missing.
- The order book and extras lines show when their last error was, and "live again" once every socket is back.

Not fixed here: "No route to host" and read timeouts are the Mac's internet connection. Tests: tests/test_dhan_calls_395.py.

## 3.94.4 · A/F paper fills and forward comparison (23 Dec 2026)

On 22 Dec two timed paper exits used bids unchanged throughout a feed outage. Starting on
23 Dec, A and F require the actual fill side received in the last 10 seconds. A fresh ask
cannot renew a bid. Entries and chart checks need an underlying price received within 30 seconds.
A fresh bid can still trigger the premium stop or scheduled exit. On recovery use the current
quote, with no retroactive fill. If the final close has no price, retain an unpriced void row.
The 22 Dec history and earlier replays stay unchanged. Practice health notices never send
Telegram messages. A quiet contract pauses the trial until a fresh price arrives. Feed
silence during a blocked fill disqualifies the comparison.

The existing session review compares original results with earlier exits, smaller size, and
the combined selection and exposure rules in rules/af_shadow.json. It observes the same
paper entries and bids through the original exit, never after it. It adds no broker calls.
The shadow reserves expected stop loss plus costs, capped by the original lots and available
capital. Gaps can exceed this estimate. The combined test checks volume, flow, failed breaks,
day direction, shared sector and directional risk. F also checks momentum and VWAP.
A bid gain of 10% arms protection. The test keeps 35% of peak gain in a continuing move,
60% in a range and 80% on a reversal, subject to the next observed bid.

See data/session_reviews/latest.json under af_shadow. Only matched sessions count.
The first review requires 20 active days and 50 paired entries per account. No automatic
promotion or claim of improved returns. Daily files retain skipped trades and reasons.

## 3.94.3 · Dhan reconnects and session recording (22 Dec 2026)

The 21 Dec journal counted 342 closing-auction and 23 main-feed rate warnings. A shared socket
cooldown now covers the main feed, auction, option stream and depth feeds. Every connection
checks the current token. Upstox can continue during a Dhan pause.

The chain cache now resolves the underlying for each incoming result. Session replay applies
recorded option Greeks independently of price ticks and uses recorded market time for timers.
The recorder snapshots daily history before IV enrichment can modify earlier events. A transient
encoding failure gets one retry. Any skipped event invalidates the evidence while capture continues.
The close summary reports minute gaps and tick recording separately. The 21 Dec tick stream
ended before the open. Its missing events cannot be reconstructed from minute bars.

## 3.94.2 · Market data limits and coverage (21 Dec 2026)

- Dhan reserves every data request before sending it. Background work stops at 92,000 and all
  reads stop at 98,000 per IST day. Quotes and chains have independent spacing checks.
- Live Upstox clients and history readers share rolling ceilings. The scanner drops old strikes
  before adding replacements. Open paper positions take precedence over ordinary window strikes.
- A rate warning pauses the affected requests across workers and restarts, including Retry-After.
  Pending Dhan seed quotes are checked again against live prices before a retry.
- System checks show pauses and Dhan coverage. No extra subscriptions, data services or orders
  are needed to measure it. Confirm actual coverage during a live session.

## 3.94.1 · Replay safeguards (21 Dec 2026)

- One Replay Lab run per data folder covers both tick review and minute replay. A second launch
  skips the busy folder. Stockway releases the lock when the run ends or its process exits.
- An invalid session worker request leaves the existing daily report in place. Daily reports are
  published by atomic rename. The System check flags any change to the reviewed replay inputs.
- Paper trading, risk settings and strategy selection are unchanged.

## 3.94 · Paper accounts and session recording (21 Dec 2026)

- Paper accounts A, F and GPT keep separate balances. A uses opening range size to choose its exit.
  F pools selected alerts under one budget. GPT ranks candidates and checks a later quote before entry.
  The selection period for F was 11–18 Dec. Evaluate it on later sessions. The main book stays off.
- From 21 Dec, Stockway saves received market updates separately from the scanner and paper decisions.
  The local review keeps three completed sessions active and verifies the archive before rotation.
  See `rules/session_tape.json` for the free-space reserve and `docs/SYSTEM.md` for the review path.
- The after-close trend exit comparison is experimental. It cannot change paper positions.
  Use fresh sessions to verify both execution and replay accuracy before drawing conclusions.

## Same-day Replay Lab · 20 Dec 2026

The existing evening job now prioritises the session that just closed. The session calendar must
allow the recording window to finish, the recorder must have removed its working file and the
minutes, bars and chains must be readable and nonempty. The page can show the result while
older sessions are still processing. The existing daily quota, morning cutoff and scoring rules
still apply. A replay with missing minutes is diagnostic only. The setting is `same_day` in
`rules/replay_lab.json`.

## Dated Replay Lab accounts, 20 Dec 2026

Only the offline Replay Lab worker opts into the paper registry by recording date. It keeps the
historical accounts through 18 Dec. From the portfolio start, it runs A, F and GPT on separate
replay ledgers with the main book off. The interactive simulator and replay keep their defaults.
For the size switch, copy earlier opening ranges only. GPT decisions use the existing log, including
the final decision after ranking. Missing account evidence or morning snapshots prevent a new pass.
These days appear under Day by day for comparison only. The A–E exit picker stays separate.
The first available post-change live recording is still required for a real fidelity measurement.

## Replay comparison, 20 Dec 2026

The live decision log used to disappear from the trimmed copy before comparison. Compare the two
sides in the parent and show the first differences in Research → Replay Lab → Day by day. Both CE
and PE purchases have dir=1, so compare the option side too. Include one-sided days in fidelity even
when there are no priced exit branches. Recording gaps and different account policies block a pass.
The five old daily reports (11, 14–17 Dec) still average 31.1% both ways. No fresh improvement is
claimed. No strategy, trading setting or account was changed by this comparison update.

## 3.93: docs/SYSTEM.md - the whole system in one document (18 Dec 2026)

Mandeep, 18 Dec 17:27: "make 1 document containing all about the app the logic, architecture and sab kuch taaki kisi or
ai ko bhi de ya developer ko dein toh ek ek cheej achhe se bina kisi fault ke samajh sake and put it into git also".

- **docs/SYSTEM.md**, written from the code:
  - what Stockway is and the rules nobody may break
  - processes and threads, a trading day hour by hour
  - market data (Dhan main / Upstox backup, router, guard, budgets, Dhan's real chain limit)
  - the every-second loop
  - where alerts come from, and the alert gate step by step
  - the main and five paper accounts (every gate and exit with its numbers)
  - measurement, data and storage (every table and folder), research
  - AI / Telegram, the web app, health
  - secrets, configuration, how to change the app safely, the state on 18 Dec, a glossary
- **Its appendices are generated from the code by `tools/system_doc.py`:** every module with its own first docstring
  sentence, every rules file with its own `about`, every web route with its handler. They can't drift:
  `tests/test_system_doc.py` fails when they are out of date, or when a module or rules file is missing.
- **CLAUDE.md** now asks every change to keep the document current.

## 3.92: an error is shown, never hidden (18 Dec 2026)

Mandeep, 18 Dec 13:53: "if there will be any error again ensure the app should show that not hide it". Before, each
Dhan piece kept only its current error and dropped it at its next good answer (the morning's option-chain 429s were gone
from the page minutes later), and 3.90 showed a chain error for 10 minutes only.

- **live/errlog.py (gun): the day's error journal.** Every error keeps what it was, how many times today, the first and
  the last time. The app log gets a line the first time and then at most every 10 minutes per kind (a repeating error
  does not flood the log; its count still grows). A symbol in the message (the stock whose chain was refused) is shown
  but does not make a new kind.
- **Every Dhan piece writes to it** wherever it sets an error: option chains, news / movers / scrip list / token,
  first quotes, technical and company records, closing auction, order book, the main feed (connection closed, process
  stopped, set aside by the price guard, price-check failures) and the shadow options feed. A test scans the code: an
  error set without a note fails the build.
- **System page:** the Dhan card ends with "Errors today: N" and every kind (source, count, first / last time, the
  message); the option-chain line keeps the day's newest error with its time and count, however long ago; the
  Problems panel is now "Problems today" - the journal for the whole day plus the log scan of the last hour.
- In memory: a restart starts the journal again (the app log keeps every line).

## 3.91: Dhan's real option-chain limit - ten in about two minutes (18 Dec 2026)

Mandeep, 18 Dec 13:24 (3.90 live, the System page still red): "this error in dhan". Measured on the System page every
6 s: after each 60 s rest Dhan answered exactly ten chains and refused the eleventh - at a 4.2 s gap, and again at a
6.6 s gap (ten calls over 69 s, the eleventh 76 s after the first refused). Dhan counts option-chain calls per account
over a window longer than 76 s and refuses past ten; the documented "one every 3 seconds" is not what it enforces.

- live/dhanchain.py: at most max_calls 9 chain calls in any window_s 120 (refused calls counted too), gap_s 14 to
  spread them (~4 a minute, ~250 an hour); the most overdue underlying relative to how often it is wanted goes first
  (before: the most seconds late, so a never-asked stock beat an index); indices every 5 min, hot stocks (alerted in
  the last hour or in play) every 15 min, the others every 45 min; a refusal rests cool_s 120 s, doubling to 15 min.
- The System page shows how many chain calls went in the last 2 minutes.
- On 18 Dec the Mac ran 3.90 with rules/dhan_chain.json gap_s set to 14 from 13:32 (a hot edit, undone after the close
  so the next start updates).

## 3.90: the System page's three red lines on the first Dhan day (18 Dec 2026)

Mandeep, 18 Dec 09:15: "solve red erreors". Fixed in the morning without a restart (rules files only), in code after the close:

- **Dhan option chains: HTTP 429 "805: Too many requests. Further requests may result in the user being blocked"**
  (40 of ~400 chain calls from 09:15 to 09:34). The old loop retried a 429 after 3 s - nearly every first 429 was
  followed by a second one, so a refusal kept a short penalty going. Now (live/dhanchain.py, rules/dhan_chain.json):
  gap_s 4.2 (a whole 4 s between two calls by any clock rounding; Dhan allows one every 3 s), a 429 is asked once and
  never retried at once, after a 429 the chains rest cool_s 60 s, doubled on every further 429 up to cool_max_s 900,
  back to 60 after a good answer; the page shows only an error of the last 10 minutes (before, one stock's message
  stayed up to 15 minutes, till its next good answer) and how many times Dhan said "too many". On 18 Dec the chains
  were switched off from 09:34 (the Dhan-only options kept the greeks they had); the code fix runs from the next start.
- **Smart chart lines: "402 line touches in your book"** (the check wants 1,000+). The weekly line-book rebuild
  (06:18) built a book from 9 graded recorded days and saved it over the 1,197-day book of 11 Dec - unlike every other
  Lab job, which since 3.58 waits for lab_min_days (60) recorded days and saves nothing until then. lab/levelbook.py
  build() now does the same (histwin.TooFew, nothing saved, the earlier book stays) and live/linegrade.py asks again a
  day later, not every 30 minutes. The 11 Dec book is in data/archive/before_3.58/learnings/lab/level_book.json; putting
  it back in data/lab/ is Mandeep's call (display and shadow grading only - nothing trades from the lines).
- **Upstox options streamed: 1,940 of the 1,900 budget** (Upstox's own limit is 2,000 with greeks). live/engine.py
  _recenter widened the top stocks' strike windows up to the budget counting only the windows, then added the options
  that always stream - open paper trades, pinned options, alert options in their keep window, the desks' legs - on
  top. With rules/option_budget.json (reserve_fixed, a dated bullet from 19 Dec; earlier days replay as traded) those
  options take their room first and every option is counted once, in a window or not.
- **Main feed guard (no change):** at 09:01 the guard set Dhan aside on pre-market prices (62.6% of 2,250 agreed);
  after the open agreement was 95% at 09:15 and 99.1% of 1,665 by 09:24, and Dhan was back as the main feed by itself.

## 3.89: the rest of Dhan's Data APIs (18 Dec 2026)

Mandeep, 18 Dec 04:09: "dhan se jo bhi data mil sakta hai sab bana liya ya nahi agar nahi toh vo bhi banalo".

- **Closing auction (CAS Live Feed, Pro plan) - live/dhancas.py:** 15:28-15:45 on trading days, one connection (the
  main feed uses 2 of Dhan's 5): every F&O stock's indicative equilibrium price, buy / sell quantity at it, imbalance,
  reference price and best bid / ask, each index's indicative close; a row per instrument every 5 s to
  data/cas/<day>.parquet. Layout as the official DhanHQ-py 2.4.0rc1 CASFeed reads it (packets 9 / 10 / 50).
- **Technical Data (Pro plan), recorded - live/dhanrecord.py:** Dhan's indicator values (SMA / EMA, RSI, MACD, Stoch,
  ATR, ADX, pivots ...) for Nifty, Bank Nifty and up to 20 hot stocks every 15 minutes to
  data/dhan_technical/<day>.jsonl. Dhan keeps no history of them; recording is the only way they can ever be tested.
  The app's own indicators stay what it uses.
- **Company Info, recorded:** each F&O stock's overview, return ratios and shareholding every 7 days to
  data/company/<sym>.json (after 15:45 or before 08:45).
- **Market Quote, a first price:** an option only Dhan streams gets Dhan's current quote (one call a second, up to
  1,000 options) when the app has no price for it yet - never over a live price.
- **Not used, on purpose:** Expired Options Data (Mandeep's order of 11 Dec), every trading / account API (orders,
  funds, holdings - never), the Global (US) stocks feed (needs Dhan's US security list and a US account).
- These keep running after the close (the auction, company info) and stop with the app. Self-check
  `dhan_extras_389`; tests `tests/test_dhan_extra_389.py`; test_no_clash: the Live Market Feed connections in use
  (main 2 + auction 1, the 3.83 shadow skipped) stay inside Dhan's 5.

## 3.88.2: your switch for the main feed; the price check no longer depends on Dhan's time format (18 Dec 2026)

Mandeep (03:45): "aaj 18 dec ko kyu nahi chalegi?" - the release goes live today (pushed before 09:15, restart before
the open), so Dhan's main feed meets the real market for the first time on a trading day with no restart allowed in
market hours. Two safety pieces first:
- **One click, no restart:** System & logins → Dhan: "Switch to Upstox only" / "Use Dhan as main again" (setting
  `live.dhan_main`; the feed router reads it every second). Upstox only = Dhan's prices compared, never applied.
- **The Dhan vs Upstox check compares prices that reached the app within `same_moment_s` (2 s) of each other** -
  not the same trade second, which depended on how Dhan writes its trade time (if that were unreadable, the guard
  would never have compared anything).

## 3.88.1: the Dhan feed, hardened before its first session (18 Dec 2026)

- The feed process gathers Dhan's packets for 50 ms and sends them to the app in one message (Dhan sends about one
  instrument a message; one pipe message each would have cost the app more than the prices themselves).
- "Token expired" from Dhan: the renewed token is handed to the feed process as soon as the app has it; the same
  refused token is handed back only after 60 s - never a reconnect loop on a token Dhan just refused. Tested end to
  end against the local Dhan-speaking server.

## 3.88: replay = live with Dhan's extra options (18 Dec 2026)

From 3.85 a live day has the strikes only Dhan streams (every stock +-3, indices +-12) live, and the day's
recording keeps their minutes. A replay subscribed only Upstox's budget, so those options would have been missing
from a replay of such a day (more replay-vs-live mismatches, Mandeep's open question). Now the replay feed
(live/replay.py `RecordingFeed`) takes the same Dhan-only strikes from the engine's strike-window recenter and feeds
their recorded minutes - only for days recorded with Dhan as the main feed (rules/feeds.json `dhan.valid_from` on);
days before it replay exactly as before. Test: `tests/test_dhan_main_385.py`.

## 3.87: greeks and IV for the options only Dhan streams (18 Dec 2026)

Since 3.85 Dhan streams every F&O stock's strikes +-3 and the indices' +-12 that Upstox's budget leaves out - but a
live feed has no greeks (Upstox streams them only for its own ~1,900 options). Those options had no delta or IV: the
five accounts' chart-reward check fell back to delta 0.5, and the alert's option card showed no IV.

- **live/dhanchain.py (gun) + rules/dhan_chain.json (on):** Dhan's option chain (Data API; one call every 3 s, kept
  at 3.1 s) gives every strike's delta, gamma, theta, vega and IV. One underlying a call, the most overdue first:
  indices every 2 min, stocks alerted in the last hour or in play every 3 min, every other stock with Dhan-only
  options every 15 min (~19 calls a minute, ~7,000 a day of Dhan's 100,000, through lab/dhan.py's shared pace).
- Only the Dhan-only options get them (`MarketState.set_greeks`: never a price, never the last-update time); the
  options Upstox streams keep Upstox's greeks. Real market only, while Dhan is the main feed.
- Self-check `dhan_option_chains`; tests `tests/test_dhanchain_387.py`.

## 3.86: the order book - all of Dhan's depth (18 Dec 2026)

Mandeep, 18 Dec: "dhan ka pura use karo 200 level wala or baaki sab bhi ... pura fayda lo". Dhan's Pro plan gives 5
sockets of 200-level depth (one instrument each) and 5 of 20-level depth (50 instruments each). The app used 2 of the
200-level sockets (Nifty and Bank Nifty futures) and none of the 20-level ones.

- **live/book.py (gun) + rules/depth.json (bullet, on):** 3 more 200-level sockets follow the stocks with the newest
  directional alerts (their cash market book), each held at least 15 minutes before it moves to a newer alert's stock;
  one 20-level socket carries up to 50 books: today's in-play list, the nazar list and the stocks alerted in the last
  hour, rebuilt every 5 minutes (a changed list reconnects at most once a minute).
- Every minute one row per book to data/book/<day>.parquet (bid vs ask quantity, the imbalance near the price, the
  biggest walls - the same reading as the index books); a directional alert keeps its stock's book at that moment
  (`a["data"]["book"]`; 200 levels when the stock has a slot, else 20).
- **Record only:** no rule, model or account trades on it - the conviction model still reads only the Nifty / Bank
  Nifty books it was trained on. Using a stock's book in a rule is a later, approved change after a test on the
  recorded days. System & logins → Dhan shows the slots and the 20-level list.
- Self-check `dhan_depth_sockets` (200 levels <= 5 sockets in all, 20 levels <= 5 x 50); tests
  `tests/test_book_386.py` (Dhan's 20-level layout, a local websocket server speaking Dhan's depth protocol).

## 3.85: Dhan is the main live price feed, Upstox the backup (18 Dec 2026)

Mandeep, 18 Dec (asked: trial first or live?): "jo dhan se aa rha hai vo sab main karo or upstox wala backup mein
rakho. aur seedha live karo". Upstox streams ~1,900 options (its 2,000 limit): most F&O stocks had only their ATM call
and put live. Dhan's Live Market Feed (Data API Pro, paid till 06 Jan 2027) allows 5 connections x 5,000 instruments.

- **live/dhanmain.py (gun):** Dhan's Live Market Feed in its own process (like the Upstox feed since 2.71): 2
  connections (rules/feeds.json `dhan.connections`), subscriptions 100 a message, each connection filled to at most
  4,800, never past it. Indices stream in ticker mode, stocks / futures / options in full mode (price, last trade
  quantity and time, volume, OI, average price, buy / sell quantity, best bid / ask, day range). Packets become the
  app's own ticks (the Upstox fields), keyed by the Upstox key: an NSE_FO / NSE_EQ key's exchange token is Dhan's id
  (checked: NSE_FO|144259 RELIANCE 29 Dec 1300 CE = Dhan 144259, RELIANCE 2885 = 2885); indices from the rules' index
  map (Dhan ids 13 Nifty, 25 Bank Nifty, 27 Fin Nifty, 442 Midcap Select, 21 VIX, 38 Next 50, 51 Sensex). Dhan's trade
  time is read as UTC or Indian-time epoch from the session's first prices; until then its ticks carry no trade time.
  A fatal disconnect (no data plan, too many connections, bad client, auth) stops that connection for the day; an
  expired token reconnects with the renewed one. The token is never logged or shown.
- **live/feeds.py router:** every subscription goes to Dhan and Upstox; the option strikes Upstox's budget leaves out
  (every F&O stock +-3, every index +-12, near expiry, at most 3,000) go to Dhan only (engine `_dhan_extra`, every
  strike-window recenter). Per instrument Dhan's tick reaches the app; Upstox's passes only when Dhan doesn't carry the
  instrument, has been quiet on it for 30 s, or Upstox shows a newer trade than any applied - prices never go back in
  time. Upstox's greeks, IV, previous close and day range are added to Dhan's ticks. When the whole Dhan feed sends
  nothing for 5 s, Upstox carries every price (one log line each way).
- **Guard (first-day safety net, no trial):** every few seconds Dhan's and Upstox's prices of the same trade second
  are compared; with 50+ compared and under 90% agreeing, Dhan's prices are set aside (compared only) and Upstox carries
  every price until they agree again at 97%.
- What changes for trading: the alert's option and the paper accounts' options now have a live price on far more
  strikes (before, a stock's non-ATM strike usually had none - "no option quote yet"). Paper only, as always.
- The 3.83 shadow connection is skipped while Dhan is the main feed (the comparison is in the router). `main: false`
  in rules/feeds.json = Upstox only, exactly as before. System & logins → Dhan shows where the ticks came from and
  the Dhan vs Upstox agreement.
- Self-check `dhan_main_feed`; tests `tests/test_dhan_main_385.py` (a local websocket server speaking Dhan's protocol,
  the real feed process end to end); test_no_clash updated (one router, Dhan main inside its 5 connections).

## 3.84: Dhan's market movers as a sixth list in the mover-timing shadow (18 Dec 2026)

The 3.80 mover-timing shadow replays five lists after the close (frozen 09:20 in-play, rolling in-play, price-led,
nazar base, nazar + price-led) to see which catches the day's top movers earliest. The app already fetches Dhan's own
market movers every minute (Data API Pro: F&O stocks' price gainers / losers, stock options' volume, futures' and
options' OI gainers - live/dhanintel.py, used by nazar's heat) but kept only the latest in memory, so it could not be
replayed. VBL on 17 Dec (rank 72 of 218 at 09:20, then a big run on ordinary volume) is the kind of move this asks about.

- live/dhanintel.py records each refresh (top 20 of each list, with the time it came) to
  data/dhan_movers/<day>.jsonl. Record only.
- live/mover_shadow.py `dhan_movers`: at each minute, the last refresh received by then (no look-ahead), the lists taken
  in turn rank by rank until `dhan_top` (10) names - a list as long as the in-play list, not five lists' worth
  (rules/mover_shadow.json `dhan_top`, `dhan_lists`). Only days with a recording count for it (from the first session
  on 3.84); the Paper page's mover table shows its own day count.
- Nothing trades; no live list, alert or paper account changes. Self-check `dhan_movers_384`; tests
  `tests/test_dhan_movers_384.py`.

## 3.83: Dhan options feed, in shadow (18 Dec 2026)

Mandeep (17 Dec): "shuru se bola hai ki live market mein saare stocks ka data live chahiye". Upstox streams ~1,900
options (its 2,000 limit with greeks): the indices +-12 strikes, every F&O stock's ATM call and put, the top-ranked
stocks +-3. So most stocks' strikes next to ATM - where an alert's option often is - had no live quote (3.79 streams
an alert's own option for 15 minutes, inside the same budget). The Dhan Data API Pro plan (paid till 06 Jan 2027)
includes the Live Market Feed: 5 connections x 5,000 instruments, unused until now.

- **live/dhanfeed.py (gun) + rules/dhan_feed.json (bullet, on):** one Dhan connection streams every F&O stock's strikes
  +-3 and the indices' +-12 (near expiry, re-centred on the price every 60 s; ~3,000 options, cap 4,800) in full mode
  (price, best bid / ask, volume, OI). One row per option a minute goes to data/dhanfeed/<day>/<HHMM>.parquet with
  Upstox's quote for the same option next to it when Upstox streams it; the day's numbers (coverage: how many wanted
  options had a fresh Dhan quote, how many of those Upstox does not stream; agreement: Dhan vs Upstox within
  0.1 / 0.5 / 1% on the options both stream) in summary.json and on System & logins → Dhan.
- **Shadow only.** Nothing alerts, trades, charts or learns from it; the app's prices stay Upstox's. Letting Dhan fill
  the options Upstox doesn't stream (paper fills on a live ask instead of none) is a later change on Mandeep's say-so,
  after the coverage and agreement are known.
- Protocol as the official DhanHQ-py 2.3.0 marketfeed reads it (v2 URL auth, JSON subscribe 100 a message, binary
  little-endian packets: 8-byte header, ticker 2 / quote 4 / OI 5 / previous close 6 / full 8 / disconnect 50). A
  disconnect for "no Data APIs plan", "too many connections", "invalid client" or "authentication failed" stops it for
  the day; "token expired" reconnects with the renewed token. The token is only in the connection address: every error
  text is scrubbed of it.
- Dhan ids for options come from the same scrip master the app already reads (lab/dhan_ids.py `option_ids`, read once
  per file). No new REST calls; the 200-level order book is a separate socket type (still one per index future).
- No-clash: test_no_clash `test_dhan_options_feed_is_a_shadow_inside_dhans_limits` (<= 5 connections, <= 5,000 an
  connection, one copy per engine, never writes a price); self-check `dhan_options_feed`; tests
  `tests/test_dhanfeed_383.py` (packets built with Dhan's byte layouts, offline).

## 3.82: screens off the event loop; every slow screen call says why (18 Dec 2026)

The speed files of 14-17 Dec: screens 1.9-2.6 s at their slowest (60-75 slow checks a day; the slowest call was
mostly the Paper page's, also Alerts, timeframes, Fortune and the board), while the same calls take 3-150 ms alone
(measured on a 17 Dec replay with the real 17 Dec database: Paper 4 ms, Paper accounts 4 ms, Alerts 3 ms, chart
37 ms, timeframes 143 ms). The time is lost when calls meet: on that replay, 14 calls at once took up to 1.7 s, and a
profile showed the web server's single event loop - the thread that also carries every page's prices - doing work for
other calls ~15% of the time:

- **The async screens made their JSON on the event loop.** The timeframe view (~360 KB: 12 ms clean + 27 ms encode +
  8 ms write), Fortune, candles, MindGame, market read, footprint and the lens ran their work in a worker thread but
  then cleaned and encoded the answer on the loop. 3.82 does both in the worker (`_run_json`, the 3.00 fastjson way
  for the async ones). Same bytes.
- **The Fortune chart's next-candle view ran on the loop and waited for the writer's lock.** Its three reads
  (`live_stats`, `recent`, `graded`) and the candle-forecast stats took `store.lock` - the lock every alert, paper mark
  and grade write holds - so while the 5-minute scan was writing, the loop (and every page) waited. The view now runs
  in the worker and reads on the screens' own reader (WAL, 2.99), like every other screen. Same rows.
- **A slow call says why** (rules/speed.json `slow_look`): a screen call still running after 1 s gets a look at what
  every thread of the app is doing (function names and lines only, never a value; up to 3 looks, 0.5 s apart). The
  look is kept with the slow call, shown under it on System & logins → Speed, and saved in the day's speed file
  (`slow_calls`), so the next slow day names the work that held the screens.

Measured (17 Dec replay at 5x, 14 screens asked at once every 2 s for 4 minutes, 3.81 vs 3.82 on the same data):
every call p95 402 → 277 ms; the page refresh (snapshot) p95 364 → 169 ms, slowest 740 → 277 ms; the Paper calls p95
~260 → ~150 ms, slowest ~750 → ~230 ms; chart p95 377 → 331 ms. The Fortune chart itself p95 640 → 784 ms: its own work
now waits its turn in a worker instead of holding every other call. The 14 async answers were compared byte for byte
(3.81 vs 3.82 server on the same data, errors included): identical.

Nothing the user sees or trades changes. Self-check `speed_382`; tests `tests/test_speed_382.py`.

## 3.81: why each account said no is recorded; a replay uses the live day's in-play list (18 Dec 2026)

Mandeep, 18 Dec ("baaki sab ab tum fix karo"): replay = live, after a correct diagnosis of the 14-17 Dec replays (five
accounts, 99 trades one side took and the other did not). The causes, measured alert by alert against the live day:

| cause | share |
|---|---|
| the alert came on both sides within 2 min, the replayed account said no, and **no reason was recorded anywhere** | 30% |
| the alert never fired on the other side (+/-10 min) | 18% |
| one trade per stock a day: an earlier difference moved a later trade | 12% |
| the technical grade differed (A vs B / C) | 12% |
| the alert fired more than 2 min apart (real timing) | 9% |
| the In play account's 09:20 list differed | 7% |

On 8,638 alert pairs (same stock, kind and direction within 2 min) the technical checks that differ most are the last
15 minutes' trend (796), order flow (719) and VWAP (428): a replay sends 4 prices a minute and the minute's own flow,
not every tick. The replay's VWAP already comes from the recorded minute values (3.69); the rest needs tick-level
recording, not in this version.

- **Decision log** (rules/decision_log.json, live.db table `decisions`): every paper account's answer to each
  directional alert with an option — `taken` or the reason it said no (main account included). Record only, kept
  `keep_days` (30). It answers "why did no account take VBL?" directly, and a replay records its own answers in its own
  folder, so live and replay can be compared alert by alert. The Replay Lab trims the replayed day's rows from its copy
  (like the alerts).
- **The silent "no" gets its exact rule.** A paper account's try_open said no in nine places without counting a reason
  (all trade slots full, already holding the stock, the day guard - loss limit / profit lock / over-trading / cool-off,
  the risk check, no option quote yet, outside the entry time, severity, kind, automatic trades off); the accounts'
  answer was then "account rules (open trades, trades a day, time)" - the 30% "unknown". 3.81 keeps the rule in
  `last_why` (live/paper.py `_quiet`) and the decision log records it. It returns None in exactly the same places, the
  skipped counters and the accounts' "why not" counts on the page keep their old words: no trade changes.
- **A replay uses the live day's own 09:20 in-play list** (rules/replay_lab.json `live_inplay`): it was made at 09:20 from
  that morning's prices, so it carries nothing from later in the day; the replayed engine loads it (never before its
  own 09:20) instead of ranking the stocks again on the replayed prices (14-16 Dec: 4-6 of the 10 names differed).
  A live session and a sim make the list exactly as before.
- Days replayed before 3.81 are replayed again (`redo_before_version` 3.81); the old results are kept in
  data/replay_lab/before_3.81/.
- Fable's 5a report (68% "timing") was a classifier artifact: it counted any alert of the same stock as "timing".
  The corrected table above comes from the replays' own databases; the 14 Dec BPCL case: live ORB 09:40:16 traded by
  three accounts, the replay's ORB at 09:40:55 (39 s later), grade A, risk pass, option quoted 7.6 / 7.7 — and no trade,
  with no recorded reason. The decision log closes that gap.

Self-check `decisions_381`; tests `tests/test_decisions_381.py`.

## 3.80: a shadow that lists the day's movers earlier (18 Dec 2026)

The in-play list is picked once at 09:20 and frozen for the day. The recorded-day research (data/archive/fable_p2,
sent 18 Dec) replayed the recorded days and found two ways to list the day's big movers clearly earlier, so this
records them **in shadow** — no live list, alert, paper account or default changes; the switch is a later,
Mandeep-approved change, champion vs challenger:

- **rolling refresh (c):** recompute the 09:20 in-play formula on a rolling cadence instead of once. 09:20-only
  listed ~1.75 of the day's top-10 movers; rolling every 15 min listed ~8.2.
- **a price-led source (i):** top stocks by |return over the last 30 min|, at any volume. A volume-led / heat-led
  list is blind to ~1 in 4 of the day's big moves (27.7% ran on ≤1.2× volume); a price-led list adds them. It raised
  the share of the day's top movers noticed to a break from 0.77 to 0.94.

A quiet in-play name (ii) was a wash, so it is not recorded; volume is **not** a filter.

- **live/mover_shadow.py (gun, after the close):** for each recorded day, replay minute by minute and record, against
  five lists — the frozen 09:20 in-play list (the yardstick), the in-play formula rolling, a price-led list, and the
  nazar base with and without that source — when each first listed each of the day's top movers, how much of the move
  was left, and which breaks (day high/low, the opening range) it would have noticed in time. Recorded only:
  `data/mover_shadow/<src>_<day>.json` per day and `data/mover_shadow.json` in all; surfaced on the exit-shadow view.
  No look-ahead: a bar stamped at minute t is knowable only from t+60.
- **The bullet (rules/mover_shadow.json, dated from 2026-12-18):** `on`, `top_movers` 10, `inplay_top` 10,
  `heat_top` 6, `price_top` 6, `rolling_min` 15, `window_min` 30, `tick_min` 5, `lead_min` 5, `min_move_pct` 1
  (a day whose top name ranged under 1% has no movers: the recorder records nothing for it). Off or missing means
  the recorder simply does nothing (shadow, no change to any live list).
- **Wiring (no new connection):** `exitshadow.build_all` runs it after the other after-close shadow tests
  (opening doors, regime, effort, opening facts, Greek check, then the mover shadow). It reuses the day's own
  recording — no new feed or API call. Shown on the Paper page's shadow tests (the mover-timing table, five lists ×
  movers listed per day / start → first listing / breaks noticed in time); the self-check entry is on System & logins.

Tests: tests/test_mover_shadow_380.py (the five lists on a synthetic day; rolling and price-led list the movers
earlier than the frozen list; no look-ahead; a day with no recording or no movers records nothing; the self-check
entry and the exit-shadow wiring). Self-check `mover_shadow`.

## 3.79: a directional alert keeps its option streaming (17 Dec 2026)

When a directional alert with an option idea fires, that option is subscribed to the Upstox option stream right at
that moment — so its price is live from the first second of the alert. The alert's own option is NOT guaranteed to
be streaming yet: `_suggest` returns any option with a last price in the state, and that can be a REST seed or a
stale print (17 Dec: the VBL options were not streaming — its 420 CE sat frozen at 7.65 from 11:30 to 12:00 while
the stock went 418 -> 438 — so a subscribe, not a re-offer, is the point). No default, alert or trade changes: the
stream keeps a price alive only; an old alert is NOT re-offered to a paper account when its quote arrives (offers
fire on a new alert, deduped by the cooldown; the stream just keeps a price live).

- **The bullet (rules/alert_stream.json, dated from 2026-12-18):** `{"on": true, "keep_min": 15, "max_extra": 12,
  "valid_from": "2026-12-18"}` — the next open session. Sessions before it replay exactly as they were traded; the
  file missing or broken means the stream is simply off (shadow, default off).
- **live/engine.py `_alert_stream` (called from `_emit` after the main paper trade):** for a directional alert that
  names an option, the option is held in `self._alert_stream_holds` until `keep_min` minutes past the alert; a
  recenter in between keeps it live (`_kept_option_keys()` now unions the four keep-sets — open paper trades,
  extra accounts' open keys, pinned, and the alert-stream wants — instead of four inline lines), and after the keep
  window the next recenter un-subscribes it back.
- **The subscribe is background, never a pin, never a synchronous quote (gate fix on be714f9):** the first draft
  called `ensure_live`, which PINS the key (`self.pinned.add`) — a pinned key is kept live all session, so an alert
  option would never drop after keep_min, `max_extra` would bound nothing, and the pinned set would grow toward the
  option limit over a day. Now: `feed.subscribe([key], "option_greeks")`, `opt_subs.add(key)`,
  `_seed_later([key], "alert")` — the REST seed runs in the background thread, so the alert path neither blocks on
  a synchronous `rest.quotes` call nor spends REST budget on every alert.
- **The cap is a second bullet on the first one:** at most `max_extra` alert options stream at once, and that cap
  sits INSIDE the Upstox option budget — `len(opt_subs) + 1 > option_budget` refuses the stream, it is never
  force-added past the limit. An option already streaming just extends its hold.
- **A paper trade holds its own option on its own:** the recenter's paper-trade union is unchanged in behaviour,
  so a kept option that a paper account takes never expires just because `keep_min` ran out.
- **Nit folded in from 3.78:** `fill_gap_for` cached only non-None values, so before `valid_from` (returns None)
  the file was re-read on every call — the cache now uses a sentinel so None is cached too, and the unused
  `import time` is dropped.

Tests: tests/test_alert_stream_379.py (the subscribe call at the alert, the cap, the drop after keep_min — the
option is un-subscribed by the recenter and is NOT pinned and NOT in the kept set; a paper trade keeping its option
live past keep_min; the background seed with no synchronous REST quote; a pre-valid_from day replaying as traded;
the rules file missing or broken = off) and tests/test_no_clash.py `test_alert_stream_stays_inside_the_upstox_option_budget`
(the new no-clash check: the cap inside the Upstox option budget, and the seed is a background `_seed_later`, never
`ensure_live` / a pin). Self-check `alert_stream_379`.

## 3.78: void fills shown as void, a lagging quote never fills, one fidelity retry (17 Dec 2026)

Four QA fixes from the 17 Dec session. Nothing changes a live trade, an alert or a default; the fill-gap guard is
a dated bullet (from 18 Dec, the next open session) and earlier days replay as they were traded.

- **A void fill is shown as void, not "open" (live/daybook.py, webapp/static/live.js):** 3.76 voids a fill at a frozen
  bid / ask and keeps it out of every money figure - but the day book still showed it under "open" (calendar, the
  day build, the trade rows) and the Pro day detail called its "why" the closed-trade text. Now: the calendar and
  the per-account day figures count `"void": n` on its own (open stays open-only), a void trade's "why" is its own
  reason note ("Not counted: filled at a frozen quote"), the void gets a bad chip of its own instead of the
  late / giveback / decay chips, and the JS shows "N void" (title "filled at a frozen quote: kept, not counted") in
  the calendar cell, the day header, the account chips and the trade-row status cell - and in the Pro month-grid
  cells too (Mandeep, 17 Dec: yes). The per-account void count rides on `calendar()`'s account dicts. Money figures
  stay closed-only.
- **The exit shadow drops a voided day when its trades change (live/exitshadow.py):** the per-day cache file is now
  tied to a fingerprint of the day's COUNTED set - the (id, status) of every paper row of that day - so when a trade
  becomes void the cache is remade instead of holding the voided trade. A void never enters the shadow. The cache
  shape is `{"fp": ..., "rows": ...}`; the old plain-list files never match a fingerprint and are remade once.
- **A quote far from its last price never fills (rules/quotes.json "fill_gap", live/state.py, live/paper.py,
  live/bench.py):** the 17 Dec APLAPOLLO case - the option's bid / ask had run off from its last price (the quote
  lagged the market ~15 %); the trail armed on the lagging quote's best price and the exit fired at a bid 15 %
  below the last price: -Rs 924 on each of the three accounts (5 such trades since 11 Dec, -Rs 5,768). New dated
  bullet `"fill_gap": {"pct": 10, "valid_from": "2026-12-18"}`: while the option's quote mid and its last price are
  more than `pct` apart, (1) a new open never fills on that quote - the paper open skips with "quote far from the
  last price, waiting for a fresh one" (the automatic path only; a manual open is the user's own call), and
  (2) the open trades' trail / target / profit checks skip that minute - the lagging quote must not move the best
  price or arm the trail. **The stop loss keeps working on a lagging quote, and so does the lvl chart stop**
  (`_reversal` runs even on a lagged minute - for the five accounts' "lvl" plans it IS the chart stop, and it is
  what builds the underlying's 5-min candles; the frozen peak above still cannot arm the reversal). The bench's
  `force` (market close), "end of day" and "time limit" keep working on a lagged leg too - only the target and the
  trail wait. The rules file is read at most once per (day, mtime), not on every tick.
- **A day whose fidelity keeps failing scores one more time, then counts as done (lab/replaylab.py):** a saved
  result whose fidelity is `{"error": ...}` used to be "not done" every night, so a day with a scoring bug
  re-replayed every night (~49 min each). Now the day's file carries `fidelity_tries`; the 1st failure schedules
  one more replay to re-score, after the 2nd the day counts as done. The Replay Lab page shows the day's error
  ("Not scored: ...", with which retry it was) and a "N days not scored" line in the summary.

Tests: tests/test_daybook.py (a void is kept, not open, not counted), tests/test_exit_shadow_359.py (the voided
trade drops out of the cached day), tests/test_paper_account.py (the dated bullet, a lagging quote does not open,
does not arm the trail, the stop loss still works), tests/test_bench.py (the bench takes the same guard),
tests/test_replay_fidelity_377.py (the one-retry counter, the day done after the 2nd failure). Self-check `qa_378`.

## 3.77: replay = live (fidelity): the day's own order flow, trade counts, rebuilt early chains, a bar against its live self (16 Dec 2026)

Phase 1, sub-step 1d (Mandeep, 15 Dec: "replay = live"). A replay of a recorded day must reproduce the LIVE day — its
trades, its P&L — so the Lab's verdicts rest on a fair test. Three gaps kept it from that; all fixed here. Nothing
changes a live trade, an alert or a default; the fidelity check is shadow (it is shown, nothing trades on it).

- **The day's own order flow in a replay (live/replay.py, live/state.py, live/engine.py):** live order flow is built
  from every tick (`MarketState._classify`, `analytics.order_flow`); a replay sends only a few price points a minute, so
  its classified split and `trades_5m` were not the day's flow and its grade-A "order flow with it" check was not the
  day's. Now a replay feeds, at each completed minute, that day's REAL per-instrument buy / sell split — rebuilt from
  the recording's per-minute cumulative `vol` and `cvd` (`buy = (Δvol + Δcvd)/2, sell = (Δvol − Δcvd)/2`) — straight into
  the instrument's flow (`state.feed_recorded_flow`), without re-classifying the synthetic price path (tick
  classification of the flow keys is switched off, in replay only).
- **Per-minute trade counts, recorded (live/record.py, live/state.py, rules/vault.json):** the minutes recording now
  carries `ntrd` (the cumulative count of classified fills, like vol and cvd; a day file started before this gets the
  column added, older rows stay NULL). From the first session that runs this code (17 Dec, `trade_counts_from`), a
  replay's trade count is the recording's own. For the older days the stated fallback is "the minutes that traded" and
  that day's replayed order flow is marked **approximate** (`flow_approx`).
- **Rebuilt early IV chains (live/replay.py):** the full option chains are swept on a 30-minute cadence, so at 09:15–09:30
  the scanner's first ask has no recorded chain yet (on 14 Dec: SWIGGY's first at 09:32; BPCL, PIDILITIND, UNOMINDA
  at 09:43). Before its first recorded snapshot, a replay now REBUILDS the chain the scanner asks for from that day's
  own per-minute quotes (ltp, bid, ask, OI, IV; strike / expiry / side from the instruments master), flagged
  `rebuilt` — so the early-IV window is the day's, not empty. Every on-demand chain the live scanner fetches is already
  recorded (`engine.chain()` → `recorder.chain()`), so from now on the recorded window keeps growing.
- **The fidelity bar (lab/replaylab.py, rules/replay_lab.json, the Replay Lab page):** every replayed day is checked
  against its OWN live day, on the five paper accounts — the Phase 1 rule Mandeep accepted: same account, symbol,
  direction, entry within 2 minutes; **trade match both ways ≥ 90%** (raised from 80 because the two fidelity fixes
  above went in with it) and the **P&L gap ≤ 15% of that day's total |trade P&L|** (the sum of |net| of the live
  five-account trades — not of the net P&L, so a flat day cannot break the percent). Shown per day (pass / below the
  bar) and as a running average on the Replay Lab page. Shadow only.
- **Void fills stay out of the money (16 Dec, 3.76's badfill):** a trade 3.76 voided (filled at a frozen bid / ask)
  did happen live, so the MATCH counts it — but the P&L gap leaves the void live trade and its matched replay twin
  out, as with live/badfill.py ("void drops out of every money figure"). `void_live` in the fidelity dict says how
  many a day carries. The quote-age check starts 17 Dec, so a replay of the 15/16 Dec days still takes those fills
  (they are not void in the replay) - the exclusion is on the P&L side only.
- **Days replayed by an older app are replayed again (`redo_before_version`):** a saved result from an older version
  (or one without its fidelity key) is not "done" - the day is replayed with the current code, and the old file is
  MOVED to data/replay_lab/before_3.77/ first (kept, never deleted). The picker, the summary and the AI ideas all
  read through `pending` / `done_days`, so they see the redone day, not the stale one. The summary skips the days
  that have no fidelity key yet, so the nightly build never crashes on those - it shows the fidelity so far and
  fills in the rest as the days get redone.
- **An app restart in the middle of the day (15 Dec: restarted 12:24) does not become a flow burst (live/replay.py):**
  the recording's cvd, trade count and cumulative volume restart from 0, so the minute of the restart has an UNKNOWN
  buy / sell split - a replay feeds NOTHING for that minute (the live engine's flow was empty right after its own
  restart), and only feeds minutes whose split is sane (0 ≤ buy, sell and buy + sell = that minute's volume).
- **A scoring bug never loses a replayed day (lab/replaylab.py):** the replay takes tens of minutes, so if the
  fidelity step itself fails (it did, on 15 Dec, until the matcher's per-account indexing was fixed), the day is
  still SAVED, with `"fidelity": {"error": ...}`. The summary skips such a day, and it is not "done" - the next redo
  re-scores it.
- **Fidelity on the two re-replayed days (the isolated worktree folder, before -> after):** 14 Dec: matched 6/23 ->
  16/23 (live-reproduced 26.1% -> 69.6%), P&L gap -60,582 -> +47,302 (76.0% of the day's total |trade P&L| - outside
  the 15% bar). 15 Dec, after the restart-reset guard and the matcher fix: 18/31 live reproduced (58.1%), 18 of the
  29 replay trades were live (62.1%), P&L gap Rs 6,210 (5.3% of the day's total |trade P&L|). Before the guard it was
  16/31 matched and a gap of Rs 10,312 (8.9%) - already inside the bar; the guard narrowed it. Neither day reaches the
  90% two-way trade-match bar yet (the match roughly doubled on both days - the honest state).

Tests: tests/test_replay_fidelity_377.py (the flow rebuild, the rebuilt chain, the fidelity matcher with its void
handling and the redo check - offline) and the self-check `replay_fidelity_377`. The replay-path changes are
replay-only, so no Lab rule's backtest moves (lab regression, 16 Dec: 0 of 3862 saved rules differ between 3.76
and 3.77 on the same bar table; the "468 changed" note in the Mac's own lab_regression is a pre-existing environment
drift - the same set at 3.75 and 3.77).

## 3.75: secrets only in the macOS Keychain (15 Dec 2026)

Mandeep, 15 Dec 2026: the app folder will also be opened by another AI session (Claude Code in VS Code through a
third-party gateway), so no credential may be readable or usable from the folder. An audit found them in two plain
files (user_settings.json: Upstox / Kite / Dhan / Telegram settings; data/upstox_token.json: the daily token); none
was ever in git history (303 commits checked; only fake test values). Nothing here changes a trade, an alert or a rule.

- **radar/vault.py:** `get_secret(name)` (raises with the exact `keyring set banknifty_radar <name>` command),
  `find_secret(name)` (None, for optional features: Kite, Telegram, AI), `set_secret` / `delete_secret` for the
  app's own logins. Keychain service `banknifty_radar`, else env `RADAR_<NAME>`; read values kept in memory 5 min.
  It never prints or logs a value. 15 names (`vault.NAMES`).
- **Settings:** radar/config.py fills the secret settings (`vault.CONFIG_KEYS`) from the vault and sends them there
  when saved; user_settings.json keeps settings only. The Settings and System pages now mask every one of them
  (before, API keys, the Dhan client ID and the Telegram chat ID were shown whole).
- **Tokens:** Upstox and Kite daily tokens go to the Keychain; their files keep who / when / expiry only (an old file
  that still holds a token is moved on first read). Dhan tokens (paste, renew, API-key login, TOTP login) go through
  the settings, so to the Keychain. The Dhan PIN and TOTP key moved to `banknifty_radar` (the old "Stockway Dhan
  auto-login" entry is still read); the plain-file fallback `data/.dhan_auto` is gone.
- **tools/migrate_secrets.py** (run once on the Mac, app stopped; `--dry-run` first): moves every secret out of the
  files, reads each back before taking it out, and drops the browser-autofill copies (Kite fields = the Upstox key and
  secret, a Telegram "bot token" and "chat ID" that are not real ones). **tools/check_secrets.py:** OK / MISSING per
  name, never a value.
- **Guards:** .gitignore covers `.env*`, `*.session*`, `*token*.json`, `*credential*`, `.dhan_auto`,
  `.claude/settings.local.json`; CLAUDE.md has a Security section; on the Mac (not in git) `.claude/settings.local.json`
  denies reading token / secret / .env / .session / settings files and asks before every shell command, and
  `.git/info/exclude` lists `.vscode/` and that file. Self-check `vault_375` (wiring) and `secrets` (none in files).
- **Limits, said plainly:** Claude Code's Read deny rules cover its own file tools, not shell commands, and the
  Keychain gives a value to any program run as you with the same Python. What actually stops another session is
  approving its shell commands yourself (the "ask" rule; never auto-accept / bypass mode), Claude Code's /sandbox, or
  giving it a code-only copy of the repo in another folder.
- tests/test_vault_375.py (in-memory keyring from tests/conftest.py: no Keychain, no broker, no Telegram).

## 3.74: dates on everything shown; UI fixes from a page-by-page audit (15 Dec 2026)

Mandeep, 15 Dec 16:23: "check what things are missing to show, is every time date heading and decription is good
explanable ... there should not be confusion about the dates of things showing. Check where we can better the UI and
fix all the bugs". A copy of the Mac's data (no tokens or settings) was opened in a headless browser: 38 pages at
desktop and phone width, every console error, failed request, slow call and sideways scroll listed, and every
section checked for "which days is this?". Nothing here changes a trade, an alert, a rule or a result.

- **One date style (webapp/static/app.js):** `dayLabel` "Tue 15 Dec", `dayShort` "15 Dec" (the year shows for other
  years), `dayRange` (the year shows when a range crosses one), `daySpan` "3 days: 11, 14, 15 Dec" or
  "21 days, 4 Nov – 15 Dec", `madeAt` "today, 16:02" / "Mon 14 Dec, 18:54" (IST, whatever the computer's own zone),
  `todayIso` by IST. About 70 places that showed 2026-12-15, 12-15, 14-DEC-2026 or a raw ISO stamp now use them.
- **Every count of days says which days:** shadow tests and entry tests (per account and in total), Day read sections
  (doors, effort, regime, size, VIX/16, gap fill), capital test, Replay Lab rehearsals and unseen days, Focus
  challengers, honest grade, Multiverse, Strategy board ranking, Peak capture, scorecard table ("By alert type" now
  says the days its latest 5,000 outcomes cover, `live/record.py scorecard_span`) and the latest-200 count.
- **Every "today" says which day:** `live/session.py phase()` (before the open / market open / after the close / no
  NSE session) on the Day read page; the expected move names the next session; the Options lens and the whole-market
  lens say when they show the last recorded session; FII futures and cash name their day.
- **Bug: "Best today" on Paper used all-time totals.** It now uses today's numbers and says the day; the totals say
  "since <first day>".
- **Older studies are marked:** results made on the history before `research_from` (rules/history_window.json, now in
  /api/status) carry an "older study" mark: the Strategy Lab's last run (banner with train / validation / holdout
  dates), the day-type Lab, the auto pick's holdout. The Trend Rider block says its real span (lab/rider_lab.py saves
  first / last) instead of "1 year".
- **Alert quality:** "since" is the later of the rule's start and the first compared day (was a fixed 3 Dec).
- **UI:** the Day calendar's account picker no longer scrolls the phone screen sideways; the sidebar says the Daily
  radar is frozen (no model; it waits for enough recorded days, in its tooltip) instead of "no model yet"; "Earlier review (13:30)".
- **Left as they are (said, not changed):** the Scorecard's first load takes 2-3 s (credibility and Focus challengers,
  kept in memory after); the speed guard's feed warnings flap (a default, Mandeep's call); Telegram is not set up.
- **Paper:** "Which alerts make money" and "Closed trades" say since when (live/paper.py `first_day`); the closed
  count is all closed trades, not the 200 listed. Strategy Lab: "stock options (1 year)" now reads "from the first
  recorded day" (the downloads start there since 3.58).
- tests/test_dates_374.py (helpers run in node with a fixed clock, session phases incl. Saturday, every new dates
  field, the scorecard span); self-check `dates_374`.

## 3.73: entry shadow (15 Dec 2026)

Mandeep, 15 Dec 14:32, on the shadow tests table: "or entry ?". The shadow tests changed only exits and a few skip
gates; how and when to buy was tested only on the test bench's signals (Multiverse delays), never on the five
accounts' own trades.

- **live/exitshadow.py (gun):** each of the five accounts' closed trades is also bought another way on the day's
  recording (the option's recorded ask; a 1-minute candle counts once closed): **2 / 5 min later**; **1-min close
  past the level** (the alert's level, else the stock's own price at the alert; no trade if none within 5 minutes);
  **retest** (after a close 0.15% past the level, the price comes back to it and a 1-minute candle closes past it its
  way within 15 minutes; a close back through it or no retest = no trade); **limit 5% lower** (filled if the ask
  reaches it within 10 minutes).
- **Two numbers per way:** *trail* = bought that way, then the main account's trail exit, next to "real entry,
  trailed" (the same exit, so only the entry differs); for the two filters, *keeps* = the real result (own exit) of
  the trades they would have taken. Better days for both.
- **Bullets:** rules/exit_shadow.json `entries`. Days already made are made again once with the entry ways.
- **Page:** Paper > Shadow tests > Entry tests.
- **11 Dec (one day, in-sample, cloud copy, 50 trades):** own exits −₹42,421. The retest filter would have kept 16
  trades worth +₹7,057 (it skipped the failed breaks), but it never fired on the index account's trend-day trades
  (their trail was +₹92,765). Bought 5 minutes later and trailed: +₹35,490 vs −₹699 for the real entry trailed (mostly
  the index account). The 5% limit filled 16 times, on trades that went on to lose (−₹71,036 real): a lower limit fills
  mostly on losers. One day proves nothing; the table grows each day.

## 3.72: a stale trend-day call is paused; a feed silence is said (15 Dec 2026)

Mandeep, 15 Dec 13:55, on the day's review ("iska kya solutions hai ... solve this"):

- **What went wrong on 15 Dec:** the day-type model's last checkpoint is 12:15. Its 12:15 read called a down trend day
  (p 42%), and that call stood for the rest of the day while Nifty climbed back from its 10:15 low (~25,834) to
  ~25,980. Account B skipped A's LT CE (13:13, +3,026 in A) and JUBLFOOD CE (13:36, +6,991 in A) as "against today's
  trend day". The same stale call also kept the profit-lock exit off for trades "with the trend".
- **Fix (lab/daytype.py `confirm`, dated from 16 Dec in rules/daytype.json `confirm`):** a trend call holds only while
  the index agrees: a down call while it is in the lower half of today's range so far, an up call in the upper half.
  Otherwise the call is **paused** (accounts and the profit-lock exit treat it as no call) until the price agrees
  again; a pause and a resume are logged once. The read itself, the checkpoints and the models are unchanged
  (`trend_raw` gives the old read). Days before 16 Dec, the Lab and anything without live bars behave exactly as before.
  On 15 Dec's prices: the 10:40 call holds (lower half), the 13:13 call is paused (near the high).
- **Judged apart:** a trade an account takes only because the call is paused is logged and kept per day (kv
  `trendgate:<day>`), so its result can be compared with what the old rule would have done.
- **The internet went down 11:56-12:23 on 15 Dec** (27 min without prices; the scanner restarted itself at 12:24 and
  refilled the missing 1-minute candles). The app recorded the silence but said nothing. Now (live/health.py): after
  2 minutes without prices a notice (System page, Telegram once set up) says since when and how many paper trades are
  open; when prices are back, a second one says for how long, and the day's silence record keeps the trades that were
  open (their exits were not checked in the gap).
  A replay or simulation (its own clock) is never counted as a silent feed and never sends these notices.
- Nothing else changes; promoting or removing B's no-trade zones stays Mandeep's call after the 5-day luck test.

## 3.71: Fibonacci golden pocket (Mandeep's PDF, 14 Dec 2026)

Mandeep, 14 Dec 02:37: "Kya humare paas Fibonacci indicators hain haan toh theek nahi toh ek baar ye pdf dekho"
(Sampati Trading Academy, "The Fibonacci Trading Guide": meaningful swing, golden pocket 0.618-0.65, golden pocket +
demand zone / order block, lower-timeframe CHoCH + buying reaction, stop below the structure).

- **Already in the app:** the retracement of the last up / down swing on 5-min and 30-min (`fib_up` / `fib_dn`,
  lab/tfacts.py, Lab and live), the day's fall / rise taken back (`fib_dday` / `fib_uday`, lab/pafacts.py, Ghanshyam's
  0.71 strategy) and smart-money structure (live/smc.py: CHoCH, BOS, order blocks, FVG, premium / discount).
- **Gun (missing piece):** the same swing's length in candles and size in ATRs, `fib_up_len` / `fib_up_size` /
  `fib_dn_len` / `fib_dn_size` on 5m and 30m, for the PDF's "meaningful swing" (5-8 candles). `fib_up` / `fib_dn`
  unchanged (a test proves it), no look-ahead (a test proves it).
- **Bullets: `rules/strategy_files/fibonacci_golden_pocket.json`** (10 strategies, 80 Lab rules): the golden pocket
  without confirmation (control); GP then CHoCH; GP + CHoCH + an order block (the full checklist); the same at
  0.786-1.0 (control); the 30-min golden pocket with the 5-min CHoCH and order block. Calls on up swings, puts on down
  swings; swing of 5+ candles and 2+ ATRs; stop at the last swing, 1.6R / 2R / day / standard exits. Upload it on
  Strategy Lab > Strategy files: Lab on recorded days it never saw + test bench only.
- **Study first (16 recorded days, 224 symbols, spot, 5-min legs of 5+ candles and 2+ ATRs, 1-min CHoCH, stop at the
  swing's start, target its end):** golden pocket alone −0.014R (win 42% vs the 38% it needs), no better than 0.382
  (+0.005R) or 0.5 (−0.008R); with the CHoCH −0.003R; with the CHoCH and an order block +0.070R (n 888, both halves
  positive, luck p 0.13 before the correction), but 0.786 with the same +0.058R. Read: the order block + CHoCH carry
  it, not the 0.618. Not proven; option costs not in these numbers.

## 3.70: stacks and the AI's ideas in the Replay Lab (13 Dec 2026)

Mandeep, 13 Dec 15:10: "Is me ai bhi Jo humne daala tha taaki new new tarike ban sakein or kya better new idea ban
sakte hai overall replay mein test karne ke liye vo hai ?" Before 3.70 it was not: the AI's ideas went to the
Multiverse (evening analyst), the Fusion Lab and the Strategy Lab, and the Replay Lab tested only the 8 fixed
exit-shadow branches. In live the AI only writes notes and explanations; it decides no trade, so a replay without AI
calls trades exactly like live.

- **Stacks (live/stacks.py, gun):** a stack is a small JSON rule over one trade: skip groups (gates), trail groups,
  an exit (own / trail / half), optionally some of the five accounts and some kinds of day (gap, size, VIX bucket).
  Its conditions use the trade's facts as known at entry: time, gap (signed, size, with the trade), the 09:45 door
  read (entries after it), the last closed footprint candle's delta, the last closed half hour's regime, the opening
  size (entries after the first 15 minutes), the Greek check's fails. A fact not known at the entry is never true.
  Anything outside the grammar is refused and never scored.
- **Exit shadow:** `day_rows(..., with_facts=True)` adds each trade's facts and its own / all trail / half trail
  results. The live exit shadow is unchanged (it does not ask for them).
- **Replay Lab:** each replayed day keeps its trades with those facts (data/replay_lab/<day>.json "trades"), so every
  stack is scored on every replayed day without replaying it. A day replayed by 3.69 (no trades kept) runs once more.
- **Written stacks (rules/stacks.json, 7):** trail with the gap and Greek gates; the same plus the delta gate; the
  gates with own exits; the index account trails; the index account trails with the gates; trail when any opening
  read says trend; everyone trails on a big-opening day. Written after seeing 11 Dec, so their fair test starts
  14 Dec.
- **The AI's stacks (data/replay_ideas.json):** each night, before the replays, the deep AI (Opus tier, task
  "replay_ideas") reads only the replayed days (pattern, own / trail / half, the trades by every fact bucket and by
  account, the stacks already tested) and proposes up to 5 new stacks with a one-line reason. One call, and only after
  a new replayed day. Invalid ones and repeats are refused and listed. Every idea is kept; the newest 200 are scored.
- **Fair test:** a stack counts only on unseen days (that morning's models) it was not written after (written: after
  seen_through; AI: days it did not see). The picker never offers a stack on such a day. A sign-flip luck test on the
  fair days' differences against the own exits, corrected for how many ways are judged (best-of-N), with a verdict
  after 5 fair days.
- **Page:** Research > Replay Lab, "Every way against the own exits": each branch, written stack and AI stack with
  its fair days, fair result vs own, luck p, verdict and in-sample result, and the AI's last call.
- **11 Dec (rehearsal, in-sample for every stack; cloud copies, 23 trades):** own exits −₹4,592; trail with the gap
  and Greek gates +₹25,849 (the delta gate added nothing here: no footprint in the cloud); gap wait +₹24,527; all
  trail +₹16,172; gates with own exits +₹15,291; index account trails +₹8,186. One seen day proves nothing; the fair
  tests start Monday 14 Dec.
- Nothing here trades: promoting a stack needs it to beat the own exits on fair days, pass the luck test, and
  Mandeep's say-so. System & logins: "Replay Lab stacks … (3.70)".

## 3.69: Replay Lab: every recorded day replayed unseen through the whole system (13 Dec 2026)

Mandeep, 13 Dec 13:29: "live day replay ho or jaise pura system analysis se lekar trade tak live mein karna hai vaise
hi testing mein bhi ho ... Wo din waise hi same test ho jaise live din hota hai system ke liye un dekha ... alag alag
din dekh ke us din ya parttren ke hisab se best choose kar sakein."

- **Replay Lab (lab/replaylab.py, rules/replay_lab.json; Research > Replay Lab, GET /api/replay_lab):**
  - Each recorded day (minutes, bars and option chains recorded) runs through the same engine as live in its own
    folder (tools/replay_check.py): scanner, analysis, alerts, risk check, every paper account, test bench. No
    Telegram, no AI, no broker.
  - **Unseen:** the copy of live.db loses that day and every later day, and the models, Lab rules and verdicts are
    the ones the app had that morning. A day without a morning snapshot runs with today's models and is marked a
    rehearsal: shown, never counted as a fair test.
  - **Branches** ("neuralinks": one analysis, many decisions): the replayed five accounts' trades go through every
    exit-shadow branch (own exit, half / all trail, doors, regime, size switch, gap wait, delta and Greek gates),
    per account and for the five together.
  - **Pattern by 09:45:** Nifty's gap bucket, its opening size, VIX bucket, its opening door.
  - **The picker** (walk-forward): for each day, the branch that did best on EARLIER days with the same pattern,
    else on all earlier days, else the own exits. Shown next to the own exits, every fixed branch and the
    best-in-hindsight upper bound; unseen days and rehearsals are counted apart.
  - Runs nightly after the Fusion Lab: 2 days a night (6 from Friday to Sunday), about 20 minutes a day, never past
    08:15.
- **Morning model snapshots (live/snapshots.py):** once a session day, before the close, every *.joblib, the
  day-type / situation / strict / multiverse / fusion verdicts and data/lab/*.json go to
  data/model_snapshots/<day>/ (40 days kept, no tokens or settings). Fair tests start with Monday 14 Dec.
- **Replay fix (live/replay.py):** a replay never sent the average traded price, so VWAP was missing. The technical
  funnel's must-pass VWAP check then failed on every replayed alert: grade C, and the five accounts never traded in a
  replay. The replay now sends each stock's VWAP from its recorded 1-minute candles, and each index future's from its
  minute snapshots.
- **Exit shadow:** `day_rows(..., rec_source=)` reads the upstox recording for replayed trades.
- **First run (11 Dec 2026, rehearsal, run in the cloud on copies; 19 min, 2,648 alerts):**
  - five accounts on today's rules: 23 trades, own exits −₹4,592
  - all trail +₹16,172; half trail +₹6,365; gap wait +₹24,527; Greek gate −₹1,308
  - doors / regime / size / delta need the Mac's day reads and footprint, so they were the own exits here
  - live that day, the five accounts on the 3.53 rules made −₹42,421 on 50 trades
- System & logins: "Replay Lab … (3.69)".

## 3.68: the shadow tests go into the Fusion Lab (13 Dec 2026)

Mandeep, 13 Dec 13:29: "Isko bhi fusion lab me daalna hai alag alag nuralinks banake quantam ke tarike se test karne
ke liye." The Fusion Lab already tries every combination (atoms × entries × exits) on every recorded day and judges the
best on days it never saw. The 3.59–3.63 shadow tests are now atoms there too, so they combine with everything else.

- **d_ day reads** (lab/fusionlab.py `day_read_facts`, from the same gun pieces as the shadow tests). Each read is
  known only from its own moment:
  - the gap from the previous close: with / against the signal, its size, and an early big gap (the exit shadow's gap
    wait: 0.6%+ before 09:45)
  - the opening size (from the end of the first 15 minutes, against the symbol's usual)
  - the opening door (from its 09:45 read)
  - the last finished half hour's regime (trending with / against, dead)
  - VIX/16
- **g_ Greek check** (`greek_facts`): pass, expiry day, IV dear, IV falling, theta's share of the premium a day, from
  the signal's own days to expiry, IV / HV and IV change.
- **f_ footprint:** the last closed 5-minute candle's delta with / against the signal.
- These atoms come after the max_atoms cut, with their own `late_atoms` (60), so the older families' atoms stay
  exactly as before. They are research-only: not offered live until the live offer computes them.
- **Seven seeds** written before any result (rules/fusion.json): greek_pass, no_early_gap, gates_stack (Greek pass +
  no early big gap), delta_with, gates_delta (all three gates), big_open_door, regime_with.
- The Fusion Lab waits for 8 recorded days on the fresh record (1 so far), then runs nightly as before.

## 3.67: Day read, and the menu in Day read / Evidence / Research (13 Dec 2026)

Mandeep, 13 Dec 06:59: "Sab karo" (claude/fit_audit_1213.md, items 4–5). Information only; no logic changes.

- **Day read > Today (new page, GET /api/dayread):** every reading of how today's day may go, on one page:
  - the expected move (model), VIX/16, and today's opening size once the first 15 minutes are over (each index
    against its usual on the recorded days before)
  - "Which forecaster has been right": each reading's own record on the recorded days (expected move band hits,
    VIX/16 inside %, opening-size link, doors' trend reads, regime follow-through, and the frozen Daily radar's own
    record)
  - opening size, gap fill by size, opening doors, regime and effort vs result tables, moved off the Paper page
- **Menu (15 → 13 entries):**
  - Day read: Today, Moves & news, and the Daily radar's tabs (the radar is frozen until enough recorded days)
  - Market & news: context, world, insider trades, briefs
  - Evidence (was Results): Scorecard first, Alert quality, Strict track, Trials scoreboard, Strategy board, Day calendar
  - Research: Strategy Lab, Fusion Lab, Strategy desk, Time Machine, Ghanshyam

  Every page keeps its address.
- **Paper page:** the Shadow tests card keeps the five accounts' exit challengers and gates, with a link to Day read.
- **Activity page:** its groups follow the new menu (Day read and market, Evidence, Research).
- System & logins: "Day read … (3.67)".

## 3.66: gun pieces in one home each (13 Dec 2026)

Mandeep, 13 Dec 06:59: "Sab karo" (claude/fit_audit_1213.md, items 8–11).

- **ATR (live/ta.py):** the true range was written 9 times. Now there is one `true_range` and named variants:
  - `atr` (rma, 10 bars): supertrend, setups
  - `atr_rolling`: candle shapes
  - `atr_trailing`: footprint candles
  - `atr_before`: forecasts
  - `atr_last`: trendlines

  Each keeps the length and averaging it had; a test proves every number is the same as before. One length for all
  would be a champion / challenger decision. The Lab keeps its own Wilder ATR (lab/exits.py) so the Lab regression
  stays identical.
- **Session window (live/session.py `bounds`, `prev_session`):** the recorded-day readers now take the day's window
  from the calendar instead of a written 09:15 / 15:30: opening facts, doors, regime, effort, closes, the Greek check,
  the exit shadow. Regular days give the same numbers; a special session (the 8 Nov Muhurat, 14:20–15:40) now uses
  its own hours. `prev_session` moved from the doors (a bullet) to the calendar; the doors still export it.
- **One previous close for every gap (live/closes.py `prev_closes`):** first the saved official close, then the close
  after the auction, then the feed's previous close read from the day's first recorded minutes, and only then the last
  1-minute bar. Used by the opening facts and the doors, and so by the gap-day test. Days whose previous session was
  not recorded now get a gap too. Cached day files from before are made again.
- System & logins: "Gun pieces in one home each (3.66)".

## 3.65: each piece on its page, the Activity page complete, the old-history wording (13 Dec 2026)

Mandeep, 13 Dec 06:59: "Sab karo" (claude/fit_audit_1213.md, items 3, 6, 7). No logic changes.

- **Greek check:** a chip on every alert card ("✓ Greeks" or "✗ IV dear, expiry day"; hover for days to expiry,
  IV / HV, the IV change and theta's share). The alert grade by days to expiry and the check's record moved from the
  Paper page to Results > Alert quality.
- **VIX/16:** today's Nifty ± points (India VIX now × the previous close ÷ 1600) with its record on the recorded
  days. Shown in the Live page's opening estimate and under "Today's expected move" on Moves & news (with the day
  table).
- **Gap fill for every F&O stock and index:** one line in the Live opening estimate (next to Nifty's own table), and
  the full table under "Next opening map" on Moves & news.
- The Paper page's Shadow tests card keeps the exit challengers, opening size, doors, regime and effort; the day
  reads move in 3.67.
- **Activity page:** the after-close builds are now listed on their pages with their last run and a number: excursion
  book, Strict track, exit shadow, doors, regime, effort, opening facts, Greek check, closing prices.
- **Wording:** pages that promised "10 years" or "years of prices" (Strategy desk, Lab, Daily radar, chart markings)
  now say the old results are kept as learnings and new tests read the recorded days.

## 3.64: one yardstick, the money grade, the conviction model's money challenger (13 Dec 2026)

Mandeep, 13 Dec 06:59: "Sab karo" (claude/fit_audit_1213.md, items 1-2).

- **Why:** the alert grade "+20% before −20% within 60 minutes" counts who came first, not money. Near-expiry options
  hit both sides fast: on the bench they "worked" 32% but failed 63% (−6.2% a trade). That grade was the Scorecard's
  headline, the credibility check's measure and the conviction model's label. And seven pages judged "what works" with
  six different measures.
- **Money grade (live/record.py money_of):** +20 when +20% came first, −20 when −20% came first, else the option's
  change at 60 minutes. The Scorecard now shows, per alert type, worked and failed % out of ALL graded alerts and the
  average money grade; the credibility table shows failed % and money for every group.
- The Scorecard's "In plain words" box trusts a type only when the money agrees (money grade and bench money above
  0). A new box, "Wins often, loses money", lists types that work 60%+ but lose money.
- **Money rule, shadow:** an alert type with 20+ graded alerts and an average money grade below 0 shows "money rule:
  would demote" next to the hit rule. The hit rule still decides demotion (Mandeep's say-so to switch).
- **One yardstick (live/yardstick.py, rules/yardstick.json):** the test bench's plain buy (ATM, 1 lot, ask in, bid out,
  every charge), one copy of each option a day, net rupees a trade, with the Strict track's verdict for that type. It
  replaces the Scorecard's "Honest ₹" column (which counted every copy of an option) and is added to Alert quality.
- **Money challenger (live/learn.py):** next to the champion (which learns "+20% first"), a model learns the money
  label (money grade above 0). Both are judged on the same unseen days by the money of the alerts each ranks in its
  top 20%. Shown on the Scorecard's conviction panel. Each alert records the challenger's chance as model_money_p. The
  champion still sets the live chance.
- System & logins: "One yardstick … (3.64)".

## 3.63: Greek check, alert grade by days to expiry, opening size, gap fill, VIX/16 (13 Dec 2026)

Mandeep, 13 Dec 06:23: "apne abhi ke last results ke suggestions banao" (the third and fourth reel batches,
claude/reels_1213.md, claude/reels_1213_batch4.md). Everything here is shadow: it records and grades after the close;
nothing alerts, trades or blocks.

- **Greek check (live/greekcheck.py, rules/greek_check.json):**
  - Every alert's option idea now carries the check at that moment (option["greek"]): days to expiry, IV / HV, the
    ATM IV change over 15 minutes, and theta's share of the premium per day (from the feed, else Black-Scholes).
  - A check fails on: expiry day, IV / HV above 1.1, IV falling 0.5 points or more in 15 minutes. Theta is recorded
    and shown by band, not yet part of the verdict.
  - Earlier alerts and five-account trades without it get their facts rebuilt from the day's recording.
  - Study before building (14,940 bench ATM buys, 17 recorded days, % of premium before charges): expiry day −6.2%
    vs −0.4%; IV dear −1.5% vs −0.6%; IV falling −2.3% vs −0.5%. All three: fail −1.55%, pass −0.39%, but the gap
    sat only in the newer half of the days.
- **Alert grade by days to expiry:** every graded alert with an option, by expiry day / 1–7 days / 8+ days, all alerts
  and the model's 50+ ones: worked (+20% first), failed (−20% first) and neither, next to the money (+20, −20 or the
  60-minute change). Worked % alone flatters expiry-day options: on the bench they hit +20% first 32% of the time
  but −20% first 63%.
- **Opening facts (live/openfacts.py, rules/open_facts.json):** per recorded day and symbol, the first 15 minutes'
  range and the rest of the day's, the gap from the previous close (3.62's official close when saved), fill and
  minutes to fill, and India VIX at the open.
  - Opening size: the first 15 minutes against the symbol's usual (median of up to 20 recorded days before, at least
    3; walk-forward). Big at 1.25× or more, small at 0.8× or less. Graded on the rest of the day.
  - Gap fill by size for every F&O stock and index (Nifty's own table stays in live/opengap.py).
  - VIX/16: Nifty's implied one-day move = previous close × VIX ÷ 1600, graded on the close-to-close move and the
    range, next to the morning expected-move forecast when that day has one.
- **Exit shadow, two new challengers (rules/exit_shadow.json):**
  - size15: the whole trade trails like the main account when its symbol's opening was big and the trade began
    after 09:30.
  - greek_gate: a trade that fails the Greek check at entry is not taken.
- **Results on the data so far (copies of the Mac's recordings and live.db):**
  - Opening size, 2,682 symbol-days on 19 days: rank link 0.17. Big openings had a 1.3×+ rest of day 31.4% of the
    time, normal 24.4%, small 20.8%.
  - Gaps, 1,822: filled the same day 84 / 73 / 57 / 43% for 0–0.3 / 0.3–0.6 / 0.6–1 / 1%+; closed beyond the open
    the gap's way 47–53% in every size.
  - VIX/16, 9 days with the previous session recorded: the close stayed inside it 67% of the time (one standard
    deviation ≈ 68%); range 1.01× the implied move on median.
  - 11 Dec alerts (2,949 with an option, all facts rebuilt): pass +0.88% of premium, fail −0.26%. Model 50+: 31
    alerts, worked 42%, failed 10%, +3.8%.
  - 11 Dec five accounts (50 trades, own −₹42,421): Greek gate −₹30,712 (13 skipped); size switch −₹60,553.
- Paper page, Shadow tests card: Greek check / alert grade, opening size, gap fill and VIX/16 tables. System & logins:
  "Greek check … opening size … VIX/16 (3.63)".

## 3.62: closing prices that match the exchange (13 Dec 2026)

Mandeep, 13 Dec 05:47: "Ye bhi ensure karo ki closing market price or humari app mein price same ho mujhe kai baar
difference mila".

- **Why they differed:** since 7 Dec 2026 stocks trade continuously only to 15:30, then the closing auction runs
  15:30–15:40 (claude/exchange_rules_348.md). A stock's official close is its auction price; an index's close is worked
  out from those at about 15:40. The app kept the last trade before 15:30 as the close (chart, Live page after the
  close, saved bars).
- **11 Dec, from the after-close recording:** Nifty 25,942.55 in the app (15:29 bar), 25,941.95 until 15:37, then
  25,921.80 from 15:40. BankNifty 64,599.55 → 64,552.90. 218 stocks: median 0.13% apart, 134 more than 0.1%, 43 more
  than 0.3% (SIEMENS −0.91%, GMRAIRPORT −0.85%, SHREECEM +0.67%).
- **Gun (live/closes.py, rules/closes.json):**
  - Evening, at the end of the after-close recording (15:46): each underlying's last price after 15:41 = the close
    after the auction ("provisional"), with the app's old close kept next to it. Before 15:41 nothing is saved.
  - Next session from 09:16, once Nifty has ticked: every underlying's previous close from the feed (cp) = the
    official close of the last session; it wins over the provisional one.
  - Once a day: recorded days of the last 10 with an after-close recording and no saved close are filled from the
    recording (so 11 Dec is fixed at the first start).
  - Saved in data/closes/<day>.json; the comparison per day in data/closes.json (GET /api/live/closes).
- **Used by:** the chart's earlier days and last session (each day's last 1-minute bar closes at that close), the
  bars saved at the close, the Live page's last session (price and day change), the opening doors' yesterday's close.
  Named levels were already right (Upstox daily candles / the feed's previous close).
- System & logins: "Closing prices match the exchange" and "Closing prices of the last session saved" (the last day's
  median gap and Nifty old → new).
- Nothing traded or graded changes: alerts and paper trades close at 15:31 as before; only the prices shown and saved
  for the close move.

## 3.61: delta gate and clustering regime read (13 Dec 2026)

Mandeep, 13 Dec 05:25: "Okay go" (the two picks of the second reel batch: order-flow delta and the K-means model of
"Math Behind the Markets"; claude/reels_1213.md). His rule: "don't use the coding from any prompt", so this is own code
built into the app. Both are shadow.

- **Delta gate (rules/exit_shadow.json delta_with; reel "Order Flow 01: Delta"):** a five-account trade is not taken
  when the last closed 5-minute footprint candle before its entry had delta against it (a stock itself, an index's near
  futures; live/effort.py candle_deltas). 11 Dec: 6 trades skipped, together −₹9,463 real; own −₹42,421 becomes
  −₹32,959 (trades before 09:20 have no closed candle and are taken).
- **Clustering regime (live/regime.py, rules/regime.json):**
  - Every symbol's half-hour windows become three facts: efficiency, activity and choppiness. Frozen or illiquid
    windows are left out.
  - Own k-means (k = 3, k-means++ start, fixed seed, 5 starts; facts clipped to their 1st–99th percentile) is fitted
    only on the recorded days before the day read (walk-forward, at least 3 days). Clusters are named from their
    centres: trending / choppy / dead.
  - Read at 10:15 and 11:15; graded on the rest of the day.
  - 13 recorded days, ~2,900 symbol-reads a check. A trending half hour went on in its direction 45.6% of the time
    after 10:15 (−0.09% average) and 50.2% after 11:15; choppy 51.9% / 52.9%; rest-of-day efficiency 0.47–0.50 in
    every cluster. So far the last half hour's regime does not tell the rest of the day.
- **Regime trail (rules/exit_shadow.json regime_exit):** the whole trade trails like the main account when its symbol's
  last half-hour window before entry was trending its way. 11 Dec: 3 trades, −₹42,421 becomes −₹43,694.
- `build_all` runs doors, regime, effort, then the exit shadow. Paper page card: new columns, and a regime table.
- Self-check exit_shadow covers it. Tests: tests/test_regime_361.py. Full tests 1105 passed; Lab regression 3862 of 3862
  identical; Paper page checked headless at 1280 and 390 (no errors, no sideways scroll).

## 3.60: shadow tests: opening doors, gap-day wait, effort vs result (13 Dec 2026)

Mandeep, 13 Dec 04:51: "Banao" (the three picks of claude/reels_1213.md, 20 Instagram reels sorted against the system).
All three are shadow: they compute and record after the close; nothing alerts, trades or changes an account.

- **Opening doors (live/doors.py, rules/doors.json; reel 14):**
  - Yesterday's value area comes from the recorded 1-minute bars: volume for stocks, time at price for an index.
  - The open is classed: inside value = balance; outside value but inside the range = lean (accepted / rejected at 09:45); outside the range = gap (runs / fills at 09:45).
  - The 09:45 read is "trend" with a direction, or "range". It is graded on the day.
  - Recorded days so far: 9 day pairs where the previous session was recorded too, 2,014 symbol-days. Trend days 49.3% of all; balance opens 49.4%, no different. Trend reads right 35.5%. Kept going after 09:45: 48.2% (a coin flip), average +0.07%. Gaps that filled became trend days 62% of the time (116, on 9 days).
- **Gap-day wait (rules/exit_shadow.json gap_wait; reel 13):** a five-account trade begun before 09:45 on a symbol that opened 0.6%+ away from yesterday's close is not taken.
  - The gap comes from the doors read, or from the recorded metrics when the previous day was not recorded.
  - 11 Dec: 16 trades skipped; own −₹42,421 becomes −₹32,884.
  - Recorded days: 1%+ gaps (265, 9 days) did not fill in the first 30 minutes (49% kept going), and from 09:45 to the close drifted −0.13% against the gap (46% kept going).
- **Doors exit (rules/exit_shadow.json doors_exit):** the whole trade trails like the main account when its symbol's door read a trend in its direction at 09:45 (trades from 09:45 on); otherwise its own exit. No read on 11 Dec, since 10 Dec was not recorded on this Mac; it works from 14 Dec.
- **Effort vs result at a level (live/effort.py, rules/effort.json; reels 19, 20):** on the saved footprint (5-minute candles with delta), at a level, a delta z-score of 2.5+ against the level, no new extreme, then the other side takes over within 3 candles. Graded +1.5R before −1R within 60 minutes.
  - The yardstick: the same setup without the footprint (a plain level touch and takeover).
  - 11 Dec (the only footprint day on this Mac): 19 effort signals, average −0.24R (+1.5R first 10.5%, stop first 42%), against 1,165 plain touches at −0.05R. One day says nothing; it grades every day from now.
- After the close (15:50, weekends to catch up) `exitshadow.build_all` runs doors, effort, then the exit shadow; one failing does not stop the others.
- Paper page: the card under the chips is now "Shadow tests" (exit challengers per account, opening doors by door, effort vs the plain touch).
- Self-check exit_shadow covers all three. Tests: tests/test_shadow_360.py. Full tests 1098 passed; Lab regression 3862 of
  3862 identical; Paper page checked headless at 1280 and 390 (no errors, no sideways scroll).

## 3.59: exit shadow for the five accounts: half book · half trail, and all trail (12 Dec 2026)

Mandeep, 12 Dec 03:35: "Pending wala complete karo but ye nahi banana" (the pending item of 11 Dec 19:11: half the
lots booked by the account's own exit, half trailed like the main account, in shadow; the funnel plan: not built).

- **Gun:** live/exitshadow.py. After the close (15:50, and any time on a weekend to catch up), every closed automatic
  buy of the five accounts gets two more results next to its real one:
  - **Half book · half trail:** half the lots (rounded down) keep the trade's real result; the rest are replayed with
    the main account's exit (rules/paper_exit.json "chand": stop 1.5 × ATR(5m) of the stock / index, then 2.5 × ATR
    behind its best price, option −40%, out 15:15). A one-lot trade trails whole (the old split account's rule).
  - **All trail:** every lot with the main account's exit.
  - The replay uses the paper trades' own LivePlan (lab/exits.py) on the day's recording: the stock / index's 1-minute
    bars (the stop checked on the bar's far side first), the option's recorded bid, the ask the trade paid, charges
    from live/paper.py. The ATR is the one saved on the alert; without it the engine's own rule on the recorded bars
    (a trade at the open gets its chart stop from 09:20, the -40% premium stop until then).
  - Checked against the main account's six real trail trades of 11 Dec: same exit, time, price and net on all six.
- **Bullet:** rules/exit_shadow.json (accounts, challengers, trail style, run time).
- **Shown:** Paper page, under the account chips ("Exit test, shadow"): own exit vs each challenger per account, with
  the days each was better. Nothing is traded and no account changes; the five keep their exit until Mandeep switches.
- **First day (11 Dec, 50 trades):** own exit −₹42,421, half book · half trail −₹15,438, all trail −₹699. By account:
  A −8.3K / −16.6K / −30.6K, B +15.1K / +14.5K / +6.6K, C (index) −19.4K / +36.8K / +92.8K, D −0.6K / −11.4K / −21.8K,
  E −29.3K / −38.6K / −47.7K. One trend day: only the index account gained from trailing; the stock accounts lost
  more. Days of both kinds decide (claude/hold_vs_quick.md).
- Self-check exit_shadow. Tests: tests/test_exit_shadow_359.py. Full tests 1088 passed; Lab regression 3862 of 3862
  identical; Paper page checked headless at 1280 and 390 (no errors, no sideways scroll).

## 3.58: the Strategy Lab's 3-year history and every other old-data reader are cut (11 Dec 2026)

Mandeep, 18:36: "yes purana sab fix karo" (to: also cut the Strategy Lab's own 3-year bar table?).

- **Gun:** lab/histwin.py gains `lab_cut()` (the Lab's bar table cut to the window; **TooFew** when it holds fewer
  recorded days than the bullet `lab_min_days` = 60), `files()` (option-history files of the window's months),
  `floor()` (every download's first day) and `split()` (a train / test date inside the window).
- **The Strategy Lab and every job that learns from its bar table** (data/lab/factory_bars.parquet) read the window:
  rule search, mass search, ML strategies (all through `factory.load_or_build`), situation picker, Day Router test,
  day type, Disha, pattern learning. The saved table itself is not changed (it is the gun's table).
- **Waits, saves nothing:** on fewer than 60 recorded days a Lab job says "waits for 60 recorded days from 04 Nov 2026
  (has N)" and keeps its earlier result. Checked on the saved table (14 recorded days in it): rule search, mass search
  and ML strategies stop before saving (the rule results in factory.json identical; only the idea queue grew); the
  situation picker, Day Router test and the Lab part of pattern learning keep their files; day type (needs 120),
  Disha (150) and the expected move now keep their trained model instead of writing a note over it (a 3.57 gap:
  they would have replaced a working model when run on the short window).
- **Option-history loops:** the Strategy desk backtest, the edge study and the Trend Rider test read days from the
  window only.
- **Downloads start at the window:** the Lab's option history (Upstox and Dhan; the "years" choice is gone from the
  Strategy desk), stock option history, NSE end-of-day files (were from 2015), VIX for the EOD studies (2014), index
  daily prices for the EOD study (2012), the Daily Radar's prices (2015) and news (2017). The Daily Radar learns from
  years of daily bars, so it now waits and says why (no model was on this Mac).
- **Line book:** its train / test split moves inside the window (was 2025-01-01, before every recorded day).
- **Learnings copied once** (live/freshstart.py `snapshot_learnings`, at the first start of 3.58): the Lab results and
  trained models listed in rules/history_window.json "snapshot" go to data/archive/before_3.58/learnings/ (a copy;
  the app keeps using the originals). Tokens and settings files are never copied.
- **The 95 live Strategy Lab rules stay live** (set-ups are tested on the fresh paper record; their live record can
  switch them off as before). Once the window has 60 recorded days, the Lab re-scores them on the recorded days only.
- Not research, not cut: the chart's older candles, 52-week high / low, the index members' 120 days (the live volume
  "usual"), tools/ (read-only studies the app never runs). tools/lab_regression.py rescores the saved rules on the same
  days they were scored on (their saved period): 3862 of 3862 identical.
- Tests: tests/test_window_358.py. Self-check recorded_days_only lists the 3.58 readers. Older tests run with the
  window open (tests/conftest.py), also in Lab jobs in a child process (env STOCKWAY_TEST_OPEN_WINDOW, test-only:
  the self-check fails if the app has it). Full tests 1078 passed, then the one child-process test fixed and
  passed; Lab regression 3862 of 3862 identical.

## 3.57: the 5-year readers 3.47 missed are cut; research reads the recorded days only (11 Dec 2026)

Mandeep, 17:18: "haan sahi kardo" (to: the scenario engine, candle forecast, pattern stats and Time Machine still read
Nifty / Bank Nifty history since 2022; cut them?). The order of 01:04: "saari 5year wala code permanently cut ... bas
live recorded days".

- **Gun:** `lab/histwin.py` (bullet `rules/history_window.json` research_from = 2026-11-04, the first recorded day).
  Every research reader of data/history goes through it: `minutes()` for the 1-minute files, `frame()` for daily
  tables, `since()` for downloads.
- **Cut to the window:** scenario engine (library, its daily test and the pattern study it runs), candle forecast,
  Time Machine's index history, line book, extremes, gap odds, expected move, next-open model, Big move ahead's option
  files (months of the window), Disha's daily sources (participant OI, global, bhav). Downloads for them start at the
  window: the index 1-minute history and India VIX (were from 2022-01-01), participant OI (2021) and global (2020).
- **What that means now** (checked on the Mac's own history, 25 sessions from 4 Nov): candle forecast needs 60 days,
  Disha 150, the scenario engine's test 300 and its live paths 60 matching sessions, the expected move a year: they wait
  and say so; models already trained stay as learnings (3.47) and retrain only on the window. Line book, extremes and
  gap odds work on the 25 days. The chart still shows older candles (display, not research). The Strategy Lab's own
  3-year bars (its rules and the regression check) are untouched.
- Tests: tests/test_window_357.py (real window); older tests run with no cut (tests/conftest.py, REAL_WINDOW).
  Self-check recorded_days_only lists the window and fails if a reader is not cut.

## 3.56: technical funnel, spread limit, lots by risk, time budget; the five accounts improved in place (11 Dec 2026)

Mandeep, 16:04, after the five accounts' first day (Main +Rs27.9K; A -8.3K, B +15.1K, C -19.4K, D -0.6K, E -29.3K):
"Ab humein iske ilawa new accounts nahi banane. Inko hi better karna hai ... loss practically per trade par aur kam kaise
ho sakta hai or better moves kaise pakad sakte hain. Trade limit ka bhi budget banao ... alerts ko better karna chahiye
ek professional trader ki tarah ... funnel better karni hai. Aisa na ho ki kuch bhi baised ho technical analysis ke ilawa."

What the day showed (the 11 Dec recording, live.db copy): 40 of 50 trades before 10:00 (A used its 15 by 09:20, B its
10 by 09:19, E its 10 by 09:35) while the money was in the 11:00-15:30 trend; the conviction model rates alerts high
only in the morning (median 32% at 09:00, 6% at 14:00, none 50%+ after 11:00); 7 trades bought at a 3%+ spread lost
Rs40K (SYRMA's call at a 33% spread: -28.6% while the stock fell 0.9%); the share-of-capital sizing put 7 lots into one
Nifty call (-Rs21.6K).

- **Technical funnel** (`live/funnel.py` gun, `rules/funnel.json` bullet): every directional alert gets a grade from
  chart facts only (no model, news, global cue or AI): VWAP side and the last 15 minutes (both must pass), outside the
  opening range its way, volume 1.5x+, order flow, chart reward 2x+. A = all six, B = five, C = less. Tested on 19
  recorded days (42,109 alerts, on the stock / index: +1.5R before -1R in 60 minutes): all alerts 37.4% / 38.1% win on
  the first 9 / last 10 days; grade A 43.9% / 44.1% (+0.29R / +0.20R at 60 min); the conviction model's 50%+ 38.3% /
  43.8%. Market agreement and the daily trend did not help: shown on the card as information, not scored. Waiting
  for a 5-minute close before a breakout entry gave the same result (later price): not added. Saved with each alert
  (`data.ta`), on every alert card (TA A / B / C, the checks under More) and as a filter on the Alerts page
  (Grade A / A + B / All; A + B by default; news and market-wide alerts always show).
- **The five accounts, improved in place** (no new accounts; records continue): A and B take grade A (A "Top technical"
  replaces the conviction model; B = A + its no-trade zones); C, D, E grade B or better. All five:
  option spread at most 2% (stock) / 1% (index); lots by risk (`Books._risk_lots`: 1% of capital at the chart stop,
  the stop counted 10-25% on the option, a lot risking over 1.5% not taken, at most 15% of capital in premium);
  premium cap -25%; time budget (`PaperBook._budget_why`, paper `time_budget`): entries from 09:25, a budget per window
  09:25-10:30 / 10:30-12:30 / 12:30-15:00 (A, B 4+4+4; D, E 4+3+3; C 2+2+2); CPR breakouts dropped.
  On 11 Dec's own trades: 36 of 50 would not pass the grade (-Rs32.0K), 3 the spread (-Rs22.2K); the 11 kept made
  +Rs11.8K as traded, +Rs0.9K with lots by risk. One day, not proof; the budget's later trades cannot be replayed.
- **Trend hold tested, not added:** a chandelier trail on the stock / index while it stays on its side of VWAP, vs
  the five's exit, on the same 19 days: +0.058R vs +0.059R a trade on the first 9 days, +0.102R vs +0.053R on the last
  10. Not steady enough; the app already grades a chandelier exit on every alert each day (plan_outcomes "chand").
- **Telegram:** a 401 / 404 answer (wrong bot token or chat) stops sending until either changes, with one log line
  (11 Dec: ~100 "Telegram failed: 404" lines).
- **Trend Rider live scan off** (`rules/buy_setup.json` "on": false, after "delete the pro also"): it took up to 6.6 s
  of the 5-minute scan with no account trading it. Code and tests kept.
- Not changed, asked: the scenario engine, candle forecast, pattern stats and Time Machine still read Nifty / Bank Nifty
  history since 2022 (3.47 missed them); cutting them to the recorded days guts those features, so it is Mandeep's call.
- Tests: tests/test_funnel_356.py; tests/test_five_352.py updated to 3.56; tests/test_rider.py runs with the scan on.

## 3.55: pre-open prices no longer rewrite yesterday's last candle (11 Dec 2026)

Mandeep, 09:06 (screenshot: Nifty 5-minute chart, the 10 Dec 15:25 candle pulled down to 25,596.9, today's pre-open
price): "time error new day 11dec but showing 10 dec".

- **Cause:** before 09:15 the chart stream has no forming candle (today's bars start at 09:15), so it sends only the
  price; the chart treated a bare price as a daily chart's update and moved the last candle on screen, which on an
  intraday chart was yesterday's 15:25 bar. Only the browser's copy was wrong: a reload showed the real candle.
- **Now** (`chPriceBar` in live.js): intraday and seconds charts wait for the day's first candle; a daily / weekly /
  monthly candle moves only with a price of its own day / week / month; a new day's daily candle starts at 09:15.
- Tests: tests/test_chart_preopen_355.py runs the rule in node (5m / 1m / 1H / 5s at 09:06 untouched; 1D same day
  moves, next day pre-open untouched, 09:16 new candle at 09:15; week and month edges; a "YYYY-MM-DD" time).

## 3.54: Pro is gone from the menu (11 Dec 2026)

Mandeep, 08:39: "delete the pro also". The Pro link is removed from the side menu (and the phone menu). Its paper
accounts were already switched off in 3.52. The page code stays (`#/pro`), like every switched-off account, so its
record can still be read; nothing else changes.

## 3.53: the Paper page's accounts as coloured chips (11 Dec 2026)

Mandeep, 08:06: "dropdown nahi main chips banado ... un chips ko green red status ke hisab se ... current open trades /
booked dikhao same day ki or neeche net same chip mein".

- The pinned buttons and the list box are replaced by one chip per account (Main and the five): name; today's open
  trades and their money now; today's booked trades and their money; under a line, **Net today** (booked today + open
  now). Green when the net is up, red when down, plain before the first trade. A click opens that account, as before.
- `/api/live/paper/total` adds `today_booked` and `closed_today` per account. Refreshes with the page (every few seconds).
- Headless: chips at 1280 and 390 px in light and dark themes, colours and numbers from a test answer, click selects;
  no console errors, no sideways scroll.

## 3.52: five paper accounts in place of the many (11 Dec 2026)

Mandeep, 07:19: "jo bhot zada accounts hain ab unki jagah best 5 unique paper accounts banao jo humein aage jaake unme
se final karne hai ... chart or price action ... entry exit trailing or targets ... kab entry leni hai kaha no trade
zone hai ... har account ko spot or option ka chart dono hi analyse karna hai ... jaha bhi reversal aaye max to max
profit book karne hain."

- **The 45 old accounts are switched off** (`"on": false`, `retired_by` says why). Their trades and records stay in the
  database; `"on": true` brings any back. The main account stays as the measuring stick. The seller engine still
  records its signals; its paper accounts are among the switched-off ones.
- **Five accounts, one exit (both charts), five different entries** (rules/paper_books.json, `five`):
  - **A · Conviction**: alerts the conviction model rates 50%+, minus the alert types that lost live, one per stock.
  - **B · Conviction + no-trade zones**: A's alerts, never inside the first-hour range after 10:15, never 11:00-12:30,
    never against the trend-day read. A vs B measures what the zones are worth.
  - **C · Index price action**: index options only; opening range, day high / low, previous-day high, CPR, VWAP,
    sharp move and chart-pattern alerts; strength 2+; outside the first-hour range; with the trend day; 6 a day.
  - **D · In-play movers**: the first momentum alert of each stock on the 09:20 in-play list.
  - **E · Stock breakouts with the trend**: stock options, break-of-level alerts only, with the trend day, outside
    the first-hour range and 11:00-12:30.
  - **Exit, the same for all**: stop on a 5-minute close past the chart level (cap -30%); a far stop needs 2x reward;
    once +10%, out on a 5-minute reversal close on the spot chart and never below 55% of the best gain on the option's
    own chart (counted after 2 s / a minute's last price); keep 90% when the chart makes a new best and the option
    does not; a dead trade (20 min, chart not 0.3x its risk our way, option red) is cut; no fixed target. Of 3.45's
    hand-off only the parts that helped in its replay are kept (the 85% lock from +45%, the climax floor and the -20%
    stock cap lost money). Sizing as Best buy: the app's capital, 3% at risk over the stop, 3 lots minimum, more on 2x+
    reward. The 20-day review only shows a verdict for these five (`review: "show"`): the final pick is Mandeep's.
- **Gun:** `Books._zone_why` gives accounts that take alerts the followers' bullets (`segment`, `skip_window`,
  `skip_inside_ib`, `max_hour_range_pct`); no existing account used them, so nothing else moves.
- **Conviction model kept until a retrain is trusted** (`Ranker._keep_trusted`): the fresh record starts with one
  day, and retraining on it threw the trusted model away, leaving A and B with no reading for 5+ days. The attempt is
  noted in the model's info (`retry`). The new Mac had no model at all: the 29 Nov trusted model (17 days, holdout AUC
  0.80) and the day-type model are put back as learnings.
- Not proven: the account settings come from the recorded days they were measured on; the fresh record decides.
  Tests: tests/test_five_352.py.

## 3.51: "Check key" for Dhan's TOTP; "Invalid TOTP" is a refusal; the PIN box says "login PIN" (11 Dec 2026)

Mandeep, 06:06, after 3.50: the card said "Dhan login failed: Invalid TOTP" and he asked "is it the login pin or the
totp pin". There is one PIN: the 6-digit Dhan login PIN (Dhan's docs: "Dhan Pin of the user - 6 digit numeric code").
"Invalid TOTP" means Dhan refused the 6-digit code the app made from the TOTP key, not the PIN.

- **Check key** (System & logins and Strategy desk → Dhan keys): shows the 6-digit code the app makes from the typed
  key right now, the seconds until it changes and the Mac's clock. It must equal the Dhan code in the Authenticator:
  same = the key is right (wait for the next code, then turn on automatic login); different = it is not the key in the
  Authenticator (copy it again from Dhan's latest Set-up TOTP and scan that QR). Local only: nothing goes to Dhan,
  nothing is saved, the key is never sent back (`POST /api/lab/dhan/totp-check`, `lab/dhan_auto.check_key`).
- **"Invalid TOTP" is a refusal whatever the HTTP status.** Dhan answered it without a 4xx status, so the app treated
  it as a passing failure: the card showed no hints, and with a saved key the background login would have tried again
  every 5 minutes (a risk to the account). Now answers with invalid / incorrect / wrong / not enabled / not registered /
  locked / blocked / disabled stop the automatic login at once, like a wrong PIN; a plain server error still retries.
- A key shorter than 16 characters (e.g. the 6-digit Authenticator code) is refused before anything goes to Dhan.
- The PIN boxes are labelled **Dhan login PIN**.
- Gun only. Tests: tests/test_dhan_totp_351.py (RFC 6238 codes, refusal at status 200 / 500 / 502, one try only, the
  check endpoint never calls Dhan); headless: both pages at 1280 and 390 px.

## 3.50: the Dhan PIN / TOTP form keeps what you typed and says why Dhan refused (11 Dec 2026)

Mandeep, 05:42 (setting up Dhan on the new Mac): "when i am saving it disappears".

- **Before:** on System & logins (and Strategy desk → Dhan keys) **Save** stored only the client ID / token, then
  redrew the card: a typed Dhan PIN and TOTP key vanished without being saved. **Turn on automatic login** redrew the
  card even when Dhan refused, so the boxes emptied, and the reason was a toast that faded in seconds.
- **Now:** Save with a PIN or key typed runs the same check as Turn on automatic login (one field only: "enter both").
  A refusal keeps the PIN and key in their boxes and shows Dhan's reason inside the card until you change something;
  the 15 s refresh still waits while they are typed. Success empties the boxes as before (PIN and key go to the
  macOS Keychain, never to the settings file).
- **The refusal message** now lists what to check: the client ID is the 10-digit number on the Dhan profile, the PIN is
  the Dhan login PIN, only the newest key works after Disable / Set-up TOTP, and a code just used to confirm TOTP is
  refused again, so wait for the next code. The PIN and key are never in the message.
- Gun only (the app's form); nothing about alerts, trades or research changes. Tests: tests/test_dhan_form_350.py;
  headless: both pages at 1280 and 390 px with Dhan answered by the test (refusal kept, refresh did not wipe, success
  cleared), no console errors, no sideways scroll.

## 3.49: world markets checked for 2026 changes; NYSE holidays and early closes as dated data (11 Dec 2026)
- **Mandeep (11 Dec, 02:25):** "USA market or global markets mein bhi agar kuch changes hai toh dekho or build accordingly".
- **Checked** (exchange notices and news, and the data the app actually receives, 11 Dec 2026):
  - **US:** from 6 Dec 2026, Nasdaq, NYSE Arca, Cboe EDGX, MEMX and 24X trade stocks 23 hours a day (overnight
    21:00-04:00 ET, about 07:30-14:30 IST). Yahoo's chart data still stops at 20:00 ET (INFY and QQQ checked), so the
    overnight prices cannot be read. The cards keep the regular hours, the ADR table now says its price is from the last
    US session, and ES / NQ futures stay the live overnight read.
  - **Korea:** KRX runs an after-market 16:00-20:00 KST since 14 Sep 2026; the KOSPI data is still 09:00-15:30.
  - **Germany:** Xetra runs 08:00-22:00 for private investors; the DAX data is still 09:00-17:30.
  - **London:** LSE 24, a separate venue, is planned for H1 2027; the main market is unchanged.
  - **Hong Kong:** only a discussion paper (Dec 2026) so far, and a longer derivatives after-hours session.
  - **CME:** crypto, 1-ounce gold and 10-barrel WTI trade 24/7; the contracts the app reads keep their hours.
  - **Taiwan:** no change.
  - Every change is noted in its session in `rules/market_hours.json`.
- **Built:** `live/marketclock.py` reads a market's own dated holiday list and early closes.
  - The NYSE 2026-2027 holidays and early closes (27 Nov 2026, 24 Dec 2026, 26 Nov 2027) are in for the US cards and
    the VIX. A US holiday now shows as Holiday, not "No update".
  - Self-check `world_hours` (next year's US holidays due by December); tests `tests/test_world_349.py`.

## 3.48: the exchange's new rules as dated data: closing auction, F&O to 15:45, VWAP settlement, GIFT Nifty hours (11 Dec 2026)
- **Mandeep (11 Dec, 01:57):** "abhi indian stock market ka new rule CAS aaya hai or jo bhi global markets ke bhi rules change
  hue hain unko figure out kro or app uske hisab se upgrade karo".
- **What changed** (checked against SEBI / NSE circulars and broker notes, 11 Dec 2026):
  - 3 Aug 2026: SEBI's Closing Auction Session for F&O stocks. Their continuous trading ended at 15:15, the auction ran
    15:15-15:35, F&O traded to 15:40, and expiring contracts settled on the auction prices.
  - 7 Dec 2026 (SEBI circular 15 Oct 2026): every stock trades continuously to 15:30, the auction runs 15:30-15:40,
    F&O trades to 15:45, and index contracts expiring that day stop at 15:30. Expiring contracts settle on the VWAP of
    15:00-15:30 (an index from its stocks' VWAPs), so the settlement can differ from the index's auction close.
  - 2 Nov 2026: GIFT Nifty trades 23.5 hours (05:15-15:40 and 16:05-02:45 IST).
  - 6-7 Dec 2026: Nasdaq and NYSE Arca trade US stocks overnight (21:00-04:00 ET). The index closes the app reads are
    unchanged, and the data source does not carry overnight prices, so the cards keep the regular hours. US index
    futures stay the live overnight read.
  - Already in the app and unchanged: STT 0.15% on option sales (1 Apr 2026), Nifty lot 65, Bank Nifty lot 30, and the
    F&O pre-open session (futures only, 09:00-09:15).
- **Built:**
  - Dated eras in `rules/market_calendar.json`, read by `live/session.py`: each day's F&O close, the close of expiring
    index contracts, the auction window and the settlement rule.
  - Alerts and paper trades still stop at 15:30, unchanged. Then the scanner records every price, with no analysis, to
    15:45 into the day recording's new `after_close` part (`<day>_after_close.parquet`). The day's minutes stay exactly
    as before.
  - The close is split in two: the trading day closes at 15:31 as before, and the recording is saved and the feed
    stopped after the window.
  - `live/settlement.py` estimates the settlement price by the day's rule. From 7 Dec it uses the members' VWAP over
    15:00-15:30 by index weight, falling back to the index's own 15:00-15:30 average.
  - The expiry desk now settles on the expiry day's close at that price. Before, its tick stopped at 15:30 and it
    settled the next session at the official close.
  - GIFT Nifty's new hours sit under `since` in `rules/market_hours.json`; `live/marketclock.py` reads dated changes.
  - The Mac stays awake to 15:50. Self-check `exchange_timings`; tests `tests/test_rules_348.py`.
- **Not changed, on purpose:**
  - NSE's option transaction charge became 0.03552% of premium from 1 Mar 2026 (the investor-protection levy cut to
    match, so the total is the same). The app's 0.03503% leaves out that levy: 5 paise on ₹10,000 of premium. The Lab
    prices every day at today's rates, so changing it would move every saved Lab result a little. It goes in a release
    of its own, so the regression can show exactly that change.
  - NSE has not published the 2027 holiday list yet; tentative lists are not used.

## 3.47: the 5-year code is cut; research on the live recorded days only; fresh paper accounts (11 Dec 2026)
- **Mandeep (11 Dec, 01:04):** "jo bhi abhi tak trainings or set-ups hai vo ab saare fresh paper account mein test honge.
  pichli saare trades clear. just jo learnings hain or jo system hai vo same rahega. saari 5year wala code permanently cut
  karna hai abhi ke liye or bas live recorded days, jisme barik se barik information analysis ke liye hogi. kyu ki mujhe
  5 years data test karke koi fayda nahi mila."
- **Cut, for good** (git history keeps it; his order overrides "experiments are kept"): the 5-year Dhan download
  (`lab/dhan_hist.py`), its folder resolver (`lab/fiveroot.py`) and mover (`tools/ship_research.py`), Fusion 5Y
  (`lab/fusion5y.py`, `rules/fusion5y.json`, `/api/fusion5y`, the Fusion page's "5 years" switch), the 5-year Lab
  (nightly mass / day type / Disha / Router Lab / Strategy Lab / Trend Rider / pattern runs on `data/lab5y`, its rules on
  trial as "5-year Lab rule" alerts, `/api/factory/lab5y*`, its panel, its column for strategy files, its export sheet),
  the index-volume study on five years (`lab/idxflow_study.py`) and the research scripts built on the 5-year moments
  (`tools/research/bigmove_1-4, 6`, `puzzle_1208`, `newsreact_study`, `nextopen_study`, `nextopen_world_check`,
  `peers_study`, `temperature_reach_study`). The big-move model now reads only the app's own history (`data/history`).
- **Kept** (the live app uses them): Dhan's instrument list moved to `lab/dhan_ids.py` (order book, news, movers, charts);
  the index members' 5-minute bars, now only the last 120 days in `data/members`, refreshed once a day outside market
  hours after the Dhan login (System page: "Index members refresh"): the live index volume's 20-day "usual" and the
  index charts' volume on earlier days.
- **Recorded days every night:** the Fusion Lab (every alert type x every recorded fact, judged on unseen recorded days)
  now runs first each night, whether or not the Lab's option history is on the Mac. Before, it sat behind the history
  check, so on a Mac without history (the new Mac) it never ran.
- **Fresh paper accounts** (`live/freshstart.py`, once, at the first start of 3.47, before any database opens): a trade
  database that holds trades (live.db paper, bench.db test bench, paths.db journeys) is moved, with its -wal / -shm,
  into `data/archive/before_3.47/`, and so is any 5-year leftover (`data/lab5y`, `fusion5y.json`). Nothing is deleted;
  `data/fresh_start.json` says what moved. On the new Mac this moves the restored test bench (trades to 3 Dec); its
  live.db has no trades and stays (settings, watchlist). Kept as they are: the accounts and their settings, the rules,
  the Lab's results (`data/lab`), the README notes, the recorded days (`data/recordings`, `data/depth`).
- Self-check `recorded_days_only`; tests `tests/test_cut5y_347.py`. Results that do not depend on the 5-year data are
  unchanged (Lab regression below).

## 3.45.2: research note: execution checks a professional would make (8 Dec 2026)
- **Mandeep (8 Dec, 17:05):** "tum agar protrader ho toh kya improvements karoge? option buying ke liye".
- **Index against stock options** (`tools/research/execution_1208.py limit`, 17 recorded days, 74,878 signals, at-the-money,
  pay the ask, sell at the bid 60 minutes later): index -0.82% a signal (median spread 0.32%), stocks -2.89% (median
  spread 1.42%).
- **A limit at the mid instead of paying the ask** (filled only once the ask itself comes down to it within 3 minutes;
  one quote a minute): it fills 57% of index signals and 43% of stock signals, mostly the ones going against us. Index:
  filled ones -4.03% at market (-3.82% with the mid fill), the ones that ran away would have made +3.41%. Selling with a
  limit at the mid was worse again (-5.15%). **Saving the spread passively picks the losers (adverse selection): on
  index options pay the ask.** Per signal the limit looks better on stocks (-1.98% vs -2.89%) only because it trades less.
- **Wait 3 minutes for the move to hold** (`... confirm`, index): -1.14% training days / -1.31% unseen (green 3/10, 2/7):
  the wait costs the move. Failed, recorded.
- No code changed in the app.

## 3.45.1: research note: where each piece fits, three new placements tested (8 Dec 2026)
- **Mandeep (8 Dec, 16:20):** "ek baar humne jo bhi banaya hai vo check karo ki konsi puzzle piece kaha better place
  hoke edge de sakta hai ... itna sab kuch toh bhot se traders ke paas ni hota. phir bhi hum ek edge tak nahi pahuche".
- **The map** (what each family answers, as measured on data it never saw):
  - Which way (direction): Disha, Candlecast, Fortune, Daily Radar's direction, day type, MTF chart reads, indicators,
    transcript votes, MindGame, footprint, OI / PCR, participant OI, peers, rub-off: 49-54% everywhere. The conviction
    model's 50+ alerts are the one lead (+20% before -20% 62-65%), about one a day, too few days yet.
  - How big / when (size): Big move ahead AUC 0.81, Market Heat rank 0.39, Daily Radar big days AUC 0.70, expected move
    0.30, results in market hours 3.5x a normal hour: these work.
  - Is the option cheap for the coming move: the 1.5x straddle range held 78-81%; the market prices size well, which
    is why the only 5-year positive is the expiry-day seller.
  - Cost: index half-spread 0.12-0.26%, stocks 0.5-1.1%, expiry-day stock options 5-12%.
  - Exits decide who catches the few big trades; none fixes the average (3.44, 3.45).
  - The judges (Lab, Fusion, Multiverse, Fusion 5Y, test bench, luck tests) work: they are why every claim above is known.
- **Placement 1, size first then the side** (`tools/research/puzzle_1208.py side`, the big-move data, unseen months
  Apr - Dec 2026, 1.39 million moments): in the top 1% of size scores one side goes +20% first 76% of the time, but
  the side is a coin flip: the call won 46.8%; the side models named it 51.7%; momentum 50-51%; the day's move 52.4%;
  Nifty's move 49.5%; gap 51.5%; IV / OI change 49-52%. **Knowing a move is coming does not tell its side.**
- **Placement 2, size without a side: the straddle** (`... strad`, top 1%, one a stock a day, both legs at the measured
  spreads, fees 0.6%): expiry day gross +11.8% but net -6.9% (median spread) / -21.4% (75th percentile); 1-3 days before
  expiry +1.2% / +0.6% (median trade -2.4%: the cheap-expiry-week pattern that failed in 3.42); stocks more than 3 days
  from expiry -1.3% / -1.9%, median -3.5%, day sign-flip p 0.99. **Failed** (as in 3.31, now with the expiry split).
- **Placement 3, the order book as the side** (`... depth data/depth`, Nifty / Bank Nifty futures, 200 levels, one row a
  minute, 19 days; never tested for direction before): price tends to go against a heavy book (top 20% imbalance), but
  not steadily: Nifty 30 min hit 49.7% on the first half of the days, 69.7% on the second; Bank Nifty 75.6% then 53.6%.
  **Unstable, not an edge**; the recording continues, re-test at 40 days.
- No code changed in the app.

## 3.45: dual-chart hand-off exit on trial (Best buy · dual chart) and the open trade's option chart (8 Dec 2026)
- **Mandeep (8 Dec, 15:24):** "gemini ka kehna tha ki spot or option dono ke charts saath lekar chalo taaki max profit
  booking ho sake peak ke baad or reversal aane par bhi loss naa jaaye" (with the spec summary of that chat), and "when
  trade is open then the live chart of that option can place above fortune chart in chart page".
- **What was already there:** Best buy reads both charts since 3.30: the stock / index decides the stop (a 5-minute
  close past the alert's level) and the reversal (a 5-minute close past the previous candle once +10%); the option
  decides the -30% cap and the floor (keep 55% of the best gain once +10%).
- **Gun / bullet split:** gun = `lab/handoff_exit.py` (the hand-off state per trade) called from `PaperBook._handoff`
  (an account's paper cfg "handoff", off unless set), `live/optbars.py` (1-minute candles of every open trade's option,
  built from the paper watcher's prices; earlier minutes from today's recording), `/api/live/trade_chart/{sym}` and the
  chart page section; bullet = the account **Best buy · dual chart** (`best_buy_dual`) in `rules/paper_books.json`.
- **The hand-off, on top of Best buy's rules (same entries, sizing, spot stop and reversal, -30% cap):** keep 55% of
  the best gain from +10% and 85% from +45% (the spec's stages 2 and 3); a minute that jumps over 2.2x the average minute
  move at a new best lifts a floor to its middle (climax); the chart's new best while the option stays under its own
  best keeps 90% (spot-option divergence); an option floor counts after 2 seconds below it on an index option, on a
  minute's last price for a stock option (one quote flicker is not an exit); after 20 minutes, if the chart has not gone
  0.3x its risk (entry to the level stop) our way and the option is red, out (dead trade); stock options capped at -20%.
- **Checked before release (the app's own code, model 50+ alerts from a copy of live.db, recorded minute quotes; 42 Best
  buy trades on 11 days, 6 Nov - 7 Dec, the same trades in both):** Best buy +Rs2,30,973, dual chart +Rs1,92,469
  (**-Rs38.5K**). Trades that ran past +45% (9): -Rs48.5K: the 85% lock sold the biggest runners on their first pullback
  (INDIGO best +137%: +Rs11.7K against Best buy's +Rs45.3K; DIVISLAB -Rs19.1K; IDFCFIRSTB -Rs14.3K), though it kept
  more on NIFTY 9 Nov (+Rs21K). Trades that stayed under +45% (9): +Rs33.1K (floors counted after 2 s / a minute's
  close, the divergence keep). Stock cap -Rs14.3K (INOXWIND dipped to -21.6% and came back), climax floor -Rs11.5K,
  no-move cut +Rs2.8K. An earlier draft with "keep 75% from +25%" (the chat's first version) did worse (-Rs45K).
  Best buy's own rules were picked on these same days, so this leans its way; the account runs on live paper next to
  Best buy and live days decide. Nothing in Best buy changes (its defaults are Mandeep's call).
- **Chart page: "Open trade · option chart"** (above the Fortune chart): every open paper trade on that stock / index,
  from every account, grouped by option (a switch when there are several); the option's 1-minute candles today; lines
  for entry, stop, the floor the trailing keeps (or the hand-off's, whichever is higher) and the best price; per trade
  its account, lots, gain, best, the chart stop (level, 5-minute close) and, on the dual-chart account, its stage
  ("survival" / "option in charge", the keep, divergence). Open trades on other charts are linked. Every 5 seconds
  while the scanner runs. Candles from before the app watched the trade (or a restart) are one quote a minute.
- Tests: 1004 passed (9 new in `tests/test_dualchart_345.py`); Lab regression 3862 / 3862 identical; headless Chart (with an open trade), Paper, System 1280 / 390 clean.

## 3.44: the Gemini discussion checked: exit ladder and rub-off tested, both recorded (8 Dec 2026)
- **Mandeep (8 Dec, 14:37):** shared a long Gemini chat (entries, exits, reversal, rub-off, sizing, crypto) and asked for
  our view, how to use it and what to add; "don't just directly go for gemini's code build your own as per the app ...
  if it is mentioned that try with Pro V2 or something like that, you have to check thoroughly". Gemini had only the
  README, not the code or the data.
- **Checked against the live paper books (the app's API, 8 Dec):** Gemini's "proven" picks came from in-sample
  replays. Pro v2 · stocks strict ("4x per lot", from the 7 days its defaults were picked on): live since 25 Nov 55
  trades +Rs443. The spread gate (stocks <= 0.5%, indices <= 0.8%): sys_spread -Rs25.6K in 3 days, 0 green. First 10 a
  day: sys_first10 -Rs5.6K. Best buy re-entry (+Rs20,603 in the replay): -Rs46.8K in 2 days. Against our own tests: its
  VWAP-distance cap (the far-away trades did better, 3.26), its "Rs15K a day average" month (invented day mix; the
  router ceiling is 2.4% a day with perfect direction) and "90% of divergences precede a reversal" (no source).
  Rupee-risk sizing, a daily loss limit and the two-stop-loss cool-off were already in the app.
- **Gun / bullet split:** gun = `lab/ladder.py` (a new exit kind in the Lab grammar, read on the option's minute path
  and the stock's chart) and `lab/rubboff.py` (sector-impulse facts); bullets = `ladder_exits` and 4 written seeds in
  `rules/fusion.json`, `ladder_exits` in `rules/fusion5y.json`, clusters and thresholds in `rules/rubboff.json`.
- **The exit ladder** (`["ladder", stop, [[start %, keep], ...], hold, options]`): once the best gain reaches a slab's
  start the exit keeps that share of it (keep 60% from +15%, 75% from +25%, 85% from +45%); options: climax (a 1-minute
  jump over 2.2x the average minute move at a new best lifts the floor to its middle), divergence (the chart's new best
  while the option stays under its own: keep 90%), persist (n minutes below), half (half sold at +p%, one more order
  charged), no-move (out at m minutes if the chart has not gone 0.3 ATR our way and the option is red), chart hand-off
  (the stock's 5-minute chart stop until the first slab, then the option's ladder). The first ladder is the control:
  the premium trail +10% keep 55% written as a ladder; it equals the trail exactly (tested). The AI may propose ladders.
- **Result, 17 recorded days (86,377 signals, 406 ways, 941,108 setups, training 5-19 Nov, unseen 23 Nov - 3 Dec):
  0 passes.** Every signal, bought at once, net % a trade (training / unseen): trail +10% keep 55% -2.99 / -5.41;
  Gemini's ladder -3.20 / -5.35; + climax -2.65 / -4.95; + divergence -3.37 / -5.30; + half at +25% -3.18 / -5.26; full
  hand-off -2.48 / -5.06; plain 60-minute hold -2.46 / -4.55. Bought on the stock's own day-high break: ladder
  -3.14 / -4.04, + climax -2.35 / -3.54. Only the climax rule helps (+0.4 to +0.8 points on both halves and both entries);
  divergence and half booking add nothing; no exit beats the 2.75% a trade the spread and fees take.
  Model 50+ with reward / risk 2+ (Gemini's best_buy_v2 entry): 40 training and 9 unseen trades in this copy, too few
  (hand-off ladder +6.07% / +2.65%: not proven).
- **Rub-off** (Gemini's challenge to the 5 Dec peers verdict, which tested a 1-2 minute lag): leader up 1.5%+, its
  sector 0.7%+, the follower only +0.2% to +0.8% (`rub_armed`), then the follower's own day-high break within 30 minutes:
  106 training trades -2.63%, 102 unseen -5.37%; bought at once -2.06% / -6.12%. **Failed, recorded.** A chandelier exit
  showed +29% on the unseen days, all from 23 Nov (15 trades; median -3.7%): a trend-day lottery, not an edge. The
  same holds for the 2-ATR chandelier on index options (+2.8% / +3.0% average, median -5%, carried by 3 trend days; on
  five years every signal -2.59% / -2.66%).
- **Risk layer** (half size after two losses in a day, stop at -4%), replayed on the last <= 200 closed trades of each of
  45 accounts (3,061 trades): -Rs4.54L -> -Rs1.97L; the trades after two losses averaged -Rs262 against +Rs9 for the
  rest; but on the one profitable account (Trailing) it costs Rs18.7K (-16%), and account by account it helped 9 and
  hurt 8. It trades less on bad days; it does not make an edge. Not built (the app's daily loss limit and two-stop-loss
  cool-off already exist; another account would add to the noise Gemini rightly pointed at); changing a default is
  Mandeep's call.
- **Five years next:** the 5-year cache keeps results, not paths, so the ladders need the 9 GB history read again. The
  cache now records which ways made it (`fusion5y.ways_key`); files made with other ways are read again and never mixed
  into a judgement, a stopped read waits for the next night (`needs_reading` also starts the weekly job early).
- Tests: 995 passed (11 new in `tests/test_ladder_344.py`); Lab regression 3862 / 3862 identical; headless Fusion Lab and System 1280 / 390 clean.

## 3.43: Nazar list: indices, sectors and stocks under watch before, during and after the session (6 Dec 2026)
- **Mandeep (6 Dec, 18:20):** "jaise hume co relation, news events or aur bhi jo new features add kiya hai toh kya ab app
  closed market ya new session se pehle ya session ke dauran koi index, stocks or sectors ki watch list ka supervision
  mein rakhega taaki agar koi movement aaye to pata chal jaaye". Until now the pieces sat on separate pages (pre-market
  brief, GIFT gap, in play at 09:20, mover sweep, filings, results calendar, peer breaks, big-move reading, sector heat)
  and the Watchlist only held your names plus Focus alerts and the most active stocks, with no notice when one moved.
- **Gun / bullet split:** gun = `live/nazar.py` (phases, one list with reasons, the movement checks, the Telegram
  limits, the store); bullets = `rules/nazar.json` (which sources, their weights, list sizes, which movements count,
  Telegram per hour / cool-down / the 09:00 list).
- **Phases** (trading days from rules/health.json): closed (after 15:30, weekends, holidays) = the list for the NEXT
  session; pre (07:30-09:15) = plus where each stock should open; live (09:15-15:30) = plus in play, movers, Focus
  alerts, and every minute each listed name is checked.
- **Why a name joins** (each with its words on the page): the indices (with today's expected move; Nifty with GIFT's
  gap); your watchlist; results today (weight 4) or another board meeting (2); a filing since the last close (results,
  order win, M&A, red flag, buyback, bonus / split, resignation, fund raising) with how that kind moved stocks before
  (news reaction book); a break from its peers (2%+ against its closest peers); the expected open gap (0.8%+, before
  the open); in play at 09:20 (top 10); the hottest movers; Focus alerts; sectors hot (80+ of 100) or cold (20 or less).
  F&O names only; up to 15 stocks (your watchlist first), 5 indices, 4 sectors.
- **Movements** (after 09:30, each once a day each way): a break of the day's high / low, of the opening range, of
  yesterday's high / low (not a gap that opened beyond it), a volume burst (3x volume and 0.6% in 5 minutes, again after
  30 minutes), a new filing, a break from its peers (2.5%+), a high big-move reading (every 5 minutes; size, not
  direction), a sector turning hot or cold. Shown on the Watchlist page (Nazar list + Movements today) and sent to
  Telegram (at most 6 an hour, a name once per 30 minutes; the day's list once at 09:00), each with why the name was on
  the list and "Information only, not a trade". Never for a practice source (sim / replay).
- **Where:** Watchlist page (top); System > Activity "Nazar list"; self-check "nazar".
- Tests: 984 passed (7 new in `tests/test_nazar_343.py`); Lab regression 3862 / 3862 identical; headless Watchlist, Activity, System 1280 / 390 clean.

## 3.42: the "cheap expiry week" candidate fails its stress test; paise options are no longer trades (6 Dec 2026)
- **Mandeep (6 Dec, 07:36):** "Ye jo setup hai nazar rakhne wala isko explain karo toh". Explaining it meant looking at
  its biggest trades: the 5-year gain came from a handful of options bought for paise (HDFCBANK 30 Mar 2026 +7,718%,
  NTPC 29 Mar 2022 +5,920%, COFORGE 25 Aug 2026 +4,875%, premiums 0.003-0.19% of the stock price), and the recorded
  days' +7.6% from 23 Nov's Rs 0.05 options (ICICIBANK PE +5,754%).
- **Stress test** (IV < 23.7 and < 7 days to expiry, round-figure stop / target, unseen Nov 2024 - Dec 2026):
  as found +3.65% a signal (49 of 112 days green); each trade capped at +300% -1.73%; premium at least 0.3% of the
  price -2.52%; not on expiry day +0.87%; a typical trade (median) -9.9%. **Failed.** The written combo stays (it was
  written down before its recorded-days test) and is now judged without paise options.
- **Gun fixes:** a signal whose option costs under Rs 1 at entry is not counted (`min_premium` in rules/fusion.json and
  rules/fusion5y.json); Fusion 5Y's modelled half-spread is never under half a Rs 0.05 tick (a Rs 0.10 option = 25%);
  the entry premium is a fact (`prem_rs`). The 5-year cache moves to v2: the Mac re-reads all history on the next
  night (older cache files are cleared by the job); the first 5-year result was taken off the Mac until then.
- Tests: 977 passed (2 new); Lab regression 3862 / 3862 identical.

## 3.41: Fusion 5Y: the same judge on five years of option history (6 Dec 2026)
- **Mandeep (6 Dec, 02:38):** "Okay banado", after the comparison with StockMock / AlgoTest: test on years of history,
  not only the 17 recorded days.
- **Gun** (`lab/fusion5y.py`): reads the 5-year Lab's Dhan 1-minute files (`data/lab5y/history`, the nearest monthly
  contract, strikes around the money) and rebuilds the same kinds of signal for every year at each 5-minute close:
  a fresh break of the day's high / low, of the opening range, of yesterday's high / low, a 15-minute momentum burst,
  and the day's direction at 10:00 / 11:30 / 13:00. Facts from the bars only (time, days to expiry, gap, the day's
  move, 5 / 15 / 30-minute returns, ATR, range against yesterday's, place in the day's range, IV and its change, the
  premium, the option's volume, OI changes on both sides, the 38 transcript votes from the underlying's bars).
  History has trades, not quotes: bought at the next minute's OPEN plus a half-spread, sold at the close minus it; the
  half-spread is the median MEASURED on the recorded days' at-the-money quotes (`rules/fusion5y.json` spread_model:
  index or stock, premium bucket, expiry day; e.g. a stock option under Rs 5 on expiry day 12.4%, an index option
  0.12-0.26%). No trade where the option did not trade in the entry minute; a day after its contract's expiry skipped.
  Every way of lab/levelplay.py (2 entries x 14 exits here) per signal, cached per raw file
  (`data/lab/fusion5y/`, re-made only when the file changes). Judged by `fusionlab.run()` (which now takes any day
  loader and facts as columns), written to `data/fusion5y.json`, every run appended to `data/fusion5y_runs.jsonl`.
- **Where:** Results > Fusion Lab > "5 years of history" (KPIs, signal kinds, facts, the ranked ways, year by year, the
  best setups with their month-by-month line); System > Activity "Fusion 5Y" (weekly at night); self-check fusion_5y.
- **First run** (7,225 files, 159 symbols, 1 Dec 2021 - 4 Dec 2026, 780,938 signals, 1,123 trading days; picked on
  Dec 2021 - Nov 2024, judged on Nov 2024 - Dec 2026; extraction on the Mac's VM in 4 parallel workers, ~25 min; the
  judge 25 s): **0 of 36,456 setups passed.**
  - Where the money goes, average signal, 60 minutes: the option's own move +0.36%, spread -1.90%, fees -0.54% =
    -2.08% (the 16 recorded days said +0.54 / -1.80 / -0.58: the model and the real quotes agree).
  - Every entry x exit on every signal lost in EVERY year 2021-2026 (-1.3% to -4.2% a signal).
  - The one candidate: IV under 23.7 + under 7 days to expiry (cheap options in expiry week), stop and target at round
    figures: training +7.7% a signal (80 of 163 days green), unseen +3.6% (49 of 112 green); with a swing stop and 2R
    +3.7% / +7.9%. Positive on both halves but carried by a few explosive days; not proven after the correction. On the
    17 recorded days' REAL bid / ask the same filter made +7.6% a signal (6 of 15 days green; 6 Nov +48.7%, 23 Nov
    +84.7%), every signal -3.5%. Added as the 6th written combo (`cheap_expiry_week`) so the recorded-days Lab tracks it
    on real quotes every night; nothing trades on it until it passes there.
  - Indices in these files run only to Aug 2024 (monthly contracts); weekly index history is not in this run.
- Tests: 976 passed (5 new in `tests/test_fusion5y_341.py`); Lab regression 3862 / 3862 identical; headless Fusion Lab (both views) and Activity 1280 / 390 clean.

## 3.40: a Dhan token marked "expired" while the data plan lapsed comes back by itself (6 Dec 2026)
- **Mandeep (6 Dec, 01:54):** "the dhan subscription was over now it is renewd check if it is working now".
- **Checked** (the app's own Test Dhan, on the Mac): Dhan answers, Data API plan Active till 6 Jan 2027, token valid till
  7 Dec 01:20. But the app still had that token marked expired: TOTP made it at 01:20 while the plan was off, Dhan
  refused it, the app marked it dead, and everything that skips a dead token (5-year download, order book, news and
  movers, chart candles) stayed off; the app would only have made a new token an hour later.
- **Fix** (`lab/dhan_token.py`): a token marked dead that has not expired is asked once every 10 minutes (one /profile
  call through `lab/dhan.py`, the shared speed limit); when Dhan accepts it and the data plan is Active, the mark is
  cleared (`clear_dead`) and everything resumes with the same token. "Test Dhan" clears it at once when it works. An
  expired token is never asked.
- Tests: 971 passed (2 new in `tests/test_dhan_token.py`); Lab regression 3862 / 3862 identical.

## 3.39: correction: 23 Nov 2026 was a real sell-off, not broken data; each signal's entry spread is a fact (5 Dec 2026)
- **Mandeep (5 Dec, 18:23):** "Toh jo paper accounts mein profits wali trade hain vo kaise ho rhe hain". Checking the
  paper winners against the recordings showed the 3.36 call on 23 Nov was wrong: Nifty fell 2.2% that day, 36% of stocks
  fell more than 2%, FINNIFTY 3.2%; the most-traded options had normal spreads (median 0.8%); the 9.4% median came from
  thinly quoted stock options in the sell-off. Dropping the whole day hid a real day. Now `max_day_spread` is off (the
  check stays, unused) and each signal's own entry spread is a fact, `q_spread` (ask - bid over mid, % at the signal),
  so a combo can ask for a tight quote. Research-only for now (like news): the live offer does not carry it yet.
- **Rerun with 23 Nov kept** (17 days, 86,377 signals, 652,120 setups): 0 passed. Average signal, bought at once and
  held 60 minutes: the option's own move +1.89%, spread -3.90%, fees -0.74% = -2.75%. Break of the day's high / low is
  still the best entry on training (-2.1%) and now -0.6% on the unseen days; buying at once -2.8% / -4.4%. A tight-spread
  combo (IV percentile high + entry spread under 0.97%) made +8.3% on the unseen days, all of it from 23 Nov (+66.8%);
  the other 5 unseen days were red: not proven.
- **What the paper accounts' profits are** (copies of live.db, 30 Oct - 3 Dec, 2,442 closed trades, 37 accounts): the
  main account -1.33L over 21 days. The best account, "trail", +1.23L over 93 trades and 14 days: 33% winners, average
  winner Rs 8,487 vs loser Rs 2,262; its 5 best trades made Rs 1.52L (without them -Rs 28.8K); its best day +Rs 80K;
  32 of its trades were closed by hand and those made +Rs 94.5K. Its biggest winners were real (checked against the
  recorded bid / ask): BANKNIFTY 62300 CE on 19 Nov (387 -> 844, held to the close; the main account sold at its target
  for +Rs 6.9K), FINNIFTY 28600 PE on 23 Nov (178 -> 395, closed by hand), PAGEIND 36000 PE on 12 Nov (1,100 -> 2,738 in 5
  minutes as the stock fell 6.9%). Sign-flip luck test on its days: p 0.17, and 37 accounts were looked at: not proven.
- Tests: 969 passed; Lab regression 3862 / 3862 identical; headless Fusion Lab 1280 / 390 clean.

## 3.38: an entry and an exit at every kind of chart level; the AI designs entry / exit scenarios (5 Dec 2026)
- **Mandeep (5 Dec, 17:35):** "Toh kya system me alag alag levels par entry or alag levels par exit or new senerio by
  ai ye sab bhi hoga?"
- **Level kinds at each signal** (`lab/levelplay.py` LEVEL_KINDS): VWAP; yesterday's high / low / close; the pivots P,
  R1, S1, R2, S2; round figures; the last swing high / low; the day's high / low so far; the opening range (9:15-9:30).
- **Entries at a level** `["level", KIND, "bounce" | "break", tol ATR, wait min]`: bounce = the nearest level of that kind
  behind the price (within 1.5 ATR) touched again within tol ATR and held on the 1-minute close (a close 0.3 ATR
  through it first = no trade); break = the nearest level ahead (within 1.5 ATR) and a 1-minute close beyond it.
  Nine in the rules: bounce off VWAP / yesterday / pivots / swing / opening range; break of yesterday / the day's high
  or low / the opening range / a round figure.
- **Exits at a level** `lvl:KIND` as the stop (the nearest level of that kind 0.1 ATR or more behind the entry, on a
  5-minute close) or the target (the first one 0.3 ATR or more ahead). Eight more chart exits: swing stop with a target at
  yesterday's levels / pivots / round figures / the opening range; pivot to pivot; yesterday to yesterday; VWAP stop to
  the day's high / low; round figure to round figure. 14 entries x 20 exits = 280 ways.
- **AI scenarios:** each night the AI is shown the training days' results of every way (never the unseen days) and the
  grammar, and proposes up to 5 entry / exit scenarios (with or without 2-3 facts). Anything outside the grammar
  (`valid_entry`, `valid_exit`) is refused and never run. At most 5 new entries and 5 new exits join a run; they are
  tested with every combo on the same unseen-day test and marked AI on the page. Paper only; nothing is ever executed.
- Fix: the "next level" target held 9 of 11 candidate levels (the last two round figures were cut); it holds 12 now.
- **First real run** (cloud, copies, 16 days, 80,049 signals, 651,560 setups, 3 minutes, 2 GB): 0 passed. Every way is
  still negative on the unseen days. The one direction that held on both halves: entries on a BREAK of a level beat
  bounces and buying at once (break of the day's high / low: training -2.1%, unseen -1.9% a signal, averaged over the
  exits, vs at once -2.8% / -2.1%; bounces -3.1% / -2.1%). Opening-range breaks looked best on the unseen days (-1.1%) but
  were among the worst on training (-2.6%): not trusted. The grid's best (score bias high + little room to the next
  daily / weekly level + an opening-range break: +27.9% a signal, 6 of 6 days green on training) made +0.3% on the
  unseen days, 1 of 5 green: luck. Recorded as failed. The ~2.4% spread + fees still decides everything.
- Tests: 968 passed (6 new in `tests/test_scenarios_338.py`); Lab regression 3862 / 3862 identical; headless Fusion Lab
  1280 / 390 clean.

## 3.37: Level play: entries that wait for the market, exits on the chart (5 Dec 2026)
- **Mandeep (5 Dec, 16:46):** "Toh ye chart levels trailing entry exit pe kaam kar rha hai?" Until now: no. The Fusion
  Lab bought at once or 2 minutes later and sold only on the option premium (fixed %, premium trail, time); chart levels
  were only yes / no filters.
- **Gun** (`lab/levelplay.py`): the stock's recorded 1-minute path next to the option's bid / ask path, the levels known
  at the signal (signal bar, last confirmed 5-minute swing, VWAP, 5-minute ATR, the prior 6 bars' range edge, the day's
  high / low, yesterday's high / low, pivots R1 R2 S1 S2, round figures), the entry and exit rules. The day loader can
  keep the ask path and a longer window (`keep_ask`, `extra_w`; off for the Multiverse, so its results do not move).
- **Bullets** (`rules/fusion.json`): entries `now`, `late 2`, `trail 5 15` (a trailing buy-stop: buy when the premium is
  +5% off its lowest ask since the signal, within 15 min), `confirm5` (the next 5-minute close beyond the signal bar),
  `retest 0.15 20` (the broken range edge touched again within 0.15 ATR and held, within 20 min); chart exits
  `[stop, target, trail, hold]`: stop on a 5-minute close beyond the signal bar / last swing / VWAP / 1 ATR; target the
  next level or 2x the risk; trail under each new swing or k ATR under the best price. 5 entries x 12 exits = 60 ways.
- **Every way is made once per day** (net % and traded yes / no per signal and way), then the day's paths are dropped:
  147,060 setups on 16 days in ~2.5 minutes, 1.9 GB peak.
- **Where the money goes** (new on the page): an average signal bought at once and held 60 minutes, 16 days: the
  option's own move +0.54%, the spread -1.80%, the fees -0.58% = -1.84% a trade. A setup has to move the option more
  than ~2.4% before it earns anything.
- **First real run** (cloud, copies, 16 days, 80,049 signals): every entry x exit on every signal is negative on the
  unseen days, from -1.7% to -3.0%. Chart exits did not beat the premium exits (best chart exit -1.8%, best premium
  exit -1.7%); waiting entries cut the trade count (trailing 9,018, 5-min close 10,054, retest 5,595 vs 32,639) without
  changing the average. 0 of 147,060 setups passed. Recorded as failed. Only `now` / `late` entries with premium exits
  can go to the Fusion pick paper account; a chart way that passes gets live support then.
- Tests: 962 passed (5 new in `tests/test_levelplay_337.py`); Lab regression 3862 / 3862 identical; headless Fusion Lab 1280 / 390 clean.

## 3.36: five combos written before the test, transcript votes on every signal, broken-quote days left out (5 Dec 2026)
- **Mandeep (5 Dec, 15:54):** "ab 5 combo banao aur explain karo as example".
- **Gun:** `rules/fusion.json` "seeds": a combo written down BEFORE any result: its facts (by name without the threshold,
  e.g. "rel_vol high" = above the training days' upper quartile, or a written threshold, e.g. "a_model_p > 50"), its ONE
  exit and entry delay. Judged once on the unseen days, p multiplied by the number of seeds judged; a seed whose fact is
  not recorded yet shows "waiting for data", never vanishes. Passes go to the Fusion pick paper account like the grid's.
- **Transcript votes on every signal** (`fusionlab.vote_facts`, facts `v_<vote>`): the Vote Lab's EMA-video, Ghanshyam,
  Aseem 51 and candle votes rebuilt from the day's recorded 1-minute bars (5-minute bars closed before the signal,
  yesterday's high / low / close); the live account computes the same from the app's own 1-minute bars. Votes that
  need a breakout level (gh_pause, gh_3touch, as_retest) are left out. Before this the votes lived only on Trend Rider
  readings, which never reached the alerts table, so the Fusion Lab had none.
- **Flags and votes** get "yes" / "no" / "against" atoms instead of quartiles; `max_atoms` 400 so no fact family is cut.
- **Broken-quote days left out** (`max_day_spread` 0.06): 23 Nov 2026's option minutes had a median spread of 9.4%
  (normal days 1-3%) and 43% of minutes with an unchanged bid and ask; every setup lost 20-46% a trade that day. The day
  is listed on the page as left out.
- **First real run** (cloud, on copies: 16 usable recorded days 5 Nov - 3 Dec, 80,049 signals, 30,852 setups, 10 days
  to pick, 6 unseen): **0 passed.** The five written combos, unseen-day average net a signal: Model haan + Nifty saath
  -11.4% (only 12 signals), Volume jaga option sasta -4.0%, Ghanshyam morning -1.9%, Poora market saath late entry nahi
  -4.3%, Aage khula raasta -1.6%. The grid's best on the training days (ORB + score high: +13.8%, 8 of 8 days green)
  made -4.6% on the unseen days: luck, caught by the split. Recorded as failed.
- Tests: 957 passed (5 new in `tests/test_fusion_seeds_336.py`); Lab regression 3862 / 3862 identical; headless Fusion Lab 1280 / 390 clean.

## 3.35: Fusion Lab: every combination, every recorded day, an AI that designs new ones (5 Dec 2026)
- **Mandeep (5 Dec):** "fusion engine ... alag alag possibility ke alerts, trades, combos, fusions ke trade setups ...
  live recorded day par replay ... saraa data ek tab mein"; "transcript ka kaam kahi le rhe ho?"; "ai lagana chahiye jo
  naye combs design kare"; "saare combinations note bhi karna alerts ke, market, news, chart analysis ke, trades ke taaki
  har month starting se latest tak sab fusions test kar sakein ... everymoment sharp record".
- **Gun vs bullet split:** gun = `lab/fusionlab.py` (fact loader, combo screen, train/test judge, Bonferroni, by-day
  record) and `live/moments.py` (the moment record); bullets = the facts, the exits and the thresholds in
  `rules/fusion.json`, and the AI's combos in `data/fusion_ideas.json`.
- **Facts it combines (5 families):** the alert's own kind and signal facts (as in Multiverse); market / chart facts
  from the day's recorded metrics at that minute (`m_`); the alert's reads, including the transcript-course votes from
  Pro (`a_vote_*`, `a_model_p` and the rest); news in the last hour (`news_`, Lab only, not live); and the moment record
  (`t_`: temperature, heat, expected-move use, how active the stock is, whether the day's high / low is already in).
- **How a setup is judged:** each fact is split at its training quartiles; single facts and strong pairs are screened
  on the first 60% of recorded days; the AI's combos are added; the top 25 by a cautious training score are judged
  ONCE on the later 40% of days they never saw, on real bid / ask with costs, at the money, entry at once or 2 min
  later, 6 exits. A setup passes only if its unseen-day average is above zero, p < 0.05 after multiplying by 25
  (Bonferroni), on 3+ unseen days. Every day counts once. Every run is appended to `data/fusion_runs.jsonl`
  (never overwritten), so each month every fusion can be retested from the first recorded day to the latest.
- **The AI combo designer:** each night (AI on) it is shown the training days' facts and results only and proposes
  10 combos with a reason; they are judged exactly like the grid's, and the page says how many of the AI's passed vs
  the grid's.
- **Moment record** (`data/moments/<day>.parquet`): every 5 minutes from 09:15 to 15:30 a market row (temperature,
  heat, expected-move use, parts) and one row per watched stock; flushed every 15 min and at the close. Past days get
  `m_` / `a_` / `news_` facts from their recordings; `t_` facts exist from the first day 3.35 runs.
- **Paper account "Fusion pick"** (`fusion_pick`, max 3 open, 6 a day): takes only alerts that match a setup that
  passed on unseen days, with that setup's exit. Paper only; empty until something passes.
- **Where it shows:** Results > **Fusion Lab** (KPIs, facts used by family, the leaderboard with passed / not proven /
  failed and an AI badge, tap a row for its day-by-day record, the AI's ideas, every run); System > Activity
  ("Fusion Lab" nightly row); Paper trades > Fusion pick; System & logins self-check "fusion_lab".
- **Honest note:** only synthetic tests have run here; the first real result comes from tonight's nightly run on the
  Mac. With ~20 recorded days most setups will fail the unseen-day test; that is expected and recorded as failed.
- Tests: 952 passed (5 new in `tests/test_fusionlab_335.py`); Lab regression 3862 / 3862 identical; headless check of
  Fusion Lab, Results and Activity at 1280 and 390 px, no console errors, no sideways scroll.

## 3.34: Activity: everything the app runs, on the page it belongs to (5 Dec 2026)
- **Mandeep (5 Dec, 13:57):** "puri app mein jo bhi chal rha hai vo apne sahi category ke page mein dikhe chahe shadow
  chahe rest in bg sab pata chalna chahiye ... progress baar ya numbers ... par clean uiux ke hisab".
- **One registry** (`live/activity.py`): 25 live / shadow / background parts and 23 nightly Lab jobs, each with its page
  (Live, Alerts, Paper trades, Market & news, Strategy Lab, Results, System), its kind, a one-line "what", its state
  (running, done, waiting for the close, idle, not run yet, off, failed), a number where one means something (alerts
  today, shadow readings kept on n of m alerts, accounts on, feeds answered, a model's AUC, moments, stocks) and when.
  Readers only look at what the app already holds; they never call a broker, open the live database or read a token.
- **Lab jobs report themselves** (`lab/proc.py`): every run's last result (`HISTORY`: when, how long, ok or failed, its
  last line) and, while running, its latest line and progress from any "k / n" line (`RUNNING`); the big-move
  extraction now says "big-move moments: 40 / 159 symbols".
- **Where it shows (clean):** System > **Activity** (filters: All, Running, Shadow, Background, Nightly Lab, Need a
  look; refreshes every 10 s; a progress bar while a job runs); a folded "Behind this page: 2 running · 6 in shadow"
  box under every page with only that page's processes (open / closed is remembered); a small "n running" line in the
  menu that turns red when something needs a look.
- Self-check `activity`. Tests: `tests/test_activity_334.py`.

## 3.33: cleaner pages: essentials first, the rest one tap away (5 Dec 2026)
- **Mandeep (5 Dec, 13:42):** "pages ke andar bhi bhot khichpich ho rahi hai ... app zada clean or achhi readable ho".
  Measured with the simulator before changing anything: an alert card was ~130 words and 9 rows (8-9 chips each), the
  Paper page opened with 45 account buttons and a paragraph naming every account, the Live page's index cards listed
  three levels each side with all their sources plus 52-week / all-time / trend rows.
- **Alert cards (compact by default, "Full cards" button brings the old card back):** title, what happened (2 lines),
  now / since the alert, one facts line (target, stop, reward:risk, 🎯 odds, day's high / low in, ✓ agree / ✗ against),
  the option idea with its buttons, a one-line risk verdict (full reasons on hover). Checks, the bigger picture, event
  risk, the Pro plan, the Multiverse line and the AI note are under "More". ~26% less height and ~35% fewer words a card.
- **Paper page:** pinned accounts as buttons (Main, the Best buy family, the one open); every account in one list,
  best today first, with its P&L. The totals show the best and worst 3 accounts today; the full list folds away.
  Capital, the prop-firm challenge and aggressive auto trading sit in one fold (stays open across the page's refresh).
- **Live page:** index cards keep the two nearest levels each side (price and distance; sources on hover); the day /
  52-week / all-time / trend rows fold away. The temperature's sector line shows distinct gainers and losers.
- Nothing removed: every number is still on the page, one tap away. Headless check: Live, Alerts, Paper (main and an
  account), Moves & news and Chart at 1280 and 390 px with the simulator running: no console errors, no sideways scroll.

## 3.32: market temperature, the option buyer's map, target odds, the next opening map (5 Dec 2026)
- **Mandeep (5 Dec, 13:07):** "ek baar puri app dekho ... koi inter connection missing hai ... market mein red down side
  heat hai ya cool green up side temperature ... next day opening har stock, index, sector ki ... kis level par tez move,
  range / no-trade / trap zones, day ka high ya low lag gaya ya nahi, target tak jaana kitna aasaan, reversals".
- **What the review found:** the pieces existed but did not talk to each other. Breadth, VWAP, sectors, buildups and the
  VIX sat in separate panels; the gamma flip was only fed to the AI note; the first-hour range lived on the chart only;
  "has the day's low / high been made" existed for Nifty and Bank Nifty at fixed times only; levels had no odds of being
  reached; the opening estimate was Nifty's alone; the news history did not reach the opening view. Joined now (all
  information only; the levels that set alert stops are unchanged).
- **Market temperature** (`live/temperature.py`, Live page and Moves & news): -100 red to +100 green from F&O stocks up,
  above VWAP, up over 30 minutes, Nifty / Bank Nifty vs VWAP, India VIX and stocks at highs vs lows, plus each sector;
  and heat 0-100 from how fast the stocks moved in the last 30 minutes vs their own typical day. Checked first on 515 days:
  red / green does not tell the next hour's direction (right 50.6-53%), so it is shown as "now"; heat does tell the next
  hour's size (Nifty 0.30 of a typical day in the coolest fifth, 0.54 in the hottest; rank correlation 0.39).
- **How far it can go** (`lab/reach.py`): odds of travelling a distance within the next hour by time of day and activity,
  and odds that the day's high / low is already in, for every stock and index, from 4.1 million moments. Older days vs
  the 6 newest months: 1.7 points apart (reach), 1.4 (day's high in). Every alert now carries 🎯 target / stop within the
  hour and "day's high (low) in" (`data.reach`).
- **Option buyer's map** (`live/optmap.py`, Moves & news, any symbol): the nearest levels up and down with how many
  sources agree and "easy / possible / hard" within the hour; where moves speed up (below the gamma flip; outside the
  first-hour range); no-trade (inside the first-hour range, a tight last-hour box, a cold market); traps (a sweep of
  yesterday's high / low that came back); the day's high / low in; the big-move chance; today's expected size.
- **Next opening map** (`lab/nextopen.py`): each F&O stock = Nifty's GIFT / pre-open gap x its beta (120 days, shrunk);
  sectors averaged; stocks with company news since the close flagged with that kind's history. On 120 unseen days: R2
  0.17 for the stock's gap, direction right 72% when Nifty gapped 0.2%+. Each stock's own world markets (Nasdaq, crude,
  rupee ...) added nothing on top (residual R2 about 0, direction 52-56%): GIFT Nifty already carries them. Recorded
  as failed; not used.
- The news history line now also shows in the Live page's "Latest official news".
- Nightly Lab: reach, nextopen (also once on the first start). Self-check `temperature_map`. Tests:
  `tests/test_temperature_map_332.py`.

## 3.31: big move ahead, expected move today, the news reaction book, the correlation map (5 Dec 2026)
- **Mandeep (5 Dec, 05:27):** "sab kuch banana hai moves wala banana tha or jo ye 3 models hain sab banana hai. Saare
  banao bina puch". Phases 2 and 3 of the 5 Dec plan, idea 3 built as facts, and the three small changes left open.
- **Big move ahead** (`lab/bigmove.py`, `live/bigmove.py`, shadow). Will the at-the-money call or put go +20% before
  -20% in the next 60 minutes? 157 F&O stocks + Nifty + Bank Nifty, every 5 minutes 09:30-14:30, Sep 2024 - Dec 2026,
  4.04 million moments from the 1-minute option history. On the 120 newest days the model never saw: AUC 0.81; the
  highest fifth of scores moved 66% of the time (17% flat), the lowest fifth 6% (94% flat). It is size, not direction:
  a high score brings big losses as often as big wins (loss AUC as high as win AUC).
  - Money test (8 unseen months, bought at the next minute's open, only options that traded, Best-buy-like exit, costs):
    -0.8% to -4% a trade at the top scores. A 60-minute straddle at the highest scores made +6.7% on traded prices, but
    the recorded bid / ask of 23 Nov turned the same 56 entries from +6.9% into **-7.6%** (median -9.6%; 5.5% half-spread
    at entry: most high scores fall on expiry days in cheap options). **Failed as a buy signal.**
  - As a filter (19 live days, model trained before 1 Oct): from the lowest to the highest fifth, flat alerts fall from
    92% to 24%, but hit minus miss only rises from +3 to +6 points; for the conviction model's 50+ alerts the bottom third
    did as well as the rest (day-level p 0.74). **Failed as a filter.** Kept: every alert records `data.bigmove`
    (p, call, put, band); learnt by itself the first time and nightly; the account filter `pick.min_bigmove` exists but
    no account uses it.
- **Expected move today** (`lab/expmove.py`). The size of Nifty's and Bank Nifty's day from what is known before 09:15
  (the GIFT / pre-open gap, the last days' ranges, India VIX and its change, the previous US / Asia / oil / dollar /
  rupee session, RBI / Budget / election days, expiry, a break). 2,406 index-days since 2022, each year judged by a model
  of the years before it (2023-2026): correlation 0.30 with the real day; the days it called biggest moved 1.22x a normal
  day, the quietest 0.86x; average miss 0.334 vs 0.345 for "a normal day" (small). Budget days 2.4x normal (10 days)
  and RBI days 1.16x (44) are taken from their own history. Shown on the opening card from 08:30 ("big / normal /
  quiet day", the range in points, the usual band, why) and on Market & news > Moves & news; each forecast is graded
  the next morning (`data/expmove_live.json`).
- **How company news moved stocks** (`lab/newsreact.py`). 48,321 NSE announcements of 156 F&O stocks (Sep 2024 - Dec
  2026, fetched by the app from NSE, only new days after the first time), sorted into kinds (`rules/newsreact.json`),
  16,815 matched to the stock's price and options:
  - Results in market hours (523): the stock moves 3.5x a normal hour; options flat 17% vs 65% normally; call +20% 37%,
    put 38% (14-15% normally). Results after the close (1,574): the next open's gap 2.9x normal, the day's range 1.4x.
  - Direction, against the same stocks' other days: order wins after the close went up at the next open 71% vs 54%
    (p 0.0002, holds after correcting for ~30 tests), press releases 58% (p 0.0004); USFDA items 37% up and
    takeover / pledge disclosures 63% do not survive the correction. After the gap, the first hour's calls and puts did
    equally (order wins: 21% / 22%): the open already prices it. **News says size, rarely direction; no buying edge.**
  - Live: an official item matched to a stock carries its kind's history (event feed; a line on the Telegram notice).
- **Stocks that move together** (`lab/peers.py`). 5-minute correlations over 60 days, 156 stocks: median closest peer
  0.40 (INFY-TCS 0.69, CANBK-PNB 0.67, the Adani group, the oil marketers ...). What breaks the link: on the 707
  stock-days that moved far from their peers, there was company news that day or the evening before 41% of the time
  vs 22.5% on other days. Each stock alert keeps how many of its 5 closest peers and Nifty moved its way in the last
  10 minutes (`data.peers`, graded with the alerts; phase 1 showed it does not pay alone); the page lists today's
  stocks furthest from their group.
- **The three open items, done:** the Multiverse brain is "trusted" only with a mean unseen-day AUC of 0.55+ and its
  top picks making money there (it was trusted at 0.491 and -3.28%); a new paper account "Multiverse pick · strict"
  takes the strict rule's picks next to the usual one (the usual one lost -Rs9,134 on 30 trades; strict did -0.5% a
  trade); MindGame shows when the opposite of a behaviour was right 55%+ with a corrected p < 0.05 (grading only;
  nothing trades it).
- **Against the target (Rs15K a day on Rs5L by buying):** none of today's work adds buying money. What it gives: the
  size of the coming move (the hour, the day, after news) is forecastable; its direction is not. Best buy remains the
  only candidate; its live record decides.
- New page: Market & news > **Moves & news**. Nightly Lab: bigmove, peers, expmove, newsreact (each its own
  low-priority process; the first run builds the option-moment cache, about 25 minutes). Self-checks `bigmove`,
  `moves_news`. Tests: `tests/test_bigmove_331.py`, `tests/test_moves_news_331.py`. Research scripts in `tools/research/`.

## Research record, 5 Dec 2026: stock / sector / index correlations and leader-follower moves (phase 1: failed as a signal)
- **Mandeep (5 Dec, 05:07):** "agar HDFC Bank gira to ICICI bhi gir rha hoga ... shayad kuch second ya minutes mein hum uska
  co related ka move pakad lein". Phase 1 of 3 (2: news / event reactions, 3: a "big move coming" model).
- **Data:** 16 recorded full days (2 Nov - 3 Dec), 1-minute prices of ~220 F&O stocks and the indices (Parquet recordings
  only). Peers and leads learned on 2-18 Nov, tested on 19 Nov - 3 Dec (`tools/research/leadlag_*.py`).
- **Who leads:** close peers move in the same minute (median correlation 0.38), the next minute hardly at all (median
  lag-1 correlation 0.01; 8% of pairs above 0.05). NIFTY -> BANKNIFTY 0.02, HDFCBANK -> ICICIBANK -0.04. NIFTY ->
  SENSEX 0.155 is most likely the feed's timing (no Sensex option prices recorded to test it).
- **Catch-up after a leader's big 2-minute move, peer not yet moved** (7,858 cases, 982 a day): +0.5 basis points in 1
  minute (t 4.2), +0.4 in 5, 0 in 10. Real but tiny: an at-the-money option on it loses about 2.4% after costs; 15-24%
  of such trades end up.
- **As confirmation of an alert** (17,960 alerts): when 4-5 of its 5 closest peers moved its way in the last 10 minutes,
  +20% came first 16.9% of the time vs 12.4-13.5% otherwise; with Nifty up 0.1%+ its way 16.2% vs 11.6% flat. Not
  enough to make those alerts pay (they lose about 5.7% a trade). For model 50+ alerts it did not help (peers agreeing
  54.3% hit / 29.6% miss vs 58.3% / 20.8%, 81 and 48 alerts).
- **Verdict:** no leader-follower alert and no filter. The relationships (peer agreement, Nifty's move) go into the
  phase 3 model as inputs, where they will be judged with everything else. Recorded as failed, nothing built.

## 3.30.8: bugs found in the 3-4 Dec logs (5 Dec 2026)
- **Mandeep (5 Dec, 03:31):** "ab aise or bhi bugs dekho jo better ho sakta hai". From the app's own log and the evening
  reports of 3-4 Dec:
- **The close stopped at its first failure.** 3 Dec 15:31 the first end-of-day step (closing the paper trades) raised
  "database disk image is malformed" and nothing after it ran: the recording was not saved, the model not trained, no
  post-market review, the feed left open. Every step is now `_eod(...)`: a failure is logged, the next steps run.
- **The evening report counted the wrong day and the wrong account.** 4 Dec (no scanner, so no source) it reported
  "Main account: 746 trades, +Rs49,648", which was every account's 3 Dec trades. It now takes that day only, account
  by account, of the real market, and says "no paper trades" when there were none.
- **No notice before the open without a login.** 4 Dec the first notice came at 09:19 and the scanner never ran. Now
  from 45 minutes before the open, every 15 minutes: "log in with Upstox before 09:15".
- **The database refusing to save was found hours later.** Now three such errors in 5 minutes send at once "Stockway
  cannot save to its database ... close the app fully and start it again", every 10 minutes while it lasts.
- **"Today, all accounts" read like a disaster.** 3 Dec it showed -Rs1.13L while the same ideas taken once were
  -Rs34K. The Paper page's total now also says what today's options came to counted once (1 lot) and how many trades
  the accounts took between them (`books.once_a_day`).
- The saved-recording line names its day ("Saved the 2026-12-03 recording"), not "today's".

## 3.30.7: charts never stop at the last Dhan bar; an unsaved day's recording is saved (5 Dec 2026)
- **Mandeep (5 Dec, 00:13, BANKNIFTY 1D):** "30th ke baad ka chart nahi hai, charts recover nahi ho rhe".
- **Why:** the main chart's bars come from Dhan, saved in data/charts/<SYM>_<base>.json. Dhan's token expired
  (data/dhan_token_state.json: "Dhan rejected the token (expired)"), so the saved bars stopped (BANKNIFTY daily at 30 Nov,
  intraday at 1 Dec) and the chart used only that file: the app's own history was used only when the file was empty.
  On top: 3 Dec's recording was never saved to Parquet (the database fault broke the end of the day), and on 4 Dec
  the scanner never ran (no Upstox login), so nothing was recorded that day.
- **Now:** `MTF._fill_gap` adds every bar after the file's last one from the app's own 1-minute history (Upstox history
  with the recorded sessions, else the scenario engine's history / Yahoo 5-minute); `MTF._fill_recent` takes a
  finished session nobody recorded from Yahoo's bars. Neither is written into Dhan's file. The watcher saves an
  earlier day's recording still in its sqlite file (`LiveEngine._finalize_leftover_recordings`, once a day, never
  today's, the one recording, or the simulator's). Self-check `chart_gaps`.
- **Still needs Mandeep:** a new Dhan token (web.dhan.co, pasted in Strategy desk -> Dhan keys) for Dhan's own bars
  and data; the daily Upstox login for the scanner, recordings and paper trades.

## 3.30.5: no paper trade is carried into a new day (4 Dec 2026)
- **Mandeep (4 Dec, 02:36):** "there is some bug some open trades did not closed".
- **What happened:** on 3 Dec the app's database stopped saving at 13:08 (its shared WAL index broke while it was being
  read from the Cowork VM, see CLAUDE.md; the file itself was fine and the restart fixed it). The 15:31 end-of-day close
  could not write, and nothing closes a trade after the session, so 138 paper trades of 3 Dec (29 accounts) were still
  open: shown as open, holding their accounts' money (nolock: 21 trades, about Rs4.6L), and the next session would have
  closed them on 4 Dec prices.
- **Now:** `PaperBook.settle_stale` closes any trade still open from an earlier day as of that day's exit time (15:15),
  at the day's recorded price (`LiveEngine._recorded_price`: the minute recording at 15:15, the bid for a buy; else the
  last price the trade saw), reason "closed after its day (...)". It runs for every account when the session starts and
  once a day in each account's update. Self-check `stale_trades`.
- **3.30.6** (Mandeep, 4 Dec 02:55, screenshot: "positions toh abhi bhi open hai"): outside a session the app makes no
  paper book, so after a night restart the 3 Dec trades still showed open until the next session. The background
  watcher now does it too, once a day, with or without a session (`LiveEngine._settle_stale_all`: the real market's
  main account and every "<source>#<account>"; never sim / replay).

## Research record, 3 Dec 2026 evening: Best buy's exit on ALL alerts (failed)
- **Question:** Best buy takes only model 50+ alerts, about one a day. Does its exit, the 2x rule and the chart's
  reward / risk make money on every directional alert, so there are 3+ trades most days?
- **Test** (`tools/bigtest_bestbuy_exit.py`, run on the Mac recordings; 16,611 alerts with an option and a chart stop,
  18 days 2 Nov - 2 Dec; entries at the minute ask, exits at the bid, 0.5% costs): per alert, model score none -0.3% a
  trade, below 30 -3.5%, 30-50 -6.4%, **50+ +16.1%** (178); chart reward / risk below 2 -2.7%, 2-2.5 -2.9%, 2.5-3
  -2.3%, 3+ -3.4% (outside the model's 50+ alerts it sorts nothing); before 12:00 -1.8%, after -4.1%; index -1.2%,
  stocks -3.1%; every alert type negative except day_high +0.8%.
- **As accounts** (one per stock, first 15 a day, lots by confidence, 10 versions, best-of-10 correction): every
  version beyond model 50+ made its money in the first half of the days and lost in the second (e.g. rr >= 2: +84.8K a
  day, then -5.2K; 6 of 18 days green); none passed. Model 50+ alone: 72 trades, +21.2% a trade, positive in both
  halves, but a median of 1 trade a day and a corrected luck chance of 1.0: not proven.
- **Verdict:** the scope cannot be widened with today's alerts; the model's 50+ readings are the only part with an
  edge. Next: more 50+ readings (the model itself), pullback entries, earlier detection. Recorded as failed, nothing
  built.

## 3.30.4: Best buy lots by confidence; what the -35% trade was (3 Dec 2026)
- **Mandeep (3 Dec, 14:30):** "5L ka capital hai toh confidence ke hisab se lots lo agar ek kharab trade 35K tak jaati
  hai toh chart par ya alerts mein kuch toh signal deta hoga system? ... loss kam karna hai bhi".
- **The -35% trade** (1 Dec 13:25 NIFTY 25900 PE, breakout + retest down, model 62, rr exactly 2.0): no alert said the
  other way (13:02 gamma flip and 13:15 EMA pullback were both down). NIFTY rose only 25 points (25,900 -> 25,925 by
  13:33), but it was the option's expiry day with two hours left: time decay plus the expiry gamma took 35% of the
  premium, through the -30% cap inside a minute. Entry was after a 130-point fall, near the day's low, with a chart
  target below that low.
- **What sorts Best buy's trades** (186 alerts under the 2x rule, 16 days, Best buy's exit): the chart's reward / risk
  (levels.rr): up to 1.5 +1.1% a trade, 1.5-2 +1.9%, 2-2.5 +14.8%, 2.5-3 +24.5%, 3+ +20.7%; entries after 12:00 -1.8%
  (-4.3% on options expiring that day) vs +18.2% (+11.2%) before; the model score above 50 does not sort them (50-55
  +17.8%, 55-60 +6.5%, 60-70 +1.5%, 70+ +13.4%).
- **Lots by confidence** (`conf_size`, `Books._conf_lots`, the four Best buy accounts): rr 2.5+ 15% of capital, 2-2.5
  10%, below 2 5%; from 12:00 half; an option expiring today after 12:00 half again; at least 3 lots only while the
  share is 10%+ (within the 15% cap); never below 1 lot. 16-day sim (one per stock, first 15 a day, 200 orderings):
  +Rs33.4K a day vs +29.8K at a flat Rs50K, worst single trade -27K vs -39K, about the same money in use. Replay of the
  last 5 days with the app's code: Best buy +Rs13,963 (flat 50K: 13,449), re-entry +17,106 (20,603), 40+ re-entry
  +34,637 (67,583); worst trade -Rs3,914 instead of -17,446 (the 13:25 put got 4 lots instead of 21). The cut also
  shrinks the afternoon winners (1 Dec 14:25 CE +67.6% got 5 lots).

## 3.30.3: Best buy sizing, at least 3 lots and about Rs50K a trade (3 Dec 2026)
- **Mandeep (3 Dec, 14:19):** "per day kitne trades or kitne lots same time me? ... minimum 3 lot's par trade karo
  taaki 5L par minimum 15K ban paaye, index ho ya stock jo bhi high confidence trades hon vo miss na ho".
- **What the replay showed** (the app's code, last 5 recorded days): only one Best buy trade was ever open at a time,
  Rs20-30K of premium, so about 95% of Rs5L sat idle; 2-5 lots a trade (NIFTY lots are cheap), so "3 lots minimum"
  alone changed little (Best buy +Rs6,177 -> +Rs7,031).
- **Now, on the four Best buy accounts:** at least 3 lots (`min_lots`); 3% of capital at risk over the stop, capped at
  10% of capital a trade (`max_trade_pct`, about Rs50K on Rs5L); an expensive lot is cut to what fits, never below 1,
  so a high-confidence trade is smaller, not missed; up to 50 lots; the day stops after a 6% loss (was 3%, which one
  stop-out at this size would hit). Replay of the 5 days at this size: Best buy +Rs13,449, re-entry +Rs20,603, 40+
  with re-entry +Rs67,583 (13.5K a day; 1 Dec alone 43.7K); worst trade -Rs17,446. At ~Rs1L a trade the same days
  gave +29.1K / +45.1K / +1.43L with a worst trade of -Rs34,845: not taken, the risk is Mandeep's call.
- `PaperBook.size`: `min_lots` and `max_trade_pct` (off unless an account sets them).

## 3.30.2: an honest replay of Best buy on the last 5 days, and two re-entry accounts (3 Dec 2026)
- **Mandeep (3 Dec, 13:54):** "5 pure days par replay karke dekho ek baar honest point par kya alerts lete kaise sab hota".
- **Replay with the app's own code** (Books / PaperBook 3.30.1 in a throw-away store) on the last 5 recorded days (25,
  27, 30 Nov, 1, 2 Dec; 26 Nov the app was off): the alerts exactly as scored live that day (model_p, levels), the
  recorded minute prices of their options and underlyings. Best buy: 30 alerts scored 50+ (0, 2, 5, 23, 0 a day);
  3 trades, 3 won, +Rs6,177 (NIFTY 25850 CE 27 Nov +8.5%, NIFTY 25850 CE 30 Nov +10.0%, NIFTY 25950 PE 1 Dec +12.3%);
  23 alerts skipped as "already traded this stock today" (NIFTY again and again on 1 Dec), 3 by the 2x rule. No trade
  on 25 Nov or 2 Dec. With re-entry after a closed trade: 9 trades, 7 won, +Rs8,928. From score 40 with re-entry: 13
  trades, 11 won, +Rs25,856 (one -35.2%: the price fell through the -30% cap inside a minute). Every trade a NIFTY
  option.
- **New paper accounts to compare** (Best buy unchanged): `best_buy_re` (re-entry on a stock after its trade closed;
  Mandeep: "baad mein fir same trade le lenge profit booking ke baad agar fir moka mile") and `best_buy40` (the same
  from a score of 40; scores 40-49 were weak on the 16-day bracket test, +1.4% a trade, so it is not Best buy).

## 3.30.1: Best buy's stop comes from the chart; a far stop needs 2x reward (3 Dec 2026)
- **Mandeep (3 Dec, 13:06):** "stop loss chart ke level se ho naa ki fix percentage se taaki liquidity sweep trap mein
  sl hit trap mein hum na fase. bas 30% se zada na ho or agar sl 20% ya us se zada door toh minimum risk ke double ki
  umeed honi chahiye".
- **Best buy now:** the alert's chart stop (`data.levels.stop`, the named level past which the idea is wrong) must sit on
  the right side of the price; its distance on the option (delta 0.5 x the underlying's distance / the premium) of
  20%+ needs the chart's reward / risk (`levels.rr`) of 2 or more, else no trade. Out on a 5-minute candle CLOSE past
  that level (a quick sweep through it does not count); the premium stop is only the cap, -30%. Sizing 1.8% at risk
  over the 30% cap (~Rs30K a trade on Rs5L). The 55% floor and the 5-minute reversal stay.
- **Checked before release** (11 recorded days, minute asks / bids, 0.5% costs, Rs30K a trade, first 15 a day, one per
  stock, averaged over 200 orderings of alerts that came in the same second; 19 Nov alone had ~60 at once and which 15
  got in moved the result by about Rs1L): with the 2x rule and the chart-close stop +13.1% a trade, ~Rs17.9K a day
  over the 16 live days (10-90%: 15.1K-21.5K; 10.9K without 19 Nov), 7 of 11 signal days green; the same with the
  fixed -20% stop +14.4% (8 of 11); without the 2x rule +5.8% / +7.6% (4 of 11). A stop on a touch of the level did
  a little worse than one on a close. So the 2x rule is what helps most; the chart stop costs ~1% a trade on these
  days, and the account **Best buy · fixed -20% stop** (`best_buy_pct`, same entries and rule) runs next to it so
  live days decide.
- Gun pieces: `Books._chart_rr` (an account's `chart_rr`), the `lvl` plan (a level checked on candle closes in
  `PaperBook._reversal`), `exit_view` words for it.

## 3.30: Best buy, one option-buying account built from everything that worked (3 Dec 2026)
- **Mandeep (3 Dec, 12:34):** "apni taraf se ek achha fusion dekho har ek feature se or 1 single best option buying
  account banao ... trail exit or agar peak se reversal ho toh confirmation milne system se or minimum 55% of profit
  toh lena hi hai peak se baaki jitna zada mil sake ... or jo best time frame ho".
- **What 22 live days said first:** 1,243 different options bought (1 lot each): gross -1.75L, costs -1.11L, net
  -2.87L; no account or alert type passed a luck test. 44% of the trades reached 10x their costs at some point, but
  exits alone could not fix it (on minute paths: breakeven after 10x -29K, keep 50% +32K). Same options, same hold: a
  random entry in the 2 hours before the alert +Rs190 a trade, the alert's own entry -Rs138: the alerts come late.
  The conviction model (model_p, on every alert) sorts them: 50+ reached +20% before -20% 62-65% of the time vs 14%
  below 30, and the main risk check blocked 348 of the 381 such alerts, so the accounts almost never took them.
  Stacking the other "good" filters on top (time windows, one per stock) made it worse on the alerts.
- **Best buy (paper account `best_buy`):** model_p >= 50; never unusual_options, trend_rider, volume_surge,
  setup_ema_pullback, order_flow (the types that lost); one trade per stock a day; at most 15 a day and 15 open; its
  own sizing (capital set in the app x 1.2% at risk over a 20% stop, about Rs30K a trade on Rs5L), not the main risk
  check. Exit: stop -20%; once +10%, out if the gain falls to 55% of its best (trailing); once +10%, out when a
  5-minute candle of the stock / index closes below the previous candle's low (call) or above its high (put)
  ("reversal confirmed (5-min close)"); else the day's exit time.
- **Checked before release** on 11 recorded days (6 Nov - 2 Dec; minute asks for entries, bids for exits, 0.5% costs,
  Rs30K a trade, the first 15 alerts a day, one per stock): 80 trades, +9.2% a trade, +Rs2.20L over the 16 live days
  (Rs13.8K a day on average; 5 of 11 signal days green, worst -Rs17K, best +Rs1.14L). Same entries, other exits:
  +20% / -20% / 60 min +3.8%; 55% floor alone +7.2%; with the reversal on 1-minute candles +4.9%, 3-minute +6.5%,
  5-minute +9.2%, 15-minute +7.7% (5 minutes is the time frame). First / second half of the days: +12.9% / +4.9%.
  Not proven: one day carries half the money and the day-level luck chance is ~20%; it runs on paper from 4 Dec.
- New bullets (gun pieces once, then data): `pick.skip_kinds`, `pick.own_risk`, an account's `exit_list`, and the paper
  `reversal` exit (`PaperBook._reversal`: candles of the underlying from 09:15 in memory, the partial first one never
  the yardstick, only candles that close after the trade armed). Self-check `best_buy`.

## 3.29.2: yesterday's candles on the morning chart; opening estimate graded both ways (3 Dec 2026, 09:20)
- **Mandeep (3 Dec, 09:22):** "gift nifty toh theek karo hi. yaha chart bhi bigad gya hai ... 2dec mein koi candle hi
  nahi hai".
- **Chart:** in the morning Upstox's 1-minute history may stop the day before yesterday (3 Dec 09:00: no 2 Dec), and
  the chart kept that for the day. `ChartData.history` now adds the missing last session from the day's recorded
  1-minute bars (`data/recordings/upstox_<day>_bars.parquet`, real OHLCV), and `last_session_bars` reads those bars
  before the one-price-a-minute fallback (the evening chart of 3.20 too).
- **Opening estimate:** 3 Dec: GIFT Nifty at 09:02 said 25,855 (+185), the pre-open at 09:10 25,780, the open was
  25,769.7 (the pre-open missed by 10 points). Read at 09:00-09:04, GIFT alone missed 41-140 points (average ~76) on 7
  recorded mornings: the band is now ±0.30% (was 0.25%). Each morning the GIFT-only estimate (last one before 09:05)
  is graded next to the pre-open one, and the card shows the real open with both misses after 9:15, its record, and
  when it last updated. GIFT's reference and yesterday's close are read once a day. A miss is now estimate − open.

## 3.29: zones on the chart: no-trade zone, last hour's box, targets with their odds (3 Dec 2026, display + paper)
- **Mandeep (3 Dec):** traders trade with confidence from their markings (consolidation ranges, no-trade zones,
  retests, how far price can go): "humare system mein agar ye hai toh kitna achha hai ... nahi hai toh kya karna
  chahiye" → "bana bhai bana".
- **What we already had:** smart lines (2.54) with each line's record (a plain line holds about as often as a random
  line; how price comes to it decides), the 11:00 check, Pro v2's targets at support / resistance. Missing: the
  first-hour range as a no-trade zone, the last hour's box, targets beyond them with their odds.
- **Checked first:**
  - Our paper trades (11 recorded days with every symbol's minute bars, 1 lot each): entries after 10:15 inside the
    first-hour range −₹470 a trade (167) vs −₹252 outside (217); after a calm last hour (≤ ~1% range) −₹7,997 on 260
    vs −₹1,20,485 on 260 after a wilder one (against each symbol's own usual hourly range: not clean).
  - Nifty / Bank Nifty 1-minute 2022-26: the first-hour range broke later on 96% / 95% of days (both sides 23% / 21%);
    after the first break 0.5× further 54% / 51%, 1× 25% / 24%; closed back inside 36% / 42%. Tight last-hour boxes
    broke within the hour 90% / 88% but came back to the middle before 1× 61% of the time (traps); wide boxes 74% /
    71%, 1× first 25%, middle first 45% / 44%.
  - The Lab, 5 years, real option prices: box and squeeze breakouts alone lose for option buyers (no tight-vs-wide
    difference). So: markings with their record, not signals.
- **Gun (`live/zones.py`, `rules/zones.json` with the dated record):** `compute` (first-hour range, inside it after
  10:15, targets 0.5× / 1×, last hour's box with its % and tight / normal / wide for the indices, calm or wild),
  `levels` (chart lines, group "zones"), `card` (side card facts). `live/chartdata.py` adds them to the chart; chart
  toggle "Zones" (on by default) and a side card "Zones" with the odds. Engine `_zones_of` → `Books.zones`; follower
  gates `pick.skip_inside_ib`, `pick.max_hour_range_pct`.
- **Bullets (paper accounts):** System · not inside the 1st-hour range, System · calm last hour.
- No alert, Telegram message, main-account trade, existing account or Lab result changes; Lab regression identical.

## 3.28: opening gap estimate: where Nifty opens, in points (3 Dec 2026, information only)
- **Mandeep (3 Dec):** "gift nifty or jo bhi reason ho sakte hain. market same level, gap up ya gap down or kitne
  expected points ho sakte hai research karke ye banao".
- **What the checks said:**
  - **GIFT Nifty's move since Nifty's previous close** (GIFT now ÷ GIFT at ~15:15-15:30 yesterday) gave the open gap
    with correlation 0.96-0.97 and an average miss of 0.21-0.25% (~55-64 points) on 7 recorded mornings.
  - **GIFT's own "change"** on NSE IX (against its own previous settlement), which the 2.40 indication tile used:
    correlation 0.14 on the same mornings (e.g. 2 Dec: GIFT +0.05%, Nifty opened −0.36%). Replaced in the tile's rules
    and given to its AI as `gap_est` (the old number is still shown as GIFT's change).
  - **Nifty's pre-open value** (call auction 9:00-9:08): ~09:10 an average miss of 0.14% (~36 points).
  - **Global markets alone** (US close, Nasdaq, US VIX, Brent, dollar, the previous Nifty day; fitted 2021-24, judged
    on 475 days of 2025-26): direction right 61-62%, size no better than "flat" (R² 0.01). Shown, not used.
  - **After the open** (Nifty 1-minute, 2022-26): under 0.2% filled by 10:00 on 77% (close 88%); 0.35-0.6% 25% / 53%;
    0.6-1% 5% / 23%; 1%+ 0% / 9%; the day closed beyond its open the gap's way 45-54%: no direction from the gap.
- **Gun (`live/opengap.py`, `rules/opengap.json`):** `estimate` (open, points, ± usual miss, word: Flat / Small gap /
  Gap), `gift_ref_from_recording` (GIFT at yesterday's close from the recorded snapshots; the engine also keeps it as
  `gift:close:<day>`), `build_stats` / `stats` (the after-the-open odds, `data/lab/gapstats.json`, weekly), `grade` /
  `record` (each morning's last estimate vs the real open, `opengap:record`). Engine `opengap_now` and
  `_opengap_tick`; `/api/opengap`; Live page card "Opening estimate" until 10:30 (3.29.1: from midnight, with the time
  GIFT last traded; it was 08:30-10:30).
- **Fix:** the indication tile's grading read yesterday's daily candle as a number and failed silently: it never
  graded the open. It now uses the candle's close.
- No alert, Telegram message, trade or Lab result changes; Lab regression identical.

## 3.27: profit keeper and "in play today" at 09:20 (3 Dec 2026, paper only, on trial)
- **Mandeep (3 Dec):** "trade ne profit kamaya ... system dekhta rahe ... peak se kam se kam 60% book karle ... jo max ho
  sake vo lekar nikal jaaye. pehle profit book karlo ... trade bhot zada nahi kheechna ... baad mein fir same trade le
  lenge" and "itne saare fno stocks or index ... 9 baje ... best opportunity par nazar ... achhe moves nahi chodne".
- **Checked first, profit keeper (20 recorded days, 1,050 different options bought, 1 lot, the first account's exit,
  minute bids; all −₹1,48,381):** keep half of the best profit (after costs) once it reaches 10 × the round-trip costs:
  **−₹99,232 (+₹49,149)**, better in both halves of the days, stocks +₹55,462, indices −₹6,313. Keeping 60%: +₹2,644;
  70%: −₹4,646 to −₹6,552; arming earlier (3 × costs) +₹22,354. "Stalled near the best while the stock's order flow or
  last 5 minutes no longer push its way": **worse** (−₹28,249 alone; with the 70% floor −₹25,370): the trades that stall
  near their best mostly go on to make more. Picked on these days: the next weeks are the test.
- **Checked first, the big movers (11 recorded days with every stock's minute bars):** the system alerted every one of
  the day's 10 biggest movers in the move's direction (median 10 minutes after 09:20; about 10 alerts the right way to
  2 the wrong way), but the paper accounts traded only 31% of them (those made +₹2.98L). Ranked at 09:20 by today's
  move, volume pace and the last 5 minutes, the top 20 held 24% of the day's top-10 movers (a random 20: ~9%); the
  direction at 09:20 matched the big move 53% of the time: it finds which stocks will move, not which way.
- **Gun:** `live/paper.py` `PaperBook._keeper` (paper cfg `keeper`: arm_costs, keep, stall_min, near; buys only, your
  own trades never touched; after a restart it starts from the saved peak) and `PaperBook.facts` (the engine's live
  facts, set through `Books.facts`); `live/inplay.py` (the 09:20 ranking, `rules/inplay.json`, `data/inplay/<day>.json`,
  `data.inplay` on the alerts of those stocks, Live page card "In play today", `/api/inplay`); `Books.pick`
  `in_play` / `kinds` / `first_per_sym`; follower `pick.reentry` (the same option again after its own exit).
- **Bullets (paper accounts):** System · profit keeper (half of the best once 10 × costs), System · keeper 70% + stall
  (Mandeep's version, on trial though the 20 days were worse), In play · first move (the first momentum alert of each
  in-play stock, one a stock, 10 a day, profit keeper).
- No alert, Telegram message, main-account trade, existing account or Lab result changes; Lab regression identical.

## 3.26: trade budget (follower accounts), Model pick, premium locks, peak capture (3 Dec 2026, paper only, on trial)
- **Mandeep (3 Dec):** "past 10 sessions mein konsi trade max profit touch karke loss mein gayi", "peak pe book karte to
  kitna banta, 15K on 5L?", "kyu profit nahi ho rha?", then outside research (claude/profit_loss_research.md:
  SEBI FY25-26 and FY23 studies, Taiwan day traders, India retail options, Kaminski & Lo on stops, trailing-stop
  studies, intraday momentum, meta-labeling, 0DTE, Nifty variance premium) → "banao sab ek saath".
- **What our own data said first (20 recorded days, 30 Oct - 2 Dec, 1,696 closed paper trades):** gross −₹1.05L before
  costs, ₹1.79L costs, net −₹2.83L; 63% of trades were in profit after costs at some point, but the same option bought
  at a random time was too (60.9%): the alerts' timing adds little, the exits and the number of trades decide; 264
  losers had first been up ₹1,000+ (₹6.87L at their peaks → −₹4.82L); days with 100+ trades −₹3.70L, the rest +₹87K.
- **Checked before building, on the 1,117 different options the accounts bought (1 lot each, the exit of the first
  account that took it; all −₹1,87,928, green 6 of 20 days; picked after seeing these days, so the next weeks are the
  test):**
  - first 10 a day: **+₹44,578** (green 9 of 20); first 5 +₹19,861; first 20 +₹16,167
  - spread at entry ≤ 0.5% on stocks / 0.8% on indices: −₹45,460 (the left-out trades −₹1,42,467)
  - no new entries 11:00-12:30: −₹1,11,312 — but the Lab's 5 years show no midday effect for buying (weak)
  - not built: a round-trip cost % gate (no effect), "anti-chase" far from VWAP (the far-away trades did better:
    skipping them −₹2,12,764 to −₹2,43,280), breakeven-after-+10% (−₹2.82L on 10 days) and half-at-+10% (−₹2.84L)
- **Built, gun:** follower accounts (`live/books.py` `Books.followed` / `follow_why`, `live/paper.py`
  `PaperBook.after_open` + `clone_open`): every automatic buy of every account and of the main account is offered to
  them; each copies an option once a day, 1 lot, with the same exit as the trade it follows, after its own gates
  (`pick.day_cap`, `pick.max_spread_pct` / `max_spread_pct_index`, `pick.skip_window`); sales, split legs and your own
  trades are not followed. `pick.min_model_p` (meta-label). Premium locks on the trailing exit
  (`lab/exits.py` `LivePlan.premium_lock`: `protect.fast_lock`, `protect.prem_trail`, the option's expiry day passed
  as `exp_today`). Excursion book (`live/excursion.py`, `rules/excursion.json`): each closed trade's best sellable
  price from the recorded minutes, once a day after 15:35, cached per day, read-only.
- **Bullets (`rules/paper_books.json`, paper accounts on trial):** System · one per option (the yardstick), System ·
  first 10 a day, System · tight spread, System · no 11:00-12:30, System · budget (all three); Model pick (any alert
  the conviction model, `model_p`, rates 35%+; risk PASS; 10 a day); Trailing · situation (once the option is +20%,
  out if it gives back half its best gain, not on a trend day its way; an option expiring today keeps 60% of its best
  gain once +40% — on 20 days the first was about the same, the second worse on 35 trades: on trial, not proven).
- **Meta-labeling:** the conviction model already on every alert (`live/learn.py` Ranker, retrained each evening on the
  days before) ranked well on 15 past days: AUC 0.77 (0.60-0.85 every day); `model_p` 50%+ reached +20% first 62% of
  the time vs 15%. Paper money is not proven (35-50%: +₹69,365 on 47 trades; 50%+: −₹24,736 on 11). Results →
  Alert quality shows a 5th list "Model ≥ 35%" (`rules/alert_quality.json` `model_min_p`), shadow.
- **Option selling, 5 years in the Lab (both indices, 1 a day, real option prices and costs):** selling the ATM straddle
  or an iron fly loses on ordinary days in every window (flies −₹1,000+ a day: four legs of costs); only expiry days
  hold (sell call + put, 35% stop: 11:00-12:30 entries +₹126 / +₹6 / +₹120 a day in train / validation / holdout),
  which the seller engine (3.15) already trades. Nothing new built for selling.
- **Results → Trials scoreboard → Peak capture:** each account's share of its trades' best prices, losers that had been
  up ₹1,000+, and the system with one trade per option per day (what the accounts really trade, not 8 times over).
- No alert, Telegram message, main-account trade, existing account or Lab result changes; Lab regression identical.

## 3.25: with-the-Nifty gate (4th shadow list) and the opening drive (gap and go): tested, both weak, both in shadow (3 Dec 2026)
- **Mandeep (3 Dec, "banao"):** after "why did we miss 2 Dec": Nifty gapped down (25,893 → 25,801) and fell to 25,549 by
  10:51; Trend Rider's 9:30 puts were right but cut at 9:45 ("no move"), 8 accounts bought puts at 10:50 at the low, and
  58 call buys before 11:00 lost ₹1.17L against the falling market.
- **1. With-the-Nifty gate, tested on 19 days of graded alerts:** stock alerts against the Nifty (the Nifty on the other
  side of its VWAP and moving the other way on the day) −0.89% vs +1.02% with it (13 of 18 days); but INSIDE the quality
  list the gap shrinks (+0.82% vs +1.56%, worse on only 6 of 13 days): the quality score already avoids much of it.
  Built as a 4th shadow list "+ with the Nifty" (`quality.against_index`, `data.quality.send_gate`): Alert quality page
  and Trials scoreboard. A weak candidate.
- **2. Opening drive (gap and go), tested on ~5 years of 1-minute Nifty and Bank Nifty (2,418 index-days):** a 0.25%
  gap and a 0.3% move from the open the same way by 9:30 (6.7% of days): kept going until 11:00 on 55.8%, until 12:00 on
  58.9% (+6.8 bp), until the close on 54.6%; by year 47% (2023) to 60% (2024); one of many rules tried, so not
  significant. The first move alone is a coin flip; a gap being filled by 9:30 did worse (47%). 2 Dec qualified (gap
  −0.36%, −0.53% since the open at 9:30). Built: a read at the top of the Market read card from 9:30 to 12:00 with its
  record (`live/marketread.opening_drive`, `rules/opening_drive.json`), and `rules/strategy_files/opening_drive.json`
  (16 Lab rules: gap and go at 9:30 / 9:45 and gap fade, real option prices, std / chandelier / trail exits) to upload.
- Neither reaches "high probability": no alert, Telegram message, paper trade or Lab result changes.

## 3.24: a third shadow list: Quality + the right side of VWAP; the AutoTrend OI software tested and not built (3 Dec 2026)
- **Mandeep (3 Dec):** a video selling "AutoTrend" (intraday change in call vs put OI, PCR of that change: below 1 sell,
  above 1 or 1.5 buy, "use after 10:30", "most accurate near 2 pm", enter near VWAP) → "how effective, can we make the
  same?" → tested before building:
  - **Its OI signal, on 2 years of 1-minute option data (ATM ±10, Nifty + Bank Nifty, ~1,066 index-days):** right to
    the close 50-53% at 10:30, 11:00, 12:00, 13:00 and 14:00 (average −0.5 to +1.4 bp), the same as the day's move so
    far 78-89% of the time, and 48-49% right when it disagrees with it: it repeats what the price already did. Not built.
  - **"Enter near VWAP", on 19 days of graded alerts:** the opposite: alerts beyond VWAP in their direction did better
    than those near it (stocks +2.21% far beyond vs +0.59% near; option 60 minutes later), and VWAP distance added to
    the quality score lost walk-forward (+1.17% vs +1.36%, 4 of 14 days).
  - **What held:** inside the quality list, alerts on the WRONG side of VWAP (an up alert below it, a down alert above
    it) averaged −1.72% (39% up) against +1.55% for the rest, worse on 11 of 14 days.
- **Built (shadow):** `live/quality.py` `vwap_wrong` (bar in `rules/alert_quality.json` `vwap_wrong_side`: stocks
  −0.15%, indices −0.1% of price) and `data.quality.send_vwap`; Results → Alert quality shows a third list "Quality +
  VWAP side" next to Telegram's and the quality list, and the Trials scoreboard counts it. Picked after seeing those 14
  days, so the next weeks are its test; the Quality pick account takes the filter only if it wins (Mandeep's call).
- Results don't move: no alert, Telegram message, account or Lab result changed.

## 3.23: Market read: every direction read side by side (2 Dec 2026)
- **Mandeep (2 Dec, "go"):** plan step 5: the direction reads sit in separate panels and sometimes disagree.
- **`live/marketread.py` (reads only, no AI call):** for a symbol, Disha (rest of the day, with its never-seen-days
  record), the day type (a direction only on a called trend day, with its trend-day direction record), MindGame's
  buyer / seller lean on 1-5 min and on the bigger picture (15 min to 1 week), Trend Rider's indicator families up vs
  down, the market right now (regime) and the futures OI build-up: each says up / down / no view, how strongly, for what
  horizon, and its record ("not graded" where there is none). Then a count ("Mixed: 3 say up, 2 say down") and whether
  they fight. Stocks show the Nifty's Disha and day type, marked "(NIFTY)".
- **Where:** a "Market read" card on top of the chart's side panel (each read with its record) and a two-line summary
  for Nifty and Bank Nifty on the Live page (refreshed every 30 s).
- Information only: no alert, Telegram message, paper trade or Lab result changes.

## 3.22: decision score: tried, lost to the quality score alone; kept as a daily challenger (2 Dec 2026)
- **Mandeep (2 Dec, "go with flow"):** plan step 3: one number per alert from all the judges, with its reasons.
- **Gun (`live/decision.py`):** score = the alert quality score (3.19) + what each other judge has been worth on top of
  it: the risk check (PASS / BLOCK), the market at that moment (trend with / against the alert, range, quiet, opening,
  volatile; per alert type), the day-type call so far (per alert type), the Disha read (agrees / against, strongly or
  not). Worth = the average over DAYS of the leftover (option 60 minutes later minus the quality score), shrunk toward
  zero by 5 days (alerts of one day move together), two rounds of backfitting so two judges saying the same thing count
  once. Bullets: `rules/decision.json`.
- **Champion vs challenger, before release (walk-forward, 12 days 12 Nov to 2 Dec, each day scored only from the days
  before it, the same number of alerts each day as the quality bar picks):** decision score's top alerts **+1.02%**, the
  quality score's **+1.40%**; better on 3 of 12 days. **It lost**, so nothing uses it: no alert, Telegram message or paper
  trade. (A first version that counted alerts instead of days lost too: +1.12% vs +1.40%.)
- What the judges were worth on top of the quality score (all days): risk PASS +0.57% / BLOCK −0.15%; the market trending
  WITH the alert −2.07%, against it +0.94%, quiet range +1.56%, volatile −2.43%; day type range −0.83% (12 days); Disha
  only 3 live days (agrees +1.05%). Chasing a running trend is the costliest.
- **Kept as a challenger:** after 15:50 every market day it is re-checked the same way (`data/decision_check.json`,
  Trials scoreboard, Alert quality page "Does adding the other judges help?"), so it can win once Disha and the day
  type have more live days. It replaces the quality score only if it wins there, on Mandeep's say-so.
- Results don't move: no alert, account, rule or Lab result changed.

## 3.21: Trials scoreboard; market minutes without prices; AI rests after the plan's limit (2 Dec 2026)
- **Mandeep (2 Dec):** "kya tangled hain or kaise system zada effective strong or clear kiya jaa sakta hai" → plan steps 1
  (one scoreboard for every trial) and 6 (the base) first: "okay go with it".
- **Results → Trials scoreboard (`live/scoreboard.py`, read-only, decides nothing):** every paper account against the main
  account on the same days (the 3.05 scorecard: win = ahead and making money, lose = behind and losing, mixed = one of
  the two, learning until 20 market days with the expected verdict day, idle = no trade for 7+ market days, off =
  switched off by 3.05), the judges and models on days they never saw (day type, Disha at 10:15 / 10:45 / 11:15, Day
  Router Lab, strict test, situation picker, alert quality vs Telegram) and the shadow signals by their graded record.
  Paper trades skipped today for lack of free money show per account.
- **The base:** market minutes with the scanner running but no price from the feed for over a minute (internet or feed
  down) are saved per day (`live/health.py`, `health:silent:<day>`) and shown for the last 5 market days next to the
  minutes the app wasn't running; days with 15+ minutes are marked (stops and targets were not checked on real prices).
- **AI:** when Claude Code says the plan's usage limit is reached, the app's automatic AI notes rest for an hour
  instead of trying again each time (questions you ask still try). Today's calls against the app's own daily allowance
  show on the scoreboard.
- Results don't move: no account, rule, exit, alert or Lab result changed.

## 3.20: the chart shows the session that just ended after an evening restart (2 Dec 2026)
- **Mandeep (2 Dec, 20:40):** "why it is not showing the chart of 2nd dec" (after restarting for 3.19 at night). With the
  scanner off the chart reads the saved 1-minute history, which gets a day from Upstox only the next day; the day's bars
  lived in the stopped app's memory.
- **At the close** (`_end_of_day`) the app saves every symbol's 1-minute bars from the live feed to
  `data/history/live_last.parquet` (one file, replaced daily). The official history is not touched.
- **Chart off-line** (`ChartData.offline_rows`): when the history's last day is older than the session that just ended, it
  adds that session from those saved bars, else from the day's recording (`data/recordings/upstox_<day>_metrics.parquet`,
  one price a minute, so 1-minute candles are rough; 5-minute and bigger look right). The chart's "Last session" pill
  says which. Once the history has the day, they step aside.
- The alert quality score is learned after hours too (it was learned at the first alert only).

## 3.19: alert quality score; Telegram's list vs the quality list in shadow; "Quality pick" paper account (2 Dec 2026, on trial)
- **Mandeep (2 Dec):** after "alerts ki quality kaisi hai?" (strength 3+ alerts, the ones Telegram sends, did no better
  than the rest: their option was up 60 minutes later on 48%): build the data-based quality score and tie the alerts and
  a paper account to it ("2nd point chhod ke baaki sab banao": no daily Telegram limit).
- **Gun (`live/quality.py`):** every alert's score q = how alerts of its type, on an index or a stock, at its time of
  day did before: their own option 60 minutes later (outcomes table, each clipped at ±40%), learned once a day in the
  background from the days before today only (read-only on live.db). Each level leans on the level above it without its
  own alerts (all → type → type + index / stock → + time of day), so a lucky handful can't top the list. Saved with every
  alert (`data.quality`: q, n, up %, take, send). Not in sim / replay.
- **Bullets (`rules/alert_quality.json`):** clip 40, shrink 40, time buckets 9:15-10 / 10-12 / 12-2 / 2-3:30, bar q ≥ 2%
  with 100+ graded alerts of the type.
- **Shadow:** Telegram is unchanged (strength 3+). Results → **Alert quality** compares, day by day, Telegram's list
  with the list the quality rule would send, each graded by its option 60 minutes later, and shows the scores by type.
- **Paper account "Quality pick"** (`rules/paper_books.json`): alerts at or above the bar, risk check PASS, the trailing
  exit (the only exit that made money on the paper record since 11 Nov). Paper only, compared with Main and Trailing.
- **Checked before release (walk-forward, 12 days 12 Nov to 2 Dec, each day scored only from the days before it, before
  spread and charges):** strength 3+ −0.50% average, 43% up, 117 a day; q ≥ 1: +0.58%, 49% up, 620 a day; **q ≥ 2: +1.46%,
  50% up, 330 a day, better than strength 3+ on all 12 days**. The bar of 2 was picked after seeing these days: the
  shadow weeks are the real test. +1.46% on the option in an hour is about one spread: it ranks alerts, it is not yet
  an edge after costs.
- Results don't move: no existing alert, Telegram rule, account, exit or Lab rule changed.

## 3.18: the "Digitel Indicator" folder: range filter, SSL Hybrid, momentum burst, liquidity sweeps (2 Dec 2026, on trial)
- **Mandeep (2 Dec):** "is folder ko achhe se dekho or jo bhi unique indicators hain humein unko app mein dalna hai ...
  jo chahiye sab banao". The folder: 60 TradingView (Pine) scripts and 5 videos. Read as text only; nothing in it is run.
- **Gun vs bullet:** about 48 of the 60 add nothing new: EMA crosses, Supertrend, engulfing / hammer, Stoch RSI, MACD,
  and ~14 "velocity / quantum / kinetic / elite algo" scripts built on one template (their on-chart "win %" counts the
  next candle's colour, not a trade). The SMC set (order blocks, FVG, BOS / CHoCH, sweeps) has been in the app since
  2.44 (`live/smc.py`) and lost in the 5-year Lab then. Volume profile / liquidity heatmap / delta zones need volume
  the Lab's index bars don't have (the live footprint has it). Two scripts use look-ahead and repaint. The file named
  "Twin Range Filter" is a MACD + RSI cross; the real range filter is built here instead.
- **Gun (`lab/tfacts.py`, same code in the Lab and live, multi-day, no look-ahead; `rules/tf_facts.json`):**
  `ind_rf` twin range filter → `rf_dir`, `rf_x`, `rf_atr`, `rf_flat` (candles the line hasn't moved: chop) on 5-min,
  `rf_dir` / `rf_x` on 15-min; `ind_ssl` SSL Hybrid (HMA 60 baseline + 0.2-ATR channel, SSL 60 trend, SSL 15 exit)
  → `ssl_base`, `ssl_ch`, `ssl_dir`, `ssl_x` (+ `ssl_dir_15m`); `ind_vel` momentum burst (one fact for the velocity
  family) → `vel_burst`; `ind_lsw` liquidity sweep sequence (sweep of the last swing, next candle confirms; 2nd deeper
  sweep continues the count; 60-candle "major") → `lsw`, `lsw_seq`, `lsw_major`.
- **Bullets: `rules/strategy_files/digitel_indicators.json`** (18 strategies, 52 Lab rules with std / chandelier /
  indicator-flip exits; Nifty and Bank Nifty). Upload it on Strategy Lab → Strategy files: it runs in the 1-year and
  5-year Lab and on the test bench only, never live paper or alerts by itself.
- **First read (before the Lab's option-price test), ~2 years of 5-min Nifty / Bank Nifty, index move in the 30 min
  after each signal, first 60% of days vs the last 40%:** every signal is a coin flip (45-50% right, average −1.4 to
  +4.3 bp against a typical 11-13 bp 30-minute move); none is right on both halves. The range filter's flat stretches
  (44% of candles) are followed by ~11-14% smaller moves: a mild chop gauge, tested as a filter in the file
  ("Day high/low break, range filter moving"). The SSL channel says nothing about chop.
- Results don't move: no existing fact, rule or exit changed (the Lab rebuilds its bar table once for the new facts).

## 3.17: footprint "Current market": an index from all its stocks, by weight (1 Dec 2026, testing)
- **Mandeep (1 Dec):** "current market ka volume foot print banana hai jo stocks us index mein hain unki volume or
  weightage calculate ... futures ka jo bana hua hai usko bhi rakhna hai ... button dedo current market aur futures ke
  liye, jo selected hoga vo footprint dikhega".
- **Built:** the footprint panel of an index has two buttons, **Current market** and **Futures** (the 3.12 futures
  footprint, unchanged). Current market: every trade of every one of the index's stocks (lab/idxflow.py members and
  weights, `rules/index_members.json`, dated) adds its traded value in rupees x the stock's weight in the index, as
  bought or sold (the same classification as the footprint), at the index's own price at that moment. Numbers are in
  rupees (weighted); delta, POC, value area and imbalances as before. Saved and restored with the day's footprint.
- **Indexes:** Nifty 50 (all 50 stocks) and Bank Nifty (all 14) now. Fin Nifty, Midcap Select, Nifty Next 50 and
  Sensex get it the moment their stocks and weights are added to `rules/index_members.json` (a data change, no code):
  NSE's official constituent lists are free, their weights still need a source.
- Display only: nothing scores, sizes or trades on it yet; the start-up log shows how much of each index's weight is live.

## 3.16: Day Router, direction read and its data sources (30 Nov 2026, paper only, on trial)
- **Mandeep (29 Nov):** "day type kaisa bhi ho put ya call buy ya sell ... minimum 3% ... 3% ke liye system strict nahi
  karna hai ki trade hi na le darr ki wajah se balki smart banana hai or 3% is not the max cap" and "apne hisab se best to
  best karo isme (data sources). or sab banao".
- **The ceiling first (`tools/router_study.py`, 1-year Lab, 1,005 index days):** even knowing the day type perfectly at
  10:15 and calling the rest of the day's direction 100% right, today's plays make about 2.4% a day on 5 lakh (Nifty, ~18
  lots of buys); 60% right: 0.13%; 50% (a coin flip): -0.45%. The morning's own move is right 49.4% / 50.9%.
- **New data sources (`lab/disha_facts.py`, gun; switched on / off in `rules/disha.json` "sources"):** NSE participant-wise
  OI (FII / client / pro index-futures longs, FII options positioning; free nsearchives, 1,457 days from Jan 2021), the
  F&O bhavcopy (put / call OI ratio near the price and overall, its change, futures premium and OI change, max-pain
  distance; plus a nightly top-up), global closes from Yahoo (S&P 500, Nasdaq, Nikkei, Hang Seng, USD/INR, Brent, dollar
  index, US VIX, US 10-year), and the index's own stocks (3.11). A daily number is used only for later days and only if
  at most 6 days old. Each source loads on its own (a broken one is skipped and reported). System page: "disha_sources".
- **Direction read (`lab/disha.py`):** at 10:15 / 10:45 / 11:15, will the index close above where it is now? Six source
  sets x two models, walked forward by month; the best log-loss skill is the live one. **5-year Lab, 1,395-1,397 unseen
  days:** 10:15 best 51.9% right (usual 50.8%), skill below the base rate; 10:45 54.9% with the index's stocks (usual
  49.9%); 11:15 54.1% with global markets. All sources together at 10:45: the 30% most confident calls 55-58% right and
  +77 / +153 a lot (logit / trees), but not steady across both halves for every model: **on trial**, not trusted
  (trust needs 54% / 56% confident, both halves, 200+ days, then 20 live days).
- **Day Router (`live/router.py`, gun; plays in `rules/router.json`):** one play per index per day at 10:15 / 10:45 /
  11:15: Nifty's expiry-day straddle sell (no trend read), a call / put buy on a confident direction read (1 lot while the
  read is on trial), and at 11:15 with nothing better a 1-lot buy on the read, so every day trades on paper and is graded.
  The quiet-day sell is off (it lost on unseen days; kept as the challenger variant). Paper accounts **Day Router** and
  **Day Router · sells only** (the Lab's champion). Alerts below Focus, no Telegram, no real order.
- **Router Lab (`lab/router_lab.py`, nightly; 5-year Lab, 721 unseen days Dec 2023 - Nov 2026, on 5 lakh):**
  Day Router as it trades +67 a day (0.013%), 45% green days, max drawdown -84,238; the same plays with buys at 30% of
  capital -1,959 a day (max drawdown -25 lakh); sells only +300 a day (0.06%), 72% of months green, max drawdown -19,332;
  buys only -255 a day. Plays: expiry-day sell +1,044 a lot (103 days, 79% won); direction buys -243 a lot (812); the 11:15
  small buy +62 a lot (472). **3% a day is not reachable with any play we have; the panel shows that gap honestly.**
- **On the Strategy board:** a Day Router panel (today's reads, each router account against the 3% line, the Router Lab's
  variants, the direction read per checkpoint, the sources); Run now fetches the sources and re-learns.
- Nothing else changes: the main account, the Seller accounts and every existing rule are as they were.

## 3.15: seller engine: the Nifty expiry-day straddle sell, on paper (30 Nov 2026)
- **Mandeep (29 Nov):** "tum apni taraf se system ki profitability par kyu kaam nahi kar rhe ... think like a best of world
  trader" -> "okay go" (research first; the seller on paper only, never a real order).
- **Where the money is (our own data):** the live Trailing account made +1,18,051 in 10 days, but +1.33 lakh of it on two
  days (12 and 19 Nov); the main account lost -1.52 lakh in 17 days; every candle buy trial lost. All 100 live rules of the
  1-year Strategy Lab and all 52 of the 5-year Lab sell the ATM straddle (near-copies of a few ideas; 34 of the 52 are
  "expiry day"). SEBI's FY25-26 study: 87.7% of individual F&O traders lost, about 97% of them mainly option buyers.
- **The research (`tools/seller_study.py`, the Lab's own 1-minute option simulation with every cost, per lot):**
  - Selling the straddle on Nifty's expiry day is positive in every period at every entry 10:00-11:15 and every stop
    (53 of 54 settings); 10:15 with a 50% stop on each leg: train +647 a trade (181 days), validation +924 (55), holdout
    +617 (56); 292 days +2,02,463, 76% won, worst day -7,244, max drawdown -18,311, every year positive; +1,29,334 even
    with 2% extra slippage in and out. Selling on any other day lost in every period.
  - Buying the morning's way with the trailing exit lost on unseen days at 10:15-12:15, even when the day-type read called
    a trend day. The first-half-hour -> last-half-hour momentum of the research papers does not hold on Nifty / Bank Nifty.
  - With the 10:15 day-type read, skipping the expiry days it called likely trend: +1,07,535 vs +93,685, max drawdown
    -9,666 vs -15,004, better in both halves (unseen days Dec 2023 - Nov 2026).
  - An Indian study says the option sellers' premium is mainly a reward for overnight risk; the intraday edge here comes
    from expiry-day decay, so it has to prove itself on live paper days before anything else.
- **Built (paper only):** `live/seller.py` (gun): on the closed 10:15 bar of an expiry day the ATM straddle of today's
  expiry, the 10:15 day-type read, an alert below Focus (not on Telegram); `Books.offer_seller` sells both legs, 1 lot, 50%
  stop each, out 15:15. Two accounts: **Seller · expiry day** and **Seller · expiry day · day type** (skips p(trend)
  45%+). Bank Nifty: signal recorded only. Bullets in `rules/seller.json`; margin in paper: 9% of the index a leg (about
  3 lakh for the straddle, close to the real expiry-day margin with SEBI's extra 2% on expiry-day shorts).
- Nothing else changes: the main account never sells, the range-day sell stays as it was (no paper).

## 3.14: the 11:00 check: has today's low (or high) already been made? (30 Nov 2026, information only)
- **Mandeep (29 Nov):** a reel ("11:00 baje hi Sharma ji ko pata chal jata hai aaj Nifty ka low ban chuka hai ya nahi")
  and an ML candle-pattern video, then "jo unique value add karrha hai vo banao".
- **Tested first (our 1-minute history, Jan 2022 - Nov 2026, 1,208 days):** at 11:00, Nifty +0.5% or more from the
  open: the day's low was already in on 85.3% of 109 days (all days 47.9%; the reel said 82% / 45%); -0.5% or less: the
  high on 80.4% of 143 (reel 85%); Bank Nifty 85.3% / 79.2%. Both halves of the years agree (Nifty 88.0% / 83.1%). But
  the close was above the 11:00 price on only 54.8-56.9% of the up days, and the reel's trade (in at 11:00, stop under
  the morning's low, out 15:15) made +0.078R (Nifty up days) to -0.052R (Bank Nifty down days) with losing years, before
  option costs. On our graded live alerts (12 days) the ones against the morning move after 11:00 averaged -0.030R vs
  +0.037R with it, worse on 7 of 12 days only. So it is a read of where today's extreme probably is (a stop beyond it;
  a target beyond it is unlikely), not which way the price goes: built as information, nothing trades on it.
- **Gun (`lab/extremes.py`):** the odds from `data/history/<index>/minutes.parquet` at 10:00, 11:00 and 12:00 for moves
  of 0.3 / 0.5 / 0.7 / 1% either way (and quiet mornings): low already in, high already in, close beyond the checkpoint
  price, the with-the-move trade in R; both halves of the days kept apart. Saved to `data/lab/extremes.json`, rebuilt
  with the nightly Lab (job "extremes") and once at start-up when missing (a few seconds).
- **Bullets (`rules/extremes.json`):** indexes, checkpoints, thresholds, minimum days (30), the alert threshold.
- **Live:** the index card line "🕚 11:00 check +0.54%: today's low 24,099 already in on 85.3% of such days (109
  days)" and a panel on the index page (move, morning low / high, the odds, both halves, close beyond). Quiet mornings
  show on the page only.
- **Recorded with every directional alert (`data.morning`, weight 0):** the move at the last checkpoint vs 0.55 x the
  day's priced move (ATM IV / sqrt(252); 0.5% for Nifty at IV ~14): with the morning move, against it, or quiet; on index
  alerts also the read (a "🕚 low 24,099 likely in (85%)" chip). No score, Focus, risk check, paper or Pro rule reads it;
  the claims study grades it later.
- **Video 2 (ML on candle shapes):** nothing new to build: pattern detection, the candle shape labeller, pattern learning
  with train / validation / holdout and every cost (2.93) and the live test bench already do what the video describes;
  on 533 Lab days the learner's top 10% of 296,973 candle patterns still lost 2.0% of the premium after costs on unseen
  days (all of them -6.4%), which is the video's own point: recognition is not prediction, prediction is not profit.

## 3.13.1: two reels tested on our own data first; nothing beat the current system, nothing changed (29 Nov 2026)
- **Mandeep (29 Nov):** "check karo is se humara system aur better ban sakta hai ?" … "jo beneficial hai vo banao".
  Input 1: an order-flow process (volume profile VAH / VAL / POC and nodes, footprint, stacked imbalance, absorption,
  exhaustion, delta). Input 2: "Sharma ji": ATM call + put 4 days before expiry x 1.5 = the week's range, closed inside
  253 of 316 expiries, a target outside it is reached 1 in 10.
- **Gun / bullet split:** the gun pieces were already there (footprint 3.12, alert evidence, ATM straddle and IV, the
  Expiry desk). The claims are bullets, so each was tested before anything was built. Read-only study:
  `python3 tools/claims_1129.py <data_dir> [straddle daily band cap vp flow evidence score condor]` (numbers in its
  header, reproduced on the Mac's data).
- **Right but no edge:** the straddle x 1.5 range held at expiry 78-81% (claim 80%), yet the price left it during the
  week 33-42% of the time; the market prices it (1.5 x straddle is about 1.2 sigma).
- **Tested and failed (kept on record, not built):**
  - The reel's static band as a filter on our alerts: far targets did no worse (index: better). A cap on the target at
    the priced move for the trade's time: lower average R at every cap (1x +0.100 vs +0.108 now, 67,176 trades).
  - Iron condor at k x the straddle in the Expiry desk's walk-forward: Bank Nifty +47K (t 0.63), Nifty -16K, both
    below the existing condor; the reel's 4-day trade lost on both indices over 12 years despite an 80% win rate.
  - Volume profile (59 stocks, 5 years): 80% rule 55.5%; VAH / VAL / POC held no more often than a random level;
    low-volume nodes did not move faster.
  - Footprint signals on our recorded minutes (13 days): absorption, exhaustion, divergence and delta all within a
    few points of the same moments without the signal.
  - The score without its order-flow fact: the same money in the top 30% (+0.097 vs +0.099 R): no challenger.
- **Still open:** stacked imbalance needs per-price buyer / seller volume, which the footprint (3.12) saves from the next
  restart: it can only be graded forward.
- App code, settings, alerts, paper trading and Lab results are unchanged (full tests, Lab regression identical).

## 3.13: speed guard, and the slow parts found on 27 Nov made faster (30 Nov 2026)
- **Mandeep (29 Nov):** "kahi bhi kuch slow na chale live mein. na live elements na hi scaner, chart or na hi paper
  trade stock ya index sab fast as a strong setup needs".
- **What 27 Nov's log showed (real day):** the 5-minute scan at 09:30 took 92.6 s and Trend Rider's paper trades came
  in from 09:30:06 to 09:31:33 (COALINDIA 62 s after the bar closed); the 09:35 scan about 60 s; raising the scan's
  alerts held the analysis loop 2-10 s at most 5-minute bars (09:50: 9.8 s). In a replay of the same day the same scan
  took 2-6 s: live, several threads want the one Python core at once (the open is the busiest minute).
- **Measured in the replay (27 Nov, scan in its own thread as live, the app's own sampler at 09:30 / 09:35):** raising
  alerts 33 s over the day, 53% of it the multiverse verdict (11 ms an alert), 20% the trial alerts (Trend Rider, Pro);
  in the busiest minutes: Fortune's next-candle backtests 16-38% of a core, the paper watcher re-reading every
  account's trades from the database every 0.25 s 13-17%, Pro v2's "main account PASS" check 12% of the analysis
  thread (it read all 51,671 alerts each time: no index).
- **Made faster, every result the same (tests prove it):**
  - `alerts(source, sym, ts)` index: Pro v2's check reads a few rows, not the whole table.
  - Paper rows: a price-only update (peak, plan, last) patches the cached rows instead of throwing them away, so the
    0.25 s watcher stops re-reading every account; a status change still reads again.
  - Fortune's backtest works out each test day's pool and its scaling once, not once per moment (the same numbers,
    checked against 3.12's code).
- **Speed guard (`live/speedguard.py`, budgets in `rules/speed.json`):** while the market is open, every 30 s: prices
  reaching the app (1.5 s), each batch of prices processed (50 ms), paper exit checks (100 ms), analysis pass (95% within
  1.5 s), 5-minute scan (5 s), bar close to the last alert / paper trade (8 s), raising the scan's alerts (2 s), page
  refresh (0.5 s), screens (1.5 s), index volume (150 ms), footprint save (10 s). Three slow checks in a row = a warning
  on System & logins and Telegram (at most every 30 min a part, with a message when quick again); the day's numbers in
  `data/speed/<day>.json` and one line in the evening summary. It only measures.
- **New timings:** each part of raising an alert (`status.alert_drain`), each part of the 5-minute scan
  (`status.scan_parts`), bar close to the last paper trade (`status.bar_to_trade`), the slowest batch of prices.
  System & logins → Speed budgets shows them.

## 3.12: footprint chart on the chart page (29 Nov 2026, testing)
- **Mandeep (28-29 Nov):** a LuxAlgo footprint screenshot, "like this"; "fortune chart ke pehle or main chart ke baad
  banao chart page par".
- **3.12.1 (Mandeep: "lux algo wala mein toh dono side tha"):** two sides, as TradingView's and LuxAlgo's footprints:
  sold volume on the left of each candle (red), bought on the right (green), darker = more; ▼ / ▲ mark imbalances; price
  axis with the row's decimals.
- **What it shows (Chart page, between the main chart and the Fortune chart):** inside every candle (1, 3, 5 or 15
  minutes), "sold x bought" at each price row; the box is the POC (the most traded row); a bold number is a diagonal
  imbalance (3x the other side one row away); a coloured bar on the left of a candle marks 3+ stacked imbalances; the
  band on the right is the value area (70% of the candle's volume); under each candle its delta (bought - sold), time
  and volume. Row size Auto (about 12 rows a candle, from `row_steps`) or chosen; rows merge to fit the screen; older
  candles with the arrows; earlier saved days from the day list.
- **Gun (`live/footprint.py`):** each feed update that traded is already classified buyer / seller
  (`live/state.py`); it is now also added to the footprint book by minute and price, with the minute's open / high /
  low / close. A stock's own trades; an index's near-month futures (an index has no trades; the chart says so).
  Saved every 10 minutes and at the close to `data/footprint/<day>.npz` (real market only; a sim / replay keeps its
  trades in memory), restored after a restart in the day, 20 days kept. Numbers are the app's own classification of
  Upstox's updates: close to, not equal to, the exchange's tick-by-tick data. History starts the day 3.12 runs.
- **Bullets (`rules/footprint.json`):** timeframes, rows per candle, row steps, imbalance ratio and minimum share,
  stacked count, value area, candles shown, save interval, days kept.
- **API:** `GET /api/live/footprint/{sym}?tf=5&row=&day=`. Display only: nothing trades on it.
- **Fix of 3.11:** the feed keeps only 30 minutes of buyer / seller flow per stock, so the index's "buyers' share today"
  was really the last 30 minutes. `lab/idxflow.Live` now keeps the day's flow minute by minute (from when the app
  started).
- System & logins: "Footprint chart ..." and "Footprint recording each trade by price".

## 3.11: index volume, breadth and buyer / seller flow from the index's own stocks (28 Nov 2026, on trial)
- **Mandeep (28 Nov):** "agar humein index ka volume nahi milta toh kyu na index me stocks hain unke volume se hum
  index ka volume banaye or is se setup shayad aur achha ho jaye".
- **Gun (`lab/idxflow.py`, the same code live and in the Lab):** from the member stocks' bars, for every 5-minute bar:
  rupees traded (the index's "volume"), that volume vs the usual for the same time of day (previous 20 days, each stock
  weighed by its index weight, one stock capped at 10x), weighted breadth vs yesterday's close and vs today's open,
  rupee volume of rising minus falling bars, stocks up, and the weight that has a price (a fact is unknown below half).
  Live it also adds the buyer / seller split of the stocks' trades (the app's trade classifier, in rupees).
- **Bullet (`rules/index_members.json`, dated):** Nifty 50 (stockmojo, 23 Nov 2026) and Bank Nifty: 12 banks before the
  rejig, 14 from 31 Dec 2025 (Yes Bank, Union Bank added), weights after the last tranche (NSE factsheet, 30 Oct 2026).
  Old entries keep their old values. Where a stock joined or left earlier without an entry, the past uses today's list
  (a small bias, written in every study). The heavyweights file (`rules/heavyweights.json`) is unchanged.
- **Data:** the 5-year download fetches the member stocks' 5-minute bars first (Dhan `/charts/intraday`, 90-day windows,
  5 years, through `lab/dhan.py`: the shared speed limit and daily count). About 1,400 calls once, then one a stock a
  day; resumable; the last saved day is fetched again; never in market hours (the job already pauses). Only in the full
  download, not in a download of chosen stocks. Files: `data/lab5y/members/<stock>.parquet`, `manifest.json`.
- **Checked on the recording of 27 Nov:** all 50 Nifty and 14 Bank Nifty stocks were in it; Nifty's stocks traded
  Rs29,786 crore that day; weighted breadth since the open moved with the index (correlation 0.96 Nifty, 0.93 Bank
  Nifty over the day's 5-minute bars).
- **Live (information only):** every 30 seconds for Nifty and Bank Nifty (`LiveEngine._ixflow_tick`), on the index
  cards ("Stocks' volume ... x usual so far, N of 50 stocks up, buyers N% today"), a panel on the index's page, kept with
  each index alert (`data.ixflow`). The usual level is read from the member files in the background once a day; until
  then (or before the first download) the rest shows without it.
- **Chart:** an index's volume bars are now its stocks' rupee volume (crore a bar): today from the feed, earlier days from
  the member files (5-minute and longer charts). The chart's VWAP for an index is unchanged (each bar counts equally) and
  the server's VWAP lines are unchanged too (the volume is only drawn).
- **Study (`lab/idxflow_study.py`, nightly on the 5-year Lab after the day-type forecaster, or Strategy Lab → "Index
  volume from its stocks" → Run now), shadow only:** (1) the day-type forecaster at 09:45 and every 3.10 checkpoint,
  walk-forward by month, its own facts vs its own facts + the stocks' volume so far, breadth and up / down volume, same
  days and models; (2) opening-range breakouts on the index with busy vs thin stock volume and with vs against breadth
  and flow; (3) Aseem 2.4 (RSI + Volume Oscillator 5,10), untestable before for lack of index volume. Index moves in %,
  no option prices or costs. Nothing joins the Lab bar table (FEATURES), a rule, an alert or a paper trade until it
  wins on days it never saw and Mandeep says so.
- System & logins: "Index volume, breadth and flow from its member stocks" and "Index members' 5-minute history on disk".

## 3.10: the day type read during the morning; "Trailing · protect" and "Trailing · day type" (26 Nov 2026, on trial)
- **Mandeep (26 Nov):** "trailing ke liye kya aisa best karein jo bade profitable traders karte hain ki profit mein aakar
  loss na le" ... "different day type par kaisa kaam karega" ... "ye sab solve karo".
- **Why the morning call said "range" every day:** the 09:45 forecaster calls the most likely class, and at 09:45 a
  trend day never is: on 501 unseen days (1-year Lab) its trend calls were right 37% of the time (all days 30%) and it
  caught none of the 150 trend days. The live record agreed: "range" on all 9 days 11-25 Nov, including the trend days
  19 and 23 Nov. Kept as it is (add, don't replace).
- **The read again at 10:15, 10:45, 11:15, 11:45 and 12:15 (`lab/daytype.py` checkpoints, `rules/daytype.json`):** the
  same model and facts at later bars, walk-forward by month. On days it never saw, with p(trend) >= 0.45:

  | Read at | Right when it calls a trend day (1y / 5y Lab) | Trend days caught (1y) | Move so far = the day's direction |
  |---|---|---|---|
  | 09:45 (old) | 38% / 50% | 8% | 83% |
  | 10:15 | 56% / 54% | 33% | 89% |
  | 10:45 | 60% / 60% | 41% | 91% |
  | 11:15 | 62% / 63% | 49% | 92% |
  | 11:45 | 65% / 66% | 55% | 96% |
  | 12:15 | 67% / 69% | 65% | 96% |

  (all days: 30% trend days in the 1-year Lab, 32% in the 5-year Lab's 1,395 unseen days). Each checkpoint keeps the
  p(trend) that was right at least 55% of the time on unseen days and caught the most (`trend_call`); no such level =
  no call at that time. Learnt each night with the 09:45 model, and once at start-up when the model file has no
  checkpoints yet (`LiveEngine.daytype_first`). Live: one read per index per checkpoint, saved and graded at the close
  (`data/daytype_live.json`, "at"), shown on the board ("Day type as the morning unfolds") with its own live record.
  A sim / replay keeps its reads to itself.
- **Trailing: where the profit goes (74 real trades, 11-25 Nov, minute prices):** winners kept 82% of their best open
  profit; of 47 losers only 12 had been +1R (-Rs10.4K). The giveback is big trades open at the day's peak (Rs92.6K)
  more than trades after it (Rs10.9K): 23 Nov BANKNIFTY PE 09:31, 3 lots, +Rs26.3K at 09:35 -> -Rs13.8K (premium 292 ->
  671 -> back; stop 1.3% wide). Fills at the open were fine (0.6% over the next minute's mid, as later in the day); the
  only rule that fixed 23 Nov was a fit to that one trade, so nothing was built for the opening minutes.
- **Rules tested on the same trades (total / green days of 9 / worst day):** actual +Rs1,20,338 / 4 / -Rs9.8K;
  **lock +0.5R once +1.5R and stop at most 0.8% of the price +Rs1,23,713 / 5 / -Rs8.8K** (the app's own LivePlan code
  replayed minute by minute; without protect it gives the actual +Rs1,20,338 exactly); breakeven after +1R
  +Rs1,13,462; book half at +1R +Rs96,838; premium "no loss after +20%" +Rs87,054; keep 75% of a trade's best after
  +Rs5K +Rs66,975; day locks +Rs48K to +Rs91K. By day type: trend days unchanged (+Rs82.8K), range days -Rs15.1K ->
  -Rs11.2K, 12 Nov -Rs1.8K, 17 Nov turns green.
- **New challengers (mirror the main account's trades, `rules/paper_books.json`, never retired automatically):**
  - **Trailing · protect** (`trail_protect`): the chand exit + `protect` {lock_at_r 1.5, lock_keep_r 0.5, max_stop_pct 0.8}.
  - **Trailing · day type** (`trail_daytype`): the same, but no lock while today's read calls a trend day the trade's
    way, and once a trend day is called, alerts against it are not taken (`skip_against_trend_day`). Nifty's read for
    stocks and the other indices, Bank Nifty's for Bank Nifty. Not testable on the 9 recorded days (no reads then).
  - Gun: `LivePlan` takes an optional `protect` (off = byte-for-byte the old plan); the Paper page says it in words.
- **Checks:** full tests 739 passed (new `tests/test_daytype_310.py`: 10); Lab regression **3763 of 3763** identical (lab/exits.py
  changed); board, Paper and System pages opened headless at desktop and phone width: no console errors, no sideways
  scroll; System & logins lists `daytype_reads`.

## 3.09: the base exit of every paper trade comes from the chart, not a % of the premium (25 Nov 2026)
- **Mandeep (25 Nov):** "bhot saare trades time limit par band hote hai ... stoploss capital percentage nahi scalping ke
  hisab se chart, price, or baaki jo bhi valuable factors hain uske hisab se banao. ye test mein nahi by default sab
  trades ke liye apply karo ... ye hi ab base rahega. har paper trade ke liye."
- **Champion vs challenger, on the same trades (11-25 Nov, real entries, recorded minute prices of the index / stock and
  the option bid):**

  | Trades | premium exit (+30% / -20% / 60 min, or the account's own) | Chandelier on the chart (new base) |
  |---|---|---|
  | Main, 81 | -Rs13,669 | **+Rs61,028** |
  | Index slot, 37 | -Rs25,010 | **+Rs34,191** |
  | Ghanshyam, 25 | +Rs1,039 | **+Rs14,655** |
  | Main · no locks, 25 Nov only, 79 | -Rs41,871 | -Rs56,761 (a bad day for stock alerts either way) |
  | **All** | **-Rs79,511** | **+Rs53,113** |

  Of six chart exits it was the most consistent. A swing stop with breakeven at the next resistance did best on Main
  (+Rs1,04,707) but worse elsewhere (+Rs42.1K in all); ATR 1:3 with breakeven lost on all four (-Rs160.2K); the no-move rule
  and the 10 EMA / 5-minute-bar runners hurt on alert trades.
- **What changed (bullet `rules/paper_exit.json`, valid from 26 Nov; gun: `PaperBook.try_open`, `LiveEngine.trade_plan`):**
  - Every automatic paper trade of the main account and of every account that had a premium % exit (Index slot, Main ·
    no locks, Best only, 3% a day, Ghanshyam, Multiverse pick, Strategy Lab picks, Strict ...) exits on the chart of the
    index or stock: stop 1.5 x its 5-minute ATR, then a stop 2.5 ATR behind the best price, no fixed % target, no
    60-minute limit, out by 15:15; the option -40% is only an emergency stop. A Strategy Lab rule's own % exit list or a
    multiverse pick's exit becomes this exit too (the pick still chooses the trade and the strike).
  - No chart stop yet, no automatic trade ("no chart stop yet" in the skip reasons).
  - 09:15-09:30: before three 5-minute bars exist the ATR comes from the 1-minute bars so far (x sqrt 5), so the first
    trades also get a chart stop (`early_atr_from_1min`). The per-style shadow grading (plan_outcomes) now also has
    these early alerts.
  - Accounts with their own chart exit keep it: Trend Rider, Pro, Pro v2, Trailing (whose exit this is, since 11 Nov:
    +Rs1,20,338 live). From 26 Nov Trailing and Main exit the same way; Trailing keeps its own record.
  - **Half book · half trail:** the booked half is sold at the next support / resistance (T1 of `lab/chart_exit.py`,
    role `t1`) with a swing-structure stop on a 5-minute close (`swing_stop`: just beyond the nearest confirmed 5-minute
    swing 0.75-2 ATR away, else 1.5 ATR), not at +30% of the premium; the other half trails as before.
  - Trades you place yourself keep your Target / Stop loss settings; lot sizing still uses Stop loss for now.
  - Trades now stay open longer (no 60-minute limit), so the main account's limit of 6 open trades can turn away more
    alerts than before ("open trades" in the skip reasons); the per-trade test above assumed every trade was taken.
    The limit is unchanged (Mandeep decides).
  - The alert's plan ("Pro plan") shows the base style, so the alert and the paper trade say the same thing.
- **The old exit is kept as a challenger, not deleted:** new account **"Main · old exit (%)"** (`main_pct`) takes exactly
  the main account's trades (same alert, lots and moment) with +30% / -20% / 60 minutes. Never retired automatically
  (`review: show`). Setting `live.paper.exit_style: premium` in config.yaml turns the base off.
- **Paper pages:** the Target / stop column of a chart-exit trade shows what it waits for in the index's or stock's
  price ("no fixed target · trails", "stop: INDIANB below ...", the emergency premium stop), not the entry x 100
  placeholder; the note under the table says which exit runs. System & logins lists the base exit (`base_exit`).
- **Fix found by the tests:** a replay run after the day's summary time sent "the live scanner did not run today" to
  Telegram (`live/health.py`); a sim / replay session no longer sends the recording summary (3.08 had the same bug).
- **Checks:** full tests (new `tests/test_base_exit_309.py`: 13); Lab regression on the Mac's bar table (1,077,006 rows):
  **3763 of 3763** saved rules identical, as with 3.08 (no Lab scoring code changed); Paper, account, Ghanshyam and Live
  setup pages opened headless at desktop and phone width: no console errors, no sideways scroll.
- **Evaluated, not built (waits for Mandeep's OK):** a day lock on Trailing (exit everything once the day's profit falls
  25% from its peak). On the 9 live days: +Rs1,20,338 (4/9 green) -> +Rs73,483 (6/9) with a Rs3K arm and trading on,
  +Rs55,152 (7/9) when it also stops for the day; most of the cost is 19 Nov (+Rs80.2K -> +Rs4.7K, locked at 10:12).
  Suggested as a challenger account "Trailing · day lock (75%)", not a replacement.

## 3.08: Stockway Pro v2: confirmed entries, exits from the chart, the 09:20 window, the Vote Lab (25 Nov 2026, on trial)
- **Mandeep (25 Nov):** "entry exit koi percentage se nahi chart, index/stock price levels, indicators, Resistance support
  ... Strong signal, valuable trades, high profit low loss and max green days ... itna strict bhi na ho ki opportunities
  hi na le"; then "okay apne suggestions ke saath V2 banao pura ek sath complete".
- **v1 is not changed** (Pro · Index / Stocks / Stocks strict): it is the control. v2 is four new paper accounts on the
  Pro page (buttons "v2 Index", "v2 Stocks", "v2 Early"), all paper, no day locks, the money set in the app is the limit.
- **Entries (gun `live/pro2.py`, bullets `rules/pro_v2.json`):**
  - Index: Pro's strong index signals, 1 lot.
  - Stocks: strong + strength with + flow not already with + **confirmed** (the main account's risk check passed an alert
    on the same stock and side in the 15 minutes before) + **not beyond VWAP ± 2σ** the trade's way (no chase).
  - Several signals on one 5-minute bar: the best score first (a pause at the level before the break adds 5 points).
  - Stocks: 2 lots when the free money covers them, else 1.
  - On trial, off: 09:45-11:00 fresh breaks only; after 3 losses on one side, fresh breaks only (no effect on the replay).
- **Exit from the chart (gun `lab/chart_exit.py`, style `chart`):** the setup's stop on a 5-minute close; T1 / T2 = the
  next support / resistance zones (yesterday's high / low / close, pivots, last week, 20-day, today's range, round
  numbers); before T1 out on a failed breakout (a close back through the broken level) or no move in 30 minutes; at T1 the
  stop goes to the entry level, then the runner: `ema10` (the 10 EMA video; default), `chand` (Chandelier, the trailing
  account's) or `bar5` (behind the last 5-minute bar, out at T2); emergency −35%; out by 15:10. Optional profit lock on a
  1-lot trade; optional two parts (one sold at T1).
- **Pro v2 · Stocks rider exit** (challenger): the same entries with Trend Rider's own exit, 2 lots.
- **Pro v2 · Early, 09:20-09:30 (gun `live/early.py`, trial alert `early_breakout`):** a 1-minute close beyond the first
  5-minute candle that also went through a key level; the first candle strong, gap and candle the same way, a tradable
  option and no chase are musts; then a score of 85+ (VWAP side, the index with it or the stock far stronger, order flow).
  1 lot, stop at the middle of the first candle on 1-minute closes, then the chart exit. A stock bought there is not
  bought again that day by v2.
- **Vote Lab (gun `live/provotes.py`, bullets `rules/pro_votes.json`):** 22 votes from the EMA videos, Ghanshyam's course,
  Aseem's 51 strategies and the PDFs, and candle patterns, computed on every Trend Rider signal and recorded as `x_` votes
  with weight 0 (the score and the trades do not change). The Checks tab grades them; the nightly learned checks (3.07)
  can propose them. A new transcript becomes votes here, not a new strategy.
- **Replay check (`tools/replay_check.py`):** replays recorded days with the current code in temporary folders (a copy of
  live.db, the recordings linked, no tokens, no Telegram, no AI, no network jobs), scores every account and compares with
  a saved baseline. `--books` replays another accounts file (the variant test below) without touching yours. Two replays
  of the same code can differ a little (at 30x the main account's alerts and a signal's bar can shift): on 19 Nov one run
  had AMBER (+₹26K a lot) in Pro v2 and the next did not, so judge accounts over several days, not one trade.
- **How the defaults were chosen: 7 recorded days with the real engine** (6, 9, 13, 16, 18, 19, 23 Nov; 17 variant
  accounts side by side):

  | Account (7 days) | Trades | Net | Per lot a trade | Green days | Worst day |
  |---|---|---|---|---|---|
  | Trailing exit | 39 | +₹1,01,661 | ₹1,338 | 5/7 | −₹6,718 |
  | Main | 80 | +₹78,787 | ₹532 | 5/7 | −₹22,571 |
  | Pro v1 · Stocks strict | 188 | +₹69,128 | ₹368 | 3/5 | −₹13,469 |
  | v2 stocks, chart exit, 10 EMA runner (1 lot) | 25 | +₹41,410 | **₹1,656** | 2/4 | −₹6,544 |
  | v2 stocks, Trend Rider exit (2 lots) | 25 | +₹71,113 | ₹1,422 | 2/4 | −₹11,768 |
  | v2 stocks, Chandelier runner (1 lot) | 25 | +₹33,452 | ₹1,338 | 2/4 | −₹6,544 |
  | v2 stocks, bar runner sold at T2 (1 lot) | 25 | +₹9,338 | ₹374 | 2/4 | −₹6,544 |
  | v2 index, best (10 EMA + lock, 1 lot) | 14 | +₹842 | ₹60 | 2/5 | −₹6,045 |
  | Pro v1 · Index | 14 | −₹250 | −₹18 | 2/5 | −₹9,067 |
  | v2 Early (1-minute trigger and stop) | 105 | +₹21,988 | ₹209 | 2/6 | −₹3,330 |

  - The v2 stock entries pay about 4× Pro v1 · Stocks strict per lot with 25 trades instead of 188.
  - Selling one of two lots at T1 added about ₹0, so all lots ride. Index: every version was about flat or lost.
  - The early window is positive but green on only 2 of 6 days; the 5-minute triggers lost.
  - **Not yet better than the trailing account on green days.** These are the days the rules were chosen on: the 20
    new market days decide (pass bar: profit after charges, PF 1.3+, 40+ trades, more than 55% green days, drawdown
    under 10%).
- **A correction:** the earlier v1-vs-v2 exit estimate (24-25 Nov chat) took a put trade's underlying the wrong way; with
  that fixed the index numbers fell (v2 exit +₹6,040 a lot, not +₹18,119). The engine replay above does not have that
  error (the trade's side decides the direction).
- Paper only. Main account, Focus, alerts, Telegram, risk check, capital and the Lab are unchanged; `lab/factory.py` and
  `lab/exits.py` untouched.
- Tests: `tests/test_pro2_308.py` (20), `test_pro` and `test_rider_exit` (account lists). Full suite: 716 passed. System
  page: check `pro_v2`. Lab regression: identical to 3.07 (`lab/factory.py`, `lab/exits.py` and the table build untouched).
  Pro page checked headless at desktop and phone width, light and dark: no console errors, no sideways scroll.

## 3.07: Pro after the 6-day replay: warm-up after a restart, Pro · Stocks strict, learned checks (24 Nov 2026)
- **Mandeep (24 Nov):** "okay" on the plan after the 6-day replay ("max profit confidence ke sath ke liye kya kya karna hai").
- **The replay.** 3.06 code, recorded days, every account side by side: 6, 9, 13, 16, 18, 19 Nov, plus 23 Nov.
  - Results over the six days (net):

    | Account | Net | Green days |
    |---|---|---|
    | Main | +₹52,940 | 4/6 |
    | Trailing | +₹54,847 | 5/6 |
    | Half book · half trail | +₹39,228 | 5/6 |
    | Main · no locks | +₹1,84,121 | 3/6 (99 trades a day) |
    | Pro · Index | +₹11,807 | 4/4 traded days |
    | Pro · Stocks | +₹78,890 | 3/5 (332 trades) |
    | Multiverse pick | −₹55,836 | 0/6 |

  - 465 of 472 Trend Rider signals scored strong: the score saturates, so it does not pick.
  - Stock signals:
    - Relative strength with the trade and order flow not yet with it: +0.40R, 60% won, 5/5 days up (36 a day).
    - All strong stock signals: +0.18R, 54%, 3/5 days.
    - Flow already with the trade: −0.01R (the move had happened).
  - 74% of the signals came between 09:15 and 10:15.
  - The 23 Nov full day (no restarts) had one Trend Rider signal, the same FINNIFTY 10:15 put. So that day's 09:31 move
    was not a Trend Rider setup; the restarts did not cost Pro a signal on 23 Nov.
- **1. Trend Rider warm-up after a late start or a restart** (`live/rider.py`):
  - It waits (no signal) until the day's earlier candles are back from the gap fill, at most 3 bars.
  - It reads the last 12 closed 5-minute bars again: series and EMA videos are rebuilt with no signal, no trade and no
    option.
  - It takes back today's recorded Trend Rider signals, so the two-a-day limit and the cool-down hold and a restart
    never buys the same setup twice.
  - Logged as "Trend Rider warmed up".
- **2. New paper account "Pro · Stocks strict"** (challenger):
  - It takes the same strong stock signals as Pro · Stocks, but only with `strength` with the trade and `flow` not yet
    with it.
  - Gun: `pro.gate` (must-have `need_with` / must-not `not_with` on any Pro account). Bullet: `rules/paper_books.json`.
  - Pro page: a third button, "Stocks strict". Its Strong / Watch tabs show the skipped strong signals with the reason;
    it also has Trades and Calendar.
- **3. Pro learns must-have / must-not checks** (`pro.suggest_gates`, `learn_gates`, nightly with the weights):
  - Proposed from graded signals: 50+ each side, 0.25R apart, per segment.
  - Judged on the next 5 market days, then only suggested on the Learning tab. Adopting one is Mandeep's call.
  - The Checks tab adds "Avg when not with" (against or no view): a check that is almost always with can still be judged.
- Main account, Focus, alerts, Telegram and the Lab are unchanged; the Lab modules are untouched.
- Tests: `test_rider` (+1, the series counts now include the warm-up), `test_pro` (+4), `test_rider_exit` (accounts
  list). Full suite: 696 passed.

## 3.06: Corporate actions of F&O stocks (splits, bonus, dividends), NSE MCP as backup (24 Nov 2026)
- **Mandeep (24 Nov, 16:57):** "haan ye bhi add karo but ek relevant page mein or system chain mein best jagah place karke
  connect karo".
- **NSE MCP check (before):**
  - NSE's official MCP has two public servers with no login: bhavcopy (21 tools) and live cash-market data (15 tools).
  - It has no F&O, option chain, OI or intraday candles. Live data is 1–5 min late. NSE says it is for educational and
    research use.
  - So it is not a price source for the app. It is used only as the backup for corporate actions.
- **Where it sits in the chain (information and warnings only, never a block):**
  1. **Data** (`live/corpact.py`, `rules/corp_actions.json`):
     - NSE's website corporate-actions list comes through the same NSE session as the filings and results calendar.
       It covers ex-dates from 370 days back to 60 days ahead, refreshed every 6 h in its own thread, starting as soon
       as the F&O list is known.
     - If the website does not answer, NSE's MCP server `get_corporate_actions` is asked per F&O stock (past
       ex-dates, one every 1.5 s).
     - The data is kept in `data/corp_actions.json`. Splits, bonus issues, dividends (₹ a share), rights, buybacks and
       demergers are read from NSE's wording, with the ratio and price factor.
  2. **Alerts** (`live/events.py`): event risk on that stock's alerts on the ex-date and the trading day before.
     - Split / bonus: high. NSE adjusts the option strikes and lot size, and the chart shows a jump that is not a real
       move.
     - Dividend of 1% or more of the price: medium. The stock opens about ₹X lower; calls lose, puts gain.
     - Fact `ev_corp_d` is recorded only; no model uses it.
  3. **The alert's bigger-picture line:** the stock's next corporate action within 10 trading days.
  4. **Market context page** (Market & news): "Corporate actions" panel with the next 30 days and the last 10 days,
     showing ex-date, stock, action and what it means.
  5. **Day calendar:** a chip on a trade made on its stock's ex-date ("the open gap was the corporate action, not a real
     move"). The AI review reads it too.
  6. **System page:** NSE row updated and an "NSE MCP (official)" row added. Self-check: `corp_actions`.
- Checked for real: NSE MCP for RELIANCE, INFY and BEL returned the right ex-dates and amounts. NSE's website was not
  reachable from the build machine (403), so its wording is handled leniently, with tests on NSE's own formats.
- Main account, Focus, Pro, paper trades, Telegram and the Lab are unchanged; the Lab modules are untouched.
- Tests: `tests/test_corp_306.py` (16). Full suite passed. Headless check of the Market context and System pages on
  desktop and phone, light and dark.

## 3.05: Exit, noise, honest grading, accounts scorecard (24 Nov 2026)
- **Mandeep (24 Nov, 16:07):** "okay sab karo" (on the four improvements proposed from the Mac data).
- **1. "Half book · half trail" (new paper account, challenger).**
  - Data, same 63 trades (12–23 Nov): the main account made +Rs13,410 and Trailing exit made +Rs1,23,461. The gain came
    from a few big runners (19 Nov Bank Nifty: +Rs40.8K against +Rs6.9K). The trailing exit gave back more on 18 and
    23 Nov.
  - The new account takes the main account's trades (same alert, moment and lots). Half the lots (rounded down) exit
    exactly like the main account; the rest trail like the Trailing exit account. One lot is trailed.
  - Gun: `PaperBook.try_open(leg=...)` lets the two legs of one alert share a symbol (mode `leg:book` / `leg:trail`).
    `Books.split_lots` / `_split_open` split the trade. Bullet: `split` in `rules/paper_books.json`.
- **2. Fewer repeats on the Alerts page (all still saved).**
  - Alerts went from 1,042 (16 Nov) to 5,551 (23 Nov). An expiry-day IV-spike burst alone was 2,150.
  - The Alerts page now shows one alert per stock every 30 minutes (60 for no-direction alerts), unless a stronger or
    Focus one comes. "Show them" shows every alert; a single stock's search shows all of its alerts.
  - On real data 23 Nov, 3,464 of 5,551 are shown. Nothing changes in what is saved, graded, paper traded, sent to the
    Lab or to Telegram (Telegram already gets Focus alerts only).
  - Gun: `live/repeats.py`. Bullet: `rules/alert_repeats.json`.
- **3. Honest grade of every alert type (on trial, Scorecard page).**
  - It uses the last 20 market days of the test bench (1 lot, ask in / bid out, every charge).
  - For each alert type, indices and stocks apart, it shows:
    - the median rupees a trade, the win % and the plain average;
    - the average with each trade capped at ±100% of the premium;
    - the 1-hour option move, as median and average.
  - It shows both the main exit and a new trailing exit.
  - Mac bench 27 Oct–23 Nov: only 9 of 58 alert types with 50+ trades had a positive median, all on indices.
  - New bench style `buy_trail`:
    - The stop is −25% of the premium.
    - Once the option is +20%, the stop trails 25% of the premium paid behind the best price.
    - There is no fixed target; the trade is out at the close.
    - Gun: trailing support in `live/bench.py` (`trail_after_pct` / `trail_pct`).
  - Finished days are summarised once into `data/bench_cache/*__grade.json.gz`. The grade is worked out in the
    background (`/api/live/grades`). Focus, Pro, the accounts and Telegram do not use it yet.
  - Gun: `live/grade.py`. Bullet: `rules/grade.json`.
- **4. Paper accounts scorecard against the main account (Paper page).**
  - Each account counts from its first trade, on every day the app traded, against the main account's net on the same
    days, with days ahead / behind.
  - After 20 market days it gets a verdict. Behind the main account and losing money means the account is switched off
    after the close (16:10). Its trades stay in every record, and "Turn back on" keeps it on for good.
  - Pro accounts only get the verdict (`review: "show"`).
  - Today every account is still learning (1–8 market days); the first verdicts come around mid-December.
  - Gun: `books.scorecard / apply_review / keep_on`, `engine.accounts_review`, and the new checks in `live/selfcheck.py`.
- Main account, Focus, alerts, Telegram and the Lab are unchanged; the Lab modules are untouched (regression identical
  by construction).
- Tests: `test_split_305` (2), `test_repeats_305` (2), `test_grade_305` (3), `test_review_305` (2). Bench style counts
  were updated for `buy_trail`. Full suite passed. Headless check of the Alerts, Scorecard and Paper pages on desktop
  and phone, light and dark: no console errors, no sideways scroll.

## 3.04: No lock on a good signal: Pro without day locks, a "Main · no locks" challenger (24 Nov 2026)
- **Mandeep (24 Nov, 15:36):** "humein na koi aisa lock nahi chahiye ki aache alert ya opportunity aaye market time me
  toh system trade hi na le. humein market situation dekhni hai but opportunity miss nahi karni".
- **What the locks cost (Mac data, 5-23 Nov, read-only):**
  - The main account's day locks stopped 233 Focus alerts that passed every other check, counting one per symbol a day.
  - 206 of them were stopped by the trades-a-day count. It is 6 a day, from the capital tier "Medium account: 3 lots,
    6 trades a day". The other 27 were stopped by the daily loss stop.
  - Held 60 minutes, they averaged -3.2% and 85 of 233 went up. 28 of them went +30% or more at some point.
  - So the locks mostly stopped average alerts, but they also stopped some big ones. That is why this is tested next to
    the main account and does not replace it.
- **Pro · Index / Pro · Stocks (on trial, live from 25 Nov):**
  - No day locks: no trades-a-day count, no day loss stop, no two-stop-losses cool-off, no good-day lock and no limit on
    open trades.
  - The money set in the app is the only limit, with one trade per symbol at a time. Entries are allowed until 15:00.
  - The 15-minute re-entry cool-off is off (`cooloff_min` 0; the code stays).
  - Market situation is still read: Pro's score already carries the day-type, flow and decay votes. After 11:00 on a
    same-day expiry, a strong signal is still bought unless the move-vs-decay check votes against it
    (`expiry_needs`). That vote means the move does not beat the time decay.
- **New paper account "Main · no locks" (challenger):**
  - It takes exactly the main account's alerts, with risk check PASS on everything except the day locks.
  - It has no trades-a-day count, daily loss stop, cool-off, good-day lock or open-trade limit.
  - The main account keeps its locks until this account beats it (Mandeep's call).
- **Day calendar › Missed:** each day lists what each day lock of the main account stopped: how many Focus alerts, from
  what time, and how they did in the next hour (`daybook.locked_out`). The AI review reads it too.
- Gun / bullet: the limits are bullets (`rules/paper_books.json`, `rules/pro.json`). The gun adds only
  `daybook.locked_out` and the `expiry_needs` check in `pro.block`.
- Tests: `tests/test_pro.py` (15); full suite; headless desktop and phone, light and dark.

## 3.03: Pro's own Calendar tab, day by day next to the main account (24 Nov 2026)
- **Mandeep (24 Nov, 15:11):** "also make the separate calendar tab inside pro and so we can compare it with main one. add
  all the things as per the pro the main has".
- **Pro page › Calendar** (Index and Stocks each have their own):
  - Each market day is green or red by the Pro account's net. Main's number for the **same segment** (its index trades
    for Pro · Index, its stock trades for Pro · Stocks) is shown small in the same cell, on a phone too.
  - Month table: Pro, Main on the same segment and Main overall. Each row has net, trades, win % and green / red days.
    Below it, Pro minus Main for the month.
  - Click a day to see the same things the main Day calendar shows, for Pro only:
    - Pro vs Main for that day, and a link to Main's full day.
    - The day's Strong / Watch / Recorded counts, each linking to its tab.
    - The market and every Pro trade, with its segment and why it made or lost money.
    - The rule checks that cost money, what Pro missed, and the AI review (or the button to write it).
- **Gun only, no bullet:**
  - `daybook.calendar` splits each account into index / stock (`accounts[x].seg`).
  - `daybook.build(..., accounts=[...])` builds one day for chosen accounts only.
  - API: `/api/live/day/{day}?acct=pro_index` (unknown account → 400). The cache keeps each account set separate.
- Nothing else changes: the main Day calendar, the main account, Focus, alerts and Telegram stay the same.
- Tests: `tests/test_pro.py` (13). Full suite passed. Headless check on desktop and phone, light and dark: no console
  errors, no sideways scroll.

## 3.02: Pro page in tabs: everything Pro watches (24 Nov 2026)
- **Mandeep (24 Nov, 14:49):** "Pro mein jo alerts aayege jo bhi observery things hai sabke tabs banao pro mein."
- **Pro page, Index / Stocks, a day list (the latest 20 days with signals), and six tabs:**
  - **Strong:** score 85+ with 3+ groups: what the Pro account may buy.
  - **Watch:** 75-85, not bought.
  - **Recorded:** every other signal Pro scored that day (listed now, not just counted), each with its votes.
  - **Trades:** the Pro account's open trades (live prices), result day by day (links to the Day calendar), closed trades
    with the best % reached.
  - **Checks:** which checks lined up and worked (last 20 market days), per tier.
  - **Learning:** each check's starting weight, the weight in use, the one being tested, and earlier tests.
- API: `/api/live/pro` adds `days`, `trades`, `base_weights`, and lists the low signals (`signals.low`, `low_n`).
- Nothing else changes. Tests: `tests/test_pro.py` (12); full suite; headless desktop + phone, light and dark.

## 3.01: Stockway Pro v1, option buying with every check voting together (24 Nov 2026, on trial)
- **Mandeep (24 Nov):** "jo rules bane hue hain vo sell wale hain ... humein option buing ka set-up rakhna hai toh vo rules
  change karke buying ke banao. ab tak ke inputs or sabhi factors ke sath khud banao jo pro v1 mein jaise tum plan kar
  rhe ho." Checked on the Mac: of the 115 live Strategy Lab rules, 113 are short straddles (sells) and 2 weak expiry-day
  put buys. They stay recorded and graded (add, don't replace); Pro is the buying setup.
- **Gun / bullet split:** gun = `live/pro.py` (score, tiers, the two new votes, account rules, after-market report,
  learning, the Pro page's data), the profit lock in `lab/rider_exit.py` (off unless an account sets it), the Pro page;
  bullets = `rules/pro.json` (weights, groups, thresholds, MindGame bullets, day-type lifts, expiry cut-off, cool-off,
  profit lock, learning limits) and two accounts in `rules/paper_books.json`.
- **How it decides:** Trend Rider's setup (every index and F&O stock, each closed 5-minute bar) passes; every factor has
  voted (breakout, trend day, trend, momentum, levels / lines, VWAP, order flow / OI, option, the EMA 5 / 10 videos,
  chase, move vs decay, tradability, strength vs Nifty, Ghanshyam's points, the other strategies / patterns / setups
  of the last 15 minutes). Pro adds MindGame's proven behaviours only (gap booking, straight run = trap, 15-minute range
  break; taken_back turned round) and the 09:45 day-type forecast; the candle forecast and the all-bullet MindGame lean
  get weight 0. Score 0-100; price-made checks count as one group. **Strong** = 85+ and 3+ groups agreeing ->
  bought; **watch** = 75-85 -> the Pro page; low -> recorded. Every signal keeps its votes.
- **Pro accounts (paper, 1 lot, the app's capital):** Pro · Index and Pro · Stocks, strong signals of their segment
  only; no same-day-expiry buy after 11:00; 15-minute cool-off after an exit on the same symbol and side; exit = Trend
  Rider's (stop on 5-minute closes, +1R to entry, ATR trail, no-move, 15:10, -35% emergency) + profit lock (once +50%,
  out at +25%). On 23 Nov's real trades the lock alone was worth ~+Rs27,000 and the cool-off ~+Rs36,000 (one day, and
  the cool-off came from that day: to be proved on new days).
- **After the close:** "Which checks lined up and worked": per check, the graded signals when it voted with vs
  against (average R, wins), per tier; also in the AI day review (pro_checks).
- **Learning from new days only (16:05, market days):** a check's weight moves only with 100+ graded signals, at most
  25%, as a challenger; it is used only if its strong signals beat the current ones on the next 5 market days (20+
  strong signals) that it never saw. No backtest.
- **New: Pro (trial)** in the menu, tabs Index / Stocks: strong signals, the account, watch list, the checks report.
  System page: "Stockway Pro v1" check.
- Not changed: the main account, Focus, alerts, Telegram, the Trend Rider account (its exit is exactly as before).
- Tests: `tests/test_pro.py` (11).

## 3.00: Start-up and screen freezes (24 Nov 2026)
- **Mandeep (24 Nov):** "pages load mein time lagta hai jab app start bhi rahe or live market ... kabhi kabhi paper
  trade ki screen number freeze ho jaate hain." Measured on the Mac (2.99, holiday):
  - **The scenario engine's daily test ran inside the app right after a start** (pattern study 19 s a symbol + 250
    sessions replayed a symbol, ~80 s of the one Python core): Paper calls took 10.7-16 s in the first 25 s after the
    00:44 start. **Fix:** it runs in its own low-priority process (`lab/proc.py` job "scenario"), paused in market
    hours; same code, same file.
  - **49 Yahoo download threads were stuck** (threads=4 downloads start worker threads that never end; Yahoo slow).
    **Fix:** one thread, one download at a time, 20 s timeout (`live/world.py` _yf).
  - **Page answers were turned into JSON on the event loop**, the thread that also streams live prices and quotes
    (Paper numbers stood still while e.g. the Alerts page's ~450 KB answer was encoded). **Fix:** `webapp/fastjson.py`
    encodes in the worker thread; the bytes are the same as before.
  - **/api/version started git for every call** (~0.65 s; the GitHub check up to 12 s): read once a minute, the GitHub
    check in the background ("Checking for updates…").
  - **The Scorecard (1.5-2 s) and the day page (1-1.4 s) were worked out on every call:** kept 60 s / until that day's
    trades change.
  - **The Alerts page drew all ~5,000 alerts at once:** 150 at a time, "Show more".
- Lab regression: identical by construction (no file of the Lab table build changed).
- Tests: `tests/test_speed_300.py` (8); full suite.

## 2.99: Why it was still slow: measured inside the running app, five causes fixed (23 Nov 2026)
- **Mandeep (23 Nov, 15:03, on 2.96): "why the system is still slow ... check thoroughly"** (Speed panel: Alerts 3.4-5.2 s,
  chart / multi-timeframe / Fortune 3.6 s together at 13:35, System page 2.8 s, Paper cards ~2 s). Read from the app's
  own timings and log, the 2.97 "Where the time goes" look (twice, on 2.98 after his 15:07 restart) and live.db:
  - **The conviction model split every prediction over 10 threads.** It is a 300-tree forest trained with all cores; a
    one-row prediction then also used all cores. Each alert gets one; the 5-minute scan raises 20-53 alerts at once
    (4,933 alerts today), and "Setup / Lab rules alerts" took 1.2-6.6 s in the loop every 5 minutes, every screen
    waiting. Measured: 41 ms → 9 ms a prediction; with the app busy ~970 ms → 72 ms. **Fix:** predictions on one
    thread (`live/learn.py` single_thread; the same for Strategy Lab ML models). Same trees, same probabilities (summed
    in tree order, within 1e-16); training unchanged.
  - **The Dhan scrip master (30 MB, 236,742 rows) was read again for every stock chart** (0.6 s each). After a start the
    chart warm-up took 309 s at ~90% of the one Python core, and any stock chart or multi-timeframe view paid it again.
    **Fix:** read once per file version (`lab/dhan_hist.py`); the same ids and lots.
  - **The 5-minute scorecard read 5,000 graded alerts holding the store's writer lock** (~2.8 s): the alert tracker
    and every alert / paper write waited ("Alert tracker 2-3.4 s", 13 of today's slow passes). The Alerts page's shadow
    Focus picks (~2.4 s a call) and other reports did the same. **Fix:** these reads use a reader connection, never the
    writer's lock (`live/store.py` reading(); scorecard, shadow Focus, day report, credibility, exits board, trials, line
    grades, Trend Rider, MindGame); a new index outcomes(source, ts) replaces a sort of every graded alert.
  - **Every screen read through one connection and one lock (2.96):** while the Alerts page read 5,000 alerts, Paper
    trades and the 0.25 s paper-exit check waited (the check was waiting ~40% of the time). **Fix:** each thread reads
    on its own connection; the open paper trades and paper cards are read again only when a paper row changes (2 s at
    most): the exit check asked 10 times every 0.25 s, now about once a second. The Alerts page keeps the day's alerts
    and today's shadow picks until a new alert arrives (20 s / 60 s at most).
  - **After the restart the recording was locked:** the gap fill read the whole day's minute snapshots in one go and
    the recorder could not write ("Saving 1-minute candles failed: database is locked" at 15:08, Data vault 12 s).
    **Fix:** the gap fill reads 15 minutes at a time (same rows, same order); the candle save tries again after 10 s.
- Not changed: every alert, filter, exit, paper rule, score and model result. Python already switches threads every
  1 ms (2.71). The Mac was on battery (64-70%): macOS slows the CPU; keep the charger in during market hours.
- Lab regression: identical by construction (no file of the Lab table build changed).
- Tests: `tests/test_speed_299.py` (11); full suite.

## 2.98: Day calendar and the AI day review (23 Nov 2026)
- **Mandeep (23 Nov, 13:48):** "ab ek chart calender bhi banao jisme daily day green ya red se mark ho or us par click
  karke pata chale kya hua, konsi trade konsa segment ki trade or kis wajah se trade ne profit or loss kiya. ai bhi
  daale taaki 1:30 tak ek report banaye ..." (what the system could take, what was missed, entry delay, missed trend,
  why, a summary of every trade, what it can learn, what to change in its training).
- **Gun / bullet split:** the gun is `live/daybook.py` (reads paper trades, alerts, graded outcomes and the day's
  1-minute candles; checks every trade; saves the AI review); the bullets are `rules/day_review.json` (the times, the
  check thresholds: entry delay 60 s, chase 0.6% index / 1.2% stock in 20 min, late exit 8% of the premium past the
  stop, give-back after +30%, the move that came after a stop 0.4% / 1.0%, a missed move 0.6% in 30 min) and the AI task
  `day_review` (deep) in `rules/ai_models.json`. Numbers change in the file, not in code.
- **New: Results → Day calendar** (`#/calendar`, the first Results tab): every market day of the month green or red by
  the net after charges of all paper accounts (or one, from the Account list); today includes the open trades' P&L;
  same-day expiry days and days with an AI review are tagged. Click a day:
  - **The market:** each index's open, last, high and low with their times, and its path.
  - **Every trade and why:** account, trade (index / stock, CE / PE, same-day expiry), the signal and its alert time,
    entry → exit with % and the best % it reached, net, and one line on why it made or lost money, with checks:
    target / stop, entered N s after the alert, entered after the move (chasing), with / against the day's move, price
    went our way but the option lost (time decay), after we were out the move came (right idea, wrong timing),
    same-day expiry, exit past the stop (with the time the app was not running, if that was the cause), profit given
    back with no lock, the same signal in several accounts.
  - **What cost money:** each check added up over the day with its rupees (e.g. "Profit given back: about ₹40,414 given
    back from the best price").
  - **Missed:** index moves of 0.6%+ in 30 min with no index trade that way open (one line when several indices moved
    together), and strong graded alerts (option +20% an hour later) that were not traded, with why they were skipped.
  - **AI review:** written by itself at **13:30** (the market still open: what to watch for the rest of the day) and
    **15:45** (after the close) on market days, or now with **"Write the AI review now"**: the market, what went right
    and wrong, what was missed / late / left early and why, trades the system could have taken, a note per trade, what
    the system can learn, what to change in its training, and one line for the next session. Its filter ideas go on
    trial in the multiverse ("AI day review"), tested on days they never saw: nothing trades on them by being proposed.
    Saved in `data/dayreview/<day>_<HHMM>.json`; a restart never writes the same slot twice; a late start writes only
    the latest slot. Never for a practice source (sim / replay). Telegram off by default (`"telegram": true` to send).
- Paper and market data only: nothing here places an order, changes a setting or touches a trading account. Nothing
  changes what the app alerts or trades: the calendar reads, the AI writes a report.
- System page: a "Day calendar and AI day review" check (times, AI on / off, last review written).
- Lab regression: identical by construction (no file of the Lab table build changed).
- Tests: `tests/test_daybook.py` (14); full suite; headless desktop + phone, light and dark, clean.

## 2.97: Where the time goes: a read-only look inside the running app (23 Nov 2026)
- **Mandeep (23 Nov, 10:27, on 2.96):** the paper-exit watcher is fixed (52 ms → 2.6 ms a check, was 2.5-4.1 s) and
  live.db runs in WAL, but the Live page refresh and Paper trades still took 2-4 s (one 29 s); the first analysis pass
  after the 10:22 restart took 95 s; later passes 146 ms; the 5-minute scan 7.2 s and the scorecard 4.8 s, each in
  its own thread. Python runs one thread at a time, so the screens wait for whichever work holds the core: guessing
  which is not good enough.
- **New: System page → Speed → "Where the time goes (20 s)"** (`webapp/sampler.py`, `/api/debug/where`): for 20 s it
  looks at every thread of the app 100 times a second and shows which threads were busy and which of the app's
  functions they were in, and how many threads wanted the one Python core at once. Read-only, runs only when asked,
  one look at a time, a few % of one core while it runs. The next fix moves or slows exactly what it shows.
- The side bar's paper figure (asked by every open page every few seconds) is worked out once per 2 s for all of them.
- Tests: `tests/test_speed_297.py` (2).

## 2.96: The clash: live.db commits held every screen and the paper exits (23 Nov 2026)
- **Mandeep (23 Nov, 09:38, restarted on 2.95 in market hours): "clash bhi hai or delay bhi".** Read from the app:
  the paper-exit watcher's 0.25 s check took 2.5-4.1 s; Paper trades calls 2.3 s on average (one 20 s), the Live page
  refresh 1.2-5.5 s; System page "health and events" 2.6 s and "checks (live)" 2.1 s; one analysis pass 15.3 s, of
  which "Saving 1-minute candles" 11.7 s; the Mac on battery.
- **Cause 1, the clash:** live.db (alerts, paper trades, outcomes, settings) was in SQLite's old journal mode with one
  connection and one lock. Every commit (several a second: alerts, paper marks, trackers) created, synced and deleted a
  journal file while holding the lock that every screen, the paper-exit watcher and the health view wait for.
  **Fix:** WAL (a commit appends to one log; synced at checkpoints: an app crash loses nothing, only a power cut can lose
  the last moments, the same as the test bench since 2.30), and the screens read on their own connection, never waiting
  for a commit (alerts, alert days, paper trades, settings). Measured on a 311 MB copy: 0.69 ms → 0.01 ms per commit
  here; much more on the Mac, where each sync is slower. Backups (SQLite's own copy) and every reader work the same.
- **Cause 2:** the System page counted the day's recording (13 counts over minutes, chains, news) on every refresh while
  holding the recording's lock, so the live loop's saving waited. Now counted at most once a minute.
- **Cause 3:** the 30-minute save of the day's 1-minute candles ran inside the analysis pass (11.7 s right after a
  restart). Now in its own thread (one at a time), with only a quick copy under the price lock.
- Keep the Mac on the charger in market hours: on battery macOS slows the CPU.
- Tests: `tests/test_speed_296.py` (4): a read during a 3-second write returns at once and sees the write after its commit.

## 2.95: Market-hours speed: the 5-year download waits, the System page and board do less (23 Nov 2026)
- **Mandeep (23 Nov, 09:19, market open): "check"** the Speed panel. Read from the running 2.94: System page 4.5 s on
  average (max 10 s), of which "jobs and log" 3.7 s; Strategy board 3.9 s (max 12 s); Alerts 1.8 s; live analysis pass
  2.8 s at the open (95% within 10.9 s, then 0.3 s); the 5-year Dhan download still running in market hours
  (23,581 calls by 09:19) inside the app, competing with the live scanner for the same Python.
- **System page:** "jobs and log" was the 5-year download's full view: it parsed both Strategy Lab results files
  (5.3 + 4.2 MB) for a comparison the System page never shows, and listed every downloaded file. Now a brief (running,
  status, % done); the full view (5-year Lab panel) parses the two files only when they change; the manifest is read at
  most once a minute.
- **5-year download waits out market hours**, the same window as the nightly Lab (15 min before the open to 5 min after
  the close, config.yaml lab: pause_in_market). It stops at a safe point, shows "paused" and resumes by itself after the
  close. Dhan's daily cap (92,000 calls) is reached at night anyway, so the download is no slower.
- **Strategy board:** the finished days are added up once (per days, family, day type) and kept; each call adds only
  today's rows. Pages share an answer for 10 s; the Live page's "what works today" asks for the board without its
  ~4,000 rows (`mini=1`). Same answers (tests: cached = fresh, today's new trades show at once).
- **Alerts page:** its pieces are now timed (read, shadow Focus picks, days list, packing) under "Inside them" for the
  next fix.
- Tests: `tests/test_speed_295.py` (3).

## 2.94: Quicker screens: slow work done once, not on every call (23 Nov 2026)
- **Mandeep (23 Nov, the System page's Speed panel): "check the speed one".** Read from the running app (2.93, 3 minutes
  after a restart, 5-year download running): Trade journeys 9.4 s, Strategy board 5.3 s (later calls ~2 s), Daily Radar
  status up to 3.9 s (avg 0.9 s on 12 calls, every page load), System page 1.1-1.7 s on every refresh.
- **Why:** each call redid the same slow work. The status loaded the Daily Radar model file (and its ML libraries) and
  17 price files every time; the board read all ~400k bench trades after every restart and scanned the whole index for
  its days on every call; the System page parsed the Strategy Lab's 5 MB results to show one date and re-ran ~60 settings
  checks; Trade journeys decoded every recorded path again.
- **Fix (`webapp/memo.py`, gun):** an answer is kept until a file it came from changes (path, modified time, size), on
  disk too where a restart would pay again. Status: model dates and price files read only when they change. Board:
  finished days kept on disk, compressed (`data/bench_cache`, a day's fingerprint from the index: trades and highest id,
  so a voided day is read again; days older than 400 dropped); its days found by one index seek each. System: Lab date by
  file, settings checks at most once a minute, recording folders every 30 s; live checks every call. Trade journeys:
  until the nightly job changes them. The three heaviest are worked out in the background right after a start.
- Measured: board days index 0.4 ms (was 19 ms; ~1 s on the Mac); 408k test trades: first board 1.9 s, after a restart
  0.4 s (was 1.9 s every restart); repeat calls ~2 ms. Answers identical (tests).
- **Speed panel:** a slow call in the first 2 minutes after a start is marked "just after start"; the pill says when all
  of them were; "Inside them" shows which piece of the System page / Strategy board took the time.
- Tests: `tests/test_speed_294.py` (6). Headless check of System, Strategy board, Tomorrow at 1440 / 390, light / dark.

## 2.93: Pattern learning: which candle patterns pay, and where (23 Nov 2026)
- **Mandeep (23 Nov):** "patterens to observe karte raho or ye dekhna hai humein ki system patterens achhe se pakdna
  seekhe toh do the best." The candle-pattern test bench keeps running exactly as before; the system now learns from it.
- **Gun (once): `lab/pattern_learn.py`.** Every candle pattern occurrence is tagged with its situation and the system
  learns, pattern by pattern, which situations make it pay after every cost: the pattern's own average plus each
  situation's difference from it (measured against the occurrences where that fact is known), shrunk toward zero by
  shrink_k occurrences (the situation picker's method). Days split train 60 / validation 20 / holdout 20: learned on
  train, the pick (top x% by quality) chosen on validation, every number shown is from the holdout days.
  Two sources: years of history (the Lab's 5-minute bar table: the at-the-money option bought its way at real prices
  with every charge, and, learned separately, whether the price itself moved the pattern's way in the next 30 minutes)
  and the live test bench (15-minute to weekly candles, honest 1-lot fills, R after costs).
- **Bullets: `rules/pattern_learn.json`.** The situations (daily trend with / against, time of day, key levels and
  touches, volume, VWAP / day's average side, Nifty with / against, other timeframes' candles, room to the next daily
  level, RSI, ADX, candle size, expiry, event risk, IV vs HV ...), cut points, words, shrinkage, pick sizes, bars.
- **Live, shadow only:** every candle pattern the test bench takes gets a quality 0-100 from the model learned on every
  bench day so far (bench record tag `pq`). Nothing alerts, trades or changes a paper account on it. The **forward
  check** compares high-quality patterns with all of them on days after the model was built: the one test it could not
  have seen. A failing learner never stops the bench (tested).
- **Runs** every night after the Lab (1-year table + bench; the 5-year table too), never in market hours; Strategy Lab
  page → "Pattern learning" (Run now, learning curve). System & logins lists it.
- **First results (Mac data, holdout days only):**
  - 5 years, 51 symbols, 737,879 five-minute patterns: all −6.2% of the premium a trade; the top 10% by quality −2.3%;
    quality fifths −8.5% → −3.6%. Price moved the pattern's way 49% of the time (picked 50%): **no better than a coin**.
  - 1 year, 32 symbols, 278,880 patterns: all −6.4%, top 10% −1.8%; moved its way 48% (picked 51%).
  - Live bench, 11 days, 39,466 patterns (15m-1W): all −0.18R, top half −0.14R; quality fifths −0.26R → −0.10R.
  - What the learning found: indices lose far less than stocks (spreads), expiry day is the worst, high volume and the
    1-hour / 75-minute candles are better, the wrong side of VWAP is worse. It **learns to sort**, but no candle pattern
    pays after costs on its own yet, and none predicts direction: patterns stay information next to other factors.
- Lab regression: lab/factory.py and lab/exits.py untouched (only read), so every saved rule rescores identically.
  Tests: `tests/test_pattern_learn.py` (8). Headless check of the Lab page at 1440 / 390, light / dark.

## 2.92: A shorter menu with tabs, smaller backups, no ₹40K left on screen (23 Nov 2026)
- **Mandeep (23 Nov), after the clean-up check:** alerts unchanged; candle patterns keep being observed on the test bench
  ("patterens to observe karte raho ... system patterens achhe se pakdna seekhe"); "pure system mein ab 40K jaisa kuch
  nahi hona chahiye"; backups 3 days + compressed; data/tanu + .venv-tanu deleted; menu in tabs.
- **Menu: 29 entries -> 15**, nothing removed. Related pages share one entry and a row of tabs on top:
  Option chain (chain, Options lens), Market & news (Market context, World, Insider trades, Briefs), Daily radar (All
  indices, Tomorrow, History, Biggest days, What drives moves, Model check), Results (Strategy board, Strict track,
  Scorecard, Strategy desk), System & settings (System & logins, Live setup, Data & settings). Each entry opens the tab
  used last; every old link and bookmark (#/world, #/strict, ...) still opens its page, with its tabs.
- **Backups** (`live/backup.py`, `rules/backup.json`): each daily copy is checked, then gzip-compressed (restore:
  `gunzip -k live.db.gz` while the app is closed), and 3 days are kept (were 7 x ~700 MB = 3.9 GB on a 91% full disk).
- **₹40K:** the exit board's "lots <= ₹10K" column, the ML strategies' ₹40K account and the 5-year Lab panel's ₹40K line
  are gone; CLAUDE.md says the capital set in the app. Left, on purpose: the Lab's own nightly ₹40K report inside
  `lab/factory.py` (not shown anywhere): that file is part of the Lab table's fingerprint, and any edit makes the Mac
  rebuild every 1-year and 5-year table (days of work); it goes with the next change that has to touch that file.
- The clean-up check itself (Mac data, 5-19 Nov): 41,388 alerts in 10 days; after costs only ORB, breakout-retest, day
  high / low and the strategy files were positive on the test bench; candle patterns ~40k bench trades a day at -1.8%
  to -3.4%. Mandeep kept the alerts and the candle bench as they are.
- Headless check: menu and tabs at 1440 and 390, light and dark, no console errors, no sideways scroll.
  Tests: `tests/test_menu_tabs.py` (1); backup and exit-board tests updated.

## 2.91: Live prices on every page, as fast as the chart (23 Nov 2026)
- **Mandeep (23 Nov):** "har chart jitni speed se upstox mein chal rha hai utni hi speed se app par bhi ho. prices live aa
  rhe ho saari jagah par live page, paper trade ya jahan bhi sab same speed as upstox".
- **How a price travels (checked):** Upstox websocket -> the feed's own process (2.71) -> a pipe -> straight into the
  app's prices (no batching) -> the browser over the app's websockets. The chart already moved on every price (/ws/ticks,
  0.1 s); the Live page's prices (/ws/prices) and open paper trades / the option chain (/ws/quotes) every 0.2 s; other
  pages only on their own refresh (Scanner 2 s, Watchlist 3 s, Ghanshyam 6 s).
- **Now:** one watcher on every page streams any price the page shows (a symbol's price and day change, an option's
  price and the trade's P&L), whatever page it is: Live, Scanner, Watchlist, Paper trades (every account), Ghanshyam, the
  option chain. Prices and quotes are pushed every 0.1 s (like the chart; were 0.2 s), alerts / paper changes every
  0.15 s (were 0.2 s); up to 250 symbols a page (were 60). `rules/chart_stream.json`.
- **Why the Mac felt slow on 19 Nov (its log):** the Mac still runs 2.78. Two Lab builds (1 year and 5 years) ran
  during market hours and the Upstox feed timed out 24 times that day ("ping/pong timed out", each a 1-3 s freeze while
  it reconnects), clustered while the Lab worked; the analysis pass also took 3-10 s every 5 minutes (stats and the
  setup scan inside the loop). Both are fixed since 2.80 (the Lab waits outside market hours) and 2.81 (stats and the
  scan off the loop): they reach the Mac with the next Start Radar restart. Replay of 19 Nov on 2.91: a pass 0.1 s
  (95% under 0.25 s); threads never waited more than 5 ms in 99% of checks.
- Headless check on the 19 Nov replay (Scanner, Watchlist, Paper, Ghanshyam, Live; 1440 and 390): prices move on
  screen without a page refresh, no console errors. Tests: `tests/test_streams_everywhere.py` (2).

## 2.90: Trend Rider confidence: every factor at once, Ghanshyam included (23 Nov 2026)
- **Mandeep (22 Nov, 23:46):** "ye ensure karna ki ye sirf entry exit check hai sab baaki factors ke saath jaise ek hi
  time par ghanshyam wale points bhi check kiye live market or chart mein or ye bhi check kiya or sab milake confidence
  or strong kiya". Until now the EMA videos sat in Trend Rider's check, but Ghanshyam's points ran apart (his own paper
  account on Nifty / Bank Nifty) and Trend Rider never looked at them or at the other strategies.
- **Gun** (`lab/rider.py` `confidence`): one score 0-100 per direction on the same closed 5-minute bar. Each factor
  votes with (+1) / against (-1) / neutral (0) / no view: breakout, trend day, the families (EMA 9/21 trend, momentum,
  higher lows / lower highs, VWAP side, order flow, option thrust, the EMA videos), not chasing, move vs decay, a
  tradable option, strength vs Nifty, and what only the live engine knows: Ghanshyam's points (his strategy file on
  Nifty / Bank Nifty), the other named strategies (library, books, strategy files, fusions) that fired on the symbol
  in the last 15 minutes, MindGame's 5-minute buyer / seller lean (only for a direction with a trigger, time-capped)
  and the candle forecast. Score = 50 + 50 x weighted net vote / weights with a view (50 = as much for as against).
  Labels at the rules' min 75 (ok) and 85 (strong): a signal that passes Trend Rider's own checks already scores about
  75-90 (19 Nov replay: 77 / 82 / 89 at the 10th / 50th / 90th percentile), so these split the signals that pass.
- **Same scan, same bar:** the strategies (Ghanshyam included) are checked first in the 5-minute scan and recorded in
  the engine's confluence record; Trend Rider runs right after and reads them, so they are on the same bar.
- **Bullet** (`rules/buy_setup.json` "confidence"): weights, min, strong; `use_in_decision` **false**. Shown and
  recorded, the decision is exactly 2.84's.
- **Shown:** the alert says "Confidence 72/100 (strong): saath ...; khilaaf ..." and carries the votes; a seventh
  sub-chart "Confidence" (calls / puts, min and 50 lines; on by default); the reading card's "Confidence" line (both
  sides, with / against / no view, Ghanshyam's and the strategies' counts).
- **Graded on the live record:** the Strategy Lab panel shows the graded Trend Rider trial alerts split strong / ok /
  weak (signals, reached target, average R). Confidence may gate entries only if strong beats weak there and Mandeep
  says so. There is no Lab way for it: what it adds exists only live, and the factors the Lab can see score 80-90 on
  every signal that passes anyway (19 Nov: 67 of 67 above 79).
- **19 Nov replay (one day):** 67 signals, all with a confidence; MindGame voted on 46 (45 with), Ghanshyam on none (his
  rules fired once on Nifty before 11:00, not near a Trend Rider signal), the candle forecast on none (at the bar close
  the new candle's forecast is not out yet). By score: under 80 n 20, 10% reached target, +0.19 R; 80-85 n 32, 12%,
  +0.28 R; 85+ n 15, 27%, +0.25 R. Not proven: the live record decides. A pass takes ~0.45 s (MindGame capped at
  1.5 s a pass, only where the setup passes).
- Regression: as-live signals on 19 Nov identical (224 of 224 symbol-days). Tests: `tests/test_ema_videos.py` (+4).

## 2.89: The 5 EMA and 10 EMA videos inside Trend Rider, on trial (22 Nov 2026)
- **Mandeep (22 Nov):** "jo 10 EMA or 5 EMA wali transcript thi uska bhi kuch use hua hai? ... saare factors ke sath ye
  bhi include karo jo transcript me hai". Until now: both videos were built in Tanu (13 Nov, research 0004 / 0005) and
  lost on 524 days of real option prices (5 EMA puts -₹137, calls -₹276, 10 EMA -₹229 a trade; random entry -₹349);
  when Tanu was removed (2.78) they were not copied, so Trend Rider did not use them.
- **Gun** (`lab/rider.py`, rules copied from Tanu's `engine/tf.py`, judged on closed 5-minute bars):
  - `ema_alert(b, n, k)`: the 5 EMA alert candle on k x 5-minute candles. A candle closing above the EMA with its low
    off it is a put-side alert (a later such candle replaces it); a break of its low in the next candle fires a put,
    stop = the alert's high; the mirror for calls. An alert lasts one candle.
  - `ema_pullback(b, n, k)`: the 10 EMA trend pullback. Above the EMA a red candle whose low stays off it; a break of
    its high in the next candle fires a call, stop = the EMA; the mirror (green below, break of its low) for puts.
  - `tf_groups` (15-minute candles from 5-minute bars, aligned to 09:15); `ema_videos` = both, with the bullets.
  - Exit (`lab/rider_exit.py`): `trail_mode` "ema" = the 10 EMA video's trail (after +1R the stop sits at entry;
    from 1:2 it follows the 10 EMA of the 5-minute closes). Default "atr" = exactly 2.85.
- **Bullets** (`rules/buy_setup.json` "ema_videos"): puts on 5-minute candles, calls on 15-minute (as the video), 10 EMA
  on 5-minute; a sixth agreement family "ema" = a video trigger in that direction within the last 3 bars.
  `count_in_agreement` and `as_trigger` are **false**: computed, recorded and shown, the decision is exactly 2.84's.
- **Live:** every bar's row has the distance from the 5 / 10 EMA (ATRs), what fired and the family vote; the alert
  carries them; the paper plan carries the setup's 10 EMA.
- **Chart:** a sixth sub-chart "EMA videos" (close vs 5 EMA and vs 10 EMA in ATRs, 5E / 10E marks where a rule fired);
  the reading card has an "EMA videos" line (what fired, which side the family agrees with, counted or not).
- **Lab** (`lab/rider_lab.py`, nightly): one reading, three entry ways per bar: as live, + the EMA family counted
  ("ema:"), + an EMA trigger standing in for a missing breakout ("trig:"); each also with the 10 EMA trail ("_t10").
  Signal cache rebuilt once (new format). The Strategy Lab panel shows those rows next to as live and the bench exit.
- **Regression:** on the 19 Nov days (224 symbols) the as-live signals are identical to 2.88 (224 of 224 symbol-days)
  and its result is the same (+₹17,274 on 52 trades). The other ways that day: EMA family counted 56 trades
  +₹16,303; EMA trigger 65 trades +₹17,320; 10 EMA trail +₹19,367 (as live entries), bench exit -₹28,310. One day.
- Tests: `tests/test_ema_videos.py` (7); Trend Rider tests updated.

## 2.88: Trades on a day without an NSE session are void (22 Nov 2026)
- **Why:** Mandeep's status check (22 Nov): 10 Nov 2026 was an NSE holiday, yet the main paper account shows -₹22,753
  of trades that day (opened on stale prices before 2.48 checked the NSE calendar). They are not real results.
- **What** (gun, `live/voidday.py`, once at every start, idempotent): a paper trade of the real market whose day had
  no NSE session (weekend or holiday, `live/session.py`; a special session such as Muhurat counts as a session) gets
  status "void" and "void: no NSE session that day" in its reason; a test-bench trade of such a day moves to the source
  "<source>|void". Nothing is deleted. Every money figure counts only closed / open trades of its own source, so void
  trades leave the accounts (main and extra), free money, the bench board, the strict test and the multiverse.
  Practice sources (sim, replay) are left alone. The start log says how many trades were voided and which days.
- Tests: `tests/test_voidday.py` (3).

## 2.87: Trend Rider tested on the Lab's history, by days (22 Nov 2026)
- **Why:** the 19 Nov replay was one day. Before any Trend Rider number changes, the setup and its exit are measured on
  every day of the Lab's option history (the year of stocks and indices; five years of Nifty / Bank Nifty once that
  archive is there). Mandeep: "baaki jo pending the ... ek ke baad ek khud karna".
- **Gun** (`lab/rider_lab.py`, Lab job "rider" in `lab/proc.py`, outside the Lab table build): the underlying's
  1-minute closes become 5-minute bars and the live setup (`lab/rider.py`) is read at each closed bar as live (first
  look 09:30, the windows, 2 signals a symbol a day 15 minutes apart). Entry: the at-the-money option at the bar's
  last minute + the Lab's slippage. Exit: the Trend Rider exit (`lab/rider_exit.py`) fed every minute; out at the
  minute's close - slippage; real charges, 1 lot (rules/lots.json). The same entries also exit the bench way
  (+30% / -20% / 60 min) as the yardstick.
- **Proxy, said on the page:** the Lab has no volume, bid / ask or order flow and no live greeks, so VWAP is
  time-weighted, flow and option thrust are unknown (at most 4 of 6 families can agree), delta 0.5, the theta
  stand-in.
- **Variants:** first look 09:30 (live) / 09:45 / 10:00 × no move after 3 (live) / 4 / 6 bars / never × emergency
  -35% (live) / -25% = 24, plus the bench exit.
- **Grading by days** (a day's trades are not independent): ₹ a day for 1 lot of each signal, t, the one-sided 95%
  lower bound, green days. The choice is made on the first 80% of days only; the last 20% (holdout) is never used to
  choose. Walk-forward: each month is traded by the way that was best on the months before it (3+ months, 20+ days).
- **Reports only:** nothing changes a rule, the live setup or a paper account; a change needs Mandeep's OK and a
  holdout win (CLAUDE.md champion vs challenger).
- **Nightly:** after the ML strategies (and on the 5-year archive after its Lab round), in its own low-priority
  process, waiting / frozen in market hours (2.80). Signals are cached per symbol and day (`data/lab/rider_signals.json`,
  rebuilt when the setup's code or entry numbers change), so a night reads only new days. Strategy Lab page: a
  "Trend Rider on the Lab's history" panel (as live, bench exit, best on train; all days, holdout, walk-forward) and
  Run now. System page: a new check.
- **Smoke run on 19 Nov** (the recording rebuilt as Lab days for 224 symbols; no yesterday's levels in a recording):
  52 signals (live had 66), 16 ms a symbol-day (a year of ~50 symbols: a few minutes). Trend Rider exit +₹17,274
  (14 won), bench exit -₹28,310, without the no-move exit +₹6,460, first look 09:45 -₹18,671. One day again: the
  year decides.
- Lab regression: identical by construction (no file of the Lab table build changed). Tests: `tests/test_rider_lab.py` (7).

## 2.86: Trend Rider sub-charts under the candles and its reading card (22 Nov 2026)
- **Mandeep (22 Nov):** "candle chart ke niche jo sub charts hain system unpar sab par sabkuch apply karre or analyse
  kare taaki main par dependent na ho or main chart clean rahe ... main chart ke side mein jo bhi analysis ya text hain
  vo bhi subchart ki reading se system lele".
- **Chart page, five sub-charts under the candles** (Indicators & levels → "Trend Rider: …"; agreement and option on by
  default, the rest one click away; intraday timeframes only; nothing is drawn on the candles' pane):
  - Trend & day: the trend-day score (line, its 50 bar dashed) and the distance from VWAP in ATRs (bars).
  - Breakout & chase: breakout quality when a level breaks (green up / red down bars, 55 bar) and the chase meter of
    that side (late above 65).
  - Flow: bid/ask + order-flow imbalance (bars, + = buyers) and strength vs Nifty.
  - Option: move vs decay for the call and the put (1 = worth it) and their tradability (dashed).
  - Agreement strip: how many families agree for calls (up) and puts (down), the 3 bar, and CALL / PUT marks where
    the whole setup passed.
  Each 5-minute reading sits on the bar it falls in, so the panes line up on 1m, 3m, 15m, 30m and 1H too.
- **Side card "Trend Rider reading"** (top of the chart's side column): the decision on the last closed bar (passes:
  which option, trigger and stop; or no trade and the first failed checks) and one line per sub-chart, from the same
  server numbers the sub-charts plot (`/api/live/rider/{sym}`: the rows of `live/rider.py`, the latest reading and
  the limits from `rules/buy_setup.json`).
- Side cards of the chart page are fetched again when you change timeframe (before, the engine eval card could stay
  empty for up to 20 seconds).
- Headless check on the 19 Nov replay (Nifty, TVS Motor; 1440 and 390 wide; light and dark; 5m, 1m, 15m, 1D): no
  console errors, no sideways scroll. Tests: `tests/test_rider_ui.py` (3).

## 2.85: Trend Rider exit and its own paper account, on trial (22 Nov 2026)
- **Mandeep (22 Nov):** "loss less ho, time limit tak sirf premium na ghista rahe agar koi movement ka chance nahi hai
  toh, reversal ho toh trail humara profit bachaye rakhe but ... ye nahi ki sl hit karwake aage ka achha move na le
  paaye. trade ka initial stoploss bhi achhi strong or confident ho", 1 lot, the capital chosen in the app, then
  "Karo ... ek ke baad ek khud karna".
- **Exit (gun, `lab/rider_exit.py`; outside the Lab table build, so no Lab table rebuild):** judged on 5-minute
  closes of the index / stock, never on a wick. (1) First stop beyond the broken level (or the breakout candle) +
  0.35 ATR. (2) At +1R the stop moves to entry: with 1 lot there is nothing to book half of, so locking is the
  booking. (3) Then a trail 2.5 ATR behind the best price, tightened to 1.5 ATR only when the closed candles show 2
  reversal signs (a rejection candle, two closes against, a close beyond the previous bar's far end): an ordinary
  pullback does not shake it out. (4) No move: 3 closes after entry, under 0.3 ATR of progress and the option not
  above entry, out (the premium does not melt to a time limit). (5) Emergency stop -35% on the premium, any tick.
  (6) Out by 15:10. The bar being built from ticks stays in memory, so the 0.25-second exit check writes the plan
  only when a bar closes.
- **Paper account "Trend Rider"** (`rules/paper_books.json` "rider", bullet): takes only Trend Rider signals, buys
  the suggested option, 1 lot, money = the capital set in the app, at most 5 open and 15 a day, the main account's
  daily loss limit. It follows the stop on the same price the setup's 5-minute bars use (the index / stock itself,
  not the future); a signal whose price is already through its stop is skipped. Never touches the main account,
  Telegram or Focus; the signal stays a trial (graded and on the test bench as in 2.84).
- **Re-entry:** signals now 15 minutes apart (was 30), still at most 2 a symbol a day: the second one is the
  re-entry after a stop (one open trade a symbol at a time).
- **Bullets:** `rules/buy_setup.json` "exit" (every number above) and "cooldown_min" 15; registry cooldown 15.
- **Replay check (19 Nov, the Mac's recording, one trend-up day; honest):** the account took 14 of 66 signals
  (the 09:30 burst filled the 5 slots; the daily loss limit and one-trade-a-symbol did the rest). Result -₹3,087
  (3 won). On the same 14 signals the test bench's buy with +30% / -20% / 60 min made +₹2,428 and holding to the
  day's end lost -₹14,379. What the exit did: TVS Motor +₹5,513 by trailing (bench +₹3,871 at its fixed target);
  no-move cut 5 losers smaller (Trent -₹114 vs -₹2,068); but no-move also cut TECHM at -14% before it ran to +27%
  (-₹2,452 vs +₹4,434), and Nifty's put fell 37% in 12 minutes, so the emergency stop (-35%) lost more than the
  bench's -20%. A second run with 10 slots took 11 trades, 10 of them at 09:30 (mostly puts on an up day), and lost
  -₹15,223: correlated first-bar signals, so the 5-slot limit stays. One day decides nothing: the Lab test (next)
  measures no-move after 3 / 4 / 6 bars, the emergency level and a later first window on a year of data before
  anything changes.
- System page: a new check (Trend Rider exit and paper account). Tests: `tests/test_rider_exit.py` (13).

## 2.84: Trend Rider v1, the option-buying setup, on trial (22 Nov 2026)
- **Mandeep (22 Nov):** "ek achhi option buying ka set-up banana hai ... saare FNO stocks and index ... loss less ho
  ... initial stoploss bhi achhi strong or confident ho", then "Karo". Plan: the doc "Option Buying Setup v1" and the
  project doc claude/buying_setup_plan.md (from the 5-19 Nov bench data: index option buys +0.04% a trade vs stock
  options -2.58%; breakout triggers, the first hour, opening-drive days and VWAP side did best).
- **Gun** (`lab/rider.py`, shared with the coming Lab test): Trend-Day Score (initial balance vs the day's ATR,
  opening drive, extension beyond the opening range, closes on one side of VWAP, VWAP lean), VWAP Pull-Go (side,
  distance and lean in ATRs; TWAP for an index), Breakout Quality (fresh break or break-and-retest of the day high /
  low, opening range, inside bar or yesterday's high / low: how clear, body, room to the next level, earlier tests),
  Chase Meter (how stretched: EMA 20 distance, closes in a row, last candle vs ATR, day range vs normal), Agreement
  (trend, momentum, structure, VWAP, flow, the option: how many families agree), Relative Strength vs NIFTY, Move vs
  Decay (the likely move over 45 min x delta against theta, half the spread and charges; above 1 = worth it),
  Tradability (spread, one lot against the account's capital, event day, ban list), Flow (bid/ask quantity
  imbalance and the order-flow change on the futures) and Option Thrust (the option's move against what delta says).
  The decision needs a breakout of quality 55+, trend-day score 50+, the right side of VWAP, chase 65 or less, 3+
  families, move vs decay 1+, tradability 40+, inside 09:20-10:15 or 11:15-13:15. The first stop is beyond the broken
  level (or the breakout candle) plus 0.35 ATR, judged on closes; a stop that would risk more than 30% of the premium
  skips the trade.
- **Live** (`live/rider.py`): every index and F&O stock at each closed 5-minute bar, inside the 5-minute scan (its own
  thread since 2.81); per-symbol readings and a row per bar are kept for the coming sub-charts. A passing setup is a
  trial alert ("trend_rider", shadow): recorded, graded on its levels (live/trials.py) and paper-tested on the test
  bench. Nothing you see or trade changes. At most 2 signals a symbol a day, 30 minutes apart.
- **Bullets:** every number in `rules/buy_setup.json` (valid from 23 Nov); a missing or broken file means the
  defaults, a symbol's bad data is logged and skipped.
- **Replay check (19 Nov, the Mac's recording, a trend-up day):** 63 trial signals over 224 symbols (49 of them
  09:20-10:15), graded on their levels: 12 hit, 23 missed, 28 timed out, average +0.23R. On the test bench the same
  signals bought ATM averaged +4.4% a trade (51% won) against -4.0% for every other alert's ATM buy that day (6,312
  trades). One day only: the Lab test and live trial decide. Move vs decay mostly passes on index options (it is a
  gate against slow expensive options, not a filter that bites often); the Lab will tune its level. The pass over all
  symbols took 0.39 s.
- System page: a new check (Trend Rider on trial). Tests: `tests/test_rider.py` (9).

## 2.83: Multiverse strict pick rule, in shadow (22 Nov 2026)
- **Mandeep (22 Nov):** "Go", after checking the evening AI analyst's three flags (22 Nov note):
  - "A test-bench rule leaked into regime picks": it shows (quiet day: "Library / book rule (test bench only)",
    166 trades), but nothing leaks. Regime picks are display only, and the Multiverse pick paper account takes
    test-bench signals by design. The weakness is that this pick stands on 2 days.
  - "The lcb ignores that trades cluster by day": not so in the code. The bound already uses the larger of the
    per-signal and the per-day (cluster) error, with Student's t on the number of days. But with 2-4 very uneven days
    one big day can still carry a timeline. The 5 live picks stand on 4-9 days, one green on only 4 of 8; the usual
    walk-forward's +16.88% comes from one day (19 Nov +49%); without it, -0.95%.
  - "Brain AUC under 0.5: flipped label": no. On data with a planted edge the brain gives AUC 0.65-0.73 and its top
    10% beats all signals every day. On the real 8 unseen days its AUC averages 0.48 (above 0.5 on 4): noise, no edge
    yet. It is already "on trial", information only, never a filter.
- **Strict rule** (`lab/multiverse.py` `day_lcb_table`, `strict_table`; bullet `rules/multiverse.json` "strict"):
  a timeline needs 5+ days with trades, green on 60%+ of them, and is ranked by the lower of the usual bound and a
  day-level bound where every day's average counts once (a day with 40 signals is one day, like a day with 1). Its
  best list, would-be paper picks, best by day type and its own walk-forward (with the usual picks on the same days,
  like for like) are shown on the Multiverse panel. **Shadow only:** the Multiverse pick paper account keeps the usual
  picks until Mandeep says switch.
- **Results do not move:** on an 8-day test universe the new code's usual outputs (best, luck, champion, by day type,
  live picks, walk-forward, verdict table) are identical to 2.82's; the strict picks are extra keys. Test: a timeline
  with 40 winners on one day and one loser on each of 6 other days gets a usual bound of +32% and a day-level bound of
  -28%: the usual rule picks it, the strict rule picks the steady one (green 6 of 6).
- Every pick also shows its day-level bound ("every day once"); the Multiverse pick list shows its green days.
- Fixed: the walk-forward's "main account's way" printed float32 noise (-1.309999942779541); now -1.31.
- System page: a new check (strict rule in shadow). Tests: `tests/test_2_83.py` (4).

## 2.82: the ML strategies' gradient-boosted trees run again (22 Nov 2026)
- **Mandeep (22 Nov):** "Karo" (fix the ML "hgb" error from the 22 Nov check).
- **What failed:** every nightly ML round since 6 Nov logged "ML hgb / std (swing, atr2r, be3r): window shape
  cannot be larger than input array shape" (13 nights x 4 exits on the Mac), so only logistic regression and random
  forest were tested. Cause: VIX is in the 1-year Lab bar table only from 5 Aug 2026 (72 of 529 days), so the VIX input
  is completely empty in the TRAIN part, and scikit-learn 1.9 (on the Mac: 1.9.1) refuses an all-missing column in
  gradient-boosted trees. Logistic regression and random forest already skip such a column (their imputer drops it).
- **Fix** (`lab/mlsafe.py` `KeepSeen`, used by `lab/mlstrat.py`): inputs with no value in the training rows are left out
  of the trees, and the same inputs are left out when a saved model scores live. Older scikit-learn gave such a column no
  splits, so the trees are identical to trees trained without it (checked in `tests/test_2_82.py`, bit-for-bit). Inputs
  with some values are untouched. Saved models of the other two kinds are unchanged.
- **What moves:** the next ML round tests 24 more versions (3 models instead of 2); a trees model still has to pass
  validation and holdout like any other before it can fire live (paper only). No Lab rule scoring changed.
- **Found on the way:** the VIX input carries nothing for the ML models yet (empty before Aug 2026 in TRAIN). Filling
  VIX history into the bar table would give it a chance; not part of this release.
- System page: a new check (ML trees accept an input empty in TRAIN). Tests: `tests/test_2_82.py` (4; the
  empty-VIX test fails on 2.81 with the Mac's exact error).

## 2.81: the scorecard and the 5-minute scan no longer hold up the live loop (22 Nov 2026)
- **Mandeep (22 Nov):** "go with it" (2.81 from the 22 Nov check: the analysis loop, which raises alerts and runs the
  alert tracker, test bench and strategy desk every second, stopped for 2-6 s every 5 minutes on the scorecard and for
  5-8 s at most 5-minute bar closes on the setup / Lab rules scan; 19 Nov log: "Slow analysis pass 10.0 s (Setup / Lab
  rules scan 8.0 s)"). Paper stop / target exits were not affected: they have run in their own watcher since 2.71.
- **Scorecard** (`live/record.py` `scorecard`): reads only the 7 columns it uses instead of every column. It used to
  load and sort each alert's stored facts too (38,000 rows, 39 MB on the Mac). Same rows, same order, same result:
  checked on a copy of the Mac's live.db (5,000 of 5,000 rows identical, in order) and in `tests/test_2_81.py`; the
  query took 0.08 s instead of 0.44 s on that copy. The 5-minute refresh also runs in its own short thread
  (`stats-worker`): the new scorecard replaces the old one in one step, and a refresh is never started twice.
- **5-minute setup / Lab rules scan** (`LiveEngine._scan_bg`, `ChartData.due`): on the live market it runs in its own
  short thread (`scan-worker`): the same scan of the same closed bar with the same time. The alerts it finds are queued
  and raised by the loop itself within a second, in the order found, so no alert is raised from a new thread.
  Never two scans at once; at the close the day waits for a running scan. A replay or the simulator keeps the scan
  inside the loop, step by step. Setting: `config.yaml` live `scan_in_background` (default true; false = as before).
  The off-by-default range-day paper straddle now takes the paper lock (the scan may run beside the paper watcher).
- **Replay check (19 Nov, the Mac's current Lab rules: 109 promoted + 52 five-year):** two runs with the scan inside the
  loop agree on 1,438 of about 1,470 scan alerts (a replay is not exact from run to run); the scan in its own thread
  agrees with them on 1,434 and 1,435, the same as one ordinary run with another. The few that differ are the same
  stock and setup a few minutes apart, around an alert cooldown. The scan itself took 0.6-2.9 s here.
- System page: a new check (scorecard and scan off the loop); the speed line shows the last scan and scorecard times.
- Tests: `tests/test_2_81.py` (6); full suite 538 passed (incl. test_no_clash). No Lab code changed, so the Lab
  regression is untouched. System page checked headless at desktop and phone width, light and dark.

## 2.80: the nightly Lab stays out of market hours and only prices new days (22 Nov 2026)
- **Mandeep (22 Nov):** "okay we will go with 2.80 build it", after the 22 Nov check showed the nightly Lab still
  running into market hours on 16, 18, 19 and 20 Nov, and the 5-year Lab rebuilding every stock from scratch each night
  (ICICIBANK 8 times since 7 Nov, one new day each time); its table has not finished since 10 Nov.
- **Market-hours pause** (`lab/proc.py`, `LiveEngine.lab_paused`): the nightly chain (mass search, day-type, Lab round,
  situation picker, ML strategies, the 5-year Lab), the trade journeys and the multiverse wait before starting, or are
  frozen if running, from 15 minutes before an NSE session opens to 5 minutes after it closes (special sessions too),
  then continue where they were: nothing is lost or redone. Runs started by hand never pause. A frozen job is woken and
  ended if the app quits. Settings: `config.yaml` lab `pause_in_market`, `pause_before_min`, `resume_after_min`. The
  System page shows "Nightly Lab (automatic): paused for market hours".
- **Only new days are priced** (`lab/factory.py` `_build_sym_cached`): each symbol's rows are kept in
  `lab/bars_cache/` with what they were built from (each day's data, its context, the build's code and settings).
  Each night only new days, days whose data changed and days whose context moved (e.g. the day before a new expiry)
  are priced; unchanged history files are not even read. A change to the build's code, strike / exit settings or
  cost rates prices that symbol again in full. Progress is kept per symbol, so an interrupted build continues the
  next night instead of starting over.
- **Results do not move:** on the same data the new full build equals the old code's build, and the cached build
  equals a full build after a new day and after an old day's data changes (synthetic history and a real ICICIBANK
  5-year sample from the Mac: 121 days, 5,281 rows × 190 columns, identical including column order). Real sample,
  one new day: **2.0 s instead of 16.7 s** (1 day priced, 120 kept).
- **Lab regression:** compared function by function with 2.79, only `build` and `day_table` changed (`day_table` gives
  the same table when called as before); `Book`, `score`, `validate` and everything they use are identical, so every
  saved rule (data/lab/factory.json) scores exactly as before on the same table. The 487 MB table is too big for this
  release's remote check, so the rescoring itself runs on the Mac (`python3 tools/lab_regression.py`).
- Tests: 532 passed (full suite incl. test_no_clash); System page checked headless at desktop and phone width, light
  and dark: no console errors, no sideways scroll.
- The first night after the update prices everything once (it builds the cache, like one full build); from then on it
  is the new days only. The cache takes about as much disk as the table itself (the 5-year one ~0.5 GB).
- New tests: `tests/test_lab_pause.py` (4), `tests/test_bars_cache.py` (3). System & logins has two new checks.

## 2.79: the week's bugs fixed (22 Nov 2026)
From the 22 Nov check of the Mac's log (16 to 20 Nov) and the System page. Mandeep: "go with it".
- **The Telegram bot token is never written anywhere any more.** A failed Telegram send used to put the bot's address,
  token included, into the log; from there it showed on the System page and went into the evening analyst's notes
  for the AI (16 and 17 Nov). Every log line is now masked (screen, `data/logs/app.log`, System page, AI notes), and a
  send without internet logs just "Telegram not sent: no internet". **Make a new bot token in BotFather** and enter
  it in the app: the old one has been in those places.
- **Telegram never loses a message to a stray "<".** The evening analyst's 22 Nov report was refused ("Unsupported start
  tag 0.9x"). The analyst's and the market brain's AI words are escaped now, and any message Telegram cannot read as
  HTML is sent again as plain text.
- **The daily summary never repeats an earlier day.** On 20 Nov (scanner never started) it said "0 MB recorded, 3,217
  option chains, 192 headlines, 52,687 test-bench trades": 19 Nov's counts. Now: "the live scanner did not run today".
- **"Live speed" is no longer red after the close** (it read the last session's stopped feed), so the System page is
  not "bad" every evening for nothing.
- **No internet at the start: one line and a back-off.** On 16 Nov the start failed 195 times, a full traceback every
  20 s, and sent 7 "many problems" alerts. Now it logs "No internet: the live scanner could not start" once (again at
  most every 10 minutes), retries after 1, 2, 3 ... up to 5 minutes, and says when the internet is back.
- **GIFT Nifty backs off without internet** (1, 2, 4 ... up to 10 minutes; one log line in 30 minutes at most): it
  wrote 281 lines this week.
- Nothing about alerts, scores, paper trades or the Lab changes. New tests: `tests/test_fixes_279.py` (7).

## 2.78.1: the Paper page never stays blank (17 Nov 2026)
- **Mandeep (17 Nov, 11:55):** the Paper trades page was not loading (empty screen).
- **Why:** the scanner started late that day (11:51; the Mac was asleep / offline from 10:38), so for its first ~6
  minutes it loaded chart history for 220 symbols, filled the morning's candles and ran a first analysis pass of 365 s.
  Every page request took 10-20 s in that time, and the Paper page waited for three of them one after another
  (the accounts, all accounts added up, then the trades) before drawing anything.
- **Now:** the page shows "Loading paper trades…" at once, says after 5 s that the app is busy and the page fills in by
  itself, draws the trades as soon as they arrive, and adds the accounts and the totals when they come (no longer
  waiting for them). A failed request says so and keeps trying. Nothing else changes.

## 2.78: Tanu removed; Stockway is the only app (15 Nov 2026)
- **Mandeep (15 Nov):** "after updating manu just delete the tanu ... now onwards we will only keep original stockway".
- Tanu's useful pieces are in Stockway (2.74 gap fill, 2.75 light / dark theme, 2.76 replay, 2.77 Strict track), so
  its code (`tanu/`) and `Start Tanu.command` are removed. Stockway's own code never imported Tanu, so nothing in the
  app, the alerts, the paper accounts or the Lab changes.
- On the Mac, Tanu's research ledger and measured costs are kept in `data/archive/tanu_2026-11` (experiments are kept).
  Its other files (copies of Stockway's recordings and history, caches, its own Python in `.venv-tanu`) are deleted
  only with Mandeep's OK.

## 2.77: Strict track: strict alerts, a Strict paper account, Explore vs Strict (15 Nov 2026)
- **Mandeep (15 Nov):** "kuch strict karna hai toh hum alage alerts banayenge, alag se us hisaab se trade lenge kyuki
  accountability or comparison se hi best ka pata chalega". Tanu's pass test (ADR-0005) is copied into Stockway
  (`live/strict.py`), run on Stockway's own live test bench.
- **The strict test.** Evidence: the test bench, where every signal is paper-traded in every style at the live ask / bid
  (the spread really paid) with every charge, so the costs are the real ones (Tanu's measured-spread model is not needed:
  the bench fills already are the measurement; time decay is inside the option prices). Measure: R = net after costs ÷
  money at risk. Each alert type + style is split by day into learn (first 80%) and holdout (last 20%, never used to
  choose). It passes only with 30+ learn trades averaging above 0R with t at the multiple-testing bar (Bonferroni over
  every pair with enough trades), 10+ holdout trades still above 0R, and beating the yardstick in both parts.
- **The yardstick: coin flips.** Every 5 minutes of market time a coin picks a symbol and a direction; the test bench
  trades it in every style under its own source (`upstox#coin`). Never an alert, never a paper account, never in the
  bench's own results, the multiverse or the journeys (they read `upstox` only). Until there are enough coin flips the
  yardstick is every signal of that style.
- **Strict alerts.** An alert whose type passed gets a ✅ Strict pill (and a "STRICT" line on Telegram). Nothing else
  about the alert, its score or whether it is sent changes.
- **Strict paper account** (`rules/paper_books.json` "strict"): takes an alert only when its type passed in Buy ATM (the
  style a paper account trades) and the risk check says PASS. Until something passes it stays in cash.
- **Strict track page** (menu, under Paper trades): Explore (the main account) vs the Strict account vs the coin flips
  since the first run, and the full test table with the reason each pair failed (failed ones kept). The test runs by
  itself every weekday evening after 15:40 (`rules/strict.json`), and from the page's "Run the strict test now".
- **Today's honest result** (the Mac's bench, 4 to 13 Nov: 248,157 closed trades, 798 pairs tested, t bar 4.0):
  **nothing passes yet.** Every style loses on average after costs (Buy ATM −0.08R on the learn days, −0.13R on the
  holdout). The closest: candle rectangle breakout 15m sold for the day (learn t 2.9), opening-range breakout sold for
  the day (t 2.1). So the Strict account starts in cash, and the comparison will show whether Explore's many trades or
  Strict's patience does better.
- Nothing else changes: the main account, alerts, the risk check, the other accounts and the Lab are untouched (no Lab
  code changed, so Lab results are identical). A replay keeps its coin flips apart too ("replay#coin", cleared at the
  next replay). System & logins has a "strict" check. New tests: `tests/test_strict.py` (7).

## 2.76: Replay a past day (15 Nov 2026)
- **Mandeep (15 Nov):** "the tanu's features of reply ... also add ... just take from tanu". Tanu's rehearsal idea (a
  past market day played through the whole live path) is now in Stockway, built on Stockway's own recordings.
- **Live → Replay a past day** (next to Run simulator, when the scanner is off): pick a recorded day and a speed (5×,
  10×, 20×, 30×; 10× plays a full day in about 38 minutes). The same scanner, alerts, risk check, paper trades,
  extra paper accounts, test bench and trials run on that day's real prices, on a replay clock.
- **What it plays** (`live/replay.py`): index and stock prices from the day's 1-minute candles (open, the two
  extremes, close inside each minute, so the candles it builds are the recorded ones); futures, options, VIX and Sensex
  from the minute snapshots; full option chains from the recorded chains, never one stamped later than the replay
  clock; that day's headlines as they were seen; that morning's daily history and IV history (cut before the day);
  that day's lot sizes; the previous session's closes. Contracts that expired since come back from the recorded chains.
  Nothing is fetched from a broker for the replayed day.
- **Kept apart like the simulator:** source "replay" for alerts, paper trades, grades, bench and trials (cleared when
  the next replay starts), its own recording folder (`data/replay`, never `data/recordings`), no Telegram, no world
  move alerts of today, no automatic AI notes (no AI calls spent), no model learns from it, never an order. Stopping a
  replay never pauses the live scanner, and the live scanner stops a replay by itself when the next session starts.
- **Honest limits:** one price path per minute, not every tick (an alert that needs seconds-level ticks can differ); world
  markets and FII figures shown are today's; the models in use were trained after that day. So a replay is a rehearsal
  of the system on a real day, not a fair test: the Strategy Lab's holdout stays the fair test.
- A slow computer slows the replay instead of skipping minutes: every replay minute waits (up to 8 s) for one full
  analysis pass. Days with gaps in the recording (13 Nov 09:15-09:19, the restart before 2.74) replay with those gaps.
- Checked on the real 13 Nov recording (224 symbols, 3,404 instruments): 09:15 to 10:24 in 150 s at 30×, 385 alerts and
  paper trades, all under "replay"; nothing written to the real recordings or the real paper book. New tests:
  `tests/test_replay.py`; System & logins has a "replay" check. Nothing else changes (no alert, score, paper rule or
  Lab result of the real market).

## 2.75: light and dark theme, like trading platforms (15 Nov 2026)
- **Mandeep (15 Nov):** "make light and dark theme like trading platforms have ... take from tanu".
- The sun / moon button next to the Stockway name (sidebar on a computer, top bar on a phone) switches the whole app:
  pages, tables, the option chain, and every chart (candles, grid, axes, VWAP / EMA / levels, Plotly charts). Light
  stays the default; the choice is remembered on that browser (copied from Tanu's switch).
- Every colour is now a token in `webapp/static/app.css` (light and dark sets); charts read the same tokens
  (`lwOpts()` and `plotLayout()` in `app.js`). The task panel and toasts stay dark in both themes.
- Checked: all 28 pages in light and dark at 1440 and 390 px: no sideways scroll, no page errors; the switch is
  remembered after a reload. Nothing else changes (no alert, score, paper rule or Lab result).

## 2.74: the day's gaps filled after a restart or a late start (15 Nov 2026)
- **Mandeep (15 Nov):** keep only the original Stockway and copy Tanu's useful pieces into it, starting with "the
  fill gaps from real data feature".
- **Problem:** a restart in the middle of the day started the 1-minute candles again from that minute (13 Nov began
  at 09:19), so VWAP, the opening range, EMAs and every candle-based alert saw only part of the day, and the next save
  of the day's candles replaced the morning in the recording.
- **Now** (`live/gapfill.py`, copied from Tanu's late-start backfill): when the scanner starts after the open it first
  restores today's own recording (the candles of every index and stock saved before the restart, and the last 45
  minutes of every instrument's minute history for OI / price-change alerts), then fetches Upstox's 1-minute intraday
  candles for any minutes still missing, indices first, at most 2 calls a second through the shared Upstox limiter,
  in its own thread (the start, the analysis loop and option chains never wait). A live candle is never replaced. The
  System page's no-clash checks list it; the log says how many minutes were filled.
- Nothing else changes: no alert, score, paper rule or Lab result (Lab code untouched). Tests: 5 new.

## 2.73: market situation picker: the right Lab rule for today's market (13 Nov 2026)

Mandeep, 13 Nov 2026: "why we have to select the rules ... the system should understand the market movement and choose
what is the best for making profit as per the market situation". (Rules were never hand-picked: a rule that passes the
Lab with moderate / strong evidence goes live by itself and switches off by itself after 15+ losing live trades; the
tick box is only an override. What was missing: every rule traded on every kind of day.)

- **Gun** (lab/situation.py; settings rules/situation.json): the market situation of any 5-minute bar from facts known
  at its close: the day so far (quiet / range / trend, against this symbol's typical day by that time; the day-type
  forecaster's definitions), the trade with or against the day's move, VIX (low / mid / high), expiry (expiry day / 1-2
  days / further), the opening gap, the daily trend. Each live rule's Lab trades are split by situation; on the train +
  validation days its average per situation (shrunk toward its own average by 20 trades, so a few lucky trades can't
  decide); a signal is taken when the expected result in today's situation is above zero. The holdout days check it
  (every signal vs the picked ones); then it is learned again on all days for live use. Every night after the Lab
  (Lab job "situation", reading only the columns it needs), once at the first start, or "Learn now".
- **Live**: each Strategy Lab rule alert carries the picker's verdict (take / skip, expected ₹, why); the new paper
  account **Auto pick** takes only Lab-rule signals the picker says fit today (1 lot, own money and rules). The main
  account is unchanged. Strategy Lab page: "Auto pick" panel (holdout proof, each rule's best / worst situations,
  today's situation of Nifty / Bank Nifty and each rule's verdict now). System & logins: its state.
- **First result on the Mac's Lab (honest)**: all 83 live Lab rules are ATM straddle sells (paper selling is off since
  11 Nov, so none of them paper-trades). On the holdout days (11 Jun - 9 Nov 2026) picking did **not** beat taking
  every signal: 2,276 trades ₹8.51L -> 2,047 picked ₹7.45L. These sells made money in every situation (₹ a trade:
  expiry day 803, trend day so far 568, range 458, quiet 467; weakest: gap up 363, gap down 376, daily uptrend 312).
  So the picker stays on trial; the Auto pick account waits for option-buying rules to pass the Lab. VIX could not be
  used yet (the table has it on a quarter of the bars, none in the learning days).
- Lab Book gets an optional `feats` (only the facts a job needs); the default is unchanged (Lab regression identical).
- Tests: test_2_73; full suite; Lab regression identical; headless desktop + phone clean.

## 2.72: no waiting anywhere: network off the analysis loop, history before the first scan, every pass timed (12 Nov 2026)

Mandeep, 12 Nov 2026 (13:27): "ek baar sabhi jagah puri app mein check karlo aisi delays dobara na aaye". The whole
app checked for places where prices, alerts or paper trades could wait. Paper only; market data only; the analysis
itself is unchanged (same rules, same data, only not waiting).

- **Network off the analysis loop**: the option chains of the indices (every 3-6 min) and the next-expiry chains were
  fetched inside the loop, and every newly streamed option (strike window moves, a new paper trade) waited for a REST
  quote first; a slow answer or a busy Upstox limit (it can wait minutes) held up alerts and paper exits. Now they
  run in one background worker (each job queued once); a new option streams at once and its REST quote never
  overwrites a newer live price; an expired login still stops the scanner as before.
- **History before the first scan**: the earlier days' 5-minute bars the Lab rules need (timeframe facts) were fetched
  on the first 5-minute scan of the day, symbol by symbol, inside the loop. Now fetched in a background thread right
  when the scanner starts (same data, earlier).
- **Every analysis pass timed**: a pass of 2 s or more records (and logs, at most every 5 min) its slowest parts;
  System & logins shows the pass time, 95% time, the last slow pass, the pages' refresh time and the network worker.
- **Delay warning**: prices more than 5 s behind Upstox for 30 s -> a warning on the app, in the log and on Telegram
  (once), and an all-clear when back. Slow passes (95% above 5 s) are logged with their slowest parts.
- **Pushed to the pages** (websocket /ws/events, ~0.2 s): new alerts (pop-up, sound, Live page) and paper trade
  opens / closes (Paper trades and Ghanshyam pages refresh at once; the P&L in the menu). Before: the next refresh
  (1-4 s) plus the snapshot's own time (~1.5 s). The snapshot's paper summary is worked out at most once a second.
- Already fast (checked): chart (/ws/ticks), Live page prices (/ws/prices), paper and chain quotes (/ws/quotes), the
  Upstox feed (own process, 2.71), Telegram (own thread), Dhan order book and Kite backup (websockets).
- Tests: test_2_72; full suite; Lab regression identical; headless desktop + phone clean.

## 2.71: faster live prices: the feed in its own process, fast paper exits, live quotes on the pages (12 Nov 2026)

Mandeep, 12 Nov 2026 (12:44): "paper trading is not fetching the options price as the real movement ... the data coming
from all the sources should be as fast as possible. Use websockets where it can be." Paper only; market data only.

- **Why it was slow**: the app's log showed the Upstox feed cut every 10-15 minutes in the morning (09:23, 09:33,
  09:48, 10:02 "Connection reset by peer"; at 09:33 "449 of 449 ... no price update for minutes"; 47 feed errors in
  the log). The feed's reader shared one Python process with the whole analysis; when the analysis was busy the
  reader fell behind, Upstox's buffer filled, the server cut the connection and prices froze until it reconnected.
- **Upstox feed in its own process** (live/feedproc.py, gun): the websocket, pings, reading, decoding and reconnects run
  in a separate process that does nothing else; the app gets ready ticks through a pipe. Restarted (and
  re-subscribed) if it dies; the old in-process reader takes over if it cannot run. Setting `live.feed_reader`
  ("process", or "thread" for the old way). Python also lets the price threads in every 1 ms instead of 5
  (`live.gil_switch_ms`).
- **Fast paper exits**: every account's open trades are checked against their stop / target / trail every 0.25 s
  (`live.paper_watch_ms`), not once per full analysis pass (which can take seconds); only changed peaks are written;
  a trade is never closed twice (lock).
- **Live quotes to the pages** (websocket /ws/quotes, ~0.2 s): the Paper trades page's "Now" and P&L move live in place;
  the option chain's streamed strikes show their live price (dotted underline; "N prices live"); the chain view puts
  the streamed price, bid / ask, OI and volume on top of its 20-second snapshot.
- **System & logins**: "Live speed": feed reader mode, pipe delay, Upstox data delay (red above 3 s), paper check time.
- Tests: test_2_71 (a local Upstox-like websocket server: ticks, re-subscribe, restart after the process dies,
  fallback); full suite; Lab regression identical; headless desktop + phone clean.

## 2.70.1: a stock's seconds chart starts at once (12 Nov 2026)

Mandeep, 12 Nov 2026 (KALYANKJIL 15s chart stayed on "No seconds prices yet"): per-second prices were kept for the
indices only, and a stock's seconds chart never opened its live stream while it was empty, so nothing started them.
Now opening a 5s / 15s / 30s chart starts that symbol's per-second prices at once (the current price is the first
candle); the next try (6 s) draws the chart and the stream keeps it live. Seconds history still starts when the chart
is first opened that day. Tests: test_2_70_1; full suite; Lab regression identical.

## 2.70: MindGame (buyer / seller scene on every timeframe), 4H and 1W charts (12 Nov 2026)

Mandeep, 12 Nov 2026 (02:50): show the buyer / seller scene on 1m / 3m / 5m on the main chart, and on the charts below
5m / 15m / 1H / 4H (replaces 75m everywhere) / 1D / 1W (long moves, strongest resistance, all-time high), each laid out
like the main chart with only its own timeframe's messages on the right. On trial: no alert, no paper trade.

- **MindGame** (live/mindgame.py, gun; rules/mindgame.json, 14 bullets from the Ghanshyam course): every behaviour is
  ACTIVITY, measured in the symbol's own typical candle on that timeframe (no fixed points, his rule): a straight run
  into a level (trap risk), a rest at the level then a strong break (real breakout), lows / highs holding, a tight
  range of small candles and the break that traps the other side, a slow weak move (someone absorbing), a side
  leaving, a confirmed hammer / star (only after a strong move), a retest, the gap, the OI strike, yesterday's close.
  Several at once are combined (bigger timeframes weigh more) into one short message: AI (fast tier, its own 60 a
  day, only when the scene changes) or the system's own lines when AI is not there. A failing check is skipped and
  named; the rest keep running.
- **Record**: every behaviour that newly shows on a closed candle is written down (live.db `mind_reads`) and graded a
  few candles later: right = a typical candle its way first, wrong = against first; a coin flip scores ~50%. The
  engine records Nifty / Bank Nifty 1m / 3m / 5m / 15m every minute in its own thread; 1H and up when the charts are
  open. Alerts only once a bullet's record is positive (Mandeep); none is on.
- **5-year check** (Bank Nifty Aug 2021 - Oct 2026, minute prices; right % of decided, coin flip 49.9% / 49.0%):
  better than a coin flip: gap booking 56% (5m, 123) / 57% (15m, 85), straight run = trap 53% (5m, 2,126), range
  break 58% on 15m (264). Worse: "most of the fall taken back -> reaches the high" 40% / 37% (the opposite happens),
  above / below yesterday's close 42% / 47%, range break on 5m 43%, rest-then-break 45% / 47%. Shown beside each
  behaviour; the weak ones weigh less in the combined reading. All kept on trial (failed ones recorded, not deleted).
- **Charts below the main chart**: 5m, 15m, 1H, 4H (09:15-13:15, 13:15-15:30), 1D, 1W; each full width with its scene,
  trend, support / resistance on the right (stacked on a phone); the weekly adds the all-time high, 52-week high / low
  and the strongest resistance / support (the band most weekly highs / lows of 3 years stopped at). 75m kept only for
  old links and the candle scanner's running trial (hidden on screen; its records kept); the candle scanner adds 4H.
- Tests: test_2_70 (18), full suite + test_no_clash; Lab regression identical; headless desktop + phone clean.

## 2.69: Ghanshyam section, paper totals and exits, seconds chart, faster Live page (12 Nov 2026)

Mandeep, 12 Nov 2026 (01:40). All paper only; broker APIs for market data only.

- **Ghanshyam section** (new page, under Trade today): his own paper account (rules/paper_books.json `ghanshyam`) that
  takes only his strategy-file signals on Nifty and Bank Nifty (1 lot, once per strategy, symbol and day, the main
  account's paper rules); a strategy accountability table (Lab 5-year / 1-year, test bench live, the account, one
  honest line each); every signal as a list with an expand button; a one-click "Load Ghanshyam's strategies".
- **One Ghanshyam file** (`rules/strategy_files/ghanshyam_course.json` v2, 25 strategies, 90 Lab rules): the 9:20
  interview file merged in, keeping the versions that did best in the 5-year Lab (920-E: yesterday's high / low taken
  out in the first candle with the trend, +₹104 / +430 / +843 per trade) plus the course's big-gap rule and the plain
  break as control; 920-A to D left out (they lost; recorded in the notes). Course fixes: Fibonacci only after a 1%+
  fall (5-year check: swing exit +₹643 / +20 / +917 vs negative at 0.5%); 2:20 "middle" = the 5 candles before it, as
  he said (standard exit +₹128 / +21 / +454, all three periods positive; the 13:00-14:15 version kept as data
  version); breakouts need 3+ touches, a wait and no long run (new facts; the check says this loses: kept on trial).
  Nothing passes the Lab bar yet.
- **Gun**: `lv_brk`, `lv_touches`, `lv_pause`, `lv_run`, `pm_edge5` (lab/pafacts.py); strategy-file signals reach
  paper accounts that ask for them (`pack_prefix`), tagged with the strategy (`mode = pack:<id>`); `packs.bench_variant`
  shared by the live scan and the page (same ids as before).
- **Paper trades**: every account added up on every tab (net, today, trades, open); Exit and Exit all in every
  account (were missing outside the main account).
- **Fortune chart**: the forming candle shows its start and close time (e.g. 9:20→9:25).
- **Main chart**: 5s / 15s / 30s candles from the app's own prices (today, from when the scanner started;
  live/secbars.py). **Live page**: prices streamed over their own websocket (~0.2 s) like the chart.
- Tests: 460+ (incl. test_no_clash); Lab regression identical; headless desktop + phone clean.

## 2.68.1: a held-back Lab rule is still measured (11 Nov 2026)

Mandeep asked whether one strategy can stop another from being measured. Checked on the live data (30 Oct - 11 Nov):
chart facts are computed once and every strategy checks its own rule; Focus and the main paper account pick one per
symbol by design, and the test bench records every strategy separately. One gap: when two different Strategy Lab
rules fired the same side on the same symbol inside the feed's 15-minute cooldown, the second was dropped before the
test bench. Now it is recorded on the test bench under its own rule id (nothing you see or trade changes).
448 tests, Lab regression 103 / 103 × 2 identical.

## Ghanshyam option-buying course: gun pieces + strategy file (2.68, 11 Nov 2026)

Mandeep shared the course transcript (72 pages, 2022). Split first (gun vs bullet), checked on Bank Nifty 2022-2026
before building (index 1-minute data, then the 5-year Lab's real option prices with every charge):

- His favourite **hammer** did not hold up (31-33% win, negative in both halves); his "90%" is not supported.
- **Shooting star after a rise on a gap-down day**: the best candle lead (51% win, small sample, not proven).
- **2:20 candle break WITH the morning move**: lost money in every period (about -Rs 300 to -670 per trade): an
  "avoid" check, kept on trial as a control. **AGAINST the morning move, away from the middle of the range**: the
  best lead (calls +Rs 83 / -97 / +514 per trade train / validation / holdout), not proven.
- **Fibonacci 0.71** after a fall: only after a big fall (0.8%+), mixed. Window strategy (1-minute), breakout "with a
  pause" and the round-figure rule: no edge found.

Gun (`lab/pafacts.py`, in every bar table and live through the same facts): `open_fall` / `open_rise`, `hs_conf`
(hammer / shooting star at the day's extreme confirmed by a close beyond it within 3 bars), `am_move` (open to 13:00),
`pm_rng` / `pm_edge` (where the 14:15-14:20 candle sits in the 13:00-14:15 range), `fib_dday` / `fall_day` and
`fib_uday` / `rise_day` (how much of today's fall / rise is taken back), and three level stops for strategy-file
exits: `pm` (the 2:20 candle), `fib38` (the 0.38 retracement), `sig` (beyond the confirmed hammer / star). Each is
isolated: a failure leaves only its own facts empty.
Bullets: `rules/strategy_files/ghanshyam_course.json` (17 strategies, 67 Lab rules, upload on Strategy Lab →
Strategy files). Everything starts on trial (test bench only). The bar tables rebuild once for the new facts.
Lab regression: 103 / 103 and 103 / 103 (1-year), 1,444 / 1,444 (5-year) identical.

## 2.67.1: sidebar order (11 Nov 2026)

Mandeep: the sidebar now reads Trade today, Market intel, Daily radar, Test & research, Setup. Same pages, new order.

## Daily Radar for all indices + grand view (2.67)

The Daily Radar (next session's big-move chance) now covers **Bank Nifty, Nifty 50, Fin Nifty, Nifty Next 50 and
Sensex** (free Yahoo daily prices since 2015). `radar/indices.py` runs the same radar engine for each index in its own
folders (`models/indices/<key>`, `output/indices/<key>`), with its own expiry calendar (dated data in
`rules/radar_indices.json`) and the same honest test: each year forecast by a model trained only on earlier years.

- **All indices** page (Daily radar → All indices): every index's next-session call, big-move chance against its flag
  level, expected move, unseen-year score, live record, and how many indices flag together ("broad big move likely"
  when 60%+ of them flag). An index picker on Tomorrow, History, Biggest days, What drives moves and Model check.
- The scheduled daily forecast and the Saturday retrain now run Bank Nifty first (unchanged), then the other indices in
  a low-priority background process; one Telegram message lists every index. A newly listed index trains by itself
  once (after 5 PM or at the weekend), or from the All indices page.
- A failing index (no data, broken prices) is skipped and marked; the others keep running. Midcap Select and Bankex
  are listed but off: Yahoo has no daily history for them.
- Bank Nifty's radar is unchanged: trained and forecast on the same demo data before and after this change, every
  output file (predictions, metrics, biggest days, factors, importance, backtest) and the forecast were identical.
- Information only: nothing trades on it.

## 2.66.1: Mac lag fixes (11 Nov 2026)

- Live metrics read the per-instrument tick and bar lists while the feed thread adds to them: "Metrics failed ...
  deque mutated during iteration" 15 times on 11 Nov (that stock's numbers skipped for that minute). They now read a
  copy. Same numbers.
- Evening Lab jobs (journeys, multiverse, mass search, Lab rounds, day type) run in macOS background mode as well as
  nice 10: efficiency cores, throttled disk. Last night's round ran 16:15 to 01:05; the Mac stays usable while it
  runs. Same results, slower only when the Mac is busy.

## Day-type forecaster: trend, range or quiet day, from the 09:45 facts (2.66)

`lab/daytype.py` learns from the Lab's bar tables (1-year and 5-year) how the first 30 minutes look on days that end
as a **trend day** (moved cleanly, wider than a usual day), a **range day** or a **quiet day** (under 60% of a usual
day's range). Facts used (rules/daytype.json): range so far vs a usual day, how cleanly it has moved so far, gap, VIX,
days to expiry, opening-range position, distance from yesterday's high / low, CPR width, ADX. Every night each
candidate model (logistic regression, small gradient-boosted trees) is tested walk-forward by month (a month is
forecast only by a model trained on the months before) against the usual shares; the best one is the live model.

First test (copies of the Lab tables, 11 Nov 2026): 1-year Lab (Nifty + Bank Nifty, 528 unseen days) 7.3% better than
the usual shares, the 20% most trend-like mornings trended 36% (all days 31%), the 20% most quiet-looking were quiet 29%
(all days 11%); 5-year Bank Nifty (631 unseen days) 8.1% better, trend 48% vs 31%, quiet 37% vs 14%. On trend days the
move by 09:45 already pointed the day's way 78-83% of the time. It does **not** beat "always say range" as a yes/no
call (range days are 55% of days): read it as odds, not a verdict.

Live: at 09:45 each index gets its odds (Live page under "What works", and the Strategy board), graded at the close
(data/daytype_live.json). On trial until the walk-forward clears the trust rule and 20+ live days agree. Information
only: nothing trades on it.

Privacy: from 2.66 every file the app writes under `data/` (models, Lab results, AI reports, paper records) is kept out
of git, not only the token and database files.

## Evening AI analyst (2.65)

After the close (after the trade journeys and the multiverse), `live/analyst.py` collects the day on one page (paper
accounts, alerts by type, the multiverse's best / walk-forward / brain, the mass search, the news radar's scores, the
day's error lines from the app log, failed self-checks) and asks the deep AI tier (Opus) for: what worked, what failed,
what looks broken (with the log line or number), up to 5 new filters to test, and one line for tomorrow. Its filters
go to data/multiverse_ideas.json and the next multiverse run tests them on days they never saw (on trial; nothing
trades them by being proposed). Report: Strategy board → Evening AI analyst (Run now too), data/analyst/<day>.json and
Telegram when set. Setting `ai.analyst` (on). Only the app's own numbers and log lines are sent.

## News radar: the fast AI reads every headline (2.64)

Until now a headline's direction came only from keywords ("rise" good, "fall" bad) and its stocks only from name
matching. `live/newsradar.py`: new headlines (RSS, Dhan, official feeds) go in batches of 25 every 2 minutes in market
hours to the fast AI tier (Haiku 5.5): impact 0-3, direction for the stocks it names (or the market), the NSE symbols
it is clearly about, a few words why. Each call is graded 30 minutes later on its stock's price (or Nifty), next to the
keyword tone: Market context → News radar shows both scores, high-impact accuracy, and stocks the AI found that name
matching missed. Shadow: news alerts stay keyword-based until the AI is clearly better, on Mandeep's say-so. Only
public headlines and symbol names are sent. Setting `ai.news_radar` (on). Fast-tier allowance now 250 a day.

## Multiverse brain: a learned model on every signal, judged on days it never saw (2.63)

Mandeep, 11 Nov 2026: "AI kaha kaha ... zada smart aur accurate bana sakta hai, kya kya cheej bhot jaldi pakad sakta hai".

- `lab/mvbrain.py`: gradient-boosted trees on every test-bench signal's facts (the same ones live: the stock, options,
  index, breadth, sector, world, VIX, news, order book, movers, bigger picture, alert type, day type), learning the net %
  under one fixed way of trading it (`rules/multiverse.json` brain.exit: ATM, at once, +30% / −20% / 60 min). Trained in
  each multiverse run; milliseconds per live signal.
- Walk-forward: the model for each day is trained only on the days before it. First run (Mac data): on 9 Nov, trained on
  5-6 Nov, its top 10% made +1.3% a trade vs −3.1% for all signals. One unseen day: on trial.
- Every alert shows "🧠 Brain: expects +x% on this one (better than y% of signals) · on trial"; the Engine eval panel and
  the Multiverse panel show it too. **Trusted** only after its top 10% beat all signals on 70% of 5+ unseen days; until
  then it is information only and decides nothing.

## AI router: the right Claude model for each job (2.62)

Mandeep, 11 Nov 2026: "model bhi vo choose karo jo sabse zada capable ho or fit ho or bina bhot zada time liye near to
accuracy analysis kar sake". Before: all 11 AI jobs used one model (Claude Code's default on the Pro plan, Opus 5.5).

- `rules/ai_models.json`: **fast** = Haiku 5.5, effort low (market pulse, world note, news) with its own daily allowance
  of 150, apart from the automatic-notes cap; **balanced** = Sonnet 5.5, effort medium (alert "Why?", market brain,
  India indication, briefs, Ask Stockway, AI chart read); **deep** = Opus 5.5, effort high (research reviews, Lab ideas,
  ebook reading, the evening analyst). Fable (Claude Code's most capable model) can be set for the deep tier; on some
  plans it bills usage credits, so it is not the default.
- A model your plan refuses is skipped for the day and the next one is used (opus → sonnet → haiku → Claude Code's
  default). An older Claude Code without `--effort` still works. Live setup → AI → "Pick the model per job" (on;
  off = your one model for everything, as before). System page: which model each job used today and how long it took.

## Engine eval: the multiverse's verdict on every alert, and on the chart (2.61)

Mandeep, 11 Nov 2026: "sab kuch dekh kar best evaluation line bhi ban rahi hai" (like a chess engine's evaluation).

- Every multiverse run now saves a verdict table: for each filter (alert type × fact), its best way to trade it (strike,
  entry time, exit) and its record on the recorded days (`lab/multiverse.py` `verdict`).
- **Every directional alert** carries the verdict for signals like it (the same facts the test bench records):
  "🌌 Multiverse (3 days): Volume surge signals, with Nifty: +4.2% a trade × 92, lower bound +1.1% · proven · best way:
  buy 1 OTM at once, exit +30% / −20%, 60 min · all Volume surge signals: +1.2% × 410". Also in Telegram.
- **Chart → Engine eval** (above Smart lines): the symbol's last 45 minutes of signals with their verdicts, a bar that
  leans to calls or puts only when that side's lower bound is above zero, and the best way to trade it
  (`/api/live/eval/{sym}`). Information only: it changes no alert, Focus, risk check or paper rule.

## Mass search: every fact alone and paired, all at once, on the Lab's years of data (2.60)

Mandeep, 11 Nov 2026: "1000 magzine ... saari mag khali karke best bullet ka pata laga le" and "prove you best".

- **Gun** (`lab/mass.py`): the Lab's bar table (every 5-minute bar of the index option history, its facts, the result
  of buying the ATM call / put under each exit, after charges) laid out as one block per day × index × direction with
  64 bars. A rule fires on its first matching bar in its window (the Lab's 1 trade a day), so a whole rule is one AND
  and one argmax: every fact at 3 thresholds above / below (singles) and the best 60 singles paired with every other,
  × 4 time windows × each direction and index × each exit. On the old 2-year Nifty / Bank Nifty copy: **879,120 rules
  in 44 seconds** (the Lab's search tries about 9,000 a night).
- **The judge:** the search sees only the Lab's train days, ranks by the lower confidence bound; month-by-month
  walk-forward on the later months (each month's pick from the months before it), next to buying every day with the
  same exit; the luck line from the same search with each train day's prices swapped with another day's. First run on
  that copy: best train lower bound ₹468 a trade vs luck ₹255; walk-forward 11 months, 43 trades, +₹363 a trade
  (+₹15,591) where buying every day lost ₹76,868 over 304 trades; most of it from one month (March 2026): a lead.
- The best 40 go to the Lab as ideas (source "mass search") and face the usual train / validation / holdout exams and
  promotion bar: nothing goes live by the mass search alone. Runs before each nightly Lab round on the 1-year and
  5-year Labs (`lab/proc.py` job `mass`), or Strategy Lab → Mass search → Run now. **Bullets:** `rules/mass.json`.
  System check `mass_search`.

## "Signals agree" alert and the "Index slot" paper account (2.59)

Mandeep, 11 Nov 2026 (Bank Nifty breakout: new day high 10:29, flag breakout + heavy 60900 PE writing 10:30, no pop-up,
the main account bought only at 10:42 because its 3 slots were full of stock trades): "jo best ho vo karo".

- **"Signals agree"** (`rules/confluence.json`, kind `confluence`): when 3 different alert types point the same way on
  the same symbol within 3 minutes, one alert names them, with a pop-up, a sound and Telegram (when set), whatever its
  strength. It does not change Focus, the risk check or any paper account (the main account doesn't trade this type);
  the test bench records it, so the multiverse grades it before anything trades it. System check `confluence`.
- **"Index slot" paper account** (`rules/paper_books.json` → `idxslot`): the main account's alert types and strength,
  but its last open-trade slot is never filled by a stock (`paper.index_slots: 1`; 0 = as before, the main account
  is unchanged). Accounts side by side shows whether keeping a slot for the indices pays; switching the main account
  is Mandeep's call.

## Multiverse: every signal down every timeline at once, judged honestly (2.58)

Mandeep, 11 Nov 2026: "saari possibilities simultaneously test karke check karke best path as fastest as we can ...
100 magzine, 1000 magzine ... gun itni smart ho ki saari mag khali karke best bullet ka pata laga le".

- **Gun** (`lab/multiverse.py`): every test-bench signal of the recorded days (data/bench.db + the day's minute
  recording) is replayed on its real option prices, minute by minute to 15:15, sold at the bid, every charge, net % of
  the premium. Timelines = filters (alert type × one fact: with / against Nifty, time of day, volume, IV, VWAP, trends,
  order flow, breadth, day type …) × strike (ATM, 1 OTM, 1 ITM) × entry time (at once, 2 or 5 min later at the ask
  then) × exit (target × stop × time, trailing). All exits come from one pass of array maths and every filter × exit
  total from one matrix product per day: **7.2 million timelines in about 20 seconds** on 3 days. The same move seen
  by several alert types or timeframes in the same minute counts once.
- **The judge:** ranked by the lower confidence bound, never the raw average; days (not signals) are the proof (the
  per-day error with Student's t for the number of days, so 2 days need 12.7 standard errors). Walk-forward: each day's
  pick is chosen only from the days before it, then scored on that day. The luck line: the same search on shuffled
  data (facts no longer tied to results). Next to it, the main account's way (its alert types and exit).
- **First run** (3 recorded days, 5, 6 and 9 Nov; 13,412 signals; 7,158,888 timelines): best lower bound +27.1% vs
  luck line +5.2%. Walk-forward on 9 Nov (chosen from 5-6 Nov only): the pick +2.9% a trade (39 trades), its top 5
  together +1.9% (195), the main account's way −2.9% (679). One unseen day: a lead, not proof. All 3 days were rising
  days; trend-down days have no data yet.
- **"Multiverse pick" paper account** (`rules/paper_books.json` → `mvpick`): takes a live test-bench signal only when
  it matches one of the live picks (lower bound above zero, entry at once, ATM or 1 OTM), with that pick's strike and
  exit, 1 lot, its own money. Nothing proven = no trades. The main account, alerts and the bench are untouched (the
  bench is called exactly as before; `_bench_add` only offers the signal to this account afterwards).
- Runs after the close (after the trade journeys) in the Lab's low-priority process (`lab/proc.py` job `multiverse`),
  or Strategy board → Multiverse → Run now. Results in data/multiverse.json. **Bullets:** `rules/multiverse.json`
  (filters, strikes, entry times, exit grid, the proof thresholds); a broken filter is skipped and listed. System check
  `multiverse`.

## Strike choice: the Lab can buy out-of-the-money strikes, alerts and paper buy the rule's strike (2.57)

Mandeep, 11 Nov 2026: "go ahead" on choosing strikes by premium (the Lab could only buy at the money).

- **Gun:** a Lab rule may name a strike (`rules/strikes.json`): `otm1` / `otm2` (strikes away from ATM on the
  out-of-the-money side) or `lowprem` (the out-of-the-money strike priced nearest 0.15% of the index, about ₹37 on
  Nifty 25,000). The bar table prices the same buy on those strikes for 3 exits (std, trail, chand) on the indices
  (32-bit columns, so the Mac's 1.1-million / 2.7-million-row tables stay small); the table is rebuilt once when
  they are missing. Scoring reads `exit@strike`; rule ids, words ("Buy the call 2 strikes out of the money …"),
  validation, the random search (tries a strike on 40% of buy rules) and mutations (switch strike / back to ATM) know
  it; strategy files may set `"strike"`. Live: a promoted rule's alert suggests that strike (`_suggest`), so the paper
  trade buys it. **A rule without a strike buys ATM exactly as before: old ids and results unchanged.**
- **First run** (the Mac's 1-year data copy, 8,302 rules, train / validation / holdout): no buy rule passed all three
  exams on any strike (1 straddle-selling rule did; luck alone ≈ 15). Among rules that passed train, the 2-OTM versions
  did best on validation (24 of 32 positive vs 28 of 58 at the money); 1 in the money did worst (0 of 9), so it is not
  priced for now. In ₹ per lot the further out-of-the-money options lose less per random trade (cheaper lots): a lead
  to keep testing, not an edge. System check `strike_choice`.
- A saved bar table without the new columns stays usable when there is no option history to rebuild from (tests,
  a fresh install): rules that need a strike column just can't be scored there.

## Live QA fixes (2.56.2)

Mandeep, 11 Nov 2026 (market open): "as a highly professional QA test the app fix the bugs". Checked page by page on the
Mac during the market. Nothing here changes an alert, a score, a paper rule or the Lab (Lab regression: identical).

- **Dhan news and market movers** said only "too many retries". Now the error says Dhan's answer (HTTP 429 = too many
  calls, 5xx = Dhan's server), a live call tries 2 times instead of 5 (a busy Dhan stalled the news loop up to 45 s),
  and a busy endpoint rests 2 min, doubling to 15 min, instead of being asked every minute. One busy movers list makes
  the others wait too. The 5-year download keeps its own 5 tries (`lab/dhan.py` `tries`).
- **Charts that took 45-100 s** to open a stock the first time: a chart's Dhan client now gives up after 2 tries and
  fills in from saved bars; an older-history fetch that failed is tried again after 10 min (it was never tried again
  that session).
- **Nifty Midcap Select "52 weeks"** showed only today's range: Yahoo has one monthly bar for that index. Less than a
  year of Yahoo history now falls back to the chart's saved daily bars (Dhan); no all-time high is claimed from under
  3 years of bars.
- **A slow page could draw over the next one** (Paper's data arrived after you opened Scanner and was drawn on top of it).
  Paper, Scanner, World, Watchlist, Strategy desk and System now drop data that arrives after you moved on.
- **The live snapshot was asked twice a second** (two loops side by side). Now one at a time: half the load on the app.
- **"Trailing exit" account took different trades from the main account** (main was full with 3 open trades, and in the
  first minutes after the scanner started there were no 5-minute bars), so the two could not be compared. Now
  `pick.mirror_main`: it takes exactly the trades the main account takes, with the same lots; the main account's limits
  decide. Only the exit differs, as 2.56 meant.
- **The conviction model was judged on a holiday.** On 10 Nov (NSE holiday) the scanner of that time (before 2.48's
  calendar) ran on Friday's frozen prices: 231 alerts, aggressive paper trades closed by hand, and 224 "graded" alerts
  with no move, which became the model's whole holdout (base rate 0, AUC 0.5: no verdict possible). Only NSE session days
  teach or judge the model now. Since 2.48 the scanner does not run on holidays. The trades stay in the record.
- Checked and fine: Alerts, Chart (smart lines: 8 lines, no sideways scroll), Option chain, Scanner, System; the
  "Range" day type on Nifty (opened at 25,338, still 25,361 after an hour: a gap-up then sideways is a range day).

## Trailing-exit paper account; the Daily Radar checked (2.56)

Mandeep, 11 Nov 2026: "go ahead" on: selling stays off (focus on buying), the trailing exit as a separate paper account
first, then strikes by premium / entries after 14:45 / per-strike OI. And: "how relevant is this section now ... check
if it is not affecting the system smartness and accuracy" (Daily Radar).

- **Selling** stays off (2.55 defaults): no paper straddles, one range-day signal per index a day below Focus.
- **"Trailing exit" paper account** (`rules/paper_books.json` → `trail`): takes the **same alerts as the main account**
  (`pick.same_as_main`: its alert types and strength, risk check PASS, lots from its own money) and differs only in the
  exit (`exit_style: "chand"` from `lab/exits.py`): stop 1.5 × 5-minute ATR, then a stop trailing 2.5 × ATR behind the
  best price, no fixed target, out by the day's exit time. Why: on 15,370 shadow-graded alerts it made +2.0% more on
  the option per trade than the +30% / −20% premium exit, better on 5 of 6 days. Paper page → its own tab; Accounts
  side by side compares it with the main account. Switching the main account stays Mandeep's call. Gun: books can give
  an account its own chart exit (`exit_style`, checked against the exit registry; a bad one marks only that account);
  the alert now carries the chart risk per exit style (`plan_R`).
- **Daily Radar** (Tomorrow / History / Biggest days / What drives moves / Model check; Bank Nifty next-day model):
  - It does **not** feed alerts, Focus, the risk check, paper trades or the Lab (only its own pages and the 18:30
    forecast), so it cannot lower their accuracy.
  - Its record (Mac, 1,936 test days): big-range days AUC 0.70 (0.61–0.80 every year); flagged days were big-range days
    35% of the time vs 20% normally (1.8×), catching 56% of them. Direction AUC 0.54: a coin flip. Buying a straddle
    every flagged day still lost after costs (−0.53% of spot a trade).
  - Fixed: the forecast date skips NSE holidays (on 10 Nov, a holiday, it forecast "for" 10 Nov). The Tomorrow page says
    how to use it (pick how to trade on flagged vs normal days, not a trade by itself).
  - Its call for the day is now recorded with every test-bench signal (`radar_big`, `radar_flag`) so the credibility
    check can show, after some days, whether trades on flagged days do better. Recorded only.

## No more naked straddle selling: one range-day sell signal, hedged versions tested first (2.55)

Mandeep, 11 Nov 2026: sell only in sideways markets and risk-controlled; "i also checked system selling call and put at
same time i think it's not hedging"; then "yes go for it".

- What was happening: 83 promoted Strategy Lab rules were live on his Mac and every one was "sell the ATM straddle"
  (near-copies of one idea: different time windows and stops). Each fired on its own, paper-sold the ATM call and put
  with no wings bought, and raised an "act now" alert (in Focus, so on Telegram). 11 such pairs, net −₹5,052; on 9 Nov
  (expiry) 6 straddles were open on Nifty at once.
- Now (`rules/range_sell.json`): the first of those rules to fire on an index raises **one "Range-day sell" signal per
  index per day** (the others count as agreeing), marked with the day's regime (range / quiet = fits, trend = skip),
  severity 2 so it stays out of Focus and Telegram, recorded under All alerts. **No paper trade**: `paper: "off"`
  (the old naked behaviour only with `"naked"`, and then only on range days). System check `range_sell`.
- Hedged challengers (`tools/hedge_study.py`, the Mac's 1-year Lab data, the 109 promoted straddle rules, 2,247
  holdout trades, ₹ per trade after costs, train / validation / holdout):

  | Exit | Train | Validation | Holdout | Rules positive in all 3 |
  |---|---|---|---|---|
  | Naked, 25% stop per leg (today's) | +469 | +545 | +283 | 66 / 109 |
  | + wings bought 10 strikes away | +35 | +444 | +13 | 22 / 109 |
  | + wings 8 strikes away | −31 | +468 | −39 | 18 / 109 |
  | + wings 4 strikes away | −94 | +447 | −152 | 14 / 109 |
  | Iron fly, wings 4 / 8 / 10, out at 30–150% of the credit | −140 to −287 | −521 to −659 | −88 to −293 | 0 / 109 |

  The wings cost about what the straddle earns in a day: no hedged version beats the naked one, so selling stays off
  paper until Mandeep decides (naked with leg stops on range days only, or no selling).

## Smart chart lines: the app draws the lines that matter, each with its record (2.54)

Mandeep, 11 Nov 2026: "check whether we are marking and analysing good support, resistance, target and stop loss and
what can be done better and also make some smart system that can draw lines on the chart by itself analysing each and
everything that matters".

- **What the check found** (4.8 years of Nifty + Bank Nifty 1-minute, 49,950 line touches; your Mac's live data):
  - Plain lines (yesterday's high / low / close, pivots, R1 / S1, opening range, round numbers, today's swings) **held
    about as often as random lines** (~50% vs 50.9%). How price comes to a line decides more: slow approaches held
    56-58%, fast ones broke 56-59%; yesterday's low, the 20-day low and the opening-range low touched on a down day
    broke 58-63% of the time.
  - Alert stop / target (21,338 alerts): 22% had the target nearer than the stop; within 60 minutes the first target
    was reached 19% of the time, the stop 31%. On 15,370 graded alerts a trailing exit (no fixed target) beat the
    +30% / −20% premium exit by +2.0% option per trade, on 5 of 6 days (shadow exits; paper exits unchanged).
- **The line book** (`lab/levelbook.py`, shipped as `rules/level_book.json`, rebuilt on your Mac from its own
  1-minute history every 7 days outside market hours, or `POST /api/lines/rebuild`): for each kind of line and each
  situation (how fast price came, with or against the day's move) how often it held or broke within 60 minutes, next to
  random lines in the same situation, older years (train, to 2024) and newer (holdout, 2025-26) apart.
- **The line finder** (`live/linesmith.py`): yesterday's lines, CPR and pivots, 5-day and 20-day highs / lows, today's
  open, round numbers, opening range, today's 5-minute swings, call / put OI walls, max pain, gamma flip, and diagonal
  trendlines through 5-minute swings of the last sessions (never broken by a 5-minute close). Lines closer than 0.08%
  become one zone. It keeps the nearest lines on each side plus farther ones that beat random lines.
- **On the chart** (Chart → Indicators & levels → "Smart lines", on by default; the old level layers are still there):
  colour = what the line usually does now (blue holds, orange breaks, grey 50/50, purple not tested yet), ★ = the line
  itself beats random lines in this situation (older and newer years agree), "(weaker than a random line)" when it
  does worse. The Smart lines panel says, for each line, the record in words and what it means for a buyer (break →
  calls / puts on a 5-minute close beyond it, stop back inside; hold → only after a rejection candle; 50/50 → no edge).
- **Live grading** (`live/linegrade.py`, shadow): every first touch of every line on Nifty / Bank Nifty is recorded with
  the situation and the book's call, then graded hold / break in 60 minutes; the panel shows the live record. OI walls,
  max pain, gamma flip and trendlines have no history yet, so they start "not tested yet" and build their record live.
- Bullets in `rules/lines.json` (touch distances, buckets, thresholds, how many lines, trendline settings, names).
  System check `smart_lines`. Display and shadow grading only: alerts, paper trades and the Lab are unchanged.

## Strategy files open and close (2.53)

Mandeep, 10 Nov 2026: "there is tab should also be expandable and contractable".

- Strategy Lab → Strategy files: each file is a card that is **closed by default**: its name, source and a one-line
  summary (strategies, how many can't be tested yet, how many passed all 3 in the 1-year and 5-year Lab). Click the
  card (or Tab + Enter) to open its strategy table; click again to close. The "On" tick does not open or close it.
- **Open all / Close all** above the cards. Which files you left open is remembered on that browser; a file you just
  uploaded opens by itself. Display only: nothing in the Lab, the test bench or the results changes.

## Kite (Zerodha) next to Upstox: a backup feed and a price cross-check (2.52)

Mandeep, 10 Nov 2026: "what if we can add kite to our platform ... using kite, dhan and upstox with their best potential",
then "okay let's do it" (step 1 of 3: the feed router; next: more strikes through Kite, then Kite's long history in the Lab).

- **Market data only.** `live/kite.py` reads Kite Connect's live price websocket (and its daily instrument list); it
  sends only subscribe / mode messages. No order, GTT, holdings, positions or funds call exists in the code
  (`tests/test_kite_feeds.py` checks this, and that Kite is reached from `live/kite.py` only).
- **The feed router** (`live/feeds.py`) sits between the live feeds and the app. Upstox stays the main feed. Kite gets the
  same instruments (matched by NSE exchange token; indices by name, `rules/feeds.json` → `index_map`; up to 2,900).
  - **Cross-check** every 5 s: each price seen by both feeds within 2 s of each other is compared (index 0.05%,
    future / stock 0.15%, option 2%). It counts agree / differ, and which feed is behind (last trade 30 s+ older).
  - **Failover**, setting "When Upstox goes quiet" (Live setup): **Only record** (default, shadow: Kite never feeds the
    app; it notes when it would have switched and for how long), **Use Kite's prices until Upstox is back** (Upstox
    quiet 8 s in market hours → Kite's prices go to the app; the first Upstox price switches back), **Do nothing**.
    Mandeep turns it on after a few market days of cross-check.
  - Without Kite keys or today's Kite login, or if Kite fails, the router is the Upstox feed exactly as before.
- **Setup** (Live setup → "1b. Kite"): a Kite Connect app at developers.kite.trade (₹500 / month), redirect URL
  `http://127.0.0.1:8765/kite/callback`, API key and secret typed into the app on the Mac (the secret is masked;
  the day's login is kept in `data/kite_token.json`, readable by you only, and ends at 6:00 AM). Log in once a day.
- System & logins shows the Kite row (off / login needed / running, the cross-check) and the self-check "feeds".
- Nothing in alerts, paper trades or the Lab changes: Lab regression identical.

## The chart moves with every price: a live stream to the browser (2.51)

Mandeep, 10 Nov 2026: "what if we connect the websocket for charting because we need TBT and price at the same time".

- The app already gets every price change Upstox sends on its one live feed (Upstox Market Data Feed V3, a websocket).
  Before, the chart asked the app for its last bars every 2 seconds. Now an open chart keeps a websocket to the app
  (`/ws/ticks`, `live/stream.py`) and gets each new price within about 0.1 s, with the forming candle of its timeframe
  (aligned to 09:15 like the chart's own bars), so the price and the candle move together. The streamed price shows its
  exchange time (● 09:22:59).
- Nothing new connects to a broker: the stream only reads the app's own prices. It checks every 100 ms and sends only
  when the price changed, at most 8 open charts (`rules/chart_stream.json`); every 10 s the chart still re-reads its last
  bars (volume, a missed bar). If the stream drops, the chart goes back to asking every 2 s and reconnects by itself.
- System & logins lists it ("Chart live stream (inside the app)": open charts, prices sent).
- About "TBT": exchange tick-by-tick (every single trade) is an NSE co-location / vendor product; Upstox V3 sends each
  price update as it has it, and the chart now shows every one of those.

## Credibility check, every stock and index, insiders in the indication, faster pages (2.50)

Mandeep's 10 Nov list, points 11, 6, 4, 2 and 7.

- **Credibility check** (`live/credibility.py`, Scorecard page, two Excel sheets). Read-only:
  - Every graded alert grouped by what the app said about it: signal score, the conviction model's chance (AUC and
    calibration), Focus, strength, risk check, time of day, day type, index / stock, direction, alert type.
  - Every test-bench "Buy ATM" trade split by each of ~50 facts recorded at the signal (Nifty with / against, VWAP,
    bigger timeframes, candles on each timeframe, news, VIX, IV, time...). A fact "helps" only with a clear gap that
    points the same way in the older and the newer half of the days, and 10+ days of data; before that it can only "lean".
  - First read on the Mac's data (30 Oct – 10 Nov; 21,338 alerts, 4,209 decided; 21,617 bench trades over 5 days):
    the **signal score is credible** (under 40: 55% worked → 70-85: 77%), **Focus is credible** (81% vs 68%), strength is
    credible; the **conviction model is weak** (AUC 0.56 on 7,253 alerts: stays hidden); mornings beat afternoons
    (75% vs 64%). On the bench, trades on the right side of the daily EMA 20, with the week's candle, with Nifty and with
    Nifty's VWAP lean better; an order book leaning the same way leans *worse*. Only 5 bench days: leads, not rules yet.
- **Candles are chart reading** (#6): candle-pattern rows on the Strategy board are folded under "Chart reading"; the
  credibility check shows whether a candle that agrees makes other signals better (so far: leans helpful, not proven).
- **Every stock and index** (#4): new symbol option "each index and each F&O stock, each on its own"
  (`factory.EACH`). With `rules/lab_universe.json` → `each_symbol_version` on, every directional strategy in every
  strategy file also gets this version (no re-upload); the file's own version is untouched (same id, same results).
  The Lab page shows each stock's result when you open a strategy. Straddle sells stay on Nifty / Bank Nifty; fusions
  are unchanged.
- **Insider trades in the indication** (#2): the last 5 days of promoter / director / key-manager market trades
  (₹50 lakh+) go to the AI as slow background and show on the India market tile (bought / sold ₹ crore, biggest names).
  The rules word doesn't use them (not tested yet); each reading records them for later grading.
- **Speed** (#7): big answers are sent compressed (alerts list 2.5 MB → 0.33 MB, Strategy board 0.83 → 0.10 MB, chart
  0.15 → 0.02 MB); the alerts list no longer carries the shadow Focus notes. The System page already lists slow calls.

## Best only, 3% a day, one Excel file, every stock behind a strategy (2.49)

Mandeep's 10 Nov list, points 14, 15, 10, 12 and 9. Paper only, as always.

- **Two more paper accounts** (`live/books.py`, rules in `rules/paper_books.json`), each with its own money and trades
  (saved as `upstox#best`, `upstox#target3`), never mixed with the main account, the scorecard or the test bench:
  - **Best only**: takes an alert only when it is Focus, strength 3, risk PASS, score 70+, and its type has a good
    live record (20+ graded, 55%+ worked, option up on average after an hour) or it is a Strategy Lab rule that passed
    the strict bar. Few trades by design.
  - **3% a day**: your own capital (default ₹1 lakh), compounding day to day, top alerts only (score 75+), one trade at
    a time. When the day's money (booked + open) reaches +3% of the morning's money it closes everything and stops; at
    −2% the same. Honest note on the page: 3% a day compounds to ~1,600× a year; this account measures how often a day
    gets there, it is not a promise.
  - Paper page: tabs Main / Best only / 3% a day, each account's capital box, why alerts were not taken, and
    **Accounts side by side** (trades, win rate, net, return, worst drop, green days, +3% days).
  - A broken account entry is skipped and shown as failed; the main account keeps running. System check `paper_books`.
- **Download Excel** (Strategy board): Alert check (every alert type: Working / Mixed / Not working / Not enough data,
  from graded live alerts), Alert check by day (the daily validation), every test-bench strategy × exit style, by day,
  exit styles (shadow), Strategy Lab 1 year and 5 years (train / validation / holdout: the historical test), paper
  accounts, and the last days' alerts and bench trades. Read-only. Needs `openpyxl` (added to requirements; the app
  installs it on the next start).
- **Strategy Lab page**: a "Start here" guide for beginners; click any strategy (strategy files) or rule to see every
  version and **every stock / index it was tested on**, with its result in train, validation and holdout. The split comes
  from the rule's own trades (saved apart in `lab/factory_sym.json`, so `factory.json` stays small); it fills on the next
  Lab run. Data downloads and the advanced tables (exit styles, ML, library, ebooks, runs) are folded away.
- **A time on every changing price**: index cards, the scanner, the stock page and open paper trades show the exchange
  time of their price.

## No trades on holidays, money that is really there, the scanner starts by itself (2.48)

What went wrong on **10 Nov 2026 (an NSE holiday)**: the scanner was running, the Upstox feed reconnected at 09:59 and
sent its last known prices again; the app read the jump as fresh activity, made alerts and opened **30 paper trades at
09:59:18** using **about ₹8.5 lakh in a ₹5 lakh account**. They closed on the time limit at 11:10 for **−₹22,753**.
Separately, on the **Diwali Muhurat session (Sun 8 Nov, 14:20–15:40)** the scanner would not start because it only
knew Monday–Friday.

- **NSE calendar** (`live/session.py`, dated data in `rules/market_calendar.json` + the holiday list in
  `rules/health.json`): regular hours, holidays and special sessions with the exchange circular (Muhurat: NSE
  FAOP76940, F&O 14:20–15:40). Nothing (alert, paper trade, test-bench fill, strategy desk) is made outside an open
  session; the exchange's own "market closed" message on the feed also stops it.
- **Prices judged by exchange time**: every quote keeps the exchange's last-trade time. A paper trade needs the
  option's last trade inside today's session and the underlying traded in the last 2 minutes, so a reconnect's old
  snapshot or a frozen feed never opens anything.
- **No Start button**: the scanner starts by itself before every session (09:00, or 14:00 on a Muhurat day) and stops at
  the close. The Live bar says when the next session is. "Pause for today" stops it; "Resume" brings it back. A day that
  ended no longer blocks the next day's auto-start when the app stays open overnight.
- **Paper money is real money**: a trade never uses more than the account's free money (capital + booked + open P&L −
  money in open positions). Lots are cut to fit; if one lot doesn't fit there is no trade, and the Paper page says how
  many were skipped and why. Aggressive mode is capped the same way.
- **Open trades update at once**: a new paper trade's option is streamed from the first second (before, it could wait
  for the next strike-window refresh), the Paper page refreshes every 1.5 s while trades are open, and each price shows
  its exchange time.
- **Your capital everywhere, no ₹40K presets**: the "Small account (₹40K)" button, the Lab's "Start with ₹40K" section,
  the ₹40K pill on alerts and the ₹40K columns are gone. Type your capital on the Paper page; the account rules of its
  size come from `rules/capital.json`; the alert plan and the capital test use your capital (the capital test adds it
  as its first account).
- **Options lens "Request failed (500)"**: after the day's recording was compressed and closed, the lens still read the
  closed file. It now reads the saved day, and any error shows as a message on the page.
- New check on System & logins: the NSE calendar (today's session, the next one, this year's holidays; asks for next
  year's list in December).

## Bigger timeframes, many days, "buy above the candle": the 51-strategy book (2.47)

- **Input (Mandeep, 10 Nov):** Aseem Singhal's "51 Trading Strategies" (e-book screenshots). Read in full; the
  gun-vs-bullet split was sent first. Extract: project doc `aseem_51.md`.
- **Gun (`lab/tfacts.py`, same code in the Lab and live):** 5-min bars of many days joined and resampled into 15m / 30m /
  1H candles (aligned to 09:15); a 5-min bar sees only the last *closed* candle (tests: identical on every cut, no
  look-ahead; live with 12 days of history = the Lab's facts). Indicators are a registry (Williams %R, MACD cross,
  Ichimoku, Parabolic SAR, Heikin Ashi, Donchian, Fibonacci retracement of the last swing, RSI divergence, fractals 4/4,
  Stochastic RSI, EMA 9/21, EMA 5/14 distance, Renko, consolidation breakout, retest, two-legged pullback, candle colour /
  pin bar, SMA 14/50/200, Supertrend 7,3, Bollinger squeeze / width); `rules/tf_facts.json` says which output runs on
  which timeframe (fact = `<output>_<tf>`, e.g. `wr_pull_30m`, `tk_age_1H`, `sma200_up_5m`). Also `new_<tf>` (this
  5-min bar closes a candle), `ph_brk_<tf>` (5-min close beyond the last closed candle's high / low) and yesterday's
  floor pivots (`piv_pos`, `piv_x`, `piv_rt`). A failing indicator leaves only its own facts empty.
- **Two-step entries** (`then`): the conditions mark a setup bar; the entry is the first later bar (within N bars)
  where the trigger holds: "green candle at the band, buy above its high". Older rules and ids unchanged.
- **Exits on a fact** (`exit_if`: out at the 5-min close where e.g. Supertrend flips, RSI reaches 70, price reaches
  VWAP / the upper band) and **on the option's own price** (`opt_stop_pct`).
- **Option momentum facts:** the ATM call / put chosen at 9:30 and 10:00, their premium change since
  (`ce_m0930`, `pe_m1000`...), and the straddle vs its average so far (`strd_avg`).
- **Live:** computed only when a rule uses them; history = Dhan 5-min bars (once a day per symbol). System page check
  `tf_facts`. The Lab's build makes its table every 40K rows (memory with the bigger table).
- **Also from three PDFs (10 Nov, 15:05):** liquidity-sweep facts (`pd_back`: closes back inside yesterday's range after
  a sweep of its high / low, counted; `pd_rt`: the swept level retested with a rejection candle; `eq_rt`: the same at
  equal highs / lows), 4-hour candles (09:15-13:15, 13:15-15:30) with a bigger-chart level broken and retested on a
  smaller chart (`xrt_4H_30m`, `xrt_1H_15m`), and a stop at the sweep's extreme (`dayx`: today's low / high so far).
- **Bullets:** nine strategy files (241 rules): `aseem_swing`, `aseem_intraday`, `aseem_advanced`, `aseem_scalp`,
  `aseem_options`, `aseem_price_action`, `daily_candle_sweep`, `james_berry_4h30m`, `nifty_liquidity_sweep`. Not testable yet (listed in the files): positional / daily holds (chapter 4,
  1.4, 1.5, 7.2, 7.5, 7.6), Elliott and Gann (hand-drawn), volume oscillator (no index volume), calendar / expiry decay /
  BTST / swing buying (overnight), 3 PM strategy (after 14:45), OI strikes and OTM-by-premium selling, Martingale (sizing).
- **5-year Bank Nifty (real option premiums, all charges): 0 of 249 rules pass train** (luck alone ~4.8 of 2,625 tried).
  Only lead positive in all three periods: James Berry sell (4H support broke on 30M, retest, close below the retest
  candle) +₹474 / +₹324 / +₹1,230 per trade on 37 / 13 / 19 trades (train t 0.73): too few trades to trust. Book
  scalping, SMC, Donchian, VWAP reversal, Supertrend / momentum option selling and buying lose in every period.
- Results don't move: Lab regression 280 / 280 on the rebuilt 5-year table, 103 / 103 on a 1-year set rebuilt from
  scratch (every old column identical).

## Fusions: the best strategies mixed, and how many agree at once (2.46)

- **Mandeep (6 Nov):** "system should prepare the list of all the fusion strategies like mixing the strategies and all
  the trades should be done with each strategy."
- **Every strategy already sees every trade:** the test bench takes every alert of every named strategy (library,
  book, file) on every symbol, and the Lab tests every rule on every day of the bar table. Nothing new was needed there.
- **Fusions (`lab/fusions.py`, a bullet maker):** two named strategies that must agree on the same bar. Mixing all
  with all would be tens of thousands of rules, and with that many tries some pass by luck alone, so: each named
  strategy is ranked on **train days only**; the best 24 per direction are paired (conditions joined, at most 4; the
  time windows' overlap; the symbols both trade); each pair is tested with 3 exits on train / validation / holdout like
  every rule, and every one counts in the Lab's "tried" number (the luck number grows with them). Validation and
  holdout days never choose the pairs. Queued in every Lab run (1 year and 5 years), only once each.
- **Never live by itself:** a promoted fusion runs on the test bench (kind "fusion") until you switch it on.
- **Confluence (gun, shadow):** at each alert the engine notes how many *different* named strategies fired the same
  way (`conf_al`) and the other way (`conf_against`) on that symbol in the last 15 minutes. Recorded with every bench
  signal, so the grader can show later whether "3 strategies agree" really wins more. Changes no alert or trade.
- 5-year Bank Nifty: 142 named entries, 49 with enough train trades, 1,221 fusion rules built (407 pairs × 3 exits).

## Trade journeys: every alert held all day, the full story of its profit and loss (2.45)

- **Mandeep (6 Nov):** "do not sell the trade whole day … record when profit start dropping and what was the
  situation … same with loss, when it started, why, how much max loss, what made it reverse."
- **What it records (`live/paths.py`, runs by itself after 15:50 from the day's recording; data/paths.db):** for every
  bench signal, its option bought at the ask and held to 15:15 with no exit, valued at the bid every minute:
  - highest profit and when; how deep it went first; how much it gave back after the peak;
  - when it first reached +10 / 20 / 30 / 50% and −10 / 20 / 30%; which came first, +20% or −20%;
  - where it stood at 15, 30, 60 and 120 minutes and at 15:15; whether a −20% trade came back to entry;
  - **the moments**: the peak, the start of the drop (gave back a third), the start of a loss, the bottom, the
    turn back (won back half), each with the market at that minute: underlying move since entry, distance from VWAP,
    last 5 minutes, option IV, open interest, Nifty.
- **Strategy board → Trade journeys:** the totals, the market at each moment, and a table per strategy. The **best
  fixed exit** (target × stop × time) is chosen on the older 60% of days and shown with its result on the newer days
  it never saw ("needs more days" until there are enough).
- **First real day (5 Nov, 5,036 signals):** +20% came first 22%, −20% first 15%; average max profit +13% at 39 min,
  then gave back 15.8 points; average max loss −11.3%; of 764 that fell 20%+, 12% came back to entry; held to 15:15
  +1.2% before charges. At the peak the underlying was +0.96% with the trade and only 6% were on the wrong side of
  VWAP; at the bottom 75% were on the wrong side of VWAP and Nifty was against 60%.
- Recorded only: nothing here changes alerts, the paper account or the bench's exits. A better exit becomes a bench
  style only when it wins on days it never saw, on your say-so (champion vs challenger).

## Four more strategies as files: option selling, EMA 8/20, Smart Money Concepts, daily 50% (2.44)

- **Mandeep (6 Nov):** four new inputs: Deepak Wadhwa's option-selling video (transcript + screenshots), Laksh Fxt's
  EMA 8/20 and SMC guides, KTZFx's daily-candle 50% guide. Gun-vs-bullet split said first, then built.
- **Gun pieces (once, same code live and in the Lab):**
  - `live/smc.py`: swings, break of structure (BOS), change of character (CHoCH), order blocks, fair value gaps,
    premium / discount, liquidity sweeps; no look-ahead (a swing is known only n bars later; tested on prefixes).
    Facts `smc_trend`, `smc_brk`, `smc_choch`, `smc_pd`, `smc_ob`, `smc_ob_recent`, `smc_fvg`, `smc_sweep`.
  - EMA 8/20: `ema8_20`, `ema8_20_x` (cross on this bar), `ema8_20_age`, `ema8_20s_x` (TradingView "smoothing line"
    version); `pd_pos` (where price is in yesterday's range; 0.5 = its 50% level); `brk_up_age` / `brk_dn_age`
    (bars since a 1-hour consolidation breakout).
  - Exit vocabulary for strategy files: stops at the other side of the **first 15 / 30 minutes' range** and **beyond
    the last swing**; targets in **index points / %** and in **option points / %**; and **option selling**
    (`"sell": true`: a bullish rule sells the ATM put, a bearish one the ATM call; bought back at the ask; safety stop
    when the option is up 40%). Old exits keep their keys (2.43 results unchanged).
  - The model strategies keep their 2.42 inputs; the search uses the new facts. Fixed nothing else.
- **Files (bullets): `deepak_orb30.json` (6 strategies × 5 exits), `laksh_ema820.json` (10 × 5), `laksh_smc.json`
  (12 × 5), `ktzfx_daily50.json` (10 × 4)**: 180 Lab rules, on trial (Lab + test bench only).
- **5-year Bank Nifty check (Aug 2021 → Oct 2026, real 1-minute option prices, every charge; Nifty runs on the Mac):**
  0 of 180 pass. Deepak's exact rule (30-minute range break, sell the ATM option, 30 option points target, stop at
  the other side of the range) wins **68-76% of trades** but averages −₹24 to −₹182 a trade after costs: many small
  wins, a few big losses. EMA crosses, SMC setups and the 50% level lose on train with every exit; a few look good on
  one period only (small samples). Nothing is promoted; they keep running on the bench.
- Results don't move: Lab regression 103 / 103 on all three saved sets, 280 / 280 on the 5-year Lab with the files.

## Strategy files: a new strategy is an upload, not an app update (2.43)

- **Mandeep (5 Nov):** "mein tumhe different transcript ya stretegies dunga tum file do or vo mein upload karu …
  kyuki baar baar version update nahi karna padega." So: you send a book, video, transcript, screenshot or script;
  Claude reads it, splits gun vs bullets, checks it on the data, and gives you one **strategy file** (`.json`).
  You upload it on **Strategy Lab → Strategy files**. No new version.
- **What the app does with a file** (`lab/packs.py`): reads it as data only (JSON, 256 KB max, a fixed vocabulary;
  nothing in it is ever run as code; there is no field for orders, brokers or accounts), keeps every upload (a new
  version never overwrites an old one), and
  1. queues each strategy for the next run of the 1-year **and** the 5-year Lab, one rule per strategy × exit, with the
     same train / validation / holdout test and the same charges as every other rule;
  2. runs each strategy live on the **test bench** (kind "Strategy file rule", paper-tested with the bench styles);
  3. never puts it on live paper or in your alerts by itself: a file rule can't even be ticked "Live paper" yet
     (its exits need their live version first). That stays your call.
  A strategy that needs a fact the app doesn't have is listed as **can't test yet** with what it needs; the rest of
  the file still loads. That missing fact is a gun piece: one app version, once; after that every file can use it.
- **What a file can use:** every Lab fact (`/api/packs/vocabulary` lists them), the built-in exits, and its **own exits**
  built from a fixed vocabulary (`lab/exits.py spec_check`): stop = ATR multiple / signal candle / **the other side of
  the first 5-min candle** / % of price; target in R or none; breakeven; ATR trail; **momentum exit** (the first 5-min
  candle that closes beyond the previous candle against the trade, or makes a new extreme against it and closes
  against it); time limit. The same exit gets the same key in every file and Lab (a content hash), and every exit
  ever uploaded stays known, so saved results can always be rescored. A file rule may start at the **09:25** bar (the
  9:20 setup); search, library and ML rules still start at 09:30.
- **Gun pieces added once (for the 9:20 setup, usable by any file):** `d_struct2` / `d_struct3` (daily structure:
  higher lows / lower highs over the last 2 / 3 days, `live/htf.py struct`, same code in the Lab and live),
  `fc_color`, `fc_range`, `fc_pd` (the first candle took out yesterday's high / low), `fc_run` (5-min closes in a row
  beyond the first candle), `hw_open` / `hw_day` (index heavyweights, weighted; `rules/heavyweights.json` is dated
  data: Bank Nifty = HDFC Bank, ICICI Bank, Axis Bank). The first-candle stop and the momentum exit.
- **First file: `ghanshyam_920.json`** (Ghanshyam Tech's 9:20 setup): 20 strategies × 5 exits = 100 Lab rules.
  Checked here on the real 5-year Bank Nifty history (Aug 2021 → Oct 2026, 1,273 days, real 1-minute option prices,
  every charge and slippage; train → Sep 2024, validation → Oct 2025, holdout → Oct 2026): **0 of 100 passed**.
  The plain first-candle break loses about ₹200-400 a trade in all three periods with every exit; the trend filter
  (920-A), against-trend (920-B), gap-against-trend (920-C) and the three banks agreeing (920-D) do not fix it. His four
  example days are found by the facts (23 Sep 2022: yesterday's low broken inside the first candle, 3-day downtrend,
  all three banks down: +₹5,389 a lot with his momentum exit). The only one positive in all three periods is 920-E
  call at 09:25 (yesterday's high taken out inside the first candle, 3-day uptrend) with the momentum exit:
  +₹104 / +₹430 / +₹843 a trade, but on 65 / 16 / 9 trades (t 0.4 on train: not proof). They now run on the test
  bench to build a live record; nothing is promoted.
- **Results don't move:** Lab regression 103 of 103 identical on both saved sets; the synthetic bar table rebuilt with
  2.43: its 101,268 old rows identical in every old column (1,044 new 09:25 rows) and 103 of 103 rules identical on
  it. The model strategies keep their 2.42 inputs and rows; the search never uses the 09:25 rows or file exits.
  The first Lab run after this update rebuilds each bar table once (new facts), 1-year and 5-year.
- Also fixed: the 5-year bar table build crashed on a symbol with no history (`day_table` on no rows).

## Full audit: every day's data kept, connected and safe (2.42)

- **Mandeep (5 Nov, 01:24):** ensure every piece of data strengthens the system, is connected and heads towards the
  best accuracy, alerts and paper trades; scan the full app as a QA / senior engineer. (The hard rule stays: alerts +
  paper only, no order code.)
- **Found on the Mac's real data (30 Oct – 5 Nov) and fixed:**
  1. **Data loss:** the 1-minute recordings of 3 and 4 Nov hold one minute each. An app restarted after the close
     (16:24 on 4 Nov, 23:26 on 3 Nov) ended its "session" at once and its one-minute save replaced the whole day
     (2 Nov, never restarted, kept 12.8 lakh rows). Now every part is merged into the day's earlier save (keyed, no
     duplicates), an unreadable file is kept aside, never deleted (`live/record.py merge_write`).
  2. **Night prices recorded as the new day:** a scanner started at 00:37 wrote 1.4 lakh rows of the last close into
     5 Nov. Prices are recorded only inside 09:00–15:31 IST, and the day's save drops any outside it (news keeps its
     own time). The simulator is unchanged (its days are replaced, as before).
  3. **Stale previous day:** the daily history built at 00:46 on 5 Nov had 3 Nov as its previous day (30 Oct had 28
     Oct): the broker publishes a day's daily candle hours later and the copy was cached for the whole day, so the
     previous high / low / close, gaps, the daily trend and daily patterns were a day old. It is now loaded again when
     it misses the last trading day, and retried every 30 minutes until the broker has it.
  4. **Newer readings not stored with signals:** every bench signal now also records the candle forecast (fc5 / fc15,
     signed strength and PAKKA), Nifty's (mfc5 / mfc15), the cascade's chance of green (nc / mnc), the India indication
     (ind_al) and the data guard (dq_bad), all aligned with the trade's direction, for the honest-label model later.
     Recorded only: nothing decides on them.
  5. **No log on disk:** the engine log lived only in the Terminal window. Now also `data/logs/app.log` (5 MB × 10),
     tokens / keys / PINs masked (`live/applog.py`).
  6. **No backup:** six months of the app's own record would sit in two SQLite files with no copy. Now a daily safe
     copy after 16:30 (SQLite online backup, checked, 7 days kept) in `data/backups/` (`live/backup.py`,
     `rules/backup.json`: set "dir" to an iCloud Drive or external-disk folder to keep a copy off this disk).
  7. A world-market alert at 00:46 was stamped on 5 Nov: macro alerts only 08:00–15:30 on weekdays now.
  8. The symbol page answered 404 (a console error) when the scanner was off: it now answers "closed" and shows the
     same message.
  9. The candle forecast trained only when the chart was opened: the watcher loop now starts it (first time, then
     weekly after 16:15), and a run that left a timeframe untrained (e.g. history missing) is retried after the close
     instead of waiting a week.
- **Checked and fine:** no duplicate rows (cascade grades, outcomes, bench trades / signals); no bench or paper trade
  left open; facts on bench signals 98–100% filled (IV percentile builds up with days); no secret in git; the server
  listens only on this Mac (127.0.0.1); no order / modify / cancel endpoint anywhere; every page on the Mac's data at
  desktop and phone width: no console error, no sideways scroll, no API call over 1.5 s.
- **Open, for Mandeep's say-so (it changes a working default):** the test bench triggers a stop on the executable price
  (bid for a long leg); where the bid-ask spread is wider than the stop distance the trade stops out at once (239 trades
  on 4 Nov, 0.7%, about −₹4,000 each). Brokers trigger SL-M on the last traded price. IV-spike alerts carry no
  direction, so the Scorecard does not grade them (160 on 4 Nov). `live/positions.py` and `live/strategies.py` are
  imported by nothing (kept: experiments are kept). Test coverage: 66% overall; bench 91%, paper 85%, recorder 89%,
  store 90%, cascade 91%, candle forecast 88%; the engine 61% (mostly broker / network paths).

## Candle forecast on the Fortune chart: colour with an honest strength, shape, patterns, 90% close zone (2.41)

- **Mandeep (4–5 Nov):** from the timeframe cascade, say which candle is forming on the real chart (hammer, shooting
  star, doji, marubozu, engulfing, inside / outside bar ...) and where it closes; give it strength from the times the
  chart looked like this before; 90%+ accuracy, counted only on predictions made before the candle closed.
- **Gun (`live/candlecast.py`):** pattern / shape labeller (8 shape families named by the move before: Hammer, Hanging
  man, Shooting star, Inverted hammer, Doji, Spinning top, Marubozu, plain up / down candle; multi-candle patterns from
  `live/candles.py`), similar-chart matcher (shape of the last 12 candles + the candle so far, nearest 50 in the
  history), strength ladder + PAKKA level, 90% close zone (quantile models widened on validation: conformal), forward
  grader (`candlecast` table, every stage of every candle), training job `lab/proc.py "candlecast"` (child process,
  nice 10, one at a time; first time when no models exist, then every 7 days after 16:15), System check `candle_forecast`.
- **Bullets (`rules/fortune.json` "cast"):** symbols (Nifty, Bank Nifty: years of 1-minute history), target 0.90,
  split 60 / 20 / 20 by days, model sizes, similar-chart pool and neighbours, pattern list, zone cover, retrain days.
  A failing pattern bullet is skipped and logged; the 2.39 cascade candle (champion) is unchanged.
- **Honest test (data/history 1-minute, Jan 2022 → Nov 2026, Nifty + Bank Nifty; learned to Nov 2024, numbers from
  the 240 days after 14 Nov 2025 no model or level saw):** PAKKA calls at 90%: 5m after 2 min 22% of candles 89.7%,
  after 3 min 54% 90.2%, after 4 min 87% 90.3%; 15m after 5 min 16% 90.9%, after 10 min 65% 90.0%; 1H after 30 min
  41% 89.9%, after 45 min 79% 88.8%; 1D after 5 hours 92% 89.9%. **The plain rule "it keeps the colour it has so
  far" was right as often on the same candles** (calls against it: almost none, about half right): price history alone
  shows what the chart already shows. Before a candle starts: 50–51% (a coin flip). Shape family: 4–6 points better
  than "the shape so far" on 5m / 15m / 1H (34–54% right), not on 1D. Inside / outside bar 90–96% right when called.
  90% close zone held 89.5–90.7% (1D 86–90%). Similar charts alone: weaker than the model (72% vs 78% at 5m after 3 min).
- **Chart:** side panel "Candle forecast (trial)": PAKKA / Watching, direction and strength, how right that strength was
  on unseen days, the plain rule's view, shape (top 3), patterns with their unseen-day record, 90% close zone, the 50
  most similar past charts (share green, closest three with date and symbol); arrow + strength on the forming candle and
  the 90% zone as two lines; report table "Candle forecast: how good" per stage with the live PAKKA record.
- **Next (to beat the plain rule):** option-chain facts from the 5-year 1-minute option files (premium, IV, OI, volume
  per strike) as a challenger voter; live order flow / OI / news after 5+ days of graded candles.

## Fortune chart: its own market of predicted candles (2.40.1)

- **Mandeep (4 Nov evening):** the shadow candle under the real one was hard to read. The Fortune chart is now its own
  "market ahead" chart: **only Fortune's predicted candles**, no real candles (those are on the chart above).
  **Blue = predicted up, orange = predicted down**; each candle is what Fortune predicted for that candle after its
  first small candles closed (same calculation as 2.39); the lighter one at the right edge is the candle forming now,
  drawn before the real one is done, with its likely close range as two grey lines.
- Its own timeframe buttons: **5m / 15m / 1H / 1D** (remembered), whatever the main chart shows. "Real close line"
  (off by default) draws the real closes as a thin grey line to compare. Past candles: the days the history never saw,
  then every live first call (graded) from the `nextcandle` table.
- Side panel in plain words (the candle forming now, how good it has been against "keeps its colour"); the smart
  report stays under the chart. The 2.36 / 2.38 ranges and ghost candles are no longer drawn (the data is unchanged).

## India market indication, the watcher loop back on, Paper page tidy (2.40)

- **India market tile (Live page, the market strip's empty space):** one word for the whole Indian market (Nifty, Bank
  Nifty, Fin Nifty, Midcap Select, Sensex together): **Gap up / Gap down** before the open, **Positive / Negative /
  Neutral** after it, with one or two short lines, marked **AI suggestion**. Claude writes it every 15 minutes from 8:30
  to 4:00 PM on trading days (8:30, 8:45, 9:00, 9:15 ...) from GIFT Nifty's move, the global indices and their pressure
  on Nifty, US futures, crude, USD/INR, the VIXes, FII / DII, today's events and the latest headlines (after the open
  also the indices' moves, breadth and the day type); after 4 PM the last reading stays until the morning. Without AI,
  past its own allowance (32 a day, apart from the other automatic notes) or on an unreadable answer, the same word comes
  from rules and the tile says "rules". Every reading is saved; after the close the last pre-open reading is graded
  (did it open with that gap, did it close that way) and the tile shows how often the open call was right.
  `live/indication.py`, bullets in `rules/indication.json`; it fills exactly the rest of its row at any width.
- **Found and fixed: the app's watcher loop had not been running since 2.11.** A second method named `_watch` (the
  Sensex / Nasdaq list) silently replaced the loop inside the class, so the 9:00 auto-start, login reminders, the 8:45
  brief, the nightly Strategy Lab, the 2.33 health monitor and keep-awake never ran. Renamed (`_watch_loop`); a no-clash
  test now fails on any method defined twice, and the System page checks the loop. From this version these all run:
  the nightly Lab in its own low-priority process (2.38) from 4:15 PM.
- **Paper page:** the prop-firm challenge numbers sit in a 2 x 2 grid (no more "−₹66," / "Biggest dro" cut off); the
  patterns say who took the trades in words ("the first day (before 2.14 ...)" instead of "None") and money as −₹251;
  the closed trades show the latest 25 (10 on a phone) with "Show all", dates as "3 Nov" and prices / exits on one line.
- Checked: full tests, Lab regression 103/103, Live strip at 1440 / 1100 / phone and the Paper page on the Mac's data.

## Next candle from the smaller ones: the Fortune chart's shadow candle and smart report (2.39)

- **Mandeep's cascade (4 Nov):** once 3 one-minute candles of a 5-minute candle have closed, say how that 5-minute
  candle ends; after 2 five-minute candles, the 15-minute one; after 3 fifteen-minute candles, the hour; after 3 hours,
  the day (pairs are bullets: `rules/fortune.json` "cascade"). The prediction updates with every small candle.
- **How (live/nextcandle.py):** every past candle of the same kind is cut at the same point and described by the same
  facts (move so far, stretch up / down, place in its range, the last small candles, volume against normal, distance
  from VWAP, trend on that timeframe, the previous candle, time of day, the day's move, the market's move in the same
  minutes: Nifty, or Bank Nifty for Nifty itself). The 60 most similar past moments (earlier days only) give the shadow
  candle: close at their middle, a 68% box, high / low by their usual stretch, and the chance it ends green.
- **On the chart:** the prediction is a faded candle under the forming one; the real candle is drawn on top and takes
  its place when it is done. "Past predictions" shows the earlier ones under the real candles (unseen days, then live);
  "Range cone" brings back the 2.38 cone and boxes (off by default: the chart is about the next candle).
- **Smart report (under the chart):** on the latest days the history never saw, live (all days) and today: how often
  green / red was called right, against the plain rule "it keeps the colour it has so far" (the real bar: after 3 of 5
  minutes most candles already show their colour), close error against "it stays put", and how often the real close
  landed in the 68% box; plus the latest graded predictions.
- **Tracked all day** (its own thread, every ~10 s): Nifty, Bank Nifty, any chart you open and the in-play stocks;
  every prediction is graded at its candle's close into the `nextcandle` table with the facts that have no history
  yet (order flow / buying, OI, PCR, news, event risk, breadth, VIX) for a later challenger.
- **First honest result (Mac history, Nifty and Bank Nifty, unseen days):** colour called right 74-89%, but "keeps its
  colour" was 76-89% on the same candles: the other facts add −2 to +1 points (no edge on any pair), the close error
  equals "stays put" (−2% to +1%), and the 68% box held 55-73%. The report says exactly this; the live record (with
  order flow, news and the rest) decides from here.
- Checked: full tests (a planted volume pattern is found, a random walk is not), Lab regression 103/103, chart on
  5m / 15m / 1H / 1D / 3m at desktop and phone on the Mac's data.

## Speed, lot and money on every trade, dates on the board, market hours, ghost candles (2.38)

- **Why the app crawled with the market closed:** the nightly Strategy Lab (thousands of rules on a 200 MB table, often
  until the morning) ran inside the app's own process and took Python's single lock from every screen; the 5-year
  Dhan download used the whole shared Dhan pace (72,000 calls by 7:45 AM today), so a chart's Dhan calls queued
  behind it; and the settings file was parsed again on every call (~30 ms each).
  - Lab rounds and model strategies now run in their own low-priority process (`lab/proc.py`, nice 10): the same
    code, the same results (a test checks it), one run per Lab folder as before.
  - Screens, news and movers go first on the shared Dhan pace; the download waits while they need it (`lab/dhan_budget.py`).
  - Settings are parsed once and again only when the file changes (0.2 ms a call).
  - Every screen call is timed: **System → Speed** shows the slow ones (over 1.5 s), so speed is measured, not guessed.
- **Lot size, quantity and money on every trade:** paper trades show lot size × lots = quantity and the money the trade
  took (premium; margin estimate for a short) out of the account size; the same is recorded for every test-bench and
  shadow-exit trade (new columns, old trades worked out again).
- **Strategy board:** every row shows its first and last trade time; tap a row for its trades (in at, out at, price,
  lots, quantity, money, net). Strategy desk positions show in / out time and quantity.
- **Live page:** every block shows when its data was fetched (or the last session's time), every market card says
  Open / Closed / Break / Holiday / No update from `rules/market_hours.json` (dated bullet: each market in its own time
  zone, lunch breaks, overnight GIFT Nifty, Sunday-Friday futures and currencies, 24/7 crypto, NSE holidays), and the
  World markets block says the global pressure on Nifty in words with its biggest drivers, like the World page.
- **Fortune chart ghost candles:** faded candles ahead of the real ones. The forming candle is drawn finished at its
  likely close; the next 6 are purple range candles on the middle path (box = where that candle's close likely lands,
  68%; wicks = its usual high / low). No direction is made up. They redraw every 10 s while the market is open
  (`rules/fortune.json`: ghost, ghost_candles, refresh_s).
- Checked: full tests, Lab regression 103/103, Live / Chart / Board / Paper / System / Desk at desktop and phone with
  the Mac's own data (no errors, no sideways scroll; a long Lab rule name no longer widens the chart page on a phone).

## Shadow Focus: is Focus leaning on one or two alert types? (2.37)

- **Why:** on the first live days 89% of Focus came from two alert types (unusual options 53-54%, sharp move 36-37%),
  and both lost on paper. The old grade (last price, ±20%) is far kinder than real fills: the same 30 sharp-move alerts
  the paper account took were +1.8% on the old grade and −6.5% in real paper trades (spread, slippage, stops).
- **Champion vs challengers (live/focuslab.py, rules/focus_shadow.json):** the current Focus is untouched. Every
  directional alert is also judged by 3 challenger versions at the same moment, and their choice (pick + why) is saved
  with the alert (`data.focus_ch`) and on its test-bench signal. Nothing you see, Telegram, the risk check or the paper
  account reads it (checked on the System page and in the tests).
  - `honest_cap30` (main): honest grade + no alert type over ~30% of the day's picks;
  - `cap30`: the current Focus rules + the same cap (is it the cap that helps?);
  - `honest`: honest grade only (is it the grade that helps?).
- **Honest grade:** the test bench's 1-lot trades of that alert type (ask in, bid out, every charge, the paper
  account's exits), from earlier days only. 15+ trades and average minus its uncertainty above 0 = winning (gets in from
  severity 2, even if the old scorecard demoted it); average plus uncertainty below 0 = losing (never in); anything else
  uses the current Focus bar. Today the bench has no record yet, so the challengers start on the current bar.
- **Type cap:** with 4+ types good enough today, none above 30% of the picks; with 2-3 types, an even split at most;
  while only one type has shown up, 2 of it. One pick per symbol per hour, like Focus.
- **Where:** Scorecard → "Focus: current vs challengers" (picks, mix, honest ₹ a trade on the same alerts, old grade,
  by day); Alerts → **Shadow Focus** view. Days before a version existed are replayed with the same code ("replayed");
  days before the current Focus rules (2 Nov) are not compared.
- **Replay on the Mac's 2 and 3 Nov:** current Focus 255 picks (127 a day: 54% unusual options, 37% sharp move);
  `honest_cap30` 46 picks (23 a day: 30% / 30% / 28% volume surge / 7%), option +9.3% vs +6.4% an hour later (last
  price, before costs: not proof). The honest bench result decides from today on.
- A challenger replaces the current Focus only on Mandeep's say-so, after it beats it on the same days with enough trades.

## Fortune chart: honest ranges for the forming candle and the next few (2.36)

- **Chart page, under the main chart (live/fortune.py, rules/fortune.json):** for the timeframe you pick (1m to 1M) the
  app replays the symbol's own history: every past candle is cut at the same point the forming candle has reached
  (say 70% of its time) and compared with how it really ended. It shows:
  - where the forming candle's close will likely land (68% and 95% ranges, orange lines on the chart) and how far its
    high / low still stretch;
  - its shape so far (hammer, inside bar...) and how often that shape held to the close in this history;
  - how often the rest of such candles went up: about 50% means **no direction edge**, and the page says so;
  - a range cone for the next 6 candles (purple: 68% and 95%), moves measured in the ATR of the time;
  - the trend on that timeframe with its own historical hit rate (a lean, not proven) and the event risk.
- **Checked live:** every forecast is graded when its candle closes ("the 68% range held 69% of 120 forecasts"). In
  the tests, the 68% range held 58-78% on days the history never saw.
- **Buying at 70% of a candle, tested honestly:** the candle scanner now also checks every 15m / 30m / 1H / 75m candle
  at 70% of its time; alertable shapes are paper-traded on the test bench as version `<tf>@70%` next to the
  close-based `<tf>` version, and how often a 70% shape held at the close is counted. The Strategy board will show
  whether entering early beats waiting. Information only: no alert, no paper account.
- Checked: 198 tests, Lab regression 103/103, chart page (1m-1D, index and stock) at desktop and phone, no errors.

## Event engine: official feeds and event risk on every alert (2.35)

- **Official feeds (live/events.py, rules/event_sources.json):** RBI press releases and notifications, SEBI orders and
  circulars, Government (PIB, economy-related only), NSE circulars and BSE notices: free RSS, read every 2 minutes in
  market hours (checked live: all six read on the Mac). Each item is tagged high / medium / low by its words, noise
  (recruitment, greetings, sanctions lists, auction results...) is dropped, it is matched to F&O stocks by name, kept
  across restarts and saved with the day's data. A new **high-impact** one naming an F&O stock (or hitting the whole
  market) goes to Telegram, at most 6 an hour.
- **Event risk on every alert and every test signal:** India's scheduled days (RBI policy, Budget, rules/events.json),
  high-impact world events in the next 2 hours (US CPI, Fed...), the stock's results / board meeting, expiry day, the
  F&O ban list, a market holiday on the next weekday, and fresh official news on the stock or the market. Shown as one
  "⚡ Event risk" line on the alert, the important ones as warnings in the risk check, and recorded as facts
  (ev_level, ev_glob_min, ev_results_d, ev_expiry, ev_ban, ev_off_sym_min...) for the models. **It never blocks an
  alert or a trade.**
- Live page "Events today" panel; System page card for the official feeds (each feed's status); selfcheck
  event_sources. Checked: 194 tests, Lab regression 103/103, Live / Alerts / System pages at desktop and phone.

## Data quality guard (2.34)

- **live/dataguard.py, rules/dataguard.json:** every 5 seconds every live price is checked.
  - A jump bigger than 1.5% (index), 6% (stock / future) or 45% (option above ₹3) since the last check is held as
    suspect: if it snaps back within 10 s it was a **bad print** (recorded, never used); if it stays it was a real move.
  - Crossed quotes (bid above ask) are suspect while they last.
  - An index / stock / future with no tick for 90 / 300 / 120 s in market hours is **stale**.
- **What it changes:** a price-based alert on a symbol whose own price is suspect or stale **waits** (mode "hold",
  on your say-so; listed on the System page; news alerts are never held). The test bench never fills on a quote older
  than 3 minutes or suspect, and never closes a trade on a suspect price. If 30%+ of the liquid instruments go stale
  at once, the health monitor tells you (a stuck feed).
- **Saved for backtests:** every finding goes into the day's recording (part "quality"), so bad ticks can be left
  out of any test. The Kite cross-check will plug in here as one more rule.
- System page "Data quality guard" card; selfcheck data_guard. Simulator: time limits scale with its speed.
  Checked: 192 tests, Lab regression 103/103, System page at desktop and phone.

## Health monitor and keeping the Mac awake (2.33)

- **Health monitor (live/health.py, rules/health.json):** every ~20 s, whether or not the scanner runs, it checks that
  the app is really collecting data and tells you on Telegram and on the System page when it isn't:
  - the Mac slept, the app froze or was closed during market hours ("not running from 10:12 to 10:40, 28 market
    minutes"); every gap is saved per day so backtests know which minutes are missing;
  - the live scanner isn't running when it should (with the reason, e.g. Upstox login needed);
  - today's recording stopped growing; problems piling up (12+ in 10 minutes, the top 3 named);
  - disk under 10 GB; the Mac on battery during market hours;
  - one summary after the close (MB recorded, chains, headlines, candle patterns, test trades, gaps).
- **Keep the Mac awake:** on trading days 08:50-15:45 the app runs macOS's built-in `caffeinate -i -w <app>` (a
  temporary "don't sleep while idle"; it ends at the close or when the app quits; no setting is changed). Closing a
  MacBook's lid still sleeps it: keep it open and on the charger. Switch: rules/health.json keep_awake.
- **NSE holidays 2026** (dated, rules/health.json): nothing nags on a holiday or weekend.
- System page: "Health monitor" card (scanner, recording, keep-awake, power, disk, problems, gaps today, latest
  notices); selfcheck health_monitor. Checked: 188 tests, Lab regression 103/103, System page at desktop and phone.

## Candle patterns on every timeframe (2.32)

- **Multi-timeframe candle scanner (live/mtfcandles.py, rules/candle_tfs.json):** every candle pattern (engulfing,
  harami, hammer / shooting star, pin bar, morning / evening star, tweezer, dojis, inside / outside bar, NR7, inside-bar
  breakout and fakey, rectangle breakout and failure) is checked on **5m, 15m, 30m, 1H, 75m, daily and weekly** candles
  of every index and F&O stock, the moment each candle closes. Intraday candles come from the live 1-minute candles,
  joined to yesterday's recorded ones; daily / weekly from finished days only. A candle still forming is never a pattern.
- **Recorded:** every pattern on every timeframe (data/recordings, part "candles"), and the day's 1-minute candles of
  every symbol (part "bars": backtest data, and tomorrow's scanner continues from them).
- **Facts on every test signal:** which way the latest candle on each timeframe points (cdl_15m_al ... cdl_1w_al,
  cdl_al_sum), so the honest-label model can learn which multi-timeframe combinations work.
- **On trial on the test bench:** alertable patterns (with their key-level rule) on 15m / 30m / 1H / 75m / daily /
  weekly get a paper trade in every style (kind candle_<pattern>, version = timeframe; weekly ones on the week's first
  session). The older 5-minute candle trials keep running as they were. No alert, no paper account until the record
  earns it.
- **Chart page:** "Candles on every timeframe": the last closed candle's patterns and how each forming candle looks so
  far (information only). System page: patterns recorded today and the scanner's last run per timeframe.
- One timeframe per loop and a one-pass pattern scan (same results as the Lab functions, tested): 218 symbols in
  about 0.4 s per closing candle. Checked: 182 tests, Lab regression 103/103 on all baselines, pages at desktop and phone.

## Every signal 3 ways, 4 capital accounts, the mover sweep and the data vault (2.31)

Testing at full width: every signal paper-traded in 8 styles, at 4 capitals, with everything around it recorded, so in
a few months the app has its own backtest data no broker app gives (intraday full option chains, every headline, every
signal and its honest result). Paper only: nothing is ever sent to a broker.
- **3 ways of trading, 8 styles (rules/bench_styles.json, bullets):** only buying (ATM, 1 OTM, 1 ITM, ATM held to the
  close), buying + selling (debit spread, credit spread) and only selling (sell ATM, sell 1 OTM held to the close).
  Fills like the paper account (buy at the ask, sell at the bid, every charge on every leg); target / stop are % of the
  premium paid or received. 2.30's option buy and debit spread fill exactly as before. A style is a list of legs: add
  one in the file, no code change; a broken one is skipped and shown on the System page.
- **Money blocked per lot (live/margin.py, rules/margin.json, dated):** premium for buys, an estimate of SPAN + exposure
  for sold options (hedged ones about 75% less). So each capital only takes what it could really afford: with ₹40K that
  is buying and some spreads; naked selling needs about ₹1.2L a lot of Nifty.
- **Capital test (Strategy board):** 12 virtual paper accounts, ₹40K / ₹1.5L / ₹3L / ₹5L × only buying / buying +
  selling / only selling, each following its tier's rules (lots, risk a trade, trades a day, daily loss stop, profit
  lock, money for margin) and growing with its profit. Each is run two ways: every signal that fits (first come), and
  **proven only** (strategies already positive after costs on earlier days: a walk-forward test of following the board).
- **Mover sweep (live/movers.py, rules/bench_movers.json):** every 15 minutes the F&O stocks moving most today (measured
  in their own daily range) and fast-moving indices are tested both ways, with the move and against it: the yardstick
  every strategy has to beat. They stay "in play" for the day and every Lab library / book rule runs on them too.
- **Facts on every test trade:** one row per signal (bench_signals) with what the app knew then (trend, day type, VIX,
  IV, PCR, OI, order flow, news, results and events ahead, daily / weekly trend, world, movers) and how it rated it
  (severity, score, conviction, Focus), for the honest-label model next.
- **Data vault (rules/vault.json):** besides every streamed price each minute, today's recording now keeps every full
  option chain the app fetches (indices every 3-6 min) plus a full chain of every F&O stock every 30 minutes (only with
  spare Upstox calls; it never changes what the scanner uses), every headline, and the market around it every 5 minutes.
  Compressed at the close into data/recordings. The System page shows what was recorded today and on past days.
- **The bench has its own database (data/bench.db):** tens of thousands of test trades a day, and the board / accounts
  reading them on their own connection, can never slow or lock the live engine (tested: a write during a full
  recompute takes 2 ms; the board on 1 million trades: 3 s once, then 0.1 s). The 2.30 trades are copied over once and
  the originals are kept.
- Checked: 177 tests incl. no-clash (new: bench styles, mover settings, the vault only with spare calls, today's
  recording); Lab regression 103 of 103 on all four baselines; Strategy board and System page at desktop and phone
  width, no errors, no sideways scroll; a simulator session ran all 8 styles, the mover sweep and the vault.

## Test bench, Strategy board, capital for any amount (2.30)

The goal: find what makes money for a ₹40K option buyer, from live markets, as fast and as honestly as possible.
- **Test bench (live/bench.py):** every directional alert (Focus or not, demoted or not), every idea on trial and every
  Strategy Lab library / book setup on the indices (84 entry rules) gets a 1-lot paper trade, filled like the paper
  account: buy at the ask, sell at the bid, STT 0.15% and every charge, the paper account's target / stop / time limit,
  closed by 15:15. Two styles each: **option buy** and **debit spread** (the same option bought, the one 2 strikes out
  sold). No daily cap: the record grows with every signal. Day type, days to expiry, time and money per lot are kept.
- **Strategy board (Test & research → Strategy board):** every strategy × style ranked by money per trade after costs
  minus its uncertainty, for today's day type (trend / range / quiet / volatile) or all days, with today's live
  results, filtered to what fits your capital. "Best for you right now" needs 5+ closed trades and a positive rank.
  The Live page shows the top 3 for today's day type.
- **Honest grade on the Scorecard:** next to the old "worked %", each alert type's real ₹ a trade from the bench.
  Demotion, Focus and the conviction model keep the old grade until you switch.
- **Capital:** type any amount ("40k", "1.5 lakh", "2,00,000", "1 cr") on the Paper page or the Strategy board; you see
  what it means before saving; wrong input gets a clear message (the old field read "40k" as ₹40). One capital for
  paper, the risk check, the Lab and the board; saving applies the account rules for that amount (rules/capital.json;
  ₹40K = the small-account preset, unchanged).
- **Prop-firm challenge (Paper page):** +10% without a 4% losing day or a 10% drop, over 20+ trading days (rules in
  rules/challenge.json). Start a new one any day.
- **Tilt coach (Paper page):** your patterns in numbers (after two losses, by who took the trade, by hour, busy days);
  after two losses in a row the risk check shows a reminder (a warning, never a block).
- Checked: 168 tests incl. no-clash; Lab regression 103 of 103; Strategy board, Live, Paper, Scorecard and settings at
  desktop and phone width, no errors; typing in the capital box survives the Paper page's 3-second refresh.

## Live page, Alerts and a broker-style chart (2.29)

- **Live page works when the market is closed:** index cards from the last session (saved every minute while the
  scanner runs), else Yahoo. No alert list on the Live page any more (they live on the Alerts page).
- **Index cards:** day range, 52-week range, all-time high / low (Yahoo, since 2007 for Nifty), daily and weekly trend,
  and **merged support / resistance**: OI walls, yesterday's high / low / close, pivots, last week's and the 20-day
  high / low, 52-week and all-time highs, round numbers; levels that agree are one zone (live/levels.py).
- **Sensex and GIFT Nifty:** change in points, open, previous close, day range, 52 weeks, all-time high; GIFT's average
  price, contracts and its gap to Nifty (premium now, or a hint for the next open after the close).
- **World markets:** US (Dow, Nasdaq, S&P 500 + futures, US VIX), Asia (GIFT, Nikkei, Hang Seng, Shanghai, Kospi,
  Taiwan, ASX, Singapore), Europe (FTSE, DAX, CAC, Euro Stoxx), money and commodities (USD/INR, dollar index, US 10Y,
  Brent, gold, silver, Bitcoin), with day range, 52-week range and all-time high; refreshed every 30 seconds.
- **Alerts page:** Act now → Focus (Focus plus the other important ones that are not demoted) → All, each with its
  count; the type chips are quick filters; the view, type and symbol are remembered.
- **Chart:** 1m 3m 5m 15m 30m 1H 1D 1W 1M with years of history (Dhan, cached on the Mac; Yahoo without Dhan); older
  bars load as you scroll left; each timeframe opens at its own zoom. Clean by default: candles plus the move
  prediction (scenarios, expected move); every indicator and level is one click away and remembered. Indicators are
  computed on all loaded bars. Opens at once when the market is closed (side panels follow).
- **All timeframes:** small to large (5m → daily), each at its own zoom, and an **All timeframes read** at the top of
  the side panel: one verdict (aligned trend, pullback or bounce, range), each timeframe's trend, RSI, structure and
  nearest levels, and what would change the view.
- Checked: 162 tests incl. no-clash; Lab regression 103 of 103; Live, Alerts, Chart, Scorecard and System at desktop and
  phone width, no errors, no sideways scroll.

## Everything connected: the bigger picture on every alert (2.28)

An end-to-end check of chart data → strategies → news → fundamentals → score → risk check → paper. What was missing
or not joined up, and what changed (nothing that decides a trade changed: score, Focus, risk verdict and paper are the same):
- **Daily / weekly trend was on the chart only, not in alerts.** Now every alert records the bigger picture (daily and
  weekly trend, supertrend, RSI, where price sits in its 20-day range, room to the 20-day high / low) from the daily
  candles already loaded, finished days only. Shown on the alert as "🔭 Bigger picture".
- **No results calendar.** NSE's upcoming board meetings (results, dividends, fund raising) are read every 6 hours.
  Alerts on a stock with results today / tomorrow say so; index alerts on RBI / Budget days say so.
- **Risk check warnings (not blocks):** results today / tomorrow (IV crush, gap), index event today, against the daily
  trend, right at the 20-day high / low. PASS / BLOCK is unchanged; these become rules only on your say-so, once the
  record shows they help.
- **Conviction model:** a challenger that also uses the bigger-picture facts competes with the current model on the
  same unseen days and replaces it only if it is 0.02 AUC better. The current model is unchanged (tested).
- **Strategy Lab:** the same daily-trend facts (d_trend, d_vs_ema20, d_pos20) in the bar table and in live Lab rules;
  5 more book setups that follow the daily trend; untested library / book setups are queued automatically before every
  Lab run (1-year and 5-year, including the nightly run), so nothing new waits for a button.
- **5-year Lab rules never reached live.** Rules it promotes now run live **on trial** (recorded and graded per rule,
  Scorecard → On trial), until you switch one on.
- Chart overlays say when a Lab rule needs facts the chart can't rebuild for past days (VIX, expiry, IV, daily trend).
- The AI "Why?" note now reads the bigger picture too.
- Checked: 154 tests incl. no-clash; Lab regression 103 of 103 identical on old and rebuilt bar tables; alerts,
  Scorecard, System, Lab and Chart pages at desktop and phone width, no errors. System page lists the NSE results
  calendar and two new checks (results calendar loaded, daily trend known).

## The basics, trained in: candles, price action and chart patterns (2.27)

From your three basics books (The Candlestick Trading Bible, Fidelity / Kirkpatrick "Identifying Chart Patterns", A to Z
of Stock Market), split into gun and bullets:
- **Gun (built once, shared live and in the Lab):** a candle-shape engine (live/candles.py) that reads 15 patterns on
  any bars; "formed at a key level" (the bar came to yesterday's high / low / close, the opening range or VWAP and
  closed on the right side); and a **trial recorder** (live/trials.py) that follows each idea's stop and 2R target live.
- **Bullets (on trial, nothing you see changes):** engulfing, harami, dragonfly / gravestone doji, hammer / shooting
  star, pin bar, morning / evening star, tweezer, outside bar, inside-bar breakout and fakey, rectangle breakout and
  failed breakout. Each is one line in the bullet catalogue marked "shadow": the engine records and grades it, but it
  never reaches your alerts, Telegram, Focus, AI notes, scorecard, conviction model or paper account. Live on the
  indices and the Lab's first 30 stocks. Results: **Scorecard → On trial**.
- **Strategy Lab:** 15 book setups (306 versions with every exit), e.g. pin bar with the trend at a level, engulfing at
  the 21 EMA or at a 50-61.8% pullback, inside-bar breakout / fakey, stars at the day's extreme, tweezers at
  yesterday's high / low, rectangle breakout with confirmation, failed breakout = stop and reverse. Tested on both
  indices and every F&O stock with history. Press **Test the strategy library** after updating (book setups show 📗).
  New Lab facts: 15 candle patterns, distance to the 21 EMA, distance to the nearest key level, level touch.
- **Chart page → All timeframes → strategy overlays:** every candle idea can be applied / removed on the chart (where it
  fired in the last 10 days, stop / target, how each ended).
- On synthetic data every book setup fails, as it should (random data has no edge); the real test is your 5-year data.
- Checked: 148 tests incl. no-clash and a new self-check (ideas on trial stay out of alerts / Telegram / paper); Lab
  regression 103 of 103 identical on old and rebuilt bar tables. Your next Lab run rebuilds the bar table once (new
  facts), which takes a few extra minutes.
- Later from the books: wedges, triple tops, gaps, and option structures (spreads, strangles) for the strategy desk.

## Options lens (2.26)

Trade today → **Options lens**: StockMojo-style tools built from the app's own minute-by-minute recording (no scraping,
no extra data plan), so every value is recorded and the Lab can test it later.
- Per symbol: **ATM straddle** through the day with its average, **call vs put premium** (which side is decaying),
  **put OI − call OI** change since the open (who is writing), **ATM IV and PCR** through the day, **OI by strike** now
  and since the open; straddle decay, max pain and the call / put walls.
- Whole market: **breadth** through the day (F&O stocks up / down, % above VWAP), **futures buildup** heatmap (long
  buildup, short covering, short buildup, long unwinding), **sectors**, **who is moving the index**, **FII / DII cash
  and participant positions**, and an **IV grid** of every F&O stock (IV, 15-min change, IV ÷ HV, PCR).
- While the scanner runs it shows today; otherwise the last recorded session. Refreshes every minute.

## All timeframes on the chart page (2.25)

Chart page → below the main chart, **All timeframes**: 1D, 75m, 1H, 15m and 5m side by side (one column on a phone).
- **Markings that suit each timeframe** (computed, the same maths as the scanner and the Lab; not drawn by AI):
  1D: previous day / week / month high-low, EMA 20/50/200, swing highs/lows. 75m and 1H: EMA 20/50, Supertrend, swings
  (HH/HL/LH/LL) and structure. 15m: VWAP, 30-min opening range, CPR, chart patterns. 5m: VWAP bands, EMA 9/21, 15-min
  opening range, OI walls.
- **Higher-timeframe levels** on lower charts (tagged "1D·PDH", "1H·Swing high"), **confluence zones** where 2+
  timeframes meet (table + orange lines), and a **trend strip** ("4 of 5 timeframes up", "all aligned").
- Less clutter: each chart shows only the levels near the price; a zone replaces the levels inside it. **Layers**
  turns each kind on or off.
- **Test a strategy on the chart:** pick a setup or a live Strategy Lab rule → **Apply**: every signal of the last
  5/10/20 sessions on the 5-minute panel and the main chart, with stop, target and how it ended (R), plus a score.
  **Remove** clears it. (Underlying moves only; the Lab tests options, costs and slippage.)
- 75m = five candles a day from 09:15 (the Indian standard); 1H and 75m are built from 15-minute bars.
- Data: Dhan candles (daily, 15-min, 5-min), cached in data/charts and refreshed at most every 30 minutes, plus
  today's live minutes; without Dhan the scanner's own history. Panels refresh as candles close (every minute).
- **AI read this chart** now also gets every timeframe's trend and the confluence zones.

## Bullets out of the engine: rules/ folder and the bullet catalogue (2.24)

- **rules/** (dated facts, plain JSON you can read): `events.json` (Budget, RBI policy, election days; now up to date
  with RBI's FY27 calendar: 8 Apr, 5 Jun, 5 Aug, 7 Oct, 4 Dec 2026, 5 Feb 2027), `costs.json` (charges, each entry valid
  from a date), `lots.json` (index lots), `stocks.json` (named stock lists). A broken file falls back to the built-in
  values and shows on the System page. Paper trades, the risk check and the Lab read charges from here.
- **live/registry.py** (the bullet catalogue): every alert / setup / pattern / strategy kind with its label, cooldown,
  auto-paper flag and display details. The detectors, chart scanner, paper account and screens read it; a new kind is
  one line there. System page → Bullets lists them all.
- Same values as before, so nothing moved: tests compare the old tables and charges with the new ones; Lab regression
  on a synthetic Lab: 103 of 103 rules identical. Only change in results: the Strategy desk's strict filter now also
  skips the 2026 RBI policy days (they were missing).
- "Any F&O stock" Lab rules firing on a stock the Lab never tested them on now say so in the alert ("tested on other
  F&O stocks, not on X"). Setting `lab.stock_rules_tested_only` (off by default) limits them to tested stocks.

## System & logins page (2.23)

Setup → **System & logins**: open it before the market opens.
- **Before the market opens:** Upstox logged in, Dhan token, TOTP, Claude, Telegram, disk, no clashes: ✓ / ✗ / –.
- **Every connection** (Upstox, Dhan, Claude, Telegram, Yahoo, NSE): status, what it is used for, and its logins and
  buttons in one place (Log in with Upstox / Log out; Dhan client ID, token, TOTP on/off, Test, Renew; Test Claude;
  Telegram test message).
- **Run live check:** one small call to Upstox and Dhan (no AI message, no Telegram message).
- **Which source does what**, with each one's limits; **background jobs**; **no-clash checks** (the same checks the
  tests run, live/selfcheck.py); **problems in the last hour** grouped from the app log.

## One Dhan token, one keeper (2.22.1)

All ways of getting a Dhan token (pasted token, Log in with Dhan, Renew, TOTP) go through one keeper, one at a time;
whichever token was saved last is the one every part of the app uses (download, order book, news, movers switch to it
on their next call). Order: renew ~3 h before expiry; if the token is gone, TOTP makes a new one (at most every 5 min).
If Dhan refuses a token TOTP made minutes ago, the app does not make token after token: it says to check the Data API
plan and tries again after an hour. Tip: let the app manage the token; a token made elsewhere for the same account
can replace the app's (Dhan keeps one active), and the app then simply makes a fresh one.

## Dhan automatic login with TOTP (2.22)

The app makes a new Dhan token by itself whenever the old one is gone (Mac was off, token expired, Dhan refused it),
using Dhan's documented Generate Token API (client ID + PIN + TOTP code). No daily step at all.

One-time setup:
1. web.dhan.co → Profile → DhanHQ Trading APIs → **Set-up TOTP** → Add TOTP. Scan the QR in Google Authenticator
   (or any authenticator) **and** copy the text key shown under the QR. Confirm with the first 6-digit code on Dhan.
2. Strategy desk → Dhan keys → Automatic login (TOTP): enter the Dhan PIN and the text key → **Turn on automatic
   login**. The app checks them with Dhan first (and makes today's token); only then are they kept.

Safety:
- PIN and key are kept in the **macOS Keychain** (encrypted, tied to your Mac login), never in user_settings.json,
  the logs, the browser or git. They go only to auth.dhan.co over HTTPS; error messages never contain them.
- A wrong PIN / key stops automatic login at once and says so (app + Telegram): no retry loop that could lock your
  Dhan account. It restarts when you save them again. At most one automatic login every 5 minutes.
- The token is used for market data only: the app has no order / position / funds / holdings calls (enforced by
  tests/test_safety.py). **Turn off** removes the PIN and key from the Keychain.
- Keep the Mac's own login password on, and FileVault on (System Settings → Privacy & Security).

## Log in with Dhan (2.21.1)

Dhan tokens last 24 hours and an expired one can't be renewed (the Mac was off). For a lasting setup, use Dhan's
API key + secret (valid 12 months):
1. web.dhan.co → Profile → DhanHQ Trading APIs → switch to **API Key** → name `Stockway`, Redirect URL
   `http://127.0.0.1:8765/dhan/callback` → Generate. Copy the key and the secret.
2. Strategy desk → Dhan keys → paste client ID, API key, API secret → Save.
3. **Log in with Dhan**: Dhan's own login page opens (password / OTP / PIN go to Dhan only); the app gets the token
   and saves it. While the app is open it renews the token by itself; if the Mac was off for a day, one click on
   Log in with Dhan (the Telegram note and the 5-year panel link to it).
- **Renew now** checks that renewing works with your token.
- The app never stores your Dhan password, PIN or TOTP. Market data only.

## 5-year download that completes itself, and a sturdier engine (2.21)

**Download (Strategy Lab → 5-year Lab)**
- Speed is set by Dhan: 5 calls a second and 100,000 a day on the Data APIs; one call = one strike, one side, one
  trading day. The download now uses up to 92,000 calls a day (the rest stay for live news and movers) at the full
  shared speed, and starts again by itself after midnight.
- Nothing is missed: trading days come from Dhan's own Nifty candles (no guessed holidays); a manifest records every
  day on disk; each run fetches exactly the missing days (whole months, holes inside months, the newest days). A
  network error never counts as "no data": after 3 in a row the download pauses and retries the same day. Each
  finished day is saved at once, so closing the app or a sleeping Mac loses at most one day in progress.
- It resumes by itself whenever the app is open (after a restart, a network drop, a new day or a new token). A Stop by
  hand is respected for the rest of the day.
- Universe: Nifty, Bank Nifty and every NSE stock with options; the 30 most liquid first, top 80 by turnover ATM±3,
  the rest ATM±1. It pauses below 10 GB free disk.
- The panel shows the whole picture: months complete / partly on disk / pending, trading days and calls left, Dhan
  calls used today, token validity, disk free. The bar is overall progress (it no longer restarts at 0%).
- All Dhan clients share one speed limit and one daily counter, so the download and live news / movers never push
  each other over Dhan's limits. Upstox stays the live price feed; the two don't overlap.
- An expired Dhan token is remembered: news and movers go quiet (no log line every minute), a Telegram note goes out
  once, and everything resumes by itself when a new token is pasted.

**Engine (gun) armour**
- One alert, setup, stock or Strategy Lab rule that fails is skipped and logged (at most every few minutes); the live
  scanner keeps running. Paper updates, big prints, VIX checks and the market view are guarded the same way.
- Strategy Lab: one research round per Lab folder at a time (a manual run waits for the nightly one instead of
  overwriting it); results and the bar table are saved atomically.
- Simulator on a weekend: the risk check no longer blocks every paper trade as "market closed".
- Quieter window: yfinance's "possibly delisted" lines during a network blip are hidden; a repeated AI error is
  logged once per 30 minutes.

## Dhan token renews by itself (2.20.1)

Dhan Web tokens last 24 hours. While the app is open it now checks the token every 10 minutes and, about 3 hours
before it expires, calls Dhan's Renew Token API (Authentication → Access Token → Renew Token), saves the new token and
every running Dhan connection (5-year download, order book, news, movers) switches to it on its next call. The Dhan
keys box shows "valid till … · last renewed …".

- No PIN, TOTP or password is stored or used: only the token you pasted.
- An expired token can't be renewed. If the Mac or the app is off for more than a day, make one new token on
  web.dhan.co, paste it once, and it renews by itself from there.
- Market data only: renewing the token doesn't touch orders, funds or holdings.

## Dhan Pro, checked against Dhan's own docs (2.20)

- **5-year download fixed to Dhan's real limits:** one trading day per call, 5 calls a second, 100,000 a day. The app
  spends up to 90,000 a day (10,000 stay free for live news / movers), skips holidays after one call, and continues by
  itself every evening until done: Nifty + Bank Nifty in about a day, the 30 stocks over about 5 more.
- **Dhan news headlines** (every minute in market hours) join the news feed with Dhan's own stock tags, so news alerts
  and the "news with / against" fact see them sooner.
- **Dhan market movers** every minute: stock options / futures by OI gainers and volume, F&O stocks by price. The Live
  page shows the names in play; rank, lists and direction are new conviction-model facts.
- **200-level order book:** packet format confirmed (41 = buy side, 51 = sell side, little-endian).
- Not used on purpose: Dhan technical data (no history, so it can't be backtested; the Lab computes the same
  indicators itself) and the CAS / portfolio feeds (your real account).

## Dhan Pro data: 5-year Lab and the 200-level order book (2.19)

Needs Dhan's Data API (Pro, ₹999/month): client ID + access token on Strategy desk → Data and settings. Market data
only: no orders, no account or holdings data (Dhan's CAS feed is deliberately not used).

- **5-year Lab (challenger)**: Strategy Lab → 5-year Lab → Download 5 years. Dhan's expired-options archive (1-minute
  from 2021; Nifty / Bank Nifty ATM ±10, 30 stocks ATM ±3), only the months before the Upstox history, saved in
  data/lab5y with the Upstox files linked in. Resumable, newest month first. "Run 5-year research" runs the same search,
  library, ₹40K finder, exit board and model strategies there; the panel compares it with the current Lab. The current
  Lab, its results and its live rules are not touched; switching is your call. It also runs every night once it has data.
  Stock entries are every 15 minutes there and numbers are 32-bit, to fit 5 years of 30 stocks in memory.
- **Order book (Dhan 200-level)**: Nifty and Bank Nifty futures, live from the market open: % of quantity waiting to buy
  near the price and the biggest walls, on the Live page index cards. A row per minute is saved to data/depth (past
  order books can't be bought, so recording starts now), and the imbalance is a new fact for the conviction model.
- Next with the Pro plan: Dhan news headlines and market movers into the alerts (after checking their API with your token).

## Pro stop-loss / targets, the ₹40K finder and several models (2.18)

- **Pro plan on every alert (testing):** entry, stop-loss and target set on the chart the way well-known traders do,
  plus the option's estimated SL / target, max loss per lot and whether it fits ₹40K (lot ≤ ₹10K, loss ≤ ₹2,000).
  Four styles (lab/exits.py): ATR 2R (Van Tharp R-multiples + Wilder ATR), signal candle 2R (Linda Raschke /
  Al Brooks), breakeven 3R, Chandelier trail (Chuck LeBeau). The one shown is the style with the best worst case over
  validation and holdout. Paper trades keep the current exits (champion) until a style wins.
- **Champion vs challengers, on history and live:** the Lab re-runs the best rules with every exit (Strategy Lab →
  Stop-loss & target), and every live alert's option is followed in shadow under the current exit and all 4 styles
  (Scorecard → Stop-loss & target styles on live alerts). First result (2 years, Nifty + Bank Nifty): no chart style
  beats the current % exits out of sample yet; on random entries every exit loses (−₹208 to −₹261 a trade).
- **Start with ₹40K (Strategy Lab):** every option-buying rule re-tested only on lots ≤ ₹10K, chosen on validation,
  judged on the holdout, with a ₹40K account run through it (end balance, worst day, deepest fall). Index and stocks.
  First result: 10 of 43 rules that made money on validation also made money on the holdout; none with strong evidence.
- **Several models:** the conviction model now compares gradient-boosted trees (champion), logistic regression and a
  random forest on the same unseen days; a challenger replaces it only with 0.02+ better AUC. The Lab also trains
  model strategies (3 models × 4 exits × 4 score cut-offs × calls / puts) with the same train / validation / holdout
  test; ones that pass fire live on paper. First result: 0 of 96 passed.
- Lab rules can now use the chart-level exits; their paper trades follow the chart stop / target (paper only).
- Regression check: the 594 saved Lab results are identical after rebuilding the bar table with this code.

## Stock options and the conviction model (2.17)

Aim: start with ₹40K buying options on stocks as well as indices, with alerts that weigh everything at once.

- **Conviction score (0-100) on every alert**, from a model that learns which alerts are worth an option buy. It looks
  at the stock (move, VWAP, futures buildup, order flow, unusual options, IV), the option you'd buy (price per lot,
  bid-ask spread, delta) and everything around it: Nifty, breadth, the stock's sector, global markets, VIX change and
  news from the last hour (news is now checked every minute in market hours). Trained on earlier days, judged on the
  latest days it never saw; **trusted only with 5+ days and a holdout AUC of 0.60+**. Until then the score is hidden
  and Focus works as before; once trusted, Focus = conviction 85+. Scorecard → Conviction model shows its state and
  what drives it.
- **₹40K chip / filter**: alerts whose option lot costs ≤ ₹10,000 (fits a ₹40K account). "₹40K only" on the alerts list.
- **Context chips** on alerts: Nifty, sector, global, breadth and news, each with or against the trade.
- **Stock option history** (Strategy Lab → Stock options data → Download 12 months): 1-minute option prices of 30
  liquid F&O stocks from Upstox Plus, newest month first. 6-8 hours (Upstox's rate limit), in the background, resumable,
  and each new month is added by itself after the close. Market data only.
- **Strategy Lab on stocks**: once downloaded, the Lab tests rules on "any F&O stock" (one trade at a time, like a
  ₹40K account; the earliest signal of the day wins), with stock slippage (wider spreads). Promoted stock rules scan
  every F&O stock live and paper-trade like the index ones. No stock straddle selling (margin in lakhs).

## Strategy library, indicator settings and option selling in the Lab (2.16)

- **Strategy library** (lab/library.py, "Test the strategy library" button): 16 well-known setups in our own words with
  sources — first 5-min candle breakout ("9:20 setup" popular with Indian option buyers such as Ghanshyam Tech), 2:20
  candle, Crabel opening-range breakout (15/30 min), Supertrend + VWAP (10,3 / 7,3 / 10,2), fresh Supertrend flip,
  Raschke's Holy Grail, Connors' RSI(2), Bollinger squeeze and band fade (2.0 / 1.5 sd), VWAP bands, MACD + EMA, EMA 9/21,
  Ochoa's narrow CPR, previous-day high/low breakout, the 9:20 short straddle (25/35/50% stops, 10:30 variant) and a
  late-morning quiet-day straddle / iron fly. Every version × every exit is tested like any rule.
- **Indicators with their usual settings** added as facts: Supertrend (3 settings), Bollinger %B and width (2 settings),
  VWAP bands (z-score), MACD 12,26,9, ADX/DI 14, RSI 2/7/14, EMA 5/13 and 9/21, SMA 20, CPR width and position, first-candle,
  30-min and 14:20-candle ranges. Computed within the day (as the live app does), so long settings start later in the day.
- **Option selling** in the Lab: ATM straddle with a stop per leg (25/35/50%) to 15:15, and an iron fly (wings 4 strikes
  away, ~₹40-60K margin) with a loss stop on the credit. Promoted selling rules alert and paper-sell both legs when the
  paper account is ₹1.5 lakh or more.
- **Live by evidence**: promoted rules trade on paper by themselves only with moderate/strong holdout evidence (holdout
  t ≥ 1), or when you tick them.
- **Result (2 years, 48,019 rules)**: all 16 famous setups fail (the 9:20 straddle made +₹1,738/lot a trade in 2024-25,
  then lost in 2026, as reported when it got crowded). Random option buys lose ~₹220/trade, random straddle sells ~₹160,
  random iron flies ~₹590 (four legs of costs). The strongest found: selling the ATM straddle (25% leg stops) when
  +DI − −DI > 22 and the day's range is still under 0.82% — positive in all three periods, holdout 88 trades, +₹492 avg,
  t 3.5, 74% green days, worst day −₹3,657; it needs straddle margin (~₹1-2 lakh), not ₹40K.

## Strategy Lab: thousands of rules, ebooks and Claude, tested honestly (2.15)

- **What it tests**: intraday rules that buy the at-the-money Nifty / Bank Nifty call or put one minute after a 5-minute
  bar closes, on ~20 facts known at that moment (moves, VWAP, EMAs, RSI, opening range, yesterday's high/low, gap, range
  expansion, VIX, ATM IV and its change, priced move, days to expiry, weekday), with five exit rules. Per lot, real
  charges and slippage, on the 2-year 1-minute option history. ~7 ms per rule, so 10,000+ rules per run.
- **Where rules come from**: a random search plus mutations of the best; **your ebooks** (PDF / EPUB / TXT on the Strategy
  Lab page; Claude reads the rule-heavy passages, turns concrete rules into testable ones and lists what it can't test
  yet); **Claude's own ideas** from what has worked and failed so far.
- **The guard**: train (first 60% of days) → validation (next 20%) → holdout (last 20%, never used to choose). Promoted =
  passed all three; evidence strong / moderate / weak by the holdout t-stat. The page shows how many rules were tried and
  how many would pass by luck, and hides nothing that failed.
- **Small-account accounting**: 1 lot, the day stops after a loss, so green-day % and worst day are what a ₹40K account
  would have lived through. Paper page: **Small account (₹40K)** preset (1 lot, max 2 trades/day, stop after one loss,
  lock the day at +₹1,200).
- **Live**: promoted rules (switched on) fire as "Strategy Lab" Act-now alerts on the bar that closes, go through the risk
  check, and are paper-traded with the rule's own exit (including the trailing exit). A rule that loses money over 15
  live paper trades is switched off automatically.
- **Every evening (16:15)**: new expiries are fetched (when logged in), losing live rules are switched off, Claude adds a
  few ideas, and a research round runs.
- **First result on real data (30 Oct 2026)**: 23,000+ rules tried; random entries lose ~₹220/trade; 3 rules promoted
  (expiry-morning ATM put buys), all with weak holdout evidence and fewer than the ~43 expected by luck. No rule has a
  proven edge yet; the 3 trade on paper only to build a live record.

## Paper account, watchlist and trading from the chain and chart (2.14)

All of this is paper: nothing reaches a broker, ever.

- **Paper account**: starting capital, account value now, today's P&L (booked + open), free cash, money in open
  positions, all booked P&L. The side bar shows today's P&L next to "Paper trades" (green / red), every 5 seconds.
- **Close all** button; each position shows its stock's live price, today's % and the move since entry, with links to
  its chart and option chain. Closed trades show the stock's entry → exit price.
- **Option chain B / S**: paper Buy or Sell any strike at the live price (Lots box above the chain). Sell closes a
  position you hold, otherwise opens a paper short (margin estimated at 15% of the underlying value).
- **Chart**: Paper BUY (at-the-money call) / Paper SELL (at-the-money put) buttons; Focus alerts are marked BUY / SELL
  on the chart and listed in "Trade signals", each with a paper-trade button.
- **Aggressive auto trading** switch (Paper page): the system paper-trades every up/down idea (Important and
  Act-now), even when the risk check blocks it, up to 15 open, 09:16–15:15. Tagged "aggressive" in reports.
- **Alerts**: live price, today's % and the move since the alert on every card; the Paper trade button disappears
  once an alert is 5 minutes old (the server refuses it too).
- **Watchlist** page: your symbols plus up to 8 smart picks (Focus alerts in the last 90 minutes, then the most active
  F&O stocks), with price, 5/15-min move, VWAP, volume pace, futures buildup, IV/PCR, range, support/resistance, bias,
  last alert, and B / S paper buttons.
- **Scanner Simple view** (default): Bullish / Bearish / Mixed plus one plain sentence per stock; "How to read this".
- **Live page**: Sensex (live from Upstox, else Yahoo) and GIFT Nifty (near-month future from NSE IX's public site).
- **Market brain** writes a fresh rule-based note every 5 minutes between Claude's hourly notes.
- **World**: all markets refresh every 30 s in about 2 seconds (Yahoo chart endpoint in parallel); sparklines show
  today against the previous close (dashed), coloured like the % change; previous closes from the daily table (Yahoo's
  own is sometimes a day stale for Indian indices).

## Discipline, Focus and the day report (2.13)

Built from the first live day (30 Oct 2026: 27 paper trades, 24 of them against the risk check, net −₹27,670; the 3 it
passed made +₹948; 3,584 alerts):

- **The risk check binds paper trades.** Clicking Paper trade re-checks the idea at that moment. Hard rules cannot be
  broken, even by hand: market not open / before 09:20 / after 14:45, weekend, F&O ban, already holding the symbol,
  daily loss limit, over-trading limit, and a 30-minute cool-off after two stop-losses in a row. Soft reasons (reward:risk,
  spread, cheap option, losing history, size) can be overridden with a confirmation: 1 lot, tagged "override", reported apart.
- **Focus feed (default).** Act-now alerts that are not demoted, at most one per symbol per hour. Pop-ups, sounds and
  Telegram follow Focus. Everything is still recorded and graded; "All" shows it. On day 1, Focus alerts worked 78% of
  decided cases (option +6.4% after an hour) vs 64% (+1.0%) for all alerts.
- **Scorecard counts decided cases.** Hit rate = option +20% first vs −20% first, among alerts that reached either within
  an hour; flat hours no longer count as failures. Alert types under 45% over 20+ decided cases, or losing over 2% of the
  option on average over 40+ alerts, are demoted (out of Focus, no Telegram, no auto paper trade).
- **Day report** (Briefs page, also in the post-market review): paper P&L, PASS vs blocked vs override, entries outside
  the window, exits, best/worst trades, Focus vs all alerts, best/worst alert types, and lessons for tomorrow.
- **Claude's allowance goes where it matters.** On the Pro plan, automatic "Why?" notes only for act-now alerts the risk
  check passed, one at a time, with 8 calls kept for the hourly market notes.
- Fixed: the post-market review is filed under the session it describes (not the next morning's date); simulator
  notes and reviews never mix with real-market ones; notes made while the market is closed say so.

## Strategy desk (aim: a positive average day)

Institution-style intraday strategies on Nifty and Bank Nifty, every one with a capped worst case:

| Strategy | When it earns |
|---|---|
| Iron fly (sell ATM straddle + wings, a stop on each side) | Calm days: options lose value faster than the index moves |
| Iron condor (sell OTM call + put + wings, combined stop and target) | Range days |
| Expiry-day iron condor | Expiry days, when time decay is fastest |
| Opening-range breakout debit spread | Days that break out after 9:30 |
| Trend-day debit spread | Clean one-way days |
| Chart setup debit spread | Four of the chart setups below (not OI-wall rejection: no OI in history), same code as the live scanner |

How it decides, the way a desk does:

1. **Test on real history.** Upstox Plus expired-options data (or Dhan's Data API): 1-minute prices and OI
   for at-the-money ±10 strikes of the nearest expiry, held at fixed strikes exactly as a position would be.
   Implied volatility is computed from the prices (Black-Scholes).
   All charges (brokerage, STT 0.15%, exchange, SEBI, GST, stamp) and slippage are included.
2. **Walk forward.** About 100 variants (entry time, strike distance, stops, filters). Each month, only the
   previous 6 months are used to choose; only the following month counts. A variant must have enough trades,
   a profit factor of 1.15+ and profit about 2 standard errors above zero. Otherwise the desk stays in cash.
3. **Size and guard.** Lots are sized so that a trade hitting its stops loses about 1.5% of capital, with a hard
   cap on the theoretical worst case and on margin. Everything closes for the day after a 2% loss.
4. **Paper trade the plan** live every day (same rules as the backtest) and compare with the backtest.

**Setup report card.** The backtest also replays every live chart-setup signal on the same 1-minute option
history (buy the ATM option, exit at the setup's target/stop or after 90 minutes, all costs) and shows, per setup,
signals, win rate, average ₹ per lot and whether it beats luck. Live Nifty/Bank Nifty setup alerts quote this record;
setups that historically lose become info-only (no paper trade). An AI filter (gradient boosting on ~25 facts known
at the signal) is tested month by month on unseen months and is used live only if it passes.

**Days like today.** On top of the 10-year end-of-day test (iron condor / iron fly / straddles held to expiry), the
desk finds the 20% of past entry days that looked most like the latest close (India VIX level and direction, trend
vs the 20-day average, the day's move, how rich options are vs recent moves) and shows how each strategy and entry
timing did on those days, next to all days and next to the strict walk-forward's own picks, with the next entry date.
It refreshes itself after each new end-of-day file. History, not a forecast; paper only.

Setup: log in to Upstox (Plus plan) on Live setup → Strategy desk → Check access → Download history (about
1–1.5 hours per year of history, resumable; data starts 2022) → Run backtest. Re-run monthly.
Dhan works too (Client ID + token under "Or use Dhan instead").

## Chart, world monitor and AI brain

**Chart** (TradingView Lightweight Charts): 1/3/5/15-minute candles for any index or F&O stock with
VWAP + bands, EMA 9/21/50, Supertrend, RSI, MACD, volume, and every level the desk uses drawn on the chart:
yesterday's high/low/close, CPR and pivots, opening range, call/put OI walls, max pain, gamma flip and walls,
and the option-implied expected move. Alerts, setups and paper/desk trades appear as markers (hover for details).
The side panel gives a plain-English chart read, today's setups with live state, and the levels by distance.

**Chart setups** (checked on every closed 5-minute bar, each with a stop and a target from real levels):
EMA pullback in a trend, VWAP reclaim/loss, narrow-CPR breakout, previous-day high/low break, OI-wall rejection.
They fire as alerts, are graded on the Scorecard, and are backtested in the Strategy desk.

**Scenarios** (Nifty, Bank Nifty): today's session so far is matched against every past session since 2022
(1-minute, scaled to each day's normal volatility, plus gap, VIX and range). The 40 most similar days show what
happened next: probabilities of up / sideways / down for 5, 15 and 60 minutes, an 80% range in points, and three
projected paths drawn on the chart. The same method is replayed on the last 250 sessions without peeking, and the
panel shows its real track record: so far the size of the move is useful, the direction is close to a coin toss.
The 1-minute history downloads by itself after an Upstox login.

**Chart patterns**: swing points (HH / HL / LH / LL) and market structure, plus double tops/bottoms, head &
shoulders, triangles, flags, breakout + retest, RSI divergence and reversal candles at key levels, each with
entry, stop and target, drawn on the chart. Every pattern is replayed on the 1-minute index history and alerts quote
its record ("491 times, 41% won, avg −0.00R"). The status bar shows Upstox's data delay and analysis time.

**Risk gate**: every alert's trade idea gets PASS or BLOCK with the reason before it can become a paper trade:
entry window (09:20 to 14:45), F&O ban, an open position on the same stock, daily loss and trades-per-day limits,
historically losing signal types, reward:risk under 1.2, bid-ask spread over 3%, options under ₹3, and lots sized so
the stop loses at most your max loss per trade (if one lot is already too much, it is blocked, never rounded up).
A reminder five minutes before the 15:15 square-off lists what is still open.

**Time Machine** (its own tab under Test & research; any index or F&O stock): type a plan (direction, entry,
stop, target, entry time) or pick one of today's alerts. The rest of the day is replayed 10,000 times from the
symbol's own last 60 sessions of 5-minute bars (same time of day), and the same plan is run on each real past
session. You get target first / stop first / neither by 15:15, the break-even check for that reward:risk, a price
fan to the square-off, and your recent tests. History comes from Upstox when logged in, otherwise free from Yahoo
Finance, so it works with the market closed too. The "Time Machine" button on any alert opens this tab with the
alert's plan. Idea from the MIT day-trader-skill, rebuilt for NSE hours.

## Pages

The menu is grouped: **Trade today** (Live, Ask Stockway, Alerts, Chart, Option chain, Scanner, Paper trades), **Test & research**
(Time Machine, Strategy desk, Scorecard), **Market intel** (Market context, World, Insider trades, Briefs),
**Daily radar** and **Setup**.

| Page | What it answers |
|---|---|
| Ask Stockway | Ask about the market right now (English or Hinglish); answered by Claude from the app's live data. |
| Time Machine | Test any trade plan before taking it: 10,000 replays plus the real past, a plain "what to do", how far price usually moves after that time, and "Find a better stop & target" (24 plans ranked). |
| Chart | TradingView-style chart with indicators, levels, setups and markers, plus a chart read. Before the open or with the scanner off it shows the last session (saved history or Yahoo 5-minute bars). |
| World | Global markets, forex, commodities, rates, ADRs, economic and results calendars, global news. |
| Insider trades | Promoter / director buying and selling in F&O stocks, net by stock, every disclosure. |
| Strategy desk | Step-by-step research checklist and "what passed, in plain words", then today's plan and positions, paper P&L by day, out-of-sample backtest results, history download (Upstox Plus or Dhan). |
| Live | Sensex, Nasdaq, Dow and S&P strip, index cards (PCR, max pain, support/resistance from option OI, IV, expected move, bias), live alerts with option ideas, market pulse, movers, news. |
| Scanner | Every F&O stock ranked by activity, with buildup, volume pace, IV, PCR, unusual options, bias. Filters and sorting. |
| Option chain | Pick any index or F&O stock from the dropdown: full chain with OI bars, OI change, IV, greeks, walls, max pain, intraday chart. |
| Market context | FII/DII/Pro/Client positioning, cash flows, ban list, big deals, company filings, global markets. |
| Briefs | Pre-market plan and post-market review. |
| Alerts | Every alert saved by day. |
| Scorecard | Which alert types actually work, sorted into Trust / Keep watching / Ignore, graded automatically. |
| Paper trades | Automatic and manual paper trades, P&L after charges, win rate by alert type. |
| Live setup | Upstox keys and login, alert levels, Telegram, AI, paper trading settings (one capital for the whole app). |
| Tomorrow | Will the next session be a big-move day? Expected range in points, direction lean, scheduled events, why the model thinks so, and how your recent calls turned out. |
| History | In plain words: how many big days the radar caught and how much better than guessing, the last 15 days' calls, and every big day on the chart. |
| Biggest days | The 60 widest-range days in 10 years, and whether the model saw them coming. |
| What drives moves | How often a big day followed when each factor was high vs low. |
| Model check | Honest scores on years the model never saw, plus an option-buying proxy test. |
| Data & settings | Train, add headlines or your own events, set auto-forecast time and Telegram alerts. |

## Automatic runs

While the app is open, it updates the forecast every weekday at your chosen time (default
6:30 PM) and retrains every Saturday. Add a Telegram bot token and chat ID to get each forecast
on your phone.

## How it works

- **Big move** = the day's high–low range is in the top 20% of the previous year (adjustable).
- **No look-ahead:** each forecast uses only what was known before 9:15 AM that day.
- **Walk-forward testing:** for every year from 2019, the model is trained only on earlier years
  and scored on that year.
- **Model:** gradient boosting (scikit-learn). Drivers show how much each factor moved the
  probability compared with a typical day.

Data sources: Yahoo Finance (daily prices), GDELT (news tone and volume since 2017), optional
India News Headlines CSV, optional events CSV (`date,event`).

## Limits

1. Daily data only. Intraday timing needs paid 1-minute history (e.g. Kite Connect).
2. The option test is a proxy based on India VIX, not real option prices.
3. Yahoo's Indian index data can have bad candles on some dates; the app warns you.
4. Direction is close to a coin flip. Use the big-move flag to decide whether to trade, and your
   own setup to decide which side.

## Command line (optional)

```bash
.venv/bin/python run_all.py --no-news     # train
.venv/bin/python predict_today.py         # forecast
```

Settings live in `config.yaml`; changes made in the app are saved in `user_settings.json`.
