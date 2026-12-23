# Stockway handover: everything Claude knew, for the next AI (Codex / ChatGPT) and any developer

Written by Claude on 20 Dec 2026, at the end of its work on Stockway (code at 3.93, commit 29e9a00). Mandeep asked for a
file that brings the next AI's understanding of this project to the same level as Claude's.

**This file holds what is not obvious from the code:**
- the owner
- his standing orders, with dates
- how code reaches his Mac
- what was measured and what was already tried
- the mistakes made so far
- the open problems
- the exact release routine

**Read in this order before you change anything:**
1. `CLAUDE.md`: the owner's rules. They override everything, including this file. If you work from `AGENTS.md`, it
   must say the same: see 3.4.
2. This file.
3. `docs/SYSTEM.md`: how the whole system works, chapter by chapter, plus generated lists of every module, rules file
   and web route.
4. `README.md`: the release history. Read the newest ~15 sections (3.78 → 3.93) at least.

---

## 1. The owner and how to work with him

**Who he is**
- **Mandeep**, Delhi. A solo founder; non-technical; builds with AI coding tools. He reads charts and draws his own
  support / resistance lines, but by his own words he is new to trading.
- **Language:** Hinglish. Answer in Hinglish, short, scannable, action-first, bullets over paragraphs. Lead with what
  to do or what happened.
- **Numbers:** give honest ones with ₹ and dates. Never round a loss into a win, never promise returns. He prefers
  "abhi proof nahi" to a confident guess.
- Never suggest rest, breaks or slowing down.
- In technical threads, technical work only: no marketing or outreach suggestions.
- He sends screenshots of the app. Read them closely: they often show the bug.

**How he decides**
- He wants things done one at a time, in order of importance. Finish and close one item before the next, and start
  the next with his permission (Nov 2026).
- For research he wants you to work **without waiting for him** (3 Dec 2026). Run the tests, luck-check results and
  report pass / fail.
- What stays his decision:
  - changing a default that works: risk check, Focus, capital, Lab promotion bar, the accounts' exits
  - creating or deleting accounts
  - restarting the app during market hours
  - restoring or deleting data
- **Ask when something can't be undone and could go either way.** Otherwise act and report.

**Machines and access**
- **His Mac:** the app runs from `/Users/sonibakshi/Documents/banknifty_radar`, a git checkout of the public repo
  `manmohanbakshi211/stockway`.
- **Commits** are authored as `manmohanbakshi211 <manmohan.bakshi211@gmail.com>` (not his other GitHub account,
  `dukanchiapp`).
- **Brokers:** an Upstox account (Upstox Plus) and a Dhan account with the **Data API Pro** plan (₹999 / month). Both
  are used for **market data only**. Kite (Zerodha) is supported but not set up.
- **AI inside the app:** runs on his Claude plan through the Claude Code CLI (`ai.provider = claude_pro`). If that
  plan ends, the app's AI notes stop. Trading does not depend on AI, so nothing else breaks. Point `ai.provider` at
  another provider or leave it off.

---

## 2. Standing orders, with dates (newest wins where they conflict)

