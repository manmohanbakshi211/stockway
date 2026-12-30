# Stockway: the whole system, end to end

For a developer or an AI who has to understand Stockway before touching it. It covers:
- what the app is and is not
- how it runs: processes, threads, the trading day
- how a price becomes an alert, an alert a paper trade, and a paper trade a result
- where every piece of data lives
- how research and testing work
- the safety rules
- how to change anything without breaking what works

Updated 25 Dec 2026 for Stockway 3.98. The handover describes the earlier 3.93 snapshot.

**Two kinds of content**
- The chapters are hand-written from the code. When the code and this document disagree, **the code is right**: fix
  this document in the same change.
- The appendices (every module, every rules file, every web route) are generated from the code by
  `tools/system_doc.py`. A test (`tests/test_system_doc.py`) fails when they are out of date. Never edit them by hand.

**Other sources**
- `CLAUDE.md` (repo root) holds the owner's standing rules. **It overrides everything here.** Read it first.
- `README.md` holds the full version history (what changed in each release and why) and the user-facing guide.

---

## 0. What Stockway is, and the rules nobody may break

Stockway is a personal **Indian F&O (index and stock options) alert and PAPER-trading app**. It runs on its owner's Mac
(Mandeep) and is used in a browser at `http://127.0.0.1:8765`.

**What it does**
- Watches the NSE indices with F&O, every F&O stock (~218) and their options, live, every second.
- Raises alerts with what, when, why, stop and target.
- Opens new automatic paper trades in A, F, GPT and V (Opening Volume, from 28 Dec 2026) on live feeds. Other accounts retain their records.
- Records everything, so that every idea can be measured honestly and tested again on recorded days.

**Goal** (owner, Dec 2026)
- Option **buying** is the priority.
- Target: Rs 15,000 a day on Rs 5 lakh of capital.
- Progress is reported on the "fresh record" that started on 11 Dec 2026 (version 3.47).

**Never** (from `CLAUDE.md`; these are absolute):
- **No real orders.** No order, modify or cancel call to Upstox, Dhan, Kite or any broker. No algo trading. No access
  to funds, positions or holdings of a real account. Broker APIs are used **for market data only**.
- **No secrets in files, logs, tests, pages or chat.**
  - Secrets live only in the macOS Keychain (service `banknifty_radar`) or `RADAR_<NAME>` env vars.
  - Code reads them with `radar.vault.get_secret(name)` / `find_secret(name)`.
  - See chapter 15.
- **Never open the app's live SQLite files from another machine or VM, not even read-only.**
  - Files: `data/live.db`, `data/bench.db`, `data/paths.db`, the day's recording `.sqlite`.
  - SQLite's WAL index is shared memory and breaks across a VM / network boundary. It did break once: 3 Dec 2026,
    13:08; the app saved nothing until restarted.
  - To read one, copy the `.db` and its `-wal` (never the `-shm`) into `data/archive/<folder>/` and open the copy.
- **Never run the live app, a script in `live/` against a broker, or anything that sends a Telegram message, from a
  test or a tool.** Tests run offline with an in-memory keyring (`tests/conftest.py`).
- **Research uses recorded days only.**
  - The window is `rules/history_window.json` `research_from` (4 Nov 2026), read through `lab/histwin.py`.
  - The 5-year download / Lab / research was cut in 3.47 and must not come back unless the owner asks.
- **Don't break what works.**
  - Add, don't replace; a new idea starts in shadow.
  - A working rule is replaced only by one that is better on data it never saw.
  - Defaults that work change only on the owner's say-so (risk check, Focus, capital, Lab promotion bar).
  - See chapter 17.

---

## 1. The picture

```
                         Mac (owner's), one folder: ~/Documents/banknifty_radar (a git checkout of this repo)
 Start Radar.command ── git pull --ff-only ── .venv/bin/python app.py ── uvicorn webapp.server:app @127.0.0.1:8765
                                                                                   │
 ┌──────────────────────────────── one Python process (the app) ───────────────────┴──────────────────────────┐
 │ webapp/server.py + webapp/live_api.py  ── ~200 JSON routes + 4 websockets ──> browser (webapp/static/*.js)    │
 │                                                                                                              │
 │ live/engine.py LiveEngine                                                                                    │
 │   watcher thread (_watch_loop): 09:00 auto-start, health, backups, after-close jobs, nightly Lab (16:15+)     │
 │   engine thread (_run -> _loop, once a second while the market is open):                                     │
 │      prices (MarketState) -> metrics per symbol -> detectors / 5-min chart scan -> _emit (the alert gate)    │
 │      -> store, Telegram, AI note, tracker, main paper account, other paper accounts, decision log, bench     │
 │      -> exits of every open paper / bench / shadow trade -> recorder (one row per instrument per minute)     │
 │   background worker + many small threads (chains, charts warm-up, vault, next-candle, Dhan chains ...)       │
 └──────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
        ▲ ticks                          ▲ ticks                                ▲ REST (data only)
 live/dhanmain.py child process     live/feedproc.py child process          Upstox REST, Dhan Data APIs (lab/dhan.py,
 Dhan Live Market Feed (MAIN)       Upstox market-data feed (BACKUP)         one app-wide pace: lab/dhan_budget.py),
 2 websockets, ~3,800 instruments   ~1,900 options + indices + stocks        NSE / Yahoo / news sources
        └────────────── live/feeds.py FeedRouter: which price wins, per instrument ──┘

 data/ (never in git): live.db (alerts, paper, decisions), bench.db, recordings/<day> (1-minute everything),
 book/, depth/, cas/, lab/, archive/, logs/app.log ...     Lab jobs run as low-priority child processes (lab/proc.py).
```

**Source folders**

| Folder | What lives there |
|---|---|
| `live/` (~45K lines) | The live engine and everything it runs during the day: feeds, state, detectors, alerts, paper accounts, exits, recording, shadows, health. |
| `lab/` (~21K lines) | Research and shared trading maths: the Strategy Lab, exits, costs, the Dhan client, day-type / router models, replay lab, history window. Also imported by `live/`. |
| `radar/` | Config (`config.py`), secrets (`vault.py`), and the old "Daily radar" (Bank Nifty big-move-day model). The radar is frozen: it waits for enough recorded days. |
| `webapp/` | FastAPI server (`server.py`, `live_api.py`) and the single-page front end (`static/index.html`, `app.js`, `live.js`, `app.css`; chart library `lightweight-charts`, `plotly`). |
| `rules/` (~95 JSON files) | **Bullets**: every threshold, setup, account, exit, schedule and dated market fact. Hot-reloaded by mtime in most readers. |
| `tests/` (~190 files, ~1,340 tests) | Offline tests, including `test_no_clash.py` (shared limits and single owners of each resource). |
| `tools/` | Maintenance scripts: Lab regression check, secrets check / migration, research helpers, this doc's generator. |
| `docs/` | This document. |