| Date | Order (his words where useful) | What it means in code |
|---|---|---|
| Oct 2026 → always | **Never real trades.** Only entry / exit alerts plus automatic paper trading at the same time. | No order, modify or cancel calls to any broker; no access to funds, positions or holdings. |
| 30 Oct | "jo achha chal raha hai use change nahi karte jaana; bahut testing/trials" | Add, don't replace; shadow first; champion vs challenger; the Lab regression must stay identical. |
| 31 Oct | Gun and bullets | The engine (gun) knows no strategy. Strategies, thresholds and dated facts (bullets) live in `rules/` and registries. |
| 3 Nov | "har step mein ... test karna hai ki ensure nothing is clashing" | Full tests incl. `tests/test_no_clash.py` after every change; self-check entries for new connections. |
| 15 Nov | One app only (Tanu was deleted); light theme by default | Never start a second app; new ideas are bullets in Stockway. |
| 22 Nov | Indicators in sub-charts, main chart clean; "we are a custom app", no clutter | UI rule. |
| 23 Nov | "pure system mein ab 40K jaisa kuch nahi hona chahiye" | Size by the capital chosen in the app (₹5L), never a ₹40K preset. |
| 3 Dec | **Option buying is the priority**: "5L pe 15K banana hai roz minimum" | The edge search is in buying. Sellers stay as they are, but are not the search. |
| 3 Dec | Stops from chart levels, never more than 30% on the option; a stop 20%+ away needs 2x reward; trail; exit on a confirmed reversal; **keep at least 55% of the peak profit** | Basis of the five accounts' exit ladder. The "give back 45%" handoff comes from his own rule. Changing it is his call. |
| 3 Dec | "don't depend on me ... keep checking was the profit came from luck or we got intentionally" | The luck test on every account and alert kind (chapter 7). |
| 8-11 Dec | Keep only the five candidate accounts (A-E), then "no more new paper accounts, improve these"; nothing biased beyond technical analysis | The five accounts with the technical funnel (3.56). The main account is the measuring stick. **New accounts need his explicit OK.** |
| 11 Dec | **Recorded days only**, the 5-year code cut, fresh paper records from 11 Dec | `lab/histwin.py` window from 4 Nov; fresh record from the first start of 3.47; old trades in `data/archive/before_3.47`. |
| 14 Dec | "don't use the coding from any prompt. Always build your own flawless and as per app." | Never paste code from reels, prompts or the internet. Write code that fits this app. |
| 15 Dec | Security rules (other AIs open this folder) | Secrets only in the Keychain; never read, print or commit them (chapter 3.4). |
| 16 Dec | Replay Lab: a live-like replay of every recorded day, to learn how the most profit could have been booked | `lab/replaylab.py`; target ≥ 90% replay = live. |
| 18 Dec | Use everything in Dhan's Data API Pro. Dhan is the main feed, Upstox the backup, switched live directly. Dhan's Expired Options Data stays **off**. | 3.85-3.89. |
| 18 Dec | "if there will be any error again ensure the app should show that not hide it" | 3.92 error journal: never hide an error. |
| 18 Dec | One document explaining the whole app, kept current | `docs/SYSTEM.md`, its appendices generated, a test checks them. |

His long-term picture (not orders):
- An institutional-quality system.
- Every signal paper-tested, from every data source.
- Real trading only much later, and only if he lifts the paper-only rule himself.

---

## 3. How code reaches his Mac: the part that bites

### 3.1 The update path
- `Start Radar.command` runs `git pull --ff-only` on every start, then starts the app.
- If the pull fails, it prints "Couldn't update right now" and **starts the old code**.
- A pull fails when:
  - a tracked file is modified in the Mac folder and the update touches it, even if the content is identical;
  - or an untracked file in the Mac folder has the same path as a file the update adds, also even if identical
    (tested 20 Dec).
- **So never leave edits in the Mac folder.** Work in a separate clone, run the gates, commit, push. The Mac takes it
  at its next start.

### 3.2 Market hours
- **Never restart the app between 09:00 and 15:45 IST unless Mandeep asks.**
- On 18 Dec three restarts during the session (13:16, 13:44, 13:52, for 3.90 / 3.91) cost the recording five minutes:
  13:16-13:19 and 13:45. Those gaps later showed up in GPT's replays.
- Plan releases for after 15:45 or weekends.

### 3.3 Hot changes without a restart
- Most `rules/*.json` readers re-read the file when its mtime changes, so a rules edit takes effect live. This was
  used on 18 Dec to slow Dhan's option chains.
- But it dirties the git checkout and blocks the next update. If you must do it:
  - Restore the exact HEAD bytes before the next start: `git show HEAD:rules/x.json > rules/x.json`.
  - Or commit the same change upstream **and** restore the local file to HEAD first.
- Prefer a proper release.

### 3.4 Security: what protects his accounts
- **Where secrets live:** only in the macOS Keychain (service `banknifty_radar`) or `RADAR_<NAME>` env vars. Names
  are in `radar/vault.py` `NAMES`.
- **How code reaches them:** `vault.get_secret` / `find_secret`. Logins save with `vault.set_secret`.
- **Never:** read, print, log or commit a secret, open the Keychain to look at one, or ask him to paste one in chat.
  To set one he types `keyring set banknifty_radar <name>` in Terminal.
- **`.claude/settings.local.json` on the Mac** blocks Claude Code from reading token / secret / env / session files.
  **It does nothing for Codex.**
  - The `AGENTS.md` found untracked in the Mac folder on 19 Dec is `CLAUDE.md` with "Claude" replaced by "Codex". It
    points at a `.Codex/settings.local.json` that does not exist.
  - Fix your own sandbox / approval settings so you cannot read those files, then correct that line in `AGENTS.md`.
- **Possible leftover secrets.** On 18 Dec, `user_settings.json` on the Mac still had the setting names `ai.api_key`,
  `lab.dhan_api_key`, `lab.dhan_api_secret`; their values were not looked at.
  - If they hold values, they must move to the Keychain: with the app stopped, run
    `.venv/bin/python tools/migrate_secrets.py` (it prints names only).
  - `tools/check_secrets.py` prints OK / MISSING per name.
- **Third-party gateway:** a key reseller (keysgen.shop) was used for one AI session ("Fable"). Treat any such
  gateway as able to read everything sent through it, including this code and data.

### 3.5 State of the Mac folder on 20 Dec (do this first)
The Mac folder is at 29e9a00 (3.93) **plus uncommitted work by ChatGPT/Codex** (18 Dec 12:05 → 19 Dec 09:47):

**Modified files**
- `docs/SYSTEM.md`, `lab/expiry_desk.py`, `lab/live.py`
- `live/ask.py`, `books.py`, `daybook.py`, `dayreport.py`, `engine.py`, `export.py`, `nazar.py`, `openfacts.py`,
  `paper.py`, `selfcheck.py`, `watchlist.py`
- `rules/paper_books.json`, `tests/conftest.py`
- `webapp/live_api.py`, `webapp/static/app.css`, `webapp/static/live.js`

**New files**
- `AGENTS.md`
- `live/buyer_trial.py`, `live/gpt_book.py`, `live/portfolio.py`
- `rules/buyer_trial.json`, `tools/buyer_trial.py`, `webapp/paper_review.py`
- `tests/test_buyer_trial.py`, `tests/test_gpt_book.py`, `tests/test_paper_review.py`, `tests/test_portfolio.py`
- `Stockway-roadmap.pdf`

**What it does**
- Changes account A's exit from 19 Dec (`exit_switch`, "size15": full trail when the first 15-minute range is ≥ 1.25x
  its 3-20-session median).
- Adds account **F · Selected alerts** (`portfolio`, 12 alert routes chosen from 11-18 Dec results).
- Adds account **GPT · Ranked buys** (`ranked_buyer`, `rules/buyer_trial.json`): risk 0.8% a trade, 1.6% open, 2% a
  day; 3 open; 10 a day; 20% premium stop; trail from +10% keeping 55%; 60-minute limit.
- Adds a Paper "view account" review page.

**Checked by Claude on 19 Dec**
- A clean copy of 3.93 plus this work passed 1,380 tests.
- Lab regression: 3,862 of 3,862 identical on Claude's standard data.
- No order call, network call or secret access in the diff.
- GPT's own report of "3,394 / 3,862" and "1 Multiverse test failing" came from running on the Mac's own data /
  environment. It was not reproduced with the 3.93 baseline on the same data; do that before calling it pre-existing
  (chapter 6).