**Gun vs bullet** (the owner's model, `CLAUDE.md`)
- The **gun** is the stable core: data loading, feeds, bars, engine, risk check, paper trading, costs, scoring, alerts,
  shadow grading, the UI. It knows nothing about any one strategy, date or lot size.
- **Bullets** are everything that changes or gets tested: strategies, alert kinds, exits, thresholds, models,
  calendars, lot sizes, cost rates. They live in registries (`live/registry.py`) and data files (`rules/*.json`, with
  a `valid_from` date).
- A bullet can never break the gun: each is loaded in isolation. A failing bullet is skipped and logged, and
  everything else keeps running.

---

## 2. Processes and threads

| What | Where | Notes |
|---|---|---|
| Launcher | `Start Radar.command` | `git pull --ff-only` (a locally modified tracked file makes the pull fail and the old version starts: never edit tracked files on the Mac by hand), installs new packages, runs `app.py`. |
| Web server | `app.py` -> `uvicorn webapp.server:app` (127.0.0.1:8765) | FastAPI; heavy JSON is built in worker threads (`webapp/fastjson.py`, `live_api._run_json`); slow calls are watched (`webapp/perf.py`). |
| Live engine | `live/engine.py` `LiveEngine` (created by `webapp/live_api.py`) | `start(source)` spawns the engine thread `_run_safe -> _run -> _loop`. `source` is `upstox` (real market), `sim` (made-up day) or `replay` (a recorded day). |
| Watcher | `LiveEngine._watch_loop` (own thread, always on) | Auto-start at the session's `start_scanner` time (09:00), health monitor, keep-awake, line-book rebuild, backups, after-close jobs, nightly Lab, AI day reviews. |
| Upstox feed | `live/feedproc.py` (own **process**) wrapping `live/upstox.py` | Protobuf market-data websocket (`upstox_feed_pb2.py`). |
| Dhan main feed | `live/dhanmain.py` `DhanMainFeed` (own **process**, 2 websockets) | Binary Live Market Feed; batches packets every 50 ms; renews its token itself. |
| Kite backup | `live/kite.py` (optional) | Only with Kite keys and a daily Kite login; cross-check / failover (`rules/feeds.json` `failover`). |
| Dhan extras | `live/book.py`, `dhanchain.py`, `dhancas.py`, `dhanrecord.py`, `dhanintel.py`, `dhanfeed.py`, `nextexp.py` | Own threads / sockets (chapter 4). |
| Swing | `live/swing.py` (thread `swing`, started by the watcher) | One look a day at 15:18; the evening files in a second thread (`swing-files`) and a child process (job `swing`), so a download never delays the look. |
| Background worker | `LiveEngine._bg` / `_bg_worker` | Network calls (option chains etc.) off the analysis loop. |
| Lab jobs | `lab/proc.py` `proc.run(job, ...)` | Low-priority child processes, one Lab run per data folder (a no-clash check enforces it). |

**The engine's loop rule:** nothing slow runs inside `_loop`. A job that ever held the loop was moved to a thread
(scan in background since 2.81, stats, bar saving, footprint saving). `live/speedguard.py` checks every part against
its time budget (`rules/speed.json`).

---

## 3. A trading day

**Times** are IST, from the code and `rules/market_hours.json` / `rules/market_calendar.json`. The NSE calendar is in
`live/session.py`.

| Time | What happens | Code |
|---|---|---|
| 05:15 on | GIFT Nifty read for the opening estimate | `live/giftnifty.py`, `opengap.py` |
| ~06:00 | Upstox's instrument file is refreshed (the app reads it at start) | `live/universe.py` |
| after 15:50 | One new Dhan token a day by the automatic login (PIN + TOTP; 4.08: Dhan does not renew such tokens, so it is not asked). A token made by hand on Dhan Web is renewed in its last three hours | `lab/dhan_token.py`, `lab/dhan_auto.py` |
| before 09:00 | **Owner logs in with Upstox** in the app (Upstox ends every token at 03:30); without it the scanner does not start | `live/upstox.py` `TokenStore` |
| 08:45 | Pre-market brief | `live/briefs.py` |
| 09:00 | Watcher auto-starts the scanner (`live.auto_start`); universe, starting prices, feeds, subscriptions, daily history | `_watch_loop`, `_run` |
| 09:15 | Market opens; opening-gap estimate graded | `_opengap_tick` |
| 09:15-09:20 | Alerts are raised, but the risk check blocks entries before 09:20 (opening range forming) | `live/riskgate.py` |
| 09:20 | **In-play list**: the 10 F&O stocks most likely to move today | `live/inplay.py`, `rules/inplay.json` |
| 09:25 | The five candidate accounts' time budget opens (windows 09:25-10:30, 10:30-12:30, 12:30-15:00) | `rules/paper_books.json` |
| 09:45 | Day-type read (trend / range / quiet), on trial | `lab/daytype.py`, `rules/daytype.json` |
| 11:00 | "Has today's high / low been made?" check (information) | `lab/extremes.py` |
| 13:30 | AI day review, first slot (`rules/day_review.json` times: 13:30, 15:45) | `live/daybook.py` |
| 14:45 | No new main-account entries after this (`no_entry_after`) | `live/paper.py` |
| 15:15 | Every open paper trade is closed ("end of day", `exit_time`) | `live/paper.py` |
| 15:30 | Session close: alerts and paper trades closed; end-of-day work | `_end_of_day` |
| 15:30-15:45 | F&O still trades (closing auction): prices recorded only; Dhan closing-auction recorder 15:28-15:45 | `_record_after_close`, `live/dhancas.py` |
| 15:40 | Post-market review | `live/briefs.py` |
| after close | Recording finalized (sqlite -> parquet parts), backups, exit shadow, strict test, excursion book, trade paths, accounts review, official closes, AI review (15:45), Pro learning | `_watch_loop`, `live/record.py`, `live/backup.py`, `live/exitshadow.py` |
| 16:15+ | **Nightly Lab** (scanner not running) | `_nightly_lab` |
| 18:30 | Daily radar schedule (`schedule.time`; the radar itself is frozen) | `radar/` |

---

## 4. Market data

### 4.1 The universe (`live/universe.py`)
- **Source:** Upstox's public NSE instrument file, downloaded daily.
- **Indices:** underlyings of type INDEX in that F&O file. On 18 Dec 2026 there were 6: NIFTY, BANKNIFTY, FINNIFTY,
  MIDCPNIFTY, NIFTYNXT50 and NIFTYFPI. `INDEX_NAMES` gives the first five their display names.
- **Stocks:** ~218 F&O stocks.
- **Also tracked:** Sensex (`BSE_INDEX|SENSEX`) and India VIX.
- **Per underlying:** expiries, strikes, lots, option keys, the near-month future.
- **Same ids in both feeds:** an Upstox `NSE_FO|<token>` equals the Dhan security id, and an `NSE_EQ` exchange token
  equals the Dhan id. Index ids are in `rules/feeds.json` `index_map`.

### 4.2 Feeds and the router (`live/feeds.py` `FeedRouter`)

**Dhan is the main feed** (3.85+, `rules/feeds.json` `dhan.main`, valid from 18 Dec 2026)
- `live/dhanmain.py`: 2 connections, up to 4,800 instruments each. Dhan allows 5 connections; the CAS recorder uses a
  third, and 1 more can go to the shadow options feed.
- Every instrument the scanner subscribes goes to **both** Dhan and Upstox.
- Option strikes beyond Upstox's budget go to Dhan only: every stock ±3 strikes, every index ±12, at most 3,000.
  These are `opt_dhan`.

**Upstox is the backup** (`live/upstox.py` via `live/feedproc.py`)
- Subscriptions: indices, stocks, futures, VIX, ~1,900 options (`option_budget`, Upstox's limit is 2,000 with greeks).
- Upstox's greeks, IV, previous close and day range are added to Dhan's ticks.

**Arbitration, per instrument:**
- Dhan's tick wins.
- Upstox's tick passes when:
  - Dhan doesn't carry the instrument,
  - Dhan has been quiet on it for 30 s (`key_stale_s`), or
  - Upstox shows a newer trade.
- If the whole Dhan feed is silent for 5 s (`healthy_s`), Upstox carries every price.

**Price guard**
- Every few seconds, prices of the same trade second (2 s window, `same_moment_s`) are compared.
- With ≥ 50 compared and < 90% agreeing (tolerance: option 2%, stock / future 0.15%, index 0.05%), Dhan is set aside.
  Upstox carries everything until agreement is back at 97%.
- The System page shows the comparison, and has a switch "Switch to Upstox only" (`live.dhan_main` setting).

**Kite** (`live/kite.py`) is an optional third feed for cross-check / failover. Not set up on 18 Dec 2026 (System page:
"Not set up (optional)").

### 4.3 What gets subscribed (`LiveEngine._recenter`, every 120 s)
- Every index's near-expiry strikes ±`index_strikes` (12).
- Every stock's ATM strike.
- The top-ranked stocks widened to ±`top_stock_strikes` (3) until `option_budget` (1,900) is used.
- Plus options that always stream:
  - open paper trades (all accounts)
  - pinned options
  - an alert's option for 15 minutes (`rules/alert_stream.json`, at most 12)
  - the desks' legs
- From 19 Dec 2026 (`rules/option_budget.json`) those always-streamed options take their room first, so the total stays
  within the budget.
- What Upstox can't carry goes to Dhan (`_dhan_extra`).

### 4.4 Option chains, greeks and other data

| Data | Source | Cadence / limit | Code |
|---|---|---|---|
| Index option chains (Upstox REST) | Upstox | NIFTY / BANKNIFTY every 180 s, other indices 360 s; next expiry 600 s | `_loop`, `chain()` |
| Data vault: every F&O stock's full chain | Upstox | every 30 min, spare calls only | `_vault_loop` |
| Greeks / IV for Dhan-only options | Dhan `/optionchain` | **At most 9 calls in any 120 s, 14 s apart.** Measured 18 Dec: Dhan answers ten and refuses the eleventh, whatever the gap, despite its documented "1 per 3 s". A refusal rests 120 s, doubling to 15 min. Indices every 5 min, hot stocks 15, others 45. | `live/dhanchain.py`, `rules/dhan_chain.json` |
| Order book: 200-level (3 rotating stocks + Nifty / Bank Nifty futures) and 20-level (≤ 50 stocks) | Dhan depth websockets | record only, minute rows to `data/book/` | `live/book.py`, `rules/depth.json` |
| Closing auction (CAS) | Dhan feed | 15:28-15:45 to `data/cas/` | `live/dhancas.py` |
| Technical / company info / first quotes for Dhan-only options | Dhan Data APIs | every 15 min / weekly / as needed | `live/dhanrecord.py`, `rules/dhan_extra.json` |
| Nearest and next expiry side by side (every F&O stock's at-the-money call and put) | Dhan `/marketfeed/quote` | **One call a minute from 10 days before the stocks' monthly expiry**, one test call at 10:00 on other days. Record only, to `data/nextexp/`; the day's comparison is in `data/nextexp.json` | `live/nextexp.py`, `rules/next_expiry.json` |
| Daily candles of every share with delivery, every index, stock options' closing prices | NSE's own files (`nsearchives.nseindia.com`, no login) | After 18:15, three small files a day; the first time every day since `swing_from` (about 2,500 files, ten minutes). To `data/swing/` by month | `lab/swingdata.py`, `rules/swing.json` |
| News headlines, market movers | Dhan + other sources | rolling | `live/dhanintel.py`, `live/notify.py` `News`, `live/newsradar.py` |
| Daily history (daily candles, ~400 days) | Upstox REST | at start, cached per day in `kv` | `_load_daily` |
| World markets, NSE filings / results calendar, official feeds (RBI, SEBI, ...) | Yahoo, NSE, official sites | rolling | `live/world.py`, `live/context.py`, `live/events.py` |

**Dhan REST rules:**
- Every Dhan data REST call goes through `lab/dhan.py`.
- `lab/dhan_budget.py` keeps one app-wide pace and the daily count (cap 100,000).
- A no-clash test checks this.

### 4.5 State and data quality
- `live/state.py` `MarketState`: the latest tick per instrument (ltp, bid / ask, volume, OI, IV, greeks,
  buy / sell quantities, trade count), 1-minute bars, the order-flow split.
- Quote freshness: a bid / ask left behind by the price is dropped (`rules/quotes.json`).
- A quote far from the last price is "lagged": no entry, trail or target on it (`fill_gap`).
- `live/dataguard.py`: suspect prints, crossed quotes, stale instruments. A suspect symbol's alerts are held
  (`_data_hold`).

---

## 5. The every-second loop (`LiveEngine._loop`)

Each pass (target 1 s) does, in this order:

1. **Clock and session.** If the session has ended, it either records the closing-auction window or runs the end of
   day and returns.
2. **New minute:**
   - the state snapshots the minute
   - the recorder writes one row per instrument (`live/record.py` `Recorder.snapshot`)
   - settings are re-read
3. **Every 120 s:** re-center the option subscriptions. **Every 180 / 360 / 600 s:** index chains in the background
   worker.
4. **Data guard.**
5. **Morning reads, by clock:** index flow from member stocks, the 11:00 check, the in-play list (09:20), the
   opening-gap grade, the expected move.
6. **`_compute_all`: per underlying**
   - `live/analytics.py` `compute` builds the metrics: spot, options, IV, OI, VWAP, regime, volume pace, levels
   - indices add GEX, the IV term structure, the VIX percentile and the regime
   - `live/detectors.py` `run` raises detector alerts (only while the session is open)
   - VIX alerts
   - every new alert goes to `_emit`
7. **Reads:** temperature, moments, Nazar list (display and recording).
8. **Chart scan on 5-minute candle closes** (`live/chartdata.py` `scan`, in its own thread since 2.81; its alerts are
   drained into `_emit` here):
   - chart setups (`setup_*`, `live/setups.py`)
   - patterns (`pattern_*`, `live/patterns.py`)
   - promoted Strategy Lab rules (`factory`)
   - range-day sells
   - Trend Rider (trial)
   - the Day Router / seller offers
   - library / pack / fusion rules (test bench only)
9. **Early breakouts** (09:20-09:30, trial) and the **multi-timeframe candle scanner** (`candle_*`, trial).
10. **Background saves:** bar vault, footprint, the speed guard.
11. **Desks:** strategy desk and expiry desk ticks; big prints.
12. **Grading and exits, every pass:**
    - smart-line grading, MindGame, the alert tracker
    - depth and order book, the shadow Dhan feed
    - shadow exits
    - **main paper account exits** (`paper.update`)
    - **other accounts' exits** (`books.update`)
    - trial alerts, test bench, mover sweep, coin-flip yardstick
13. **Housekeeping:**
    - data vault context, flat-by reminder, last-session save
    - every 5 s: market view, rule pulse, watchdog
    - every 300 s: stats
    - the AI brain note (every 10 min, or hourly on the Pro plan) and the AI pulse

**Errors never stop the loop:**
- Each part runs inside `_guard(name, fn)` or `try` and logs at most every few minutes.
- `PermissionError` (an expired login) is the exception: it stops the engine so the owner logs in again.

---

## 6. Where alerts come from

**Every alert is a dict**
- Keys: `sym, kind, direction ("up" | "down" | neutral), severity (1-3), title, detail, price, data{...}`.
- The **kind** must be in the bullet catalogue `live/registry.py` `KINDS`. A missing kind still works, with defaults.
- The catalogue gives each kind:
  - a family: detector, setup, pattern, candle, lab, info, desk, bench, manual
  - a label and a cooldown in minutes
  - `paper: True` if the **main** account may trade it
  - `shadow: True` if it is on trial

**Main-account kinds today:** `beyond_priced, oi_buildup, orb, sharp_move, unusual_options, volume_surge, factory`.
Index price-action kinds (`day_high`, `vwap_cross`, `setup_*`, `pattern_*`, `confluence`) are **not** traded by the
main account; account C trades them.

| Family | Producer | Examples |
|---|---|---|
| detector | `live/detectors.py` (every second, from metrics) | sharp_move, orb, day_high / day_low, vwap_cross, volume_surge, unusual_options, oi_buildup, oi_wall, gamma_flip, iv_spike, beyond_priced, order_flow, absorption, big_print, pcr_shift, vix_jump / vix_drop |
| confluence | `_confluence_check` (`rules/confluence.json`) | "Signals agree": several kinds on one symbol and side within minutes |
| setup | `live/setups.py` via the chart scan | setup_pdh_break, setup_cpr_breakout, setup_ema_pullback, setup_vwap_reclaim, setup_wall_fade; trend_rider and early_breakout on trial |
| pattern | `live/patterns.py` via the chart scan | breakout_retest, flag, triangle, double top / bottom, head & shoulders, candle at level, RSI divergence |
| candle | `live/mtfcandles.py` (trial) | engulfing, harami, pin bar, inside-bar break, ... on several timeframes |
| lab | promoted Strategy Lab rules (`factory`), range_sell, expiry_sell, router; library / pack / fusion (bench only) | `lab/factory.py`, `live/router.py`, `live/seller.py` |
| info | news, filings, insider trades, macro, flat-by reminder | `live/notify.py`, `live/context.py`, `live/insiders.py`, `live/world.py` |

**Trials:** a kind with `shadow: True` goes to `_trial_timed`. It is recorded and graded (`live/trials.py`) and changes
nothing the owner sees or trades. It is promoted by removing the flag after it beats the current alerts on graded live
data.

---

## 7. The alert gate (`LiveEngine._emit`): what happens to every alert, in order

1. **Trial kinds** are recorded and graded only, then stop.
2. **Data hold:** the symbol's own price is suspect or stale, so the alert is dropped.
3. **Cooldown:** same symbol + kind + side within the kind's cooldown (default 15 min), and not stronger, is dropped. A
   different Lab rule on the same side still goes to the test bench.
4. **Enrichment** (all kept in `alert.data`):
   - the suggested option (`_suggest` / `_strike_for`: strike, expiry, lot, ltp, ask, IV, delta, cost per lot)
   - evidence lines (`live/record.py` `evidence`: VWAP side, last 15 min, opening range, volume, order flow, market)
   - features, bigger picture (daily / weekly trend), event risk
   - the conviction model's chance (`live/learn.py` `Ranker`)
   - signal score
   - scorecard **demotion**: a kind with a poor live hit rate gets severity -1 and is "muted"
5. **Focus:** strong, non-demoted directional alerts, at most one per symbol per hour. This is what the owner should
   look at. Shadow Focus challengers are recorded (`live/focuslab.py`).
6. **Trade plan:** chart levels, stop, targets, and the risk distance R for each chart exit (`trade_plan`, `plan_R`).
7. **Risk check** (`live/riskgate.py` via `risk_for`): PASS / BLOCK with reasons and lots.
   - Hard rules: entry window 09:20-14:45, F&O ban list, duplicate symbol, day limits.
   - Soft rules (a manual override is possible): bad history, reward:risk under `min_rr`, spread, cheap premium, size.
   - Warnings: events, against the daily trend, room to 20-day extremes.
8. **Information attached** (nothing decides on it unless an account says so):
   - multiverse verdict, strict-test verdict, in-play rank
   - the order book at the alert, the alert-quality score
   - index flow, the morning read
   - big-move reading, peer agreement, target odds
9. **Technical funnel grade** (`live/funnel.py`, `rules/funnel.json`), from chart facts only. Six checks:
   - VWAP side (must pass)
   - last 15 min its way (must pass)
   - outside the opening range its way
   - volume ≥ 1.5x
   - order flow with it
   - chart reward ≥ 2x risk

   **A** = all 6, **B** = 5, **C** = less, or a must-pass check failing. Measured on 19 recorded days: grade A won
   43.9% / 44.1% vs 37-38% for all alerts (win = +1.5R before -1R within 60 min).
10. **Store** (`live/store.py` `add_alert` into `live.db`). Alerts on one symbol within 30 min form a **story**.
11. **Telegram:** severity ≥ `telegram_min_severity` (3) and Focus, or a "Signals agree" alert. Never from a replay.
12. **AI note** (severity ≥ `ai.explain_min_severity`, by budget; never from a replay).
13. **Tracker** (grades the alert over 5 / 15 / 60 min into `outcomes`) and **shadow exits** (premium-% exit variants,
    `plan_outcomes`).
14. **Main paper account:** `paper.try_open`, unless the alert is muted. Its answer ("taken" or the reason) is kept.
15. **Alert stream:** the alert's option keeps streaming for 15 minutes.
16. **Other paper accounts:** `books.consider` (each account answers taken / reason).
17. **Decision log** (`decisions` table, 3.81): every account's answer to every alert.
18. **Test bench:** every directional alert, 1 lot per style, honest fills.
19. **Confluence check.**

---

## 8. Paper trading

Paper only. Fills are real prices:
- **Buy at the ask, sell at the bid.**
- Every Indian charge: `rules/costs.json` via `lab/engine.py` `charge_amount`. Brokerage Rs 20 an order, STT 0.15% on the
  option sell premium, exchange 0.03503%, SEBI, GST 18%, stamp 0.003% on buys. Dated entries.
- A fill at a frozen quote is voided after the fact (`live/badfill.py`).
- A trade left open on an earlier day is closed at that day's recorded prices (`settle_stale`).

**Two results of every paper trade.** (4.05) An account trades all its lots at the best price. `live/fillcheck.py` counts the
same trade a second time: Dhan's full packet carries five prices with their quantities on both sides (`dhanfeed.parse` `five`, the last
packet of each option in `fillcheck.LEVELS`), and the lots are taken through them. Hooks: `PaperBook._open`, `clone_open`, `_close`
and V's `PartsBook._sell`. One line a trade side in `data/real_quantity/<day>.jsonl`; `summary()` adds `real_quantity` for the account
and `real_net` for each closed trade. Without five prices of the last 120 seconds a side is "not measured" and the paper price
stands. Record only: no account reads it. Bullets: `rules/real_quantity.json`. V is judged on both results on 22 Jan 2027.

### 8.1 The main account (`live/paper.py` `PaperBook`; the measuring stick)

**Settings** (Mac, 18 Dec 2026)
- Capital Rs 5,00,000; risk 1% a trade.
- Daily loss limit 3% (Rs 15,000).
- 12 trades a day, 6 open at once.
- Cool-off 30 min after two stop-losses in a row.
- Defaults are in `paper.DEFAULTS`; the owner's values are in `user_settings.json` (`live.paper.*`).
- Account rules by capital: `rules/capital.json` (`live/capital.py`).

**`try_open` gates, in order:**
1. has an option
2. auto on
3. severity ≥ `min_severity` (2) and kind in the main kinds
4. time 09:16 to 14:45
5. not already holding the symbol, and a free slot
6. index slots
7. **day guard**: loss limit, profit lock, trades a day, time budget, the two-stops cool-off
8. risk check PASS
9. a live option quote
10. market ok (the underlying traded in the last 2 min)
11. the quote not lagged

Lots come from the risk check. The day guard only blocks **new** trades: open trades keep running. That is why a day
can end past the loss limit (18 Dec: -Rs 25,382 with a Rs 15,000 limit).

**Exit "chand"** (`rules/paper_exit.json`, `lab/exits.py`, base since 3.09)
- Stop 1.5x the 5-minute ATR on the **underlying's** price.
- Then a trail 2.5x ATR behind the best price.
- No fixed target, no time limit; out at 15:15.
- Option -40% is the only premium stop (emergency).
- A Strategy Lab rule can bring its own exit.

### 8.2 The five candidate accounts (`live/books.py` `Books`, `rules/paper_books.json` "five", since 11 Dec 2026)

**Current live policy.** `entry_only` selects the primary account A. From 19 Dec its Size switch uses the completed
opening range against earlier recorded days only. Before the read or without it, A retains the original exit.
A big opening selects the full Chandelier trail at entry. The mode stored with each trade fixes that choice.

F (`selected_alerts`) is an independent paper experiment. `live/portfolio.py` reads the ordered A–E routes in
`rules/paper_books.json`. Each source must pass its original filters. The first eligible route claims the signal.
F has one balance and one overall time budget, with additional per-source caps. Main supplies no signals.
Selection used positive net by alert type on 11–18 Dec. Do not treat those dates as forward evidence.
The original exit remains on F's A day-low entries. C and D use All trail. E had no profitable whole-account
exit, so only its profitable previous-day-high alert is included with All trail. B keeps its no-trade zones.
Only A, F, GPT and V have live paper accounts. B–E are signal templates for F. The ledger, risk and position
budget for a template come from F. The old Main and other account trades remain as historical research data.
The live account selector, API, daily totals and exports exclude the former accounts.
The rules below describe the account definitions. Simulator and replay remain separate. Live totals, Watchlist
position badges and Paper trades default to A. Use View account to switch between A, F, GPT and V.

**GPT.** This is an independent paper account (`<feed>#gpt`). `live/gpt_book.py` freezes the buyer trial's
score on each eligible alert. At the next minute it ranks candidates, rechecks quotes and the chart, and
sizes positions from GPT's own cash, open risk and daily budget. The paper engine uses live stops, reversal
checks and trading costs. Pending signals expire if missed. Practice sources are excluded. Recorded replay
uses a different execution clock and never credits this ledger. No language model or external order is used.

**V · Opening Volume.** (3.99, Mandeep, 25 Dec 2026) An independent paper account (`<feed>#openvol`), in
`live/openvol.py`; every number is a bullet in `rules/opening_volume.json`, fixed for the test of 28 Dec 2026 to
22 Jan 2027. It trades no alerts, so it answers none in the decision log.
- *The averages.* `baseline()` reads the last complete recorded days before today (at most 14, at least 4): each stock's
  volume of the first half hour and its day range. Older volumes are put on today's scale after a split or bonus
  (`live/corpact.py`). Made once in the morning on a thread, saved in `data/opening_volume/<source>_<day>.json`.
- *The list.* At 09:45 `rank()` keeps the 20 stocks with the most volume against their own average. After a late start it
  waits until the opening candles of 95% of the stocks are filled in (at most 45 minutes); a stock needs 28 of the 30. It is stored with its
  time in the key-value table (`openvol:<source>`), so a restart goes on with the same list.
- *The buy.* `OpeningVolume.flush()` runs once a minute from the engine's loop, next to GPT's. A finished candle past the
  half hour's high (green first candle, call) or low (red, put) buys 4 lots of the ATM option at the ask. No buy with a
  spread of 2% or more, after 14:45, more than three minutes after the break, or without the money for all 4 lots.
- *The sale.* `PartsBook` is a `PaperBook` whose trades leave in parts, checked on every fresh price (0.25 s). A part that
  is sold becomes a closed row of its own (`plan` = `{"style": "part", "of": <trade id>}`); the open row keeps the rest.
  Stop: 4 lots lose at most 60% of what they would make at 0.75 of the stock's usual day range. +15%: one lot is sold and
  the stop moves to where the whole trade ends at zero after charges. After that move, when the stock's last five minutes
  gained no more than a third of its best five: two lots. The last keeps half of its best gain, out at 15:15.
- *The day.* Booked and open together at Rs 20,000: lots are sold until that much is booked. If the total falls back to it,
  the rest is sold. Then only rank 1 to 5 with 3x volume or more is bought. `day_loss` (off) would stop the day at a loss.
- *Replay.* The session recording keeps the averages (`tape.OUTSIDE` "opening_volume"). A replay part that starts after a
  restart puts parts sold later back into their trade (`tapeparts._whole`).

**A vs GPT replay.** `live/buyer_trial.py` evaluates option buys in shadow using `rules/buyer_trial.json`.
It never submits trades. After close, Paper trades reads daily results via `webapp/paper_review.py` and
`/api/live/paper/buyer-review`. Keep retrospective estimates in `data/buyer_trial/<version>/diagnostics`
separate from complete forward sessions. Incomplete sessions are flagged and excluded from forward totals.
On Watchlist, Nazar List checks saved opening levels and alert candles against recorded bars via `/api/nazar`.
These checks leave the original alerts intact.

The other ~45 accounts in that file are switched off; their records are kept. Each of the five has the main capital
and these shared rules (3.56):
- **Spread:** at most 2% (stock option) / 1% (index option).
- **Lots by risk:** 1% of capital at the chart stop. The stop is counted 10-25% on the option; one lot risking > 1.5%
  is not taken; at most 15% of capital in premium.
- **Chart R:R:** an entry whose chart stop is ≥ 20% away on the option needs 2x reward.
- **Time budget:** trades spread over 09:25-10:30 / 10:30-12:30 / 12:30-15:00.
- **Daily loss limit:** 6%.

| Account | Takes |
|---|---|
| **A · Top technical** (`five_conviction`) | grade-**A** alerts of any kind except `unusual_options, trend_rider, volume_surge, setup_ema_pullback, order_flow, setup_cpr_breakout`; first per stock a day |
| **B · + no-trade zones** (`five_zones`) | A's alerts, but never inside the 09:15-10:15 range after 10:15, never 11:00-12:30, never against the day-type trend read |
| **C · Index price action** (`five_index`) | index options only: orb, day high / low, sharp move, beyond priced, VWAP cross, PDH break, VWAP reclaim, patterns, confluence; grade **B+**; not inside the first-hour range, not against the trend day; 2 open, 6 a day |
| **D · In-play movers** (`five_inplay`) | the first momentum alert (sharp move, orb, day high / low, PDH break, beyond priced, OI buildup) of each stock on the 09:20 in-play list; grade B+ |
| **E · Stock breakouts with the trend** (`five_breakout`) | stock options on level breaks (orb, day high / low, PDH break, beyond priced, breakout-retest, flag, triangle); grade B+; zones as B |

**Exit ladder, the same in all five**
- Stop on a 5-minute **close** past the chart level (a wick doesn't count), the option capped at -25%.
- Once the option is +10%:
  - out on a 5-minute candle closing against the trade (reversal, spot chart)
  - out if it gives back more than 45% of its best gain (option chart)
  - keep 90% when the chart makes a new best and the option doesn't
- A dead trade (20 min, chart not 0.3x its risk our way, option red) is cut.
- No fixed target.

**Gate order in `consider`:** account pick (kind, segment, in-play, first per stock, grade, demotion) → zones → spread
→ risk lots → chart R:R / risk check → against the trend day → `try_open` with the account's own guard.

### 8.3 Swing: held for days (`live/swing.py`, `lab/swingdata.py`, `rules/swing.json`; 4.07)

Two pages, one set of daily candles. Nothing of it touches the intraday accounts, alerts or models, and its book is a file of its own
(`data/swing/book.json`), because everything in `live/paper.py` closes on the day it opened.

**Share analysis (`#/swing`, no trades).** `swingdata.run` in the evening: `update` (NSE's files, by month; a file served under a holiday's
name is recognised by the date inside and left out), `adjust` (splits and bonuses: a jump at the open no share can make in a day, or a step
the app's own list names), `facts` (one row a share, all known at that close), the setups (`rules/swing.json` `setups`: conditions written
as [fact, op, fact or number, times], so a new setup needs no code), `score` (a share's place in four facts: delivery trend, delivery share,
nearness to the 52-week high, 12-month strength), sectors, market. Companies only: funds are not on NSE's company list. The best 20 of each evening
are frozen in `lists.json` and graded after 5, 10 and 20 sessions against the average share.

**Swing calls (`#/swingfo`, paper).** 15:18, `Swing.decide`: the exits first, then today's candle so far goes to a child process
(`swingdata.decide`), and `funnel` walks from all F&O shares to at most two buys: score, setup, sessions to the expiry, corporate actions,
spread and price of a lot, held already, places and money. Every step's count and every "why not" is kept (`days`). Quotes: one Dhan
`/marketfeed/quote` call with five prices a side (through `lab/dhan.py`), the app's feed when Dhan does not answer. The fill is the average
through the five prices. Exits (`exit_reason`) are looked at only at that time, because the five years they were tested on had one price a
day. No price: held on and said. The app was off: the official close stands in for the look (`_fill_marks`); it can raise the best gain, never sell.

**The test.** After 40, 80 and 120 closed trades (`verdict`): money made after charges, and better than calls picked blind on the same
evenings (`luck`, NSE's official closes, 5% divided by the three looks).

### 8.4 Known behaviour (measured: the owner's project doc `claude/hold_vs_quick.md`, and 18 Dec 2026)
- Holding with a trail wins **trend** days: 7 trend days, +38R a day vs +8R for quick booking.
- Quick booking wins **range** days (5 of 8).
- No account changes its exit during the day, and the day type is known only ~58-65% right by 11:15-12:15.
- **18 Dec example** (a V-day):
  - Account C bought NIFTY 25700 CE at 10:47 (the minute three signals agreed up) and was taken out by the "gain
    given back" rule one minute later (+Rs 1,516). The option was +20% at 15:25.
  - 63 index up-alerts were blocked as grade C.
  - The main account doesn't take index price-action kinds.

---

## 9. Measurement: how the app judges itself

**Market data protection (3.94.2).** Stockway sets up `lab/market_limits.py` at server startup.
Local processes configured for the same folder lock the Dhan and Upstox counters before a request.
`data/dhan_calls.json` retains the previous daily count. `data/upstox_calls.json` stores rolling
timestamps for live and historical reads. These files contain no credentials. Do not remove the
counters to clear a pause. Authentication and renewal have separate controls. Limits consumed
by other apps are unknown. The System page shows active pauses. Dhan coverage counts requested
keys, mapped subscriptions and prices observed at least once during this session. A mapping
does not establish delivery. The recent count uses the time Stockway received each price and the
existing `key_stale_s` threshold. A quiet contract may have no update in this window. This count
does not establish exchange trade time or the freshness of a bid, ask or Greek.

**Dhan data calls (3.95).** All Dhan calls together go out at most 3.3 a second: measured on 23 Dec, Dhan refuses the
fifth call inside one second. A refused data call (charts, technical, news, movers) rests that group 15 s, doubling to
300 s while refusals repeat; quotes, chains and sockets keep 120 to 900 s. A call held back by the app's own pause raises
`DhanError` with `sent = False`: it is not an error and is not journaled. A mover list Dhan answers with "no data" rests by
itself (10 min to 1 h). `LiveEngine._reset` stops every Dhan worker of the last run before a new one starts.

**Session recording and verification (3.94).** From 21 Dec the live engine uses `live/tape.py` and
`live/session_detail.py` for local capture. Inputs and audit answers have separate streams under
`data/session_tape`. The recorder admits selected market routes. It does not guarantee coverage of
every calculation or response. Check the daily manifest for missing minutes, skipped scans and drops.
`lab/sessionreview.py` writes reviews under `data/session_reviews`. Keep three completed sessions
active and verify older local archives under `data/Stockway-Archive/Ready`. A replay comparison requires a real
completed recording. This review needs one unbroken, unpacked part; the tick replay below does not.

**Tick replay, part by part (3.96).** `lab/tickreplay.py` (rules/tick_replay.json) plays a finished day's
recorded inputs through the whole app and compares alerts, the accounts' answers and the trades with the live
day. It runs first in the Replay Lab job. The day may be in several parts, one per app start:
`lab/tapeparts.py` finds them (a part the app was closed on may end in a half-written frame, which is left
out), and each part is one isolated worker. A worker starts with the app's own saved rows up to that minute,
under the source name `replay` (`as_replay`; the kv key `replay:seeded` tells `prepare_store` to keep them):
the scorecard that demotes an alert type, earlier trades, a trade still open. The conviction model's files
are copied to the replay's name as well. In the worker `time.time` and `datetime.now` are the recorded clock
(`tools/replay_check.py recorded_time`). The gap fill after a restart is an input of its own (`filled`), and
so are the world correlations (`context.corr`); a recording's first event is `begin`. The result is
`data/replay_lab/tick/<day>.json`. The first `settle_s` seconds after a restart are counted apart.
A trade Mandeep closed by hand counts in the match; its result is not compared, no replay knows his click (4.03, `by_hand`).

**Steps inside a look (3.96).** One look at the market takes 1 to 3 seconds and prices keep arriving. `tape.step(engine,
name)` writes a small `step` event before each symbol, each alert, the trackers and the paper accounts. In the tick replay
the same call (`SessionFeed.step`) takes in the recorded prices up to that step, so every symbol sees the prices it saw
live. Setup alerts, which live finds in a second thread, are raised in the look in which the recording has them
(`LiveEngine._scan_as_live`). A step live did not have changes nothing. Recordings before 3.96 have no steps: there the
prices stand still during a look and a break at the edge can come one look later.

**The bar scan and outside alerts in the recording (3.97).** Live scans each closed 5-minute bar in its own thread for some
seconds while prices come in. That thread now notes each stock it comes to (`bar:lab:`, `bar:setup:`, `bar:rider:` steps, then
`bar:end`). In the tick replay the scan is a second thread as well, but it works only when the recording gives it the turn
(`Turns` in live/replay.py), so each stock is scanned with the prices live had. `begin.bars` says that a recording has these
notes; without them the scan is done at once, as in 3.96. An alert whose source is not the market feed (a world move, an event
ahead, a filing, an insider trade) goes through `LiveEngine._outside_alert`, which writes it into the inputs as `outside`; the
replay gives it again at that moment, and the accounts' answers to it are the replay's own.

**Facts beside the prices (3.98).** `tape.OUTSIDE` lists what the conviction model and the event risk read that is not a price:
the world's event calendar, Dhan's market movers, the official news. `capture_scan` writes each as a `context` input when it
changed; `SessionFeed._apply` puts it where live has it. The index futures' order book was in the recording already
(`depth`) and is now read (`SessionFeed.index_depth`). A new outside source that an alert reads belongs in `OUTSIDE`.

**When the recorder's writer is behind (3.98).** Events wait in a line of `queue_units` (rules/session_tape.json, about three minutes of a
busy market). Evidence that no replay reads (`wire`, `dhan`, `analysis`...) may use `audit_share` of it, the inputs all of it. A
skipped batch is counted (`dropped`, and `dropped_inputs` for what a replay needs: only those cost the day its pass) and said in the log
at once. Do not copy large files off the Mac while the market is open.

**The night must end before the session (3.98).** Lab jobs run in their own process at nice 10 and, on a Mac, in macOS background mode
(`lab/proc.py`). Jobs listed in rules/night_jobs.json `full_speed` (`replay_lab`, `tape_cloud`) leave background mode out: it made
them about nine times slower. A new heavy evening job that the next session waits for belongs in that list.

**Packing and the cloud copy (3.96).** After the replays the job `tape_cloud` (`lab/cloudcopy.py`,
rules/tape_cloud.json) packs each finished part: `lab/tapepack.py` writes blocks of columns (`.swp`), reads
the pack back from the disk and compares every line's checksum. The unpacked `.swz` of the last
`keep_raw_days` (2) recorded days stay next to their packs; older ones go, never before that check (null keeps them all). `tape.records`
reads both kinds. A packed day is then encrypted on the Mac (AES-256-GCM, key `tape_box_key` in the Keychain)
and uploaded in pieces (16 MB, sent in small blocks so that a slow line is no error) to one private Backblaze B2 bucket, with the day's recording files and model snapshot
(`SUPPORT`). Pieces already there are not sent again, the contents list goes last, and the bucket's own list is
compared with ours. Nothing there is ever deleted by the app. Packs older than `keep_local_days` recorded days
leave the Mac only after the bucket was asked again. `tools/cloud_setup.py` is run by the owner in Terminal;
without its three secrets only the packing happens. Restore: `python -m lab.cloudcopy restore DAY --to FOLDER`.

**The day so far (3.96).** `LiveEngine._day_so_far` reads today's alerts at every start (their repeat limits, `self.cool`) and, when
the app was away for at most 3 minutes, goes on grading the open ones (`Tracker.waiting` / `resume`); a stop in the middle of
the session no longer grades them "flat". The recording keeps the rows it went on with (`filled.grades`) for the replay.

**Fresh quotes (3.96).** The A / F paper clock (3.94.4) counts a quote's age from the start of the look. A quote received while
the look is running is newer than that and counts as fresh (`live/paper.py _fresh`).

**After a restart in the session (3.96).** `Bars.closes(n)` never reaches across a hole of 6 minutes or more,
so "5 minutes ago" is never an hour ago. The day's candles go into the recording every 2 minutes (`bars_tail`),
a save never removes minutes it does not know, and the gap fill finds almost everything in the recording.

**3.94.3 recovery.** Each main-feed socket requests permission from its parent before connecting.
All Dhan streams check the token keeper and the shared `websocket` cooldown in the Dhan ledger.
The ledger stores timestamps only for reconnects. A 429 pauses new connections, respecting
Retry-After and increasing the cooldown on repeated failures. Existing streams stay connected.

Daily snapshots own their symbol maps. The final one includes IV history. A Dhan option-chain
Greek update is a separate ordered input under the state lock and leaves price age and tick count
unchanged. The replay worker uses its virtual clock and restores the near and next chain cache.
Market temperature uses the scan timestamp. Only the isolated session worker recomputes
the pre-open GIFT estimate in practice. It cannot grade or save it. Each published daily
history batch stays stable until the next batch is ready.
An encoder RuntimeError gets one retry before counters advance. A skipped event keeps the day
ineligible even if later recording succeeds. Disk or writer failures remain visible. The closing
message distinguishes minute continuity from a pending or incomplete tick recording.

Since 3.94.1, `lab.replaylab.run` holds a nonblocking macOS file lock on `data/replay_lab/.run.lock`
across tick review, minute replay and summary publication. The file stays in place between runs.
Its presence alone does not mean a run is active. Route new scheduled replay calls through this
entry point. The System check verifies the input list independently of the recorder.

**Replay comparison.** The two-minute trade match checks account, symbol, CE/PE
and buy/sell direction. Different contracts are counted separately. During replay preparation the parent
reads the copied live alerts and decision log before trimming. After the worker finishes, the parent compares
unmatched entries with alerts of the same kind, symbol and direction in the other run at signal time.
Only a unique same-contract candidate can supply a skip reason. The stored result contains counts and up
to eight examples. No live answers go to the worker. A one-sided trade day scores 0% even without priced
exit branches. Missing minutes or a different paper policy prevent a pass. Replay Lab selects the dated
A/F/GPT books from the portfolio start date, and V from 28 Dec 2026. Ordinary practice keeps the older books. The existing
evening job queues today's recording first once the session recording window ends and the recorder
has finalised all three required files. The dated comparison also needs a morning snapshot and both
decision logs. Older scores are labelled and stay as originally recorded.


| Piece | What it measures | Where |
|---|---|---|
| Tracker / outcomes | every alert: underlying move at 5 / 15 / 60 min, option +20% before -20% within 60 min = hit | `live/record.py` `Tracker`, table `outcomes` |
| Scorecard | hit rate and option move by alert kind (used for demotion) | `record.scorecard`, Evidence page |
| Test bench | every directional signal paper-traded once per style, 1 lot, honest fills | `live/bench.py`, `rules/bench_styles.json`, `bench.db` |
| Coin-flip yardstick | random-direction signals on the bench: the "luck" line | `Bench(source#coin)` |
| Strict track | the strict pass test of each alert kind on the bench | `live/strict.py`, `rules/strict.json` |
| Trials | shadow kinds graded | `live/trials.py` |
| Exit shadow | after the close, the five accounts' trades replayed with the main "chand" trail (half and all) | `live/exitshadow.py`, `data/exit_shadow/` |
| Mover shadow, Focus shadow, quality score, decision check | challengers recorded next to the live choice | `live/mover_shadow.py`, `focuslab.py`, `quality.py`, `decision.py` |
| Accounts review | each account against the main account, daily | `live/review.py`, `data/accounts_review.json` |
| Decision log | every account's yes / no and its reason, per alert | `decisions` table |
| Luck test (owner's standard) | one copy of each option a day, 1 lot, random-entry / sign-flip with a best-of-N correction, train / unseen by whole days | `CLAUDE.md`; research scripts |

---

## 10. Data and storage

**`data/` is never in git** (`.gitignore` `data/*`; only `data/events_template.csv` is tracked). It is ~6 GB on 18 Dec
2026. Main items:

| Path | What |
|---|---|
| `data/live.db` (+ `-wal`) | SQLite (WAL). Tables: `alerts`, `paper` (every paper trade of every account; `source` = `upstox` for main, `upstox#<account id>` for the others), `decisions`, `outcomes`, `plan_outcomes`, `trial_alerts`, `kv` (settings and day caches), `line_touches`, `mind_reads`, `nextcandle`, `candlecast`, `strat_trades` |
| `data/bench.db` | test bench: `bench_signals`, `bench_trades` |
| `data/paths.db` | trade journeys (`trade_paths`, `path_days`) |
| `data/recordings/` | the day being recorded: `upstox_<day>.sqlite`. After the close it becomes zstd parquet parts `upstox_<day>_<part>.parquet`. **minutes** (ts, key, ltp, vol, oi, iv, bid, ask, tbq, tsq, cvd, ntrd), bars, metrics, chains, candles, context, news, quality, after_close. Kept 365 days. A replay writes to `data/replay/`, never here. |
| `data/book/`, `depth/`, `cas/`, `dhan_movers/`, `dhan_technical/`, `company/`, `footprint/`, `inplay/`, `moments/`, `closes/` | per-day records of each piece |
| `data/lab/` | Lab results and models (factory rules, bar tables, line book, ...) |
| `data/history/` | 1-minute index history (research reads it through `lab/histwin.py`'s window) |
| `data/archive/` | snapshots and copies: `before_3.47` (the old trades), `before_3.58/learnings`, `check_*` folders with copies of live DBs for reading |
| `data/backups/` | daily gzip copies of live.db / bench.db, 3 kept (`rules/backup.json`) |
| `data/logs/app.log` | every engine log line, 5 MB x 10 files, tokens / keys masked (`live/applog.py`) |
| `user_settings.json` (repo root, not in git) | settings changed in the app (never a secret since 3.75) |
| `data/upstox_token.json`, `kite_token.json` | date and expiry only (the token itself is in the Keychain) |

**Reading the data for research:**
- `cp data/live.db data/live.db-wal data/archive/<folder>/` (never the `-shm`), then open the copy.
- Parquet recordings can be read directly.
- Use `lab/histwin.py` for any history reader.

---

## 11. Research

| Tool | What it does | Code |
|---|---|---|
| History window | every research reader goes through `histwin` (recorded days from `research_from`). A Lab job on fewer than `lab_min_days` (60) recorded days waits and saves nothing (earlier results stay). | `lab/histwin.py`, `rules/history_window.json` |
| Nightly Lab (16:15+) | in child processes: mass search, day-type learn, 11:00 check study, big-move model, target odds / next-open map, correlation map, expected move, news reaction, Disha / Day Router study, **factory** (rule search: random + mutations, train / validation / holdout), situation picker, ML strategies, Trend Rider test | `_nightly_lab`, `lab/proc.py`, `lab/factory.py`, ... |
| Strategy Lab promotion | a rule passes train / validation / holdout on real option prices, then the owner switches it on -> kind `factory` alerts | `lab/factory.py`, `data/lab/factory.json`, Research page |
| Lab regression check | before every release: every saved rule rescored on the same bar table must give identical results (3,862 of 3,862 on 18 Dec 2026) | `tools/lab_regression.py` |
| Replay | a recorded day through the same scanner (`source="replay"`): no Telegram, no AI calls, never touches the real paper book or models | `live/replay.py`, `live/practice.py` `PRACTICE` |
| Replay Lab | replays recorded days in bulk and compares with the live trades (fidelity) | `lab/replaylab.py`, `rules/replay_lab.json` |
| Simulator | a made-up day (`source="sim"`) | `live/sim.py` |
| Proof (4.00) | few written setups ("cards"), each judged only on the market days after it was written, on fixed days (20, 40, 60), with the luck test multiplied by looks and cards; see below | `lab/proof.py`, `rules/proof.json`, Research page |
| Time Machine, Fusion Lab, Strategy desk, Ghanshyam | interactive research pages | `live/timemachine.py`, `lab/fusions.py`, ... |
| Day reads | day type, Disha (direction), Day Router, MindGame, Multiverse, expected move, opening gap | `lab/daytype.py`, `live/router.py`, `live/mindgame.py`, ... |
| Smart chart lines | levels graded by how price reacted (the line book) | `lab/levelbook.py`, `live/linegrade.py`, `live/linesmith.py` |
| Daily radar | Bank Nifty big-move-day model (yfinance daily data). **Frozen**: no model until enough recorded days | `radar/` |

**Nazar List for the next session.** (4.01, Mandeep, 28 Dec 2026) `live/nextday.py` with `live/nazar.py`, bullets in `rules/nazar.json` `next`.
- *Gathering* (`Nazar._gather`, own thread, outside the session): the headline feeds (`data/nextday/headlines.json`), the daily candles
  (`data/nextday/candles.json`: own recording first, NSE's end-of-day server when it has the day; `checked` refuses a price that
  is far from the recording or the last close, because that server can give a bond's price) and the grades.
- *Names* before the scanner starts: `LiveEngine._names_ready` (public instrument file). Words per company: `rules/names.json`.
- *Filings*: `Context.poll_filings` asks by date after any pause over 5 minutes; without dates NSE gives only 20.
- *Score* = chart + headlines + media lists + filings + results. Items carry `next` (score) and `levels`; items of the older sources carry
  `base`. In the session the names stay as they were (`carried`).
- *Grade*: `data/nextday/list_<day>.json`, kept 09:08 to 09:15, graded when the day's candles are there. A replay gathers and keeps nothing.

**Proof.** (4.00, Mandeep, 27 Dec 2026: "set-up kam hon but proven") `lab/proof.py`, every night after the Fusion Lab (`_recorded_research`).
- *A card* = `setup` (`at`, `rank`, `top`, `side`, `go`, `until`, optional `exit`) + `when` (up to three conditions on `FACTS`) + `from`.
  A new entry is a new card in `rules/proof.json`, no code. A card outside the grammar is left out, the rest go on.
- *Version 3* (4.03): the tone of a recorded headline is worked out again by whole words, and each contract has its own lot
  (`universe.contract_lot`, `rules/lots.json` "contracts"), so every kept day is computed once more.
- *A day* (`Day`) is read from the recordings: 1-minute candles, the day's own contract list, the option quotes of each minute, news and
  sectors. Facts at the minute of the buy use only what was known by then. A day without a whole recording is left out with its reason
  and tried again the next night. Each setup's trades of a day are kept in `data/proof/<day>/<setup key>.json`.
- *The verdict* (`judge`) is worked out from the trades each time, day by day, so it does not depend on when the job ran: proven or
  dropped only on a look day; a clear loser is dropped earlier; once given it does not change.
- *The AI's cards* (`ask_ideas`, once a week, at most three, at most 12 cards on trial): `data/proof/cards.json` holds them with every
  asking and every refusal. They count from the next market day.
- Output `data/proof.json` -> `/api/proof` -> Research page, tab Proof. Nothing trades from it.

---

## 12. AI and notifications

**AI** (`live/notify.py` `AI`)
- **Provider** (setting `ai.provider`):
  - `claude_pro`: Claude Code CLI on the Mac (`claude`, a subprocess, the owner's plan), the current setting
  - `claude`: the API
  - `gemini`
- **Routing:** each job (pulse, brain, news, world, ...) picks a model by `rules/ai_models.json`.
- **What AI does:**
  - why-notes on alerts
  - the desk note ("brain") and hourly pulse
  - the AI day review (13:30 and after the close)
  - the evening analyst
  - Ask Stockway
  - research reviews and strategy ideas for the Lab
  - once a week, new setups for Proof. This job alone runs with a tool: `ask(web=True)` gives Claude Code WebSearch and nothing else
- **No AI answer opens or closes a paper trade.** AI writes notes and ideas; an AI idea for a rule goes through the Lab
  or a shadow trial like any other.

**Telegram** (`live/notify.py` `Telegram`)
- Sends strong Focus alerts and "Signals agree" alerts, plus login reminders.
- Not set up on 18 Dec 2026.
- Never sent from a replay or a test.

---

## 13. The web app

**Front end**
- Single page: `webapp/static/index.html` with `app.js` (router, radar pages), `live.js` (every live page) and `swing.js` (swing). Hash
  routes `#/<page>`.
- Menu groups with tabs (`TABS` in `app.js`):

| Menu | Pages (tabs) |
|---|---|
| Live | live dashboard |
| Ask Stockway | AI Q&A |
| Alerts | every alert, filters, AI notes |
| Chart | candles, indicators, levels, live stream, paper buttons (`#/chart?s=SYM`) |
| Option chain | `sym` (chain), `lens` (options lens) |
| Scanner | all symbols |
| Paper trades | accounts, open / closed trades, calendar |
| Swing | swing (every share's analysis), swingfo (swing calls on paper); own script `swing.js` |
| Watchlist | pinned |
| Day read | dayread, moves, radar pages |
| Market & news | context, world, insiders, briefs |
| Evidence | scorecard, quality, strict, scoreboard, board, calendar |
| Research | lab, fusion, replaylab, desk, timemachine, ghanshyam |
| System & settings | system (logins, feeds, self-check, errors today), activity, connect (live setup), data |

**API and streams**
- ~200 routes in `webapp/server.py` and `webapp/live_api.py` (Appendix C).
- Live data streams: the `/api/live/snapshot` poll and 4 websockets: `/ws/events`, `/ws/prices`, `/ws/quotes`,
  `/ws/ticks`.

**Logins**
- Upstox `/upstox/login` → `/upstox/callback`, Kite `/kite/*`, Dhan `/dhan/*`.
- The app stores tokens through `radar.vault`.

**Quality bar for a page change:** open it in a headless browser, check no console errors and no sideways scroll at
phone width.

---

## 14. Health and safety nets

| Piece | What |
|---|---|
| Self-check (`live/selfcheck.py`) | ~140 checks shown on the System page ("No clashes"): one feed owner, one token keeper, Dhan limits, sockets, rules loading, budgets, the error journal ... A new connection / job / data source adds its check here. |
| Health monitor (`live/health.py`, `rules/health.json`) | every ~20 s: price gaps, scanner down, recording stalled, error bursts, disk, battery; keeps the Mac awake in market hours (`caffeinate`); notes on the System page and Telegram |
| Speed guard (`live/speedguard.py`, `rules/speed.json`) | every live part against its time budget |
| Error journal (`live/errlog.py`, 3.92) | every error of the day with its count and first / last time; shown on the Dhan card ("Errors today") and in "Problems today"; never hidden |
| Data guard (`live/dataguard.py`) | suspect prices hold their symbol's alerts |
| No-clash test (`tests/test_no_clash.py`) | shared Dhan pace and count, one token keeper, Upstox option budget, order-book sockets, one Lab run per folder, one live price feed, every Dhan data call through `lab/dhan.py` |
| Backups (`live/backup.py`) | daily DB copies |

---

## 15. Secrets and security

**Where secrets live**
- Only in the macOS Keychain, service `banknifty_radar`, or `RADAR_<NAME>` env vars.
- Names are in `radar/vault.py` `NAMES`:
  - Upstox API key / secret / access token
  - Kite key / secret / token
  - Dhan client id / access token / API key / API secret / PIN / TOTP key
  - Telegram bot token / chat id
  - AI API key

**How code handles them**
- Code calls `vault.get_secret(name)` (needed) or `find_secret(name)` (optional).
- The app's own login flows save them with `vault.set_secret`.
- `radar/config.py` sends a secret setting (`vault.CONFIG_KEYS`) to the Keychain and takes it out of
  `user_settings.json`.

**Tools**
- `tools/check_secrets.py` prints OK / MISSING per name, never a value.
- `tools/migrate_secrets.py` moves old file secrets into the Keychain (stop the app first).

**Rules**
- Logs mask anything that looks like a token (`live/applog.py`).
- Never print, log, commit or paste a secret.
- To set one, the owner types it in Terminal: `keyring set banknifty_radar <name>`.
- `.claude/settings.local.json` on the Mac (deny rules for AI sessions) must not be loosened.

---

## 16. Configuration: three layers

1. **`config.yaml`** (in git): defaults (radar, lab, live sections).
2. **`user_settings.json`** (Mac only):
   - settings changed in the app, flat keys like `live.paper.capital`
   - only keys in `radar/config.py` `EDITABLE` / `EDITABLE_PATTERNS` can be changed
   - `load_config()` merges 1 + 2 + Keychain secrets
3. **`rules/*.json`** (in git), the bullets:
   - Most readers cache by file mtime, so an edited rules file takes effect without a restart.
   - A rule with a date has `valid_from`. Market facts are dated entries (costs, lots, expiry days, hours), so past
     days keep their old values and backtests stay identical.

**Editing rules files on the owner's Mac by hand dirties the git checkout and blocks the next update.** Change them
in git and let `Start Radar.command` pull.

---

## 17. How to change Stockway safely

1. **Read `CLAUDE.md`.**
2. **Gun or bullet?** Split every new idea first.
   - A new alert kind = detection code + one line in `live/registry.py`.
   - A threshold or setup = a `rules/` entry.
   - If a bullet needs a gun edit, the gun is missing a registry hook: fix that.
3. **Add, don't replace.**
   - The new thing starts off or in shadow (`"shadow": True`, a shadow account, or record-only).
   - It replaces the current one only when better on the same unseen data (Lab holdout or graded live alerts). Say by
     how much in the commit and README.
4. **Dated facts.** A change that would alter past days' results gets `valid_from` (the next session) so replays of
   earlier days stay as traded.
5. **Gates before every release:**
   - full tests: `python3 -m pytest -q tests`, including `tests/test_no_clash.py`
   - Lab regression: `tools/lab_regression.py`; every saved rule must rescore identically unless the change meant to
     alter it
   - headless page check
   - self-check entry for any new connection / job / data source
   - `README.md` section
   - `VERSION`
   - this document: its chapters by hand, its appendices with `python3 tools/system_doc.py`
6. **Ship:**
   - Commit and push to `main`.
   - The Mac updates on its next start (`Start Radar.command` pulls).
   - Never restart the app during market hours unless the owner asks.
7. **Never** touch the live databases from another machine, place orders, or expose secrets (chapter 0).

---

## 18. State of the system on 18 Dec 2026 (for orientation; check live numbers yourself)

**Fresh record** (all accounts, `paper` table, from 11 Dec)

| Day | Trades | Net (Rs) |
|---|---|---|
| 11 Dec | 56 | -14,522 |
| 14 Dec | 35 | +10,541 |
| 15 Dec | 40 | +21,733 |
| 16 Dec | 44 | +47,332 |
| 17 Dec | 46 | -48,881 |
| 18 Dec | 49 | about -9,800 |

**Known gaps**
- **Moves seen but not ridden.** The alerts see moves, but quick exits and filters keep the paper accounts from riding
  them. See 8.4.
- **Owner's latest request:** a deep profit study, with a prompt in the project docs `claude/fable_profit_study_prompt.md`.

**Recent releases**
- 3.85-3.89: Dhan became the main feed and every Dhan Data API is used.
- 3.90-3.92: the System page's red lines were fixed, Dhan's real option-chain limit was measured, and errors are
  never hidden.

---

## 19. Glossary

| Word | Meaning |
|---|---|
| ATM / strike window | the strike nearest the price / the strikes subscribed around it |
| Bench | the test bench: an honest 1-lot paper trade of every signal |
| Bullet / gun | changeable rule or data / the stable engine (chapter 1) |
| chand | the main account's base exit: ATR stop and ATR trail on the underlying |
| Confluence ("Signals agree") | several alert kinds agreeing on one symbol and side within minutes |
| Day guard | per-account daily limits: loss, trades, time budget, cool-off |
| Factory rule | a Strategy Lab rule promoted to live alerts |
| Focus | the few alerts worth the owner's eyes (strong, not demoted, one per symbol per hour) |
| Fresh record | paper results from 11 Dec 2026 (3.47); older ones are in `data/archive/before_3.47` |
| Grade A / B / C | the technical funnel's grade of a directional alert (chapter 7) |
| In play | the 09:20 top-10 F&O stocks by move, volume pace and last 5 minutes |
| opt_dhan | option strikes streamed by Dhan only (beyond Upstox's budget) |
| Practice source | `sim` or `replay`: never touches the real paper book, models, Telegram or AI |
| R | the distance from entry to the chart stop on the underlying |
| Recorded day | a session the app recorded minute by minute (`data/recordings`) |
| Shadow | computes and records, changes nothing seen or traded |
| valid_from | the first session a dated rule applies to |

---

## Appendix A. Every code module (generated)

<!-- BEGIN generated:modules -->
#### `live/`

| File | What it is (its own first sentence) |
|---|---|
| `live/accounts.py` | Capital accounts (gun): what real-sized paper accounts would have made from the test bench's trades. |
| `live/activity.py` | Activity (3.34): everything the app runs, on the page it belongs to, with its state, progress and numbers. |
| `live/analog.py` | Scenario engine: today's chart vs every past session, and three live paths (up / sideways / down). |
| `live/analyst.py` | Evening AI analyst (2.65): after the close the deep AI reads the whole day and writes what worked, what failed, what looks broken, and a few new ideas that go on trial in the multiverse. |
| `live/analytics.py` | Per-underlying metrics computed from live state. |
| `live/applog.py` | App log on disk (gun, 2.42): every engine log line also goes to data/logs/app.log (5 MB, 10 files kept), with anything that looks like a token or key masked. |
| `live/ask.py` | Ask Stockway: questions in plain English or Hinglish, answered from the app's own live data. |
| `live/backup.py` | Daily safe copy of the app's databases (gun, 2.42). |
| `live/badfill.py` | Paper trades filled at a frozen quote are void (gun, 3.76). |
| `live/bench.py` | Test bench: an honest paper trade for every signal, so every strategy gets a live record after costs. |
| `live/bigmove.py` | Big move ahead, live (3.31, shadow): the chance that a symbol's at-the-money option moves 20% either way in the next hour, for every alert, from the same facts the Lab model learned on (lab/bigmove.py derive / market). |
| `live/book.py` | 3.86 the order book, all of Dhan's depth (gun; rules/depth.json). |
| `live/books.py` | Extra paper accounts next to the main one (gun, 2.49). |
| `live/brain.py` | AI market brain: every few minutes it looks at everything the app knows and writes a desk note: headline, bias with confidence, key levels, risks, a watchlist, and what changed since the last note. |
| `live/briefs.py` | P5: pre-market brief (8:45) and post-market review (15:40). |
| `live/buyer_trial.py` | Paper A challenger. No orders or paper writes. |
| `live/candlecast.py` | Candle forecast (gun, 2.41): what the forming candle becomes, with an honest strength. |
| `live/candles.py` | Candlestick and price-action patterns (bullets), from the basics Mandeep gave the system: "The Candlestick Trading Bible", Fidelity / Kirkpatrick "Identifying Chart Patterns", "A to Z of Stock Market". |
| `live/capital.py` | Capital: read any amount the way people write it, and the account rules that fit it (rules/capital.json). |
| `live/chartdata.py` | Chart data (candles, indicators, levels, markers) and the live setup scanner. |
| `live/clock.py` | Market clock in IST. The simulator runs its own clock (starts at 09:15, can run faster). |
| `live/closes.py` | 3.62 closing prices that match the exchange (Mandeep, 13 Dec 2026, 05:47: "Ye bhi ensure karo ki closing market price or humari app mein price same ho mujhe kai baar difference mila"). |
| `live/coach.py` | Prop-firm challenge and tilt coach, both read from the paper account's own trades (nothing new is traded). |
| `live/context.py` | P2: who is positioned where, and what just happened. |
| `live/corpact.py` | 3.06: corporate actions of the F&O stocks (Mandeep, 24 Nov 2026: "haan ye bhi add karo but ek relevant page mein or system chain mein best jagah place karke connect karo"). |
| `live/credibility.py` | Credibility check of the alerts, the score / conviction model and every parameter the app reads (gun, 2.50). |
| `live/dataguard.py` | Data quality guard (gun): bad ticks, crossed quotes and stale prices are caught before they become alerts or test fills. |
| `live/daybook.py` | 2.98 Day calendar and day review (gun). Mandeep, 23 Nov 2026, 13:48: "ab ek chart calender bhi banao jisme daily day green ya red se mark ho or us par click karke pata chale kya hua, konsi trade konsa segment ki trade or kis wajah se trade ... |
| `live/dayreport.py` | End-of-day report: what happened today in paper trading and alerts, and what to change tomorrow. |
| `live/decision.py` | 3.22 Decision score (gun): one number per alert, with its reasons. |
| `live/detectors.py` | Alert detectors. Each compares the latest metrics with the previous ones and returns alerts. |
| `live/dhancas.py` | 3.89 Dhan CAS Live Feed: the closing auction, recorded (gun; rules/dhan_extra.json "cas"). |
| `live/dhanchain.py` | 3.87 Dhan option chains: greeks and IV for the options only Dhan streams (gun; rules/dhan_chain.json). |
| `live/dhandepth.py` | 200-level order book (Dhan Data API, Pro plan) for Nifty and Bank Nifty futures: who is waiting to buy vs sell. |
| `live/dhanfeed.py` | 3.83 Dhan options feed, in shadow: record only (rules/dhan_feed.json). |
| `live/dhanintel.py` | Dhan Pro market intelligence (Data API, read-only): live news headlines, market movers and technical values. |
| `live/dhanmain.py` | 3.85 Dhan as the MAIN live price feed, Upstox kept as the backup (gun; rules/feeds.json "dhan"). |
| `live/dhanrecord.py` | 3.89 the rest of Dhan's Data APIs (gun; rules/dhan_extra.json): Technical Data, Company Info and Market Quote. |
| `live/doors.py` | 3.60 opening doors (Mandeep, 13 Dec 2026, 04:51: "Banao" - reel 14 of claude/reels_1213.md, The Delta Kid ep. |
| `live/early.py` | Early Breakout, 09:20-09:30 (3.08, Stockway Pro v2, on trial): a strong move right after the first 5-minute candle. |
| `live/edgebook.py` | What history says about a live setup signal: the setup's record on 1-minute option data (lab/edge.py) and, if it passed its out-of-sample test, the signal filter's score (lab/meta.py). |
| `live/effort.py` | 3.60 effort vs result at a level (Mandeep, 13 Dec 2026, 04:51: "Banao" - reels 19 and 20 of claude/reels_1213.md). |
| `live/engine.py` | Live engine: feed -> state -> metrics -> alerts -> scoring, notifications, paper trades, briefs. |
| `live/errlog.py` | 3.92: the day's error journal - an error is shown, never hidden (gun piece). |
| `live/events.py` | Event engine (gun): official feeds (RBI, SEBI, Government, NSE, BSE) and the event risk of every alert. |
| `live/excursion.py` | Excursion book (3.26, gun): what every closed paper trade could have made, and how much of it was kept. |
| `live/exitshadow.py` | 3.59 exit shadow: the five accounts' trades with a second exit, recorded only (Mandeep, 12 Dec 2026, 03:35: "Pending wala complete karo" - the pending item of 11 Dec 19:11: half the lots booked by the account's own exit, half trailed like ... |
| `live/export.py` | Everything the app tests, in one Excel file (gun, 2.49). |
| `live/feedproc.py` | The Upstox price feed in its own process (gun, 2.71). |
| `live/feeds.py` | The feed router (gun, 2.52): Upstox stays the main live feed; Kite runs next to it as a backup and a cross-check. |
| `live/fillcheck.py` | 4.05 The real quantity: what a paper trade's lots would have cost and brought at the quantity that was there (gun; rules/real_quantity.json). |
| `live/focuslab.py` | Shadow Focus (gun, 2.37): other ways of choosing Focus, run in shadow next to the current Focus. |
| `live/footprint.py` | 3.12: footprint chart: inside every candle, how much was bought and sold at each price. |
| `live/fortune.py` | Fortune chart (gun): honest ranges for the candle forming now and the next few, from the symbol's own history. |
| `live/freshstart.py` | 3.47 fresh start: every setup is tested again in fresh paper accounts; the old trades leave the app, nothing is deleted. |
| `live/funnel.py` | 3.56 Technical funnel (gun): a professional trader's checklist, from chart facts only. |
| `live/gapfill.py` | 2.74: fill the day's gaps from real data after a late start or a restart (copied from Tanu's late-start backfill). |
| `live/ghanshyam.py` | The Ghanshyam section (2.69). Mandeep, 12 Nov 2026: "ghanshyam ke naam se ek different section banao... |
| `live/giftnifty.py` | GIFT Nifty: the near-month Nifty future on NSE International Exchange (GIFT City), from NSE IX's public site. |
| `live/gpt_book.py` | GPT paper book. Rank confirmed buyer-trial signals once per minute and use the native paper ledger. |
| `live/grade.py` | 3.05: honest grade of every alert type (Mandeep, 24 Nov 2026: "okay sab karo"). |
| `live/greekcheck.py` | 3.63 Greek check before an option buy, in shadow (Mandeep, 13 Dec 2026, 06:23: "apne abhi ke last results ke suggestions banao"; claude/reels_1213_batch4.md). |
| `live/health.py` | Health monitor (gun): makes sure the app is really collecting data during market hours, and says so when it isn't. |
| `live/htf.py` | The bigger picture for every alert: daily and weekly trend, where price sits in its recent range, and events ahead. |
| `live/indication.py` | India market indication (gun, 2.40): one word for where the Indian market is headed, on the Live page. |
| `live/inplay.py` | In play today (3.27, gun): the F&O stocks most likely to make the day's big moves, picked at 09:20. |
| `live/insiders.py` | Insider and promoter trades (SEBI insider-trading disclosures on NSE) and quarterly results, for F&O stocks. |
| `live/jobsdone.py` | Once-a-day job markers that survive a restart (gun, 3.76). |
| `live/kite.py` | Zerodha Kite Connect: login, the instrument list and the live price websocket (gun, 2.52). |
| `live/learn.py` | P5: market regime, and a model that learns which alerts actually work. |
| `live/lens.py` | Options lens: StockMojo-style views built from the app's own data (no scraping, no new paid source). |
| `live/levels.py` | Support and resistance from every source the app has, merged into a few clear levels. |
| `live/linegrade.py` | 2.54 live grading of the smart lines (shadow): every first touch of every line the app draws on Nifty / Bank Nifty is recorded with the situation and what the line book expected, then graded HOLD / BREAK within 60 minutes with the same ... |
| `live/linesmith.py` | 2.54 smart chart lines: the line finder. Draws the lines that matter by itself and says what each one usually does. |
| `live/margin.py` | Money a trade blocks per lot: the premium paid plus an estimate of the margin on sold options. |
| `live/marketclock.py` | Is that market open right now? (gun, 2.38) Sessions and the ticker -> session map are bullets in rules/market_hours.json (each market in its own time zone, with lunch breaks, overnight sessions, Sunday-to-Friday futures and currencies, ... |
| `live/marketread.py` | 3.23 Market read: every direction read the app has for a symbol, side by side, with how far each can be trusted. |
| `live/mindgame.py` | MindGame (gun, 2.70): the buyer / seller scene on any timeframe, read from the candles as ACTIVITY. |
| `live/moments.py` | Moment record (3.35): every 5 minutes, what the app's reads said about the market and every F&O stock, kept per day. |
| `live/mover_shadow.py` | 3.80 mover-timing shadow (Fable, 18 Dec 2026 - the two "list the day's movers earlier" ideas the recorded-day research cleared on the days up to then, data/archive/fable_p2/q12_v2.json; Mandeep: "build 3.80 only as shadow"). |
| `live/movers.py` | Mover sweep (gun): which stocks are moving decently right now, so the test bench can paper-test them. |
| `live/mtf.py` | Multi-timeframe charts: 1W / 1D / 4H / 1H / 15m / 5m candles (2.70: 4H replaces 75m on screen, 1W added), the markings that suit each timeframe, higher-timeframe levels drawn on lower charts, confluence zones, a trend strip, and strategy ... |
| `live/mtfcandles.py` | Multi-timeframe candle scanner (gun): every candle pattern on every timeframe, the moment each candle closes. |
| `live/nazar.py` | Nazar list (3.43): one supervised list of indices, stocks and sectors, kept before, during and after the session. |
| `live/newsradar.py` | News radar (2.64): the fast AI reads every new headline and says what it means, next to the keyword tone. |
| `live/nextcandle.py` | Next candle from the smaller ones (gun, 2.39): the Fortune chart's shadow candle. |
| `live/nextday.py` | 4.01 The next session's list: what the last session, the news and the filings say about it (for live/nazar.py). |
| `live/nextexp.py` | 4.04 The next expiry, recorded next to the nearest one (gun; rules/next_expiry.json). |
| `live/notify.py` | Telegram alerts, AI explanations / market pulse, and market news from free RSS feeds. |
| `live/openfacts.py` | 3.63 opening facts on the recorded days (Mandeep, 13 Dec 2026, 06:23: "apne abhi ke last results ke suggestions banao"; the third reel batch, claude/reels_1213.md). |
| `live/opengap.py` | Opening gap estimate (3.28, gun): before 9:15, where Nifty will open, in points, and what such a gap usually does next. |
| `live/openvol.py` | V · Opening Volume: the stocks with the most unusual opening volume, bought with 4 lots and sold in parts (paper only). |
| `live/optbars.py` | 3.45 Option bars for open paper trades (Mandeep, 8 Dec 2026: "when trade is open then the live chart of that option can place above fortune chart in chart page"). |
| `live/optmap.py` | Option buyer's map (3.32): for one index or stock, everything that says how far and how fast it can go from here. |
| `live/paper.py` | Paper trading: buys the suggested option on strong alerts and manages exits, with real costs. |
| `live/paths.py` | Trade journeys (2.45): every test-bench signal followed to 15:15 with no exit, and what happened on the way. |
| `live/patterns.py` | Chart pattern engine: reads a chart the way a trader does, with exact rules so every pattern can be drawn, graded live and tested on years of history. |
| `live/portfolio.py` | Paper account routing. Select a source before entry and persist its exit on the trade. |
| `live/practice.py` | 2.76: the practice sources. The simulator (a made-up market) and the replay of a recorded day (live/replay.py) are never the real market: no Telegram, no real-day reviews, no NSE-calendar or broker checks, their alerts and paper trades ... |
| `live/pro.py` | Stockway Pro v1 (3.01, Mandeep 24 Nov 2026): one option-buying setup where every input votes together (gun). |
| `live/pro2.py` | Stockway Pro v2 (3.08, Mandeep 25 Nov 2026): Pro's entries checked harder, exits from the chart (gun). |
| `live/provotes.py` | Vote Lab (3.08, Stockway Pro v2): every book, video and course turned into votes on Pro's own signals (gun). |
| `live/quality.py` | 3.19 Alert quality score (gun): how good an alert of this kind has been, from its own graded record. |
| `live/record.py` | P1: record everything, score every alert, and measure which signals work. |
| `live/regime.py` | 3.61 market regime by clustering (Mandeep, 13 Dec 2026, 05:25: "Okay go" - the K-means pick of the second reel batch, claude/reels_1213.md). |
| `live/registry.py` | The bullet catalogue: every kind of alert, setup, chart pattern and strategy the app can produce, in one place. |
| `live/repeats.py` | 3.05: which alerts are repeats on the Alerts page (Mandeep, 24 Nov 2026: fewer alerts shown, all still recorded). |
| `live/replay.py` | 2.76 Replay a past day (the idea copied from Tanu's rehearsal: a past market day through the whole live path). |
| `live/review.py` | Claude reviews for the Test & research pages: Time Machine results, the Strategy desk, the Scorecard. |
| `live/rider.py` | Trend Rider v1, live (2.84): at every closed 5-minute bar, the setup's indicators for every index and F&O stock. |
| `live/riskgate.py` | Risk gate: every trade idea gets PASS or BLOCK, with the reason, before it can become a paper trade. |
| `live/router.py` | 3.16 Day Router (gun): one play per index per day from the day-type and direction reads, on paper only. |
| `live/scoreboard.py` | 3.21 Trials scoreboard: everything on trial in one place, what it is measured against, and where it stands. |
| `live/secbars.py` | Seconds candles for the main chart (gun, 2.69). |
| `live/selfcheck.py` | No-clash checks: the things that must never collide, checked the same way in the tests and on the System page. |
| `live/seller.py` | 3.15 seller engine (gun): the Nifty expiry-day straddle sell, on paper only. |
| `live/session.py` | NSE F&O trading calendar (gun, 2.48): is there a session today, is it open now, when does the next one start? Mandeep, 10 Nov 2026: "today is holiday still system took trades made loss" and "the system should auto start live market ... |
| `live/session_detail.py` | Audit market response bodies, feed frames and scanner calculations during a live session. |
| `live/settlement.py` | 3.48: the final settlement price of an expiring index contract, by the exchange's rule that day (gun). |
| `live/setups.py` | Classic intraday setups as exact rules, evaluated on each closed 5-minute bar. |
| `live/shadow.py` | Shadow grading of exits on live alerts: champion vs challengers on the same trades. |
| `live/sim.py` | Market simulator. Produces the same tick format as upstox.decode() and the same REST shapes as UpstoxREST, so the whole app can be tested (and demoed) without a broker login. |
| `live/smc.py` | Smart-money structure on any bars (2.44, gun): swings, break of structure (BOS), change of character (CHoCH), order blocks, fair value gaps, premium / discount and liquidity sweeps. |
| `live/snapshots.py` | 3.69 model snapshots: what the system knew on the morning of each session (Mandeep, 13 Dec 2026: "Wo din waise hi same test ho jaise live din hota hai system ke liye un dekha"). |
| `live/speedguard.py` | 3.13: speed guard: every part of the live path against its time budget. |
| `live/stacks.py` | 3.70 Stacks: one trade, many decisions, written as data (Mandeep, 13 Dec 2026, 15:10: "Is me ai bhi Jo humne daala tha taaki new new tarike ban sakein or kya better new idea ban sakte hai overall replay mein test karne ke liye vo hai ?"). |
| `live/state.py` | In-memory market state, updated by the feed thread, read by the engine and the API. |
| `live/store.py` | SQLite storage for alerts, paper trades and small cached values. |
| `live/stream.py` | The chart's live stream (gun, 2.51). Mandeep, 10 Nov 2026: "what if we connect the websocket for charting because we need TBT and price at the same time". |
| `live/strict.py` | 2.77 Strict track: which alert types beat luck after every real cost (Tanu's pass test, ADR-0005, copied). |
| `live/swing.py` | 4.07 Swing F&O: calls held for days, from the analysis to the paper trade, once a day at 15:18 (paper only). |
| `live/ta.py` | Technical indicators on numpy arrays. Pure functions: the same code feeds the chart, live setups and backtests. |
| `live/tape.py` | Session recording. Sequential compressed market inputs and a separate audit of live decisions. |
| `live/temperature.py` | Market temperature (3.32): one reading of which side has the heat right now, and how hot the market is. |
| `live/timemachine.py` | Time Machine: before you take a trade, replay the rest of the day 10,000 times and check the real past. |
| `live/trendexit.py` | Paired exit shadow for option buys using completed bars and recorded executable bids. |
| `live/trials.py` | Trial (shadow) alerts: new bullets tested live before you ever see them. |
| `live/universe.py` | F&O universe from Upstox's public instrument file (refreshed daily ~6 AM). |
| `live/upstox.py` | Upstox login (OAuth), REST calls with rate limiting, and the live market-data websocket. |
| `live/vault.py` | Data vault (gun): what is being recorded for future backtests, and how complete each day is. |
| `live/voidday.py` | Trades on a day NSE had no session are void (gun, 2.87). |
| `live/vol.py` | P3: volatility context, dealer gamma (GEX) and trade structure. |
| `live/watchlist.py` | Watchlist: symbols you add by hand plus smart picks the system finds, with everything worth seeing on one row. |
| `live/world.py` | World monitor: global indices, currencies, commodities, rates, crypto, Indian ADRs, economic and results calendars, and global news with impact tags. |
| `live/yardstick.py` | 3.64 one yardstick for "what works" (Mandeep, 13 Dec 2026, 06:59: "Sab karo"; claude/fit_audit_1213.md item 2). |
| `live/zones.py` | Zones (3.29, gun): the first-hour range (no-trade zone inside it after 10:15) and the last hour's box, with targets and their odds, from today's 1-minute bars. |

#### `lab/`

| File | What it is (its own first sentence) |
|---|---|
| `lab/afshadow.py` | Forward A/F checks on existing live paper evidence. |
| `lab/bhav.py` | NSE F&O bhavcopy: the exchange's free end-of-day file with every futures and options contract (open, high, low, close, settlement price, open interest, volume). |
| `lab/bigmove.py` | Big move ahead (3.31, Phase 3 of the 5 Dec plan): how likely is it that this symbol's at-the-money option moves 20% (up or down) in the next 60 minutes, from what is known right now? Mandeep, 5 Dec 2026: "kya ulta seedha kisi bhi tarike se ... |
| `lab/chart_exit.py` | Chart-level exit (3.08, Stockway Pro v2): targets and stops from the chart, not from a premium percentage. |
| `lab/cloudcopy.py` | 3.96: a second copy of each packed tick recording in Mandeep's own private Backblaze B2 bucket. |
| `lab/data.py` | Download and organise historical option data. |
| `lab/daytype.py` | Day-type forecaster (2.66): at 09:45, how likely is today to end a trend day, a range day or a quiet day? Mandeep, 11 Nov 2026: "kya kya cheej bhot jaldi pakad sakta hai". |
| `lab/dhan.py` | Dhan Data API client (historical expired options, daily index candles). |
| `lab/dhan_auto.py` | Automatic Dhan login with TOTP: the app makes a fresh access token by itself whenever the old one is gone. |
| `lab/dhan_budget.py` | One counter and one speed limit for every Dhan Data API call the app makes (index-member refresh, depth, news, movers, tests). |
| `lab/dhan_ids.py` | Dhan's list of instruments (the scrip master): every NSE stock's Dhan id and every stock option's lot. |
| `lab/dhan_token.py` | Keeps the Dhan access token alive: renews it before it expires (Dhan's RenewToken API), saves the new one, and lets every running Dhan connection pick it up. |
| `lab/disha.py` | 3.16 Disha (direction) forecaster: at 10:15 / 10:45 / 11:15, will the index end the session above where it is now? Mandeep, 29 Nov 2026: "day type kaisa bhi ho put ya call buy ya sell ... |
| `lab/disha_facts.py` | 3.16: fact sources for the direction forecaster (lab/disha.py) and the Day Router (live/router.py). |
| `lab/ebooks.py` | Strategies from your trading ebooks, tested like everything else. |
| `lab/edge.py` | The edge study: every chart-setup signal on history, the option trade it implies, and what happened. |
| `lab/engine.py` | Position model, costs and exit simulation, shared by the backtest and the live paper runner. |
| `lab/eod_study.py` | Ten-plus years of index option strategies on NSE end-of-day data (lab/bhav.py). |
| `lab/exits.py` | Where to get out: stop-loss and targets set on the chart, the way professional traders do it. |
| `lab/expiry_desk.py` | Expiry desk: the end-of-day strategy that passed the 10-year test, paper-traded live, held to expiry. |
| `lab/expmove.py` | Expected move today (3.31, Phase 2 of the 5 Dec plan): before 09:15, how big will Nifty's and Bank Nifty's day be? Mandeep, 5 Dec 2026: news and events (also from the hours the market is shut) should set up the next session: "aaj ka din ... |
| `lab/extremes.py` | 3.14 the 11:00 check (gun): has today's low (or high) already been made? Information for stops and targets only. |
| `lab/factory.py` | Strategy factory: test thousands of intraday option-buying rules at once, honestly. |
| `lab/fusionlab.py` | Fusion Lab (3.35): every combination of what the app knows, tested on every recorded day, honestly. |
| `lab/fusions.py` | Fusions (2.46): two named strategies that must agree at the same bar, tested like any other rule. |
| `lab/handoff_exit.py` | 3.45 Dual-chart hand-off exit for paper trades (Mandeep, 8 Dec 2026: "spot or option dono ke charts saath lekar chalo taaki max profit booking ho sake peak ke baad or reversal aane par bhi loss naa jaaye"). |
| `lab/histwin.py` | 3.57 History window (gun): research and analysis read history only from the first live recorded day. |
| `lab/idxflow.py` | 3.11: an index's volume, breadth and buyer / seller flow, made from the stocks inside it. |
| `lab/ladder.py` | 3.44 Exit ladder (Mandeep, 8 Dec 2026, after his Gemini discussion: "reversal pakadne ka sabse sateek tareeka", "spot ke chart se nahi option ke chart se exit lo", "beech mein red candle bhi banti hai"). |
| `lab/levelbook.py` | 2.54 line book: how often each kind of chart line held or broke on your own 1-minute history, by situation. |
| `lab/levelplay.py` | 3.37 Level play (Mandeep, 5 Dec 2026: "Toh ye chart levels trailing entry exit pe kaam kar rha hai?"). |
| `lab/library.py` | Strategy library: well-known trading setups written as Strategy Lab rules, in our own words, with where they come from. |
| `lab/live.py` | Run the backtested strategy plan live, as paper trades on real (or simulator) prices. |
| `lab/market_limits.py` | Local market-data quotas shared by live clients, screens and history readers. |
| `lab/mass.py` | Mass search (2.60): every single and paired condition x time window x direction x exit on the Lab's bar table at once, then month-by-month walk-forward on the months the search never saw. |
| `lab/meta.py` | Meta-model: should this setup signal be taken? Learned from the edge study (lab/edge.py), tested walk-forward. |
| `lab/mlsafe.py` | Shared model pieces for the Strategy Lab (gun): safe to put in front of any scikit-learn model. |
| `lab/mlstrat.py` | Machine-learning strategies: instead of a hand-written rule, a model reads all the bar facts at once and scores each possible option buy. |
| `lab/multiverse.py` | Multiverse (2.58): every live signal replayed down every timeline at once; the best path found honestly. |
| `lab/mvbrain.py` | Multiverse brain (2.63): a fast learned model on every test-bench signal, judged only on days it never saw. |
| `lab/newsreact.py` | News reaction book (3.31, Phase 2 of the 5 Dec plan): how did a stock and its options react to each kind of company news, in market hours and when it came out while the market was shut? Mandeep, 5 Dec 2026: news types graded "panic ya ... |
| `lab/nextopen.py` | Next-day opening map (3.32): before 09:15, where each F&O stock and sector should open, and which ones may open far. |
| `lab/packs.py` | Strategy files: new strategies arrive as a file you upload, not as a new app version. |
| `lab/pafacts.py` | Price-action facts and level stops (2.68): gun pieces for the Ghanshyam option-buying course. |
| `lab/pattern_learn.py` | 2.93 Pattern learning (gun): the system learns which candle patterns, in which situation, are worth catching. |
| `lab/pattern_study.py` | Every chart pattern (live/patterns.py) replayed on years of 1-minute index history, with what happened next. |
| `lab/peers.py` | Correlation network (3.31, idea 3 of the 5 Dec plan): which F&O stocks move together, how much each follows Nifty, and on which days a stock breaks away from its group (and whether company news was behind it). |
| `lab/proc.py` | Heavy Strategy Lab work in its own low-priority process (gun, 2.38). |
| `lab/proof.py` | 4.00 Proof: few setups, each written down before its test and judged only on the days after. |
| `lab/reach.py` | How far can it go (3.32): odds that a stock or index travels a given distance within the next hour, and odds that the day's high (or low) is already in, from our own 1-minute history. |
| `lab/replay_audit.py` | Post-replay diagnostics. The comparison never feeds the scanner or the strategy picker. |
| `lab/replaylab.py` | 3.69 Replay Lab: every recorded day replayed through the whole system, unseen, with its branches and its pattern (Mandeep, 13 Dec 2026, 13:29: "live day replay ho or jaise pura system analysis se lekar trade tak live mein karna hai vaise ... |
| `lab/rider.py` | Trend Rider v1 (2.84): the option-buying setup's indicators and its decision, as plain functions. |
| `lab/rider_exit.py` | Trend Rider exit engine (2.85): how a Trend Rider trade is managed, tick by tick, for paper and grading. |
| `lab/rider_lab.py` | Trend Rider in the Strategy Lab (2.87): the live setup (lab/rider.py) and its exit (lab/rider_exit.py) replayed on every day of the Lab's option history, graded by days, with walk-forward and holdout checks. |
| `lab/router_lab.py` | 3.16 Router Lab: the Day Router's whole policy (rules/router.json) on Lab days its reads never learnt from. |
| `lab/rubboff.py` | 3.44 Rub-off facts (Mandeep, 8 Dec 2026, from his Gemini discussion: "correlation wale stocks mein achha trade ... |
| `lab/rules.py` | Dated facts (bullets) read from the rules/ folder: events, charges, lot sizes, stock lists. |
| `lab/scenario.py` | Days like today: how each end-of-day option strategy did when the market looked like it does now. |
| `lab/sessionreview.py` | Four-session paper review. Reuse finished trials, keep evidence by day, verify before local rotation. |
| `lab/situation.py` | Market situation picker (gun, 2.73): which live Strategy Lab rule fits today's market. |
| `lab/stock_hist.py` | 1-minute option history for F&O *stocks* (Upstox Plus expired-instrument API), so the Strategy Lab and the conviction model can learn stock options, not only Nifty and Bank Nifty. |
| `lab/strategies.py` | Institution-style intraday index option strategies. |
| `lab/swingdata.py` | 4.07 Swing: daily candles of every NSE share, what each share's chart says, and which shares look best (gun). |
| `lab/synth.py` | Synthetic history in Dhan's rolling-option format, ONLY for testing the pipeline offline. |
| `lab/tapepack.py` | 3.96: a finished session recording, packed to about a fifth of its size. |
| `lab/tapeparts.py` | 3.96: a day recorded in several parts, because the app was started again during the session. |
| `lab/tfacts.py` | 2.47 Bigger-timeframe and multi-day facts (gun): the same code in the Lab's bar table and in the live app. |
| `lab/tickreplay.py` | 3.96: the day's recorded ticks played back through the whole app, and compared with what the app did live. |
| `lab/upstox_hist.py` | Historical option data from Upstox (needs the Upstox Plus plan for expired contracts). |
| `lab/walk.py` | Run every strategy variant over history, then choose variants walk-forward and report out-of-sample results. |

#### `radar/`

| File | What it is (its own first sentence) |
|---|---|
| `radar/backtest.py` | Option-buying proxy backtest. We have no free 10-year option-chain history, so we test the question that matters for an option buyer: on flagged days, did Bank Nifty actually move MORE than the options market had priced in? Buy an ATM ... |
| `radar/config.py` | Config = config.yaml (defaults) + user_settings.json (changes made in the app). |
| `radar/dates.py` | One date precision everywhere. pandas 3 keeps whatever precision a source gives (s, ms, us, ns). |
| `radar/events.py` | Scheduled-event features: expiries, budget days, holidays, custom events. |
| `radar/features.py` | Feature + label construction. Row index = target trading day T. |
| `radar/indices.py` | Daily Radar for every major index (2.67). |
| `radar/market.py` | Daily market data from Yahoo Finance, cached as Parquet. |
| `radar/model.py` | Walk-forward gradient boosting (scikit-learn, installs cleanly on Mac). |
| `radar/news.py` | News features. Two free sources: 1. GDELT DOC API timelines: daily average tone + article volume per query, 2017 onward. |
| `radar/pipeline.py` | The two jobs the app runs: train (full history) and forecast (next session). |
| `radar/report.py` | Builds output/report.html plus CSVs. |
| `radar/synthetic.py` | Synthetic market data so the full pipeline can be tested offline (--demo). |
| `radar/vault.py` | Where Stockway keeps its secrets: the macOS Keychain (keyring service "banknifty_radar"), else an environment variable RADAR_<NAME>. |

#### `webapp/`

| File | What it is (its own first sentence) |
|---|---|
| `webapp/fastjson.py` | 3.00: page answers turned into JSON in the worker thread that worked them out, not on the event loop (gun). |
| `webapp/live_api.py` | HTTP routes for the live scanner (mounted by webapp.server). |
| `webapp/memo.py` | 2.94: screen answers that only change when their files change (gun). |
| `webapp/paper_review.py` | Read-only views for the existing Paper trades and Watchlist pages. |
| `webapp/perf.py` | How quickly the app answers (gun, 2.38). Every /api call is timed in the web server's middleware. |
| `webapp/sampler.py` | 2.97: where the app's time really goes (gun; Mandeep, 23 Nov 2026, after 2.96: the Live page and Paper trades still took 2-4 s with the market open). |
| `webapp/server.py` | Bank Nifty Radar - local web app (FastAPI). |

#### `tools/`

| File | What it is (its own first sentence) |
|---|---|
| `tools/bigtest_bestbuy_exit.py` | THE BIG TEST (3 Dec evening): Best buy's exit + the 2x rule on ALL directional alerts with an option, one day per call (python3 bestsim3.py <day>). |
| `tools/buyer_trial.py` | Diagnose recorded sessions on a disposable, local archive copy. |
| `tools/check_secrets.py` | Which secrets the app has, and where: OK / MISSING per name. |
| `tools/claims_1129.py` | 3.13.1 study (29 Nov 2026): two inputs Mandeep shared, tested on our own data before anything was built. |
| `tools/cloud_setup.py` | Set up the private cloud copy of the tick recording (3.96, lab/cloudcopy.py). |
| `tools/hedge_study.py` | 2.55 study: hedged straddle challengers vs the naked straddle, on the same Lab bars. |
| `tools/lab_regression.py` | Lab regression check: rescore every saved Strategy Lab rule on the saved bar table with the current code. |
| `tools/migrate_secrets.py` | One-time move of every secret out of this folder's files into the macOS Keychain (radar/vault.py, service "banknifty_radar"). |
| `tools/replay_check.py` | Replay check (3.08): replay recorded market days with the current code and score every paper account the same way, so a change to Pro (or any account) is judged on the same days before release. |
| `tools/router_study.py` | 3.16 ceiling study (29 Nov 2026): if the day type and the direction were known at 10:15, what would ₹5 lakh make a day? python3 tools/router_study.py <lab_dir> [at_tod] [capital] Mandeep, 29 Nov 2026: "minimum 3% banake de ... |
| `tools/seller_study.py` | 3.15 study (29 Nov 2026): where does this system make money? The research behind the seller engine. |
| `tools/system_doc.py` | Keeps the generated parts of docs/SYSTEM.md exact (3.93). |
<!-- END generated:modules -->

## Appendix B. Every rules file (generated)

<!-- BEGIN generated:rules -->
| File | Valid from | What it controls (its own `about`, first sentence) |
|---|---|---|
| `rules/af_shadow.json` | 2026-12-23 | Forward comparison on actual paper option buys. |
| `rules/ai_models.json` | 2026-11-11 | 2.62 AI router (Mandeep, 11 Nov 2026: 'model bhi vo choose karo jo sabse zada capable ho or fit ho or bina bhot zada time liye near to accuracy analysis kar sake'). |
| `rules/alert_quality.json` | 2026-12-03 | 3.19: the alert quality score's bullets (live/quality.py). |
| `rules/alert_repeats.json` | - | 3.05 (Mandeep, 24 Nov 2026: alerts were 1,042 on 16 Nov and 5,551 on 23 Nov; 'okay sab karo' on: one alert per stock every 30 minutes unless a stronger one comes, every alert still recorded). |
| `rules/alert_stream.json` | 2026-12-18 | live/engine.py _alert_stream (3.79): when a directional alert with an option idea fires, that option is SUBSCRIBED to the Upstox option stream and seeded in the background, so its price is live from the first second - the alert's own ... |
| `rules/backup.json` | 2026-11-05 | 2.42 daily safe copy of live.db and bench.db (live/backup.py): once a day after the close, SQLite online backup, checked, kept for `keep` days. |
| `rules/bench_movers.json` | 2026-11-04 | Mover sweep (bullets): every every_min minutes between start and end, the F&O stocks moving most today (up or down) are paper-tested on the test bench in every style, both with the move and against it (fade), as a yardstick every strategy ... |
| `rules/bench_styles.json` | - | Test bench styles (bullets). Every directional signal is paper-traded once per style, 1 lot, with honest fills (buy at the ask, sell at the bid, every charge). |
| `rules/bigmove.json` | 2024-09-01 | - |
| `rules/buy_setup.json` | 2026-11-23 | 2.84 Trend Rider v1, the option-buying setup (Mandeep, 22 Nov 2026: 'ek achhi option buying ka set-up banana hai'; plan: the project doc claude/buying_setup_plan.md). |
| `rules/buyer_trial.json` | 2026-12-19 | - |
| `rules/candle_tfs.json` | 2026-11-04 | Multi-timeframe candle scanner (bullets). |
| `rules/capital.json` | - | Account rules by capital. When you type your capital on the Paper page the app applies the tier it falls in (you can still change any rule in Data & settings). |
| `rules/challenge.json` | - | Prop-firm style challenge on the paper account: pass it before thinking about real money. |
| `rules/chart_stream.json` | 2026-11-23 | 2.51 (Mandeep, 10 Nov 2026: 'connect the websocket for charting, we need tick-by-tick and the price at the same time'): the chart's live stream. |
| `rules/closes.json` | 2026-12-13 | 3.62 closing prices that match the exchange (live/closes.py; Mandeep, 13 Dec 2026: 'closing market price or humari app mein price same ho'). |
| `rules/confluence.json` | 2026-11-11 | 2.59 confluence alert (Mandeep, 11 Nov 2026, Bank Nifty breakout at 10:29-10:30: new day high + flag breakout + heavy PE writing in the same minute, but no pop-up because each was strength 2; 'jo best ho vo karo'). |
| `rules/corp_actions.json` | - | 3.06 corporate actions of F&O stocks (Mandeep, 24 Nov 2026: 'haan ye bhi add karo but ek relevant page mein or system chain mein best jagah place karke connect karo'). |
| `rules/costs.json` | - | Indian F&O option charges. Each entry is valid from its date until the next one. |
| `rules/dataguard.json` | 2026-11-04 | Data quality guard (bullets). Every few seconds it checks every live price: a jump bigger than jump_pct within one check is held as suspect; if the price snaps back within confirm_s it was a bad print (recorded, never used), if it stays it ... |
| `rules/day_review.json` | 2026-11-23 | 2.98 Day calendar and AI day review (live/daybook.py). |
| `rules/daytype.json` | 2026-11-11 | Day-type forecaster (lab/daytype.py, 2.66): at 09:45 the chance that today ends a trend day, a range day or a quiet day, for each index. |
| `rules/decision.json` | 2026-12-03 | 3.22: the decision score's bullets (live/decision.py): the quality score (3.19) plus what each other judge has been worth on top of it, learned from the graded record (each judge's worth = the average over days of the leftover, shrunk ... |
| `rules/decision_log.json` | - | 3.81 (Mandeep, 18 Dec 2026): every paper account's answer to each directional alert with an option - 'taken' or the reason it said no (e.g. |
| `rules/depth.json` | 2026-12-18 | 3.86 the order book - all of Dhan's depth (live/book.py). |
| `rules/dhan_chain.json` | 2026-12-18 | 3.87 Dhan option chains for the options only Dhan streams (live/dhanchain.py). |
| `rules/dhan_extra.json` | 2026-12-18 | 3.89 the rest of Dhan's Data APIs (Mandeep, 18 Dec 2026: 'dhan se jo bhi data mil sakta hai sab bana liya ya nahi agar nahi toh vo bhi banalo'). |
| `rules/dhan_feed.json` | 2026-12-18 | 3.83 Dhan options feed, in shadow (live/dhanfeed.py). |
| `rules/disha.json` | 2026-11-30 | 3.16 Disha (direction) forecaster, lab/disha.py: at each checkpoint (minutes after the open) the chance that the index ends the session (the Lab's last bar, 14:45) above where it is now. |
| `rules/doors.json` | 2026-12-13 | 3.60 opening doors (live/doors.py, gun; Mandeep, 13 Dec 2026: 'Banao', reel 14 of claude/reels_1213.md). |
| `rules/effort.json` | 2026-12-13 | 3.60 effort vs result at a level (live/effort.py, gun; Mandeep, 13 Dec 2026: 'Banao', reels 19 and 20 of claude/reels_1213.md). |
| `rules/event_sources.json` | 2026-11-04 | Event engine (bullets). Official feeds read every poll_market_s seconds in market hours (poll_other_s otherwise); every item is saved with the day's data and matched to F&O symbols by name. |
| `rules/events.json` | - | Scheduled high-volatility days (Union Budget, RBI policy decisions, election results). |
| `rules/excursion.json` | 2026-12-03 | 3.26 excursion book (live/excursion.py, gun): every closed paper trade's best sellable price (best bid) between entry and exit from the day's recorded minute prices, in rupees after its costs. |
| `rules/exit_shadow.json` | 2026-12-11 | 3.59 exit shadow (live/exitshadow.py, gun; Mandeep, 12 Dec 2026, 03:35: 'Pending wala complete karo'). |
| `rules/extremes.json` | 2026-11-30 | 3.14 the 11:00 check (bullets for lab/extremes.py). |
| `rules/feeds.json` | 2026-11-11 | 2.52 (Mandeep, 10 Nov 2026: 'let's do it' - Kite with Upstox and Dhan): the live price feeds. |
| `rules/focus_shadow.json` | 2026-11-04 | Shadow Focus (bullets, 2.37). Other ways of choosing Focus, run next to the current Focus on every alert and recorded only: they never change what you see, Telegram, the paper account or anything else (champion vs challenger). |
| `rules/footprint.json` | 2026-11-30 | 3.12 footprint chart (live/footprint.py; Mandeep 28 Nov, LuxAlgo screenshot: 'like this'; 29 Nov: 'fortune chart ke pehle or main chart ke baad banao chart page par'). |
| `rules/fortune.json` | 2026-11-04 | Fortune chart (bullets). For the timeframe you pick, the app replays this symbol's own history: every past candle is cut at the same point as the candle forming now (e.g. |
| `rules/funnel.json` | 2026-12-11 | 3.56 technical funnel (Mandeep, 11 Dec 2026: "alerts ko better karna chahiye ek professional trader ki tarah ... |
| `rules/fusion.json` | - | - |
| `rules/grade.json` | - | 3.05 honest grade of every alert type (Mandeep, 24 Nov 2026: 'okay sab karo' on: grade by median and win %, a single trade's effect capped, and with the trailing exit, not the 60-minute hold). |
| `rules/greek_check.json` | 2026-12-13 | 3.63 Greek check before an option buy (live/greekcheck.py; Mandeep, 13 Dec 2026: 'apne abhi ke last results ke suggestions banao'; claude/reels_1213_batch4.md). |
| `rules/health.json` | 2026-11-04 | Health monitor (bullets). It watches that the app is really collecting data during market hours and tells you on Telegram (and on the System page) when something stops: the Mac slept or the app froze (gap_alert_s), the live scanner isn't ... |
| `rules/heavyweights.json` | - | Index heavyweights for the hw_open / hw_day facts (lab/factory.py hw_series, same code live and in the Lab). |
| `rules/history_window.json` | 2026-12-11 | 3.57 (Mandeep, 11 Dec 2026, 17:18: "haan sahi kardo", to cutting what 3.47 missed): research and analysis read history only from research_from, the first live recorded day. |
| `rules/index_members.json` | - | 3.11 (Mandeep, 28 Nov 2026: 'index ka volume nahi milta toh kyu na index me stocks hain unke volume se hum index ka volume banaye'). |
| `rules/indication.json` | 2026-11-04 | India market indication (bullets, 2.40, Mandeep): one word for where the Indian market is headed (Gap up / Gap down / Positive / Negative / Neutral) and one or two short lines, on the Live page's market strip. |
| `rules/inplay.json` | 2026-12-03 | 3.27 In play today (live/inplay.py, gun): at 'at' (IST) the F&O stocks ranked by how far they have moved today, their volume pace and their last 5 minutes (each as a rank among all F&O stocks, added); top_n kept as today's list, saved to ... |
| `rules/lab_universe.json` | 2026-11-11 | 2.50 (Mandeep, 10 Nov 2026: 'check the strategies on all the stocks and indices'): which symbols the Strategy Lab tests strategy-file rules on. |
| `rules/level_book.json` | 2026-11-11 | - |
| `rules/lines.json` | 2026-11-11 | 2.54 smart chart lines (Mandeep, 11 Nov 2026: 'make some smart system that can draw lines on the chart by itself analysing each and everything that matters'). |
| `rules/lots.json` | - | Index option lot sizes. The Lab uses the lot valid today for every past day (it answers 'what would this trade cost today'). |
| `rules/margin.json` | - | Estimated margin for sold options (bullets, dated: add a new entry with its start date when the exchange or your broker changes margins; old dates keep their old values). |
| `rules/market_calendar.json` | 2026-11-10 | 2.48: when NSE F&O trades (bullets, dated). |
| `rules/market_hours.json` | 2026-11-04 | Market hours (bullets, dated, 2.38): when each market on the Live page trades, in its own time zone, so a card can say Open / Closed / Lunch break and a price that stopped moving is not mistaken for a live one. |
| `rules/market_limits.json` | 2026-12-21 | Stockway market-data budgets. The Upstox windows are one second, one minute and thirty minutes. |
| `rules/mass.json` | 2026-11-11 | 2.60 mass search (Mandeep, 11 Nov 2026: '1000 magzine ... |
| `rules/mindgame.json` | 2026-11-12 | MindGame bullets (2.70). Each bullet is a buyer / seller behaviour from a course or transcript, written as ACTIVITY (Mandeep, 12 Nov 2026: 'points, level ke number nahi, activity kya ho rahi hai ye dekhna hai'). |
| `rules/mover_shadow.json` | 2026-12-18 | 3.80 mover-timing shadow (live/mover_shadow.py, gun; the two 'list the day's movers earlier' ideas the recorded-day research cleared - data/archive/fable_p2/q12_v2.json). |
| `rules/multiverse.json` | 2026-11-11 | 2.58 Multiverse (Mandeep, 11 Nov 2026: 'saari possibilities simultaneously test karke best path ... |
| `rules/names.json` | - | 4.01 The words by which a headline is about an F&O company (live/notify.py symbol_words). |
| `rules/nazar.json` | - | - |
| `rules/newsreact.json` | 2024-09-01 | - |
| `rules/next_expiry.json` | 2026-12-30 | 4.04 (Mandeep, 30 Dec 2026, 01:18: 'okay go ahead'): towards a stock's monthly expiry its options get dear to trade (at-the-money, expiry 29 Dec 2026: 185 of 219 stocks under a 2% spread 32 days before, 102 at 7 days, 54 at 5, 10 at 1, ... |
| `rules/night_jobs.json` | 2026-12-25 | 3.98 (Mandeep, 25 Dec 2026: 'ab replay ka kya status hai'): which evening jobs run at normal Mac speed. |
| `rules/open_facts.json` | 2026-11-04 | 3.63 opening facts (live/openfacts.py; Mandeep, 13 Dec 2026: 'apne abhi ke last results ke suggestions banao'; claude/reels_1213.md third batch). |
| `rules/opengap.json` | 2026-12-03 | 3.28 opening gap estimate (live/opengap.py, gun). |
| `rules/opening_drive.json` | - | 3.25 Opening drive (gap and go), a read in the Market read card and a strategy file for the Lab (rules/strategy_files/opening_drive.json). |
| `rules/opening_volume.json` | 2026-12-28 | 3.99 V · Opening Volume, a paper account of its own (live/openvol.py). |
| `rules/option_budget.json` | 2026-12-19 | 3.90 (18 Dec 2026, the System page: "Upstox options streamed within the budget: 1,940 of 1,900"): live/engine.py _recenter widened the top stocks' strike windows up to option_budget counting only the windows, then added the options that ... |
| `rules/paper_books.json` | 2026-11-11 | 2.49: extra paper accounts next to your main one (Mandeep, 10 Nov 2026, points 14 and 15). |
| `rules/paper_exit.json` | 2026-11-26 | 3.09 the base exit of every paper trade (Mandeep, 25 Nov 2026: 'stoploss capital percentage nahi scalping ke hisab se chart, price, or baaki jo bhi valuable factors hain uske hisab se banao. |
| `rules/pattern_learn.json` | 2026-11-23 | Pattern learning (lab/pattern_learn.py, 2.93). |
| `rules/pro.json` | 2026-11-25 | Stockway Pro v1 (3.01, Mandeep 24 Nov 2026: option buying only; every input votes together, no separate Ghanshyam / pattern boxes; strong checks; after the close, which check really lined up and worked). |
| `rules/pro_v2.json` | 2026-11-25 | 3.08 Stockway Pro v2 (Mandeep, 25 Nov 2026: 'okay apne suggestions ke saath V2 banao pura ek sath complete'). |
| `rules/pro_votes.json` | 2026-11-25 | 3.08 Vote Lab (Mandeep, 25 Nov 2026: the transcripts' best use, everything together). |
| `rules/proof.json` | 2026-12-28 | 4.00 Proof (lab/proof.py). Mandeep, 27 Dec 2026, 23:03: 'Chahe set-up kam hon but proven bane har din se hisab se, sectors ke hisab se, index ke hisab se, news ke hisab se or Stocks ke hisab se', on the live recorded days only (no 5-year ... |
| `rules/quotes.json` | 2026-12-17 | 3.76 quote freshness (live/state.py MarketState._quote_age; Mandeep, 16 Dec 2026: AUBANK 960 CE kept its 09:01 bid / ask 21.05 / 21.20 all day while it traded at 16.50, and two accounts bought it at 21.20). |
| `rules/radar_indices.json` | 2026-11-11 | Daily Radar indices (radar/indices.py, 2.67). |
| `rules/range_sell.json` | 2026-11-11 | 2.55 range-day sell playbook (Mandeep, 11 Nov 2026: sell only in sideways markets and risk-controlled; 'i think it's not hedging'; then 'yes go for it'). |
| `rules/real_quantity.json` | 2026-12-30 | 4.05 (Mandeep, 30 Dec 2026, 02:57: 'banao'): the second result of every paper trade, at the quantity that was really there (live/fillcheck.py). |
| `rules/regime.json` | 2026-12-13 | 3.61 market regime by clustering (live/regime.py, gun, own k-means; Mandeep, 13 Dec 2026: 'Okay go', the K-means pick of claude/reels_1213.md). |
| `rules/replay_lab.json` | 2026-12-14 | 3.69 Replay Lab (lab/replaylab.py; Mandeep, 13 Dec 2026: 'live day replay ho ... |
| `rules/router.json` | 2026-11-30 | 3.16 Day Router (live/router.py, tested by lab/router_lab.py): Mandeep, 29 Nov 2026: 'ek aisa app jisme smartly engines ... |
| `rules/rubboff.json` | - | - |
| `rules/seller.json` | 2026-11-30 | 3.15 seller engine (bullets for live/seller.py). |
| `rules/session_tape.json` | 2026-12-21 | Local shadow recording of received market updates, scanner boundaries and separate paper evidence. |
| `rules/situation.json` | 2026-11-13 | Market situation picker (lab/situation.py, 2.73). |
| `rules/speed.json` | 2026-11-30 | 3.13 speed guard (live/speedguard.py). Mandeep (29 Nov 2026): 'kahi bhi kuch slow na chale live mein. |
| `rules/stacks.json` | 2026-12-14 | 3.70 written stacks (live/stacks.py grammar; Mandeep, 13 Dec 2026, 15:10: 'kya better new idea ban sakte hai overall replay mein test karne ke liye'). |
| `rules/stocks.json` | - | Named stock lists. liquid: order used to rank stocks when volume history is missing; lab_first: the stocks the history downloads take first; banks: bank stocks (a fact for the conviction model). |
| `rules/strict.json` | - | Strict track (2.77, live/strict.py): the pass test copied from Tanu (ADR-0005). |
| `rules/strikes.json` | 2026-11-11 | 2.57 strike choice for option-buying rules (Mandeep, 11 Nov 2026: 'go ahead' on choosing strikes by premium; the Lab could only buy at the money). |
| `rules/swing.json` | 2026-12-31 | 4.07 Swing. Mandeep, 30 Dec 2026, 16:15: 'for equity and cash it will only give the analysis ... |
| `rules/tape_cloud.json` | 2026-12-23 | 3.96 (Mandeep, 23 Dec 2026: 'mac will record and after market close the test will be run ... |
| `rules/temperature.json` | - | - |
| `rules/tf_facts.json` | 2026-11-10 | 2.47: which indicators run on which timeframe for the Lab and live facts (lab/tfacts.py). |
| `rules/tick_replay.json` | 2026-12-22 | 3.96 (Mandeep, 23 Dec 2026: 'dekho pehli priority humari replay ko match karna hai'): each evening the day's recorded ticks go through the whole app again (lab/tickreplay.py) and the result is compared with what the app did live. |
| `rules/trend_exit.json` | 2026-12-21 | Paired paper exit test on recorded option buys, by account and underlying type. |
| `rules/vault.json` | 2026-11-04 | Data vault (bullets): what the app records besides the minute-by-minute prices of every streamed instrument. |
| `rules/yardstick.json` | 2026-12-13 | 3.64 one yardstick for 'what works' (live/yardstick.py; Mandeep, 13 Dec 2026: 'Sab karo', claude/fit_audit_1213.md item 2). |
| `rules/zones.json` | 2026-12-03 | 3.29 zones (live/zones.py, gun). ib_end: the first-hour range is 09:15 to this time; after it, a price inside the range is the no-trade zone. |
| `rules/strategy_files/` | - | a folder of 4 files |
<!-- END generated:rules -->

## Appendix C. Every web route (generated)

<!-- BEGIN generated:routes -->
207 routes.

| Method | Path | Handler | Note |
|---|---|---|---|
| GET | `/` | `server.py:index` | index.html with ?v=<version> on the app's own CSS/JS, so every update loads fresh files. |
| GET | `/api/activity` | `live_api.py:activity_view` | 3.34 Activity (live/activity.py): every process with its page, kind (live / shadow / background / nightly), state, progress and numbers. |
| POST | `/api/ai/review` | `live_api.py:ai_review` | Claude's research review of a Time Machine test, the Strategy desk or the Scorecard. |
| GET | `/api/ai/status` | `live_api.py:ai_status` | Which AI is set, whether Claude Code (your Pro plan) is installed on this Mac, and today's use. |
| POST | `/api/ai/test` | `live_api.py:ai_test` | - |
| GET | `/api/analyst` | `server.py:analyst_latest` | - |
| POST | `/api/analyst/run` | `server.py:analyst_run` | - |
| POST | `/api/ask` | `live_api.py:ask_stockway` | Ask Stockway: a question answered from the app's live data by the AI chosen in Live setup. |
| GET | `/api/biggest` | `server.py:biggest` | - |
| GET | `/api/brain` | `live_api.py:brain_view` | - |
| POST | `/api/brain/run` | `live_api.py:brain_run` | - |
| GET | `/api/company/{sym}` | `live_api.py:company` | - |
| GET | `/api/day/{date}` | `server.py:day` | - |
| GET | `/api/dayread` | `live_api.py:dayread_view` | 3.67 Day read (claude/fit_audit_1213.md items 4-5): every reading of how today's day will go, in one place, with each forecaster's record on the recorded days. |
| GET | `/api/daytype` | `server.py:daytype_view` | - |
| POST | `/api/daytype/run` | `server.py:daytype_run` | - |
| GET | `/api/debug/where` | `server.py:debug_where` | 2.97: a short look at every thread of the running app: which code is busy (webapp/sampler.py). |
| GET | `/api/excursion` | `live_api.py:excursion_view` | 3.26 Excursion book (live/excursion.py): each account's share of its closed trades' best sellable price. |
| GET | `/api/factors` | `server.py:factors` | - |
| GET | `/api/factory` | `server.py:factory_view` | - |
| POST | `/api/factory/ebook` | `server.py:factory_ebook_upload` | Upload one ebook (PDF / EPUB / TXT) into data/ebooks. |
| POST | `/api/factory/ebook/read` | `server.py:factory_ebook_read` | - |
| POST | `/api/factory/ideas` | `server.py:factory_ideas` | - |
| POST | `/api/factory/library` | `server.py:factory_library` | Queue the strategy library (famous setups, every exit and setting) for the next research run. |
| POST | `/api/factory/rule/{rid}` | `server.py:factory_rule_live` | - |
| GET | `/api/factory/rules_detail` | `server.py:factory_rules_detail` | 2.49 (Lab page): saved rules by id with their results split by stock / index (factory_sym.json). |
| POST | `/api/factory/run` | `server.py:factory_run` | - |
| GET | `/api/factory/stocks` | `server.py:factory_stocks` | - |
| POST | `/api/factory/stocks/download` | `server.py:factory_stocks_download` | - |
| POST | `/api/factory/stocks/stop` | `server.py:factory_stocks_stop` | - |
| GET | `/api/forecast` | `server.py:forecast` | - |
| GET | `/api/fusion` | `live_api.py:fusion_view` | 3.35 Fusion Lab (lab/fusionlab.py): the latest run (leaderboard, passes, AI record), the AI's ideas, every run. |
| GET | `/api/health` | `live_api.py:health` | Open files and threads: if these keep climbing, something is leaking. |
| GET | `/api/history` | `server.py:history` | - |
| GET | `/api/inplay` | `live_api.py:inplay_view` | 3.27 In play today (live/inplay.py): the 09:20 list, each stock's move now and today's alerts up / down. |
| GET | `/api/insiders` | `live_api.py:insiders_view` | - |
| POST | `/api/insiders/refresh` | `live_api.py:insiders_refresh` | - |
| POST | `/api/jobs` | `server.py:job_start` | - |
| GET | `/api/jobs/current` | `server.py:job_current` | - |
| POST | `/api/jobs/stop` | `server.py:job_stop` | - |
| POST | `/api/kite/logout` | `live_api.py:kite_logout` | - |
| POST | `/api/lab/backtest` | `server.py:lab_backtest_start` | - |
| POST | `/api/lab/demo` | `server.py:lab_demo_start` | - |
| GET | `/api/lab/desk` | `server.py:lab_desk` | - |
| DELETE | `/api/lab/dhan/auto` | `server.py:lab_dhan_auto_off` | - |
| POST | `/api/lab/dhan/auto` | `server.py:lab_dhan_auto_on` | Turn on TOTP automatic login: checks the PIN + key with Dhan first, then keeps them in the macOS Keychain. |
| POST | `/api/lab/dhan/renew` | `server.py:lab_dhan_renew` | Renew now (to check that auto-renew works with this token). |
| POST | `/api/lab/dhan/test` | `server.py:lab_dhan_test` | - |
| POST | `/api/lab/dhan/totp-check` | `server.py:lab_dhan_totp_check` | 3.51: the 6-digit code the app makes from a TOTP key right now, to compare with the Authenticator app (Mandeep, 11 Dec 2026: "Invalid TOTP" with the key typed ... |
| POST | `/api/lab/download` | `server.py:lab_download_start` | - |
| GET | `/api/lab/edge` | `server.py:lab_edge` | - |
| GET | `/api/lab/eod` | `server.py:lab_eod_results` | - |
| POST | `/api/lab/eod/download` | `server.py:lab_eod_download` | - |
| POST | `/api/lab/eod/run` | `server.py:lab_eod_run` | - |
| GET | `/api/lab/eod/status` | `server.py:lab_eod_status` | - |
| GET | `/api/lab/expiry` | `server.py:lab_expiry` | - |
| GET | `/api/lab/idxflow` | `server.py:idxflow_view` | - |
| GET | `/api/lab/mass` | `server.py:mass_view` | - |
| POST | `/api/lab/mass/run` | `server.py:mass_run` | - |
| GET | `/api/lab/patlearn` | `server.py:lab_patlearn` | Which candle patterns pay, in which situation: years of history, the live test bench, the learning curve and the forward check of the live quality scores ... |
| POST | `/api/lab/patlearn/run` | `server.py:lab_patlearn_run` | Run the pattern learner now (its own low-priority process; about a minute). |
| GET | `/api/lab/results` | `server.py:lab_results` | - |
| GET | `/api/lab/rider` | `server.py:lab_rider` | Trend Rider's Lab test: the year of stock and index days (3.47: the 5-year run is cut). |
| POST | `/api/lab/rider/run` | `server.py:lab_rider_run` | Run the Trend Rider test now on the year of data (its own low-priority process; minutes). |
| GET | `/api/lab/scenario` | `server.py:lab_scenario` | Days like today: refreshed automatically when a newer end-of-day file or a new 10-year test exists. |
| POST | `/api/lab/scenario/run` | `server.py:lab_scenario_run` | - |
| GET | `/api/lab/situation` | `server.py:lab_situation` | Which live Strategy Lab rule fits which market situation: the holdout proof (every signal vs the picked ones), each rule's best / worst situations, and today's ... |
| POST | `/api/lab/situation/learn` | `server.py:lab_situation_learn` | Learn the picker now (its own low-priority process; about a minute on the Lab's bar table). |
| GET | `/api/lab/status` | `server.py:lab_status` | - |
| POST | `/api/lab/upstox/test` | `server.py:lab_upstox_test` | - |
| POST | `/api/lines/rebuild` | `server.py:lines_rebuild` | Rebuild your own line book from the Mac's 1-minute history (background, one at a time). |
| GET | `/api/lines/status` | `server.py:lines_status` | 2.54 smart chart lines: which line book is in use and the live record (all symbols). |
| GET | `/api/live/accounts` | `live_api.py:live_accounts` | 2.31 capital test: virtual paper accounts at your capital plus the levels in rules/capital.json, one per way of trading (only buying, buying + selling, only ... |
| GET | `/api/live/alerts` | `live_api.py:live_alerts` | view (2.29, the Alerts page): act = act-now alerts; focus = Focus plus the other important ones (severity 2+, not demoted); all = everything. |
| POST | `/api/live/alerts/{alert_id}/explain` | `live_api.py:live_explain` | - |
| POST | `/api/live/alerts/{alert_id}/paper` | `live_api.py:live_paper_from_alert` | Paper trade from an alert. The risk gate is re-checked now: hard rules (time window, day loss limit, ban, duplicate) always refuse; other BLOCK reasons need an ... |
| POST | `/api/live/alerts/{alert_id}/timemachine` | `live_api.py:live_timemachine_alert` | Replay an alert's plan (entry now, its stop and target) 10,000 times and on the real past. |
| GET | `/api/live/board` | `live_api.py:live_board` | Strategy board (2.30): every strategy paper-tested on the test bench, ranked for today's day type and your capital. |
| GET | `/api/live/board/trades` | `live_api.py:live_board_trades` | 2.38: one Strategy board row's test trades with their date and time, lots, quantity and money used. |
| GET | `/api/live/briefs` | `live_api.py:live_briefs` | - |
| POST | `/api/live/briefs/{kind}` | `live_api.py:live_make_brief` | - |
| GET | `/api/live/calendar` | `live_api.py:live_calendar` | Every day of a month green / red: the net after charges of every paper account, trades, won, the Nifty's day. |
| GET | `/api/live/candles/{sym}` | `live_api.py:live_candles` | Main chart bars (2.29): long history per timeframe; `before` (epoch seconds) loads older bars for scroll-back. |
| GET | `/api/live/candles_now/{sym}` | `live_api.py:live_candles_now` | 2.31: the latest closed candle's patterns on every timeframe for a symbol, and how each forming candle looks so far (information only: a candle is a pattern ... |
| GET | `/api/live/capital` | `live_api.py:live_capital` | Read an amount ("40k", "1.5 lakh", "2,00,000") and show the account rules that fit it. |
| POST | `/api/live/capital` | `live_api.py:live_capital_set` | Set the one capital the whole app uses (paper account, risk check, Strategy Lab, Strategy board) and, unless told not to, the account rules of its tier ... |
| GET | `/api/live/chart/{sym}` | `live_api.py:live_chart` | - |
| POST | `/api/live/chart/{sym}/ai` | `live_api.py:live_chart_ai` | - |
| GET | `/api/live/closes` | `live_api.py:closes_view` | 3.62 closing prices (live/closes.py): each day's close after the closing auction / the official close against the app's old close (the last trade before 15:30). |
| GET | `/api/live/coach` | `live_api.py:live_coach` | Prop-firm challenge status and your trading patterns, from the paper account's trades. |
| POST | `/api/live/coach/challenge` | `live_api.py:live_coach_start` | Start a new challenge today (earlier trades no longer count). |
| GET | `/api/live/context` | `live_api.py:live_context` | - |
| POST | `/api/live/context/refresh` | `live_api.py:live_context_refresh` | - |
| GET | `/api/live/credibility` | `live_api.py:live_credibility` | 2.50 (#11): does a higher score / conviction / Focus really mean better alerts, and which facts make a test-bench trade better (with vs against, both halves of ... |
| GET | `/api/live/day/{day}` | `live_api.py:live_day` | One day: the market, every trade of every account with its segment and why it made or lost money, what was missed, the lessons and the AI reviews. |
| POST | `/api/live/day/{day}/review` | `live_api.py:live_day_review` | Write the AI day review now (one at a time; a deep-tier AI message, a minute or more). |
| GET | `/api/live/eval/{sym}` | `live_api.py:live_eval` | 2.61 engine evaluation: the symbol's alerts of the last `minutes` with the multiverse's verdict on each (signals like it: how they did on the recorded days, ... |
| GET | `/api/live/events` | `live_api.py:live_events` | 2.35: official feeds (RBI, SEBI, Government, NSE, BSE) and the event risk right now (NIFTY or a symbol). |
| GET | `/api/live/export.xlsx` | `live_api.py:live_export` | 2.49: everything the app tests in one Excel file (alert check, daily validation, test bench, exit styles, Strategy Lab, paper accounts). |
| GET | `/api/live/feeds` | `live_api.py:live_feeds` | 2.52: the main feed, the Kite backup, failover and the cross-check. |
| POST | `/api/live/feeds/dhan_main` | `live_api.py:live_dhan_main` | 3.88.2: your switch - Dhan the main live feed, or Upstox only (Dhan compared only). |
| GET | `/api/live/focus_shadow` | `live_api.py:live_focus_shadow` | 2.37 shadow Focus: the current Focus vs the challenger versions (rules/focus_shadow.json) on the same alerts: picks, how much is one alert type, and the test ... |
| GET | `/api/live/footprint/{sym}` | `live_api.py:live_footprint` | 3.12 footprint chart: buyers and sellers at each price inside every candle (live/footprint.py). |
| GET | `/api/live/fortune/{sym}` | `live_api.py:live_fortune` | 2.36 Fortune chart: ranges for the forming candle and the next few of a timeframe, from the symbol's own history (every past candle cut at the same point and ... |
| GET | `/api/live/ghanshyam` | `live_api.py:live_ghanshyam` | 2.69: the Ghanshyam section: his strategies' records (Lab, test bench, paper account) and their signals on Nifty and Bank Nifty. |
| POST | `/api/live/ghanshyam/install` | `live_api.py:live_ghanshyam_install` | 2.69: load the repo's Ghanshyam strategy file into the Strategy Lab (same check as an upload). |
| GET | `/api/live/grades` | `live_api.py:live_grades` | 3.05: honest grade of every alert type (live/grade.py, on trial): median rupees a trade, win %, capped average, the main exit and the trailing exit, from the ... |
| GET | `/api/live/info` | `live_api.py:live_info` | - |
| GET | `/api/live/lens/{sym}` | `live_api.py:live_lens` | Options lens for one symbol: straddle, call vs put premium, IV, PCR, PE-CE OI change, OI by strike. |
| GET | `/api/live/lens_market` | `live_api.py:live_lens_market` | Market lens: breadth through the day, futures buildup heatmap, IV grid, sectors, contributors, FII / DII. |
| POST | `/api/live/logout` | `live_api.py:upstox_logout` | - |
| GET | `/api/live/logs` | `live_api.py:live_logs` | - |
| GET | `/api/live/market_read/{sym}` | `live_api.py:live_market_read` | 3.23 Market read (live/marketread.py): every direction read for this symbol side by side, with its record. |
| GET | `/api/live/markets` | `live_api.py:live_markets` | World markets for the Live page (US, Asia, Europe, money and commodities), with day range and 52-week range. |
| GET | `/api/live/mind/{sym}` | `live_api.py:live_mind` | 2.70 MindGame (on trial): the buyer / seller scene on 1m / 3m / 5m, the bigger timeframes' scenes (from the timeframe charts), and one short combined message: ... |
| GET | `/api/live/mind_record` | `live_api.py:live_mind_record` | Every MindGame bullet with its record (graded right / wrong / flat), per timeframe; none sends an alert. |
| GET | `/api/live/mtf/{sym}` | `live_api.py:live_mtf` | All timeframes of one symbol: candles, markings, higher-timeframe levels, confluence and the trend strip. |
| GET | `/api/live/mtf/{sym}/overlay` | `live_api.py:live_mtf_overlay` | Where a strategy would have fired on the last `days` sessions (apply on the chart; remove = just stop drawing). |
| GET | `/api/live/mtf/{sym}/overlays` | `live_api.py:live_mtf_overlays` | - |
| GET | `/api/live/newsradar` | `live_api.py:live_newsradar` | 2.64: the fast AI's read of every headline, graded 30 minutes later against the keyword tone (shadow). |
| GET | `/api/live/paper` | `live_api.py:live_paper` | - |
| GET | `/api/live/paper/books` | `live_api.py:live_paper_books` | 2.49: the extra paper accounts and how each compares with the main account on the same days. |
| POST | `/api/live/paper/books/{bid}` | `live_api.py:live_paper_book_set` | 2.49: set an extra paper account's capital (Mandeep: "capital can be set manual"). |
| POST | `/api/live/paper/books/{bid}/close_all` | `live_api.py:live_book_close_all` | 2.69 (Mandeep: "har section mein exit all"): close every open trade of one extra paper account. |
| POST | `/api/live/paper/books/{bid}/keep` | `live_api.py:live_paper_book_keep` | 3.05: turn an account the scorecard switched off back on (never switched off by it again). |
| POST | `/api/live/paper/books/{bid}/{trade_id}/close` | `live_api.py:live_book_close` | 2.69: close one open trade of an extra paper account at the live price. |
| GET | `/api/live/paper/buyer-review` | `live_api.py:buyer_review` | - |
| POST | `/api/live/paper/close_all` | `live_api.py:live_paper_close_all` | - |
| GET | `/api/live/paper/exit_shadow` | `live_api.py:exit_shadow_view` | 3.59 exit shadow (live/exitshadow.py): the five accounts' closed trades with half booked by their own exit and half trailed like the main account (and all ... |
| GET | `/api/live/paper/mini` | `live_api.py:live_paper_mini` | For the side bar: today's net (booked + open) and the demo account. |
| POST | `/api/live/paper/open` | `live_api.py:live_paper_open` | Paper Buy (direction 1) / Sell (-1) one option by instrument key; or {sym, side: buy/sell} for the chart's at-the-money buttons. |
| POST | `/api/live/paper/settings` | `live_api.py:live_paper_settings` | Paper switches from the Paper page (aggressive mode). |
| GET | `/api/live/paper/total` | `live_api.py:live_paper_total` | 2.69 (Mandeep: "sabhi trades ka mila ke bhi dikhao"): every paper account added up: booked, open, today. |
| POST | `/api/live/paper/{trade_id}/close` | `live_api.py:live_paper_close` | - |
| GET | `/api/live/pro` | `live_api.py:live_pro` | 3.01 Stockway Pro v1: one segment's strong / watch signals of the day (Trend Rider scored by Pro), its paper account, which checks lined up and worked (graded ... |
| GET | `/api/live/replay/days` | `live_api.py:replay_days` | 2.76: the recorded days a replay can play, newest first. |
| GET | `/api/live/report` | `live_api.py:live_report` | End-of-day report: paper P&L, discipline vs the risk check, alerts and what worked, lessons. |
| GET | `/api/live/rider/{sym}` | `live_api.py:live_rider` | 2.86: Trend Rider's readings for one symbol (live/rider.py): one row per closed 5-minute bar for the chart's sub-charts (time on the chart's IST axis) and the ... |
| GET | `/api/live/scanner` | `live_api.py:live_scanner` | - |
| GET | `/api/live/scorecard` | `live_api.py:live_scorecard` | - |
| GET | `/api/live/snapshot` | `live_api.py:live_snapshot` | - |
| POST | `/api/live/start` | `live_api.py:live_start` | - |
| POST | `/api/live/stop` | `live_api.py:live_stop` | - |
| GET | `/api/live/symbol/{sym}` | `live_api.py:live_symbol` | - |
| GET | `/api/live/trade_chart/{sym}` | `live_api.py:live_trade_chart` | 3.45 (Mandeep, 8 Dec 2026: "when trade is open then the live chart of that option can place above fortune chart in chart page"): every open paper trade on this ... |
| GET | `/api/live/trials` | `live_api.py:live_trials` | Bullets on trial (shadow in live/registry.py): recorded and graded only, never in alerts or paper trades. |
| GET | `/api/live/vault` | `live_api.py:live_vault` | 2.31 data vault: what is being recorded today and on past days, the test bench styles and the mover sweep. |
| GET | `/api/moves` | `live_api.py:moves_view` | 3.31 Moves & news (Phase 2 / 3 of the 5 Dec plan): the expected size of today's index day and its record, the big-move model's honest numbers, how each kind of ... |
| GET | `/api/moves/map/{sym}` | `live_api.py:moves_map` | 3.32 Option buyer's map (live/optmap.py) for one index or stock. |
| GET | `/api/moves/peers/{sym}` | `live_api.py:moves_peers` | - |
| GET | `/api/multiverse` | `server.py:multiverse_view` | - |
| POST | `/api/multiverse/run` | `server.py:multiverse_run` | - |
| GET | `/api/nazar` | `live_api.py:nazar_view` | 3.43 Nazar list (live/nazar.py): the supervised list (indices, sectors, stocks with why) and today's movements. |
| GET | `/api/opengap` | `live_api.py:opengap_view` | 3.28 Opening gap estimate (live/opengap.py): where Nifty opens, in points, from GIFT Nifty's move since Nifty's previous close (or the pre-open from 09:05); ... |
| GET | `/api/packs` | `server.py:packs_view` | - |
| POST | `/api/packs/upload` | `server.py:packs_upload` | - |
| GET | `/api/packs/vocabulary` | `server.py:packs_vocabulary` | - |
| POST | `/api/packs/{pack_id}/on` | `server.py:packs_on` | - |
| GET | `/api/paths` | `server.py:paths_view` | 2.94: worked out again only when the journeys change (a nightly job) or a new day starts; kept across restarts. |
| POST | `/api/paths/run` | `server.py:paths_run` | - |
| GET | `/api/performance` | `server.py:performance` | - |
| GET | `/api/price/{sym}` | `live_api.py:last_price` | Live price, or the last close when the live feed is off (from saved history or Yahoo). |
| GET | `/api/proof` | `live_api.py:proof_view` | 4.00 Proof (lab/proof.py): the written setups, their verdicts, and the first setup's trades by day, sector, index, news and stock. |
| GET | `/api/quality` | `live_api.py:quality_view` | 3.19 Alert quality (live/quality.py): the score by alert type, the shadow check (the alerts Telegram sent vs the ones the quality rule would send, graded by ... |
| GET | `/api/radar/grand` | `server.py:radar_grand` | - |
| GET | `/api/radar/indices` | `server.py:radar_indices` | - |
| GET | `/api/registry` | `server.py:registry_view` | The bullet catalogue (live/registry.py) for the screens. |
| GET | `/api/replay_lab` | `live_api.py:replay_lab_view` | 3.69 Replay Lab (lab/replaylab.py): each recorded day replayed unseen through the whole system, its branches, its pattern and the walk-forward picker. |
| GET | `/api/router` | `server.py:router_view` | - |
| POST | `/api/router/run` | `server.py:router_run` | - |
| POST | `/api/scenarios/refresh` | `live_api.py:scenarios_refresh` | - |
| GET | `/api/scenarios/status` | `live_api.py:scenarios_status` | - |
| GET | `/api/scoreboard` | `live_api.py:scoreboard_view` | 3.21 Trials scoreboard (live/scoreboard.py): every piece on trial, its yardstick and status, and the base. |
| GET | `/api/settings` | `server.py:get_settings` | - |
| POST | `/api/settings` | `server.py:post_settings` | - |
| GET | `/api/status` | `server.py:status` | - |
| GET | `/api/strict` | `live_api.py:strict_view` | 2.77 Strict track: the strict test's latest result (live/strict.py) and the head-to-head since it began: the main account (Explore: every alert it takes), the ... |
| POST | `/api/strict/run` | `live_api.py:strict_run` | 2.77: run the strict test now (it also runs by itself every evening after the close). |
| GET | `/api/swing` | `live_api.py:swing_shares` | 4.07: every share's analysis from the daily candles (lab/swingdata.py): no trades. |
| GET | `/api/swing/account` | `live_api.py:swing_account` | 4.07: the swing paper account (live/swing.py): funnel, trades, rules, test. |
| GET | `/api/swing/brief` | `live_api.py:swing_brief` | 4.07: for every open page: how many swing calls are held and the last buy or sell. |
| GET | `/api/swing/share` | `live_api.py:swing_share` | 4.07: one share's daily candles and what the app knows about the company. |
| GET | `/api/symbols` | `live_api.py:symbols` | Indices and F&O stocks for the symbol pickers (works before the scanner starts). |
| GET | `/api/system` | `server.py:system_view` | - |
| POST | `/api/system/check` | `server.py:system_check` | Live checks against each service (one small call each; no AI call, no Telegram message). |
| POST | `/api/telegram/test` | `server.py:telegram_test` | - |
| GET | `/api/temperature` | `live_api.py:temperature_view` | 3.32 Market temperature (live/temperature.py): red / green side and heat now, with today's readings. |
| POST | `/api/timemachine` | `live_api.py:timemachine_plan` | - |
| POST | `/api/timemachine/scan` | `live_api.py:timemachine_scan` | Find a better stop and target for an entry: a grid of 24 plans, each replayed 4,000 times and on the real past. |
| GET | `/api/timemachine/setup` | `live_api.py:timemachine_setup` | What the Time Machine page needs: symbols with a live price, and today's alerts that carry a plan. |
| POST | `/api/upload/{kind}` | `server.py:upload` | - |
| GET | `/api/version` | `server.py:version_check` | Compare this copy with the latest version on GitHub (checked at most every 15 minutes). |
| GET | `/api/watchlist` | `live_api.py:watchlist_view` | - |
| POST | `/api/watchlist` | `live_api.py:watchlist_change` | - |
| GET | `/api/world` | `live_api.py:world_view` | - |
| POST | `/api/world/refresh` | `live_api.py:world_refresh` | - |
| GET | `/dhan/callback` | `server.py:dhan_callback` | - |
| GET | `/dhan/login` | `server.py:dhan_login` | Log in with Dhan: API key + secret (12 months) -> Dhan's own login page -> back to /dhan/callback. |
| GET | `/kite/callback` | `live_api.py:kite_callback` | - |
| GET | `/kite/login` | `live_api.py:kite_login` | - |
| GET | `/report` | `server.py:full_report` | - |
| GET | `/upstox/callback` | `live_api.py:upstox_callback` | - |
| GET | `/upstox/login` | `live_api.py:upstox_login` | - |
| WEBSOCKET | `/ws/events` | `live_api.py:ws_events` | 2.72 (Mandeep: no delays anywhere): every open page gets new alerts and paper trade changes pushed at once (~0.2 s) instead of waiting for its next refresh ... |
| WEBSOCKET | `/ws/prices` | `live_api.py:ws_prices` | 2.69: the Live page's prices as fast as the chart's (the browser sends {"syms": [...]}; the app sends the prices that changed, ~every 0.2 s). |
| WEBSOCKET | `/ws/quotes` | `live_api.py:ws_quotes` | 2.71: live quotes of any instrument keys (the browser sends {"keys": [...]}: open paper trades' options, the option chain's streamed strikes); the app sends ... |
| WEBSOCKET | `/ws/ticks` | `live_api.py:ws_ticks` | 2.51: an open chart's live stream (live/stream.py). |
<!-- END generated:routes -->