**To keep it (Mandeep's call)**
1. Copy the files into a clean clone at `origin/main`.
2. Run every gate.
3. Commit as 3.94 with a README section, and `python3 tools/system_doc.py` for the new modules.
4. Push.
5. Then clean the Mac folder **before the next start**, in Terminal on the Mac with the app stopped:
   1. Move `Stockway-roadmap.pdf` (and any file you want to keep) out of the folder.
   2. `git fetch`.
   3. Check that the local files equal the pushed ones:
      - `git diff --stat origin/main` shows nothing for the committed paths.
      - For each new file: `git show origin/main:<path> | cmp - <path>`.
   4. `git stash -u && git pull --ff-only`.
   5. Keep the stash until the app runs fine on the new version, then `git stash drop`.

**To drop it:** with his OK, `git stash -u` keeps it recoverable rather than deleting it.

**Two open questions for him**
- Accounts F and GPT were added after his 11 Dec "no more new paper accounts" order. Get his explicit OK.
- A's exit changed in place, against "add, don't replace". The rule was chosen on the same six days it was tested on.
  Label it a forward test.

---

## 4. What was built most recently (3.78 → 3.93) and why

| Version | What | Why |
|---|---|---|
| 3.78-3.80 | Replay fixes (by Fable + Claude); replay accuracy measured | Replay Lab must equal live to be trusted. 3.80: 71 of 120 live trades matched (59%); target ≥ 90%. |
| 3.81 | Decision log: every account's "taken" / reason for every alert (`decisions` table); silent "no" reasons named; replay uses the live day's in-play list | So a replay and the live day can be compared reason by reason. |
| 3.82 | Screens built off the event loop; slow-call watcher | Page latency p95 402 → 277 ms. |
| 3.83-3.84 | Dhan options feed (shadow); Dhan market movers recorded | Use the Dhan plan. |
| 3.85 | **Dhan is the main live feed**, Upstox the backup; FeedRouter arbitration and a price guard | His 18 Dec order. |
| 3.86 | All of Dhan's depth recorded (200-level, 20-level) | Order-book research later. |
| 3.87 | Greeks / IV for Dhan-only options from Dhan's option chain | Options beyond Upstox's budget had no delta. |
| 3.88-3.88.2 | Replay feeds recorded Dhan-only options; feed batching; safe token renewal; "Switch to Upstox only" button; guard by arrival time | Robustness. |
| 3.89 | Closing auction recorder, technical / company records, first quotes | "Use everything in Dhan". |
| 3.90 | Dhan chain 429 back-off; the line book waits for 60 recorded days; Upstox budget counts always-streamed options first (from 19 Dec) | The red lines of 18 Dec. |
| 3.91 | **Dhan's real option-chain limit**: at most 9 chain calls in any 120 s | Measured live: Dhan answers ten chain calls, then refuses the eleventh, at any gap. Its documented "1 per 3 s" is not what it enforces. |
| 3.92 | Error journal (`live/errlog.py`): every error of the day kept with count and times, shown on the System page | "never hide an error". |
| 3.93 | `docs/SYSTEM.md` + `tools/system_doc.py` + `tests/test_system_doc.py` | The whole system documented. |

---

## 5. What has been measured (use these numbers; don't re-derive them without reason)

### 5.1 Fresh record (all accounts, `paper` table)

| Day | Trades | Net (₹) |
|---|---|---|
| 11 Dec | 56 | -14,522 |
| 14 Dec | 35 | +10,541 |
| 15 Dec | 40 | +21,733 |
| 16 Dec | 44 | +47,332 |
| 17 Dec | 46 | -48,881 |
| 18 Dec | 49 | about -9,800 |

**18 Dec by account**

| Account | Net (₹) |
|---|---|
| E (breakout) | +18,044 |
| C (index) | +4,263 |
| A (top technical) | +2,168 |
| B (zones) | +2,168 |
| D (in-play) | -11,062 |
| Main | -25,382 (8 trades, 2 winners) |

Main went past its ₹15,000 daily limit because the limit only blocks **new** trades.

**Day-1 lessons, 11 Dec**
- Accounts traded the choppy first hour: 40 of 50 trades before 10:00.
- Wide spreads cost ₹40K.
- One NIFTY call was 7 lots.
- C's six index calls held to 15:15 would have made about +₹1.68L gross.

### 5.2 The 18 Dec "missed move" (the clearest example of the main leak)
- **The move:** NIFTY opened 25,793, fell to 25,547 at 09:37, then climbed all day to 25,804.
- **The alerts saw it:** up signals at 09:48 (VWAP cross, 25,610), 09:55 (breakout + retest), and 10:47 (three
  signals agree, 25,717); about 60 index up-alerts in all.
- **The trades didn't ride it:**
  - C bought NIFTY 25700 CE at 10:47 for 147.7. The exit ladder's "gain given back" rule sold it one minute later at
    160.1 (+₹1,516). It was 177.6 at 15:25, and its peak was 194.85.
  - 63 index up-alerts were blocked as technical grade C in every account.
  - Main doesn't trade index price-action kinds: its kinds are `beyond_priced, oi_buildup, orb, sharp_move,
    unusual_options, volume_surge, factory`.
- **Conclusion:** the leak is more in **taking and exiting** than in alerting.

### 5.3 Hold vs quick exits (15 recorded days, grade A/B alerts, 2,288 trades, in R on the underlying)

| Exit | Total | Trend days (7) | Range days (8) |
|---|---|---|---|
| Hold / trail ("chand") | +259R | won all 7, +38R a day | -0.9R a day |
| Quick ladder (the five's exit) | +104R | +8R a day | won 5 of 8, +5.8R a day |

- Half / half: +181R, with the smallest worst day.
- No account changes its exit during the day.
- The day-type model is right ~58-65% of the time by 11:15-12:15 and catches 37% / 60% / 73% of trend days by
  10:15 / 11:15 / 12:15.
- Exit shadow, 11 Dec: C under all-trail +₹92,765 vs its own exit -₹19,412; the stock accounts did worse trailing.

### 5.4 Technical funnel (3.56; 19 recorded days, win = +1.5R before -1R in 60 min)
- All alerts won 37-38%.
- Grade A won 43.9% / 44.1% on the first / last days (+0.29R / +0.20R).
- The conviction model at 50%+ won 38.3% / 43.8%.
- Market agreement and the daily trend did not help.

### 5.5 Earlier record (30 Oct - 2 Dec, before the fresh start; 1,696 closed trades)
- **Costs:** gross -₹1.05L, costs ₹1.79L, net -₹2.83L. Costs are the biggest single leak in option buying.
- **Win rate:** win 28.6%, average win ₹3,671, average loss ₹1,704. Breakeven needs 31.7%.
- **Overtrading:** days with more than 100 trades lost ₹3.70L; days with ≤ 100 made +₹86.7K.
- **Time of day:** 11:00-12:00 entries won 15% and lost on 11 of 14 days.
- **Stocks vs index:** stock options -₹2.59L on 1,513 trades; index -₹24.6K on 183.
- **Giveback:** 264 losers had been up ≥ ₹1,000 first; winners kept ~70% of their sellable peak.

**Outside evidence** (see the SEBI studies)
- Option-only buyers lost in ~90% of cases in FY26.
- Trading more is linked with losing more.
- Stops and trailing stops mostly cut risk, not raise returns; they add value only with momentum.

### 5.6 Tested and did NOT help (don't redo without a new reason)
- A tight spread filter alone (0.5% / 0.8%).
- No trading 11:00-12:30.
- Anti-chase (skip trades far from VWAP).
- Breakeven after +10%; half booking at +10%.
- A round-trip cost gate.
- Option selling outside expiry days.
- Buying by time-of-day or VWAP distance on random entries.
- "Rub-off armed → own day-high break".
- Tight peak locks (they kill runners: big option winners pull back more than 15% and keep going).
- Waiting for a 5-minute close before a breakout entry (same result, later price).
- Exiting when a breakout fails its 5-minute close.
- Fusion search on 17 recorded days: 0 combinations passed. Average signal: option +1.89% at 60 min vs spread -3.90%
  and fees -0.74%.

### 5.7 GPT's replays of 11-18 Dec (from its PDFs)
- 19 replay settings were tried on 6 days.
- **After a sign-flip test with the multiple-comparison correction, every adjusted p = 1: no edge established.**
- No setting gave more than 1 day of ≥ ₹15K out of 6.
- The best-looking ones each rest on 1-2 trades (PREMIERENE on 18 Dec = 84.7% of "pause only").
- "Range direction" (+₹21,256) was chosen for a forward test only.

### 5.8 Data and limits measured live
- **Dhan data calls (measured 23 Dec, 3.95):** the fifth call inside one second is refused (8 of 8 refusals); four pass.
  Stockway sends 3.3 a second in all.
- **Dhan option chain:** at most ten calls in a window longer than 76 s, then 429 "805 Too many requests". Stockway
  allows 9 in any 120 s, 14 s apart (3.91). Zero refusals after that.
- **Dhan feed:** 2 of its 5 sockets for the main feed; up to 4,800 instruments each.
- **Dhan vs Upstox:** before 09:15 untraded options disagree (62.6% agreement at 09:01). After the open: 95-100%. The
  guard needs 97% to switch back.
- **Upstox:** ~2,000 options with greeks; the app budget is 1,900. On 18 Dec 1,940 streamed, because always-streamed
  options were counted outside the budget; fixed from 19 Dec.
- **Replay vs live:** 59% of live trades matched (3.80). The decision log (3.81) exists to close that gap. From 3.96 the tick
  replay (`lab/tickreplay.py`) plays the recorded ticks part by part: 96% of the alerts of 22 Dec, 14:06 to 15:46, came again.
- **SQLite:** reading `data/live.db` from a VM broke its WAL index on 3 Dec (the app saved nothing until restarted).
  Always read a copy.

---

## 6. Release routine (every change, however small)

**1. Work in a clone, never in the Mac folder.**
```
git clone https://github.com/manmohanbakshi211/stockway.git && cd stockway
pip install -r requirements.txt   # Python 3.10+; Playwright + Chromium for the page check
```

**2. Full tests** (about 8-9 minutes, offline; `tests/conftest.py` gives an in-memory keyring):
```
python3 -m pytest -q tests
```
- Includes `tests/test_no_clash.py`: one feed owner, one token keeper, Dhan's shared pace, Upstox budget, sockets, one
  Lab run per folder, every Dhan call through `lab/dhan.py`.
- Tests write a few files into `data/` (`open_facts`, `exit_shadow`, `mover_shadow`, `book`, `cas`, ...). Delete the
  untracked ones afterwards; `data/` must stay out of git.

**3. Lab regression.**
- Every saved Strategy Lab rule is rescored with the new code on the same bar table. Every train / validation /
  holdout number must be identical unless the change meant to alter them:
  ```
  python3 tools/lab_regression.py <data_dir>   # needs data/lab/factory.json + factory_bars.parquet (a copy of the Mac's)
  ```
- **Compare against a baseline, not only the stored numbers.** Run it with the last released code and with yours on
  the same data folder; the counts must match. (Claude's runs on its data copy: 3,862 / 3,862 identical at every
  release 3.56-3.93.)

**4. Page check.**
- Start a copy of the app on a spare port with copied data, then open every page you changed in headless Chromium at
  1280 px and 390 px.
- Pass means: no console errors, no failed `/api/` calls, no sideways scroll. Appendix A has a script.

**5. Self-check.**
- A new connection, job or data source adds its check to `live/selfcheck.py` (shown on System & logins).
- Run `/api/system` on the copy: every check `ok`.

**6. Docs.**
- A README section: what changed, why, his words, numbers.
- `VERSION` bumped.
- `docs/SYSTEM.md`: chapters by hand, then `python3 tools/system_doc.py` (`tests/test_system_doc.py` fails if
  forgotten).

**7. Dated changes.**
- Anything that would change past days' results gets `valid_from` = the next session, so replays of earlier days stay
  as traded.

**8. Commit and push.**
- Author `manmohanbakshi211 <manmohan.bakshi211@gmail.com>`.
- Before pushing, scan the added lines for anything that looks like a key or token.
- Push to `main`; the Mac takes it at its next start.

**9. Tell Mandeep** in Hinglish:
- what changed
- the numbers
- whether a restart is needed: after 15:45 only
- what is still unproven

---

## 7. The research standard (how to say "it works")

**Unit:** one copy of each option a day, 1 lot, real fills (buy at the ask, sell at the bid), every charge
(`rules/costs.json`).
- Never add up accounts that took the same trade.
- Never count replay or simulator money as real record.

**Split by whole days.** Build on earlier days, freeze, test on later days the rule never saw. With only ~7 fresh
days, say so: anything is a hypothesis until about 20 unseen days.

**Luck test** (`CLAUDE.md`):
- random entries at the same times and sizes, plus sign-flips of daily paired differences
- a best-of-N correction for how many variants you tried
- remove the biggest winner and the worst day and see what is left

**Report every time:**
- trades, net after costs, green days, ₹15K days, worst day, drawdown
- the share of profit from the top trade
- capture ratio (net / best sellable)

**Before a change ships:** it ships next to the current logic (a shadow account, a shadow branch in the exit shadow,
or record-only). It replaces the current one only when better on the same unseen days, by a stated margin, and with
his OK if it is a working default.

**Reading data**
- Recordings: `data/recordings/upstox_<day>_<part>.parquet` (minutes: ts, key, ltp, vol, oi, iv, bid, ask, tbq, tsq,
  cvd, ntrd; plus bars, metrics, chains, candles, context).
- Live databases: only copies (`cp data/live.db data/live.db-wal data/archive/<folder>/`).
- History: through `lab/histwin.py`.
- The `decisions` table tells you why each account said no to each alert.

---

## 8. Open problems, in the order Claude would take them

1. **The exit / day-type leak** (5.2, 5.3).
   - Test, in shadow, an exit that switches to the trail once the index confirms a trend: new day high / low its way,
     outside the first-hour range, VWAP side. Run it on C first, then the others.
   - The exit shadow already replays "all trail" and "half trail" every night: build on it, don't rebuild.
   - His 3 Dec rule (keep ≥ 55% of the peak, exit on a confirmed reversal) still has to hold.
2. **Grade C blocks on index alerts.**
   - 63 blocked on 18 Dec. Counterfactual them with the same exit and costs on all fresh days, before any change.
   - "Don't loosen a rule only from missed winners": count the losers it blocked too.
3. **Replay fidelity to ≥ 90%** (59% at 3.80). The decision log makes it measurable reason by reason. Without it,
   replay results are not evidence.
4. **Forward-test discipline for A's new exit, F and GPT** (3.5). Don't judge before ~20 fresh days. Write their kill
   / promotion numbers down now.
5. **Smart chart lines.** The weekly rebuild replaced the 1,197-day line book (50,992 touches) with a 9-day one (402)
   on 18 Dec. 3.90 stops that from happening again.
   - Putting the old one back (`data/archive/before_3.58/learnings/lab/level_book.json` → `data/lab/level_book.json`)
     needs **his explicit ask**. An automatic check blocked Claude from doing it unasked.
   - Display only; nothing trades from it.
6. **Housekeeping**
   - The secret names in `user_settings.json` (3.4).
   - Telegram isn't set up.
   - NSE 2027 holidays: the self-check reminds after 24 Dec; add them as dated data.
   - The NSE option transaction charge: 0.03552% since 1 Mar 2026 vs 0.03503% in the app; its own dated release.
7. **His study prompt** for a full profit study: in his Claude project docs (`fable_profit_study_prompt.md`). It
   lists the questions worth answering: missed-move audit, gate audit, exit audit, day-type playbook, luck check.

---

## 9. Mistakes so far, so they are not repeated

**By Claude**
- Hot-edited a tracked rules file on the Mac during the market. It blocked the next update twice on 18 Dec, until the
  file was restored.
- Restarted during the session three times on 18 Dec (5 recorded minutes lost).
- Trusted Dhan's documented chain limit (1 per 3 s) instead of measuring it. 40 refusals and an "805" warning before
  the real limit was found.
- Showed a chain error for 10 minutes only (3.90). He wants errors never hidden (3.92).

**By the line-book rebuild:** it ignored the "wait for 60 recorded days" rule every other Lab job follows (fixed in
3.90).

**By other AI sessions**
- Fable needed several fix-up rounds on replay work.
- ChatGPT/Codex wrote directly into the Mac folder without git, changed account A in place, and added two accounts
  after the "no new accounts" order.
- Its AGENTS.md security line points at a non-existent file.
- It reported test / regression failures but shipped anyway.

**General**
- Six days decide nothing. Every "best setting" so far rests on one or two trades.

---

## Appendix A. Headless page check (Claude's script, not part of the app)

Start a copy of the app on a spare port, with copied data:
```
python3 -m uvicorn webapp.server:app --host 127.0.0.1 --port 8780
```

Then run (needs `pip install playwright && playwright install chromium`):

```python
"""Open every page at 1280 px and 390 px; report console errors, failed /api/ calls, slow calls, sideways scroll."""
import sys, time
from playwright.sync_api import sync_playwright

PORT = sys.argv[1] if len(sys.argv) > 1 else "8780"
PAGES = ("live scanner sym alerts paper connect context moves activity fusion scorecard briefs desk chart world insiders "
         "timemachine ask watchlist lab ghanshyam strict quality scoreboard system dayread replaylab lens board calendar").split()
with sync_playwright() as p:
    b = p.chromium.launch(args=["--no-sandbox"])
    for width in (1280, 390):
        ctx = b.new_context(viewport={"width": width, "height": 900})
        for name in PAGES:
            pg, errs, bad, started = ctx.new_page(), [], [], {}
            pg.on("console", lambda m: errs.append(m.text[:200]) if m.type == "error" else None)
            pg.on("pageerror", lambda e: errs.append("PAGEERROR " + str(e)[:200]))
            pg.on("request", lambda r: started.__setitem__(r.url, time.time()))
            pg.on("response", lambda r: bad.append(f"{r.status} {r.url[-100:]}")
                  if "/api/" in r.url and r.status >= 400 else None)
            pg.goto(f"http://127.0.0.1:{PORT}/#/{name}", wait_until="domcontentloaded")
            pg.wait_for_timeout(7000)
            sideways = pg.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
            flags = [f"{len(errs)} errors"] if errs else []
            flags += [f"bad {bad[:2]}"] if bad else []
            flags += ["sideways"] if sideways else []
            print(width, name, "|", "; ".join(flags) or "ok")
            pg.close()
        ctx.close()
    b.close()
```

## Appendix B. Quick map of where things are decided

| Question | Look at |
|---|---|
| Why didn't account X take alert Y? | `decisions` table (copy of live.db); `live/books.py` `consider`; `live/paper.py` `try_open` / `last_why` |
| What grade did an alert get, and why? | `alert.data.ta` (`live/funnel.py`, `rules/funnel.json`) |
| Why did a trade exit? | `paper.reason`; `live/paper.py` `update`; plan in `lab/exits.py`; the five's ladder settings in `rules/paper_books.json` |
| What would another exit have done? | `data/exit_shadow/upstox_<day>.json` (`live/exitshadow.py`) |
| Which feed carried the price? | System page / `/api/live/feeds` (`live/feeds.py` FeedRouter) |
| What errors happened today? | System page "Errors today", "Problems today" (`live/errlog.py`); `data/logs/app.log` |
| Which rules file controls X? | `docs/SYSTEM.md` Appendix B |
