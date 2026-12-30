# Stockway: rules for anyone (or any AI) changing this code

## 15 Nov 2026: Stockway (this app) is the only app again
Mandeep: "now we don't need any second body like tanu ... now onwards we will only keep original stockway and modify
that only ... you don't need to code again for same features just take from tanu and add in manu".
- The 13 Nov freeze is lifted: live/, lab/, webapp/, radar/ get changes again, under the rules below.
- Tanu (the trial rebuild) is gone (2.78: tanu/ and Start Tanu.command removed). Its useful pieces were COPIED into
  Stockway first: gap fill (2.74), light / dark theme (2.75), replay of a recorded day (2.76, live/replay.py), the
  Strict track (2.77, live/strict.py: strict pass test on the live bench, coin-flip yardstick, Strict alerts and paper
  account, comparison). Its research ledger and measured costs are kept in data/archive/tanu_2026-11 on the Mac.
  Never start a second app again: new ideas go into Stockway as bullets, in shadow first.

## 30 Dec 2026: swing trading next to intraday; daily candles are open for it
Mandeep (16:15): "we are now planing for swing trading also. because only intraday is not matching 15K on 5L per day ... so now we
have to change the only things that are locked ... for equity and cash it will only give the analysis ... ek page par har stock ka
analysis ... is se kuch trade nahi lena abhi. but swing fno ka system banao aur pura funnel analysis se lekar trade tak".
- Intraday stays as it is. Swing (live/swing.py, lab/swingdata.py, rules/swing.json) is its own page, book and test next to it.
- Cash shares: analysis only, no trade, not even on paper, until he says so. Swing F&O: calls on paper, one look a day.
- The lock of 11 Dec is open for one thing: NSE's own **daily** files (one candle a day, delivery, indices, option closes), read only by
  lab/swingdata.py from `swing_from` (rules/history_window.json). Intraday research, the Lab and every other download stay on the
  recorded days.
- The numbers in rules/swing.json "account" stay as they are until the test's looks (40, 80, 120 closed trades). A change is a new account.

## 11 Dec 2026: live recorded days only; the 5-year code is cut; fresh paper accounts
Mandeep: "jo bhi abhi tak trainings or set-ups hai vo ab saare fresh paper account mein test honge. pichli saare trades
clear. just jo learnings hain or jo system hai vo same rahega. saari 5year wala code permanently cut karna hai abhi ke
liye or bas live recorded days, jisme barik se barik information analysis ke liye hogi."
- Research and analysis run on the live recorded days (data/recordings, data/depth, the alerts and the test bench
  recorded from 11 Dec on). Do not add back a 5-year download, Lab, Fusion 5Y or 5-year rules / research (3.47 removed
  them; git history keeps them) unless Mandeep asks. This order overrides "experiments are kept" for the 5-year code.
- The fresh record starts at the first start of 3.47: the old trades are in data/archive/before_3.47 (read a copy of
  it for research, never a live file). Learnings (README notes, rules files, data/lab) and the system stay as they are.
- Report progress against the Rs 15K a day target on the fresh record only.
- 3.57 / 3.58 ("haan sahi kardo", "yes purana sab fix karo"): every research reader, Lab job and download goes through
  lab/histwin.py (rules/history_window.json research_from 2026-11-04). The Strategy Lab's bar table is read through
  `lab_cut()`; a Lab job on fewer than lab_min_days recorded days waits and saves nothing (earlier results and trained
  models stay). A new reader or download of history must use histwin too (self-check recorded_days_only).

- **One exception (Mandeep, 28 Dec 2026, 09:34, "karo"):** NSE's five years of daily candles were used once, outside the app, to
  test the Nazar List's chart score (README 4.02). It is no permission for other research: everything else stays on the
  recorded days, and the app itself downloads nothing before research_from (30 Dec: except swing's daily files, above).

## 3 Dec 2026: option buying is the priority; the edge must come from buying
Mandeep: "bhai ye samajh lo ki humein option buying hi priority par rakhna hai or usi mein edge chahiye. bar bar nahi
bolunga" and "5L pe 15K banana hai roz minimum. kaise banega isi par kaam karna hai". Also (11:21): "don't depend on
me overall. keep making fusions keep checking was the profit came from luck or we got intentionally".
- Research effort goes to option BUYING. The seller engines stay as they are; selling is not the search.
- Target: Rs 15K a day on Rs 5L. Report progress against it with numbers.
- Work without waiting for his input: luck-check every account and alert kind (one copy of each option a day, 1 lot,
  random-entry / sign-flip test with a best-of-N correction), build fusions of what survives, test them on days they
  never saw, and say pass or fail. Ask him only for what the rules reserve to him (changing defaults that work).
- 3 Dec baseline: 22 live days, 1,243 unique trades, gross -1.75L, costs -1.11L, net -2.87L; no account or alert kind
  passed the luck test. Lead: alerts with model_p > 0.5 hit +20% before -20% in 65% of 359 cases (16 days).

## Security (Mandeep, 15 Dec 2026: this folder is also opened by other AI sessions)

- **Never read, print or hardcode secrets.** Secrets (broker API keys and secrets, access tokens, the Dhan client ID,
  PIN and TOTP key, the Telegram bot token and chat ID, AI API keys) live only in the macOS Keychain, service
  `banknifty_radar`, or an env var `RADAR_<NAME>`. Code gets them with `radar.vault.get_secret(name)` (needed) or
  `find_secret(name)` (optional feature); the app's own logins save them with `vault.set_secret`. Never a file,
  a log line, a test fixture with a real value, a page or a chat message. Don't open the Keychain, `keyring` or
  `security` to look at one.
- **Files hold settings only.** `user_settings.json` and `config.yaml` never get a secret (radar/config.py sends the
  secret settings, `vault.CONFIG_KEYS`, to the Keychain); `data/upstox_token.json` / `kite_token.json` keep only the
  date and expiry. `tools/check_secrets.py` says OK / MISSING per name (never a value); `tools/migrate_secrets.py`
  moved the old ones (3.75). A new secret gets a name in `vault.NAMES`, nothing else.
- **Never run the live app, a script in live/ against a broker, anything that places an order, or anything that sends
  a Telegram message.** Tests run offline with an in-memory keyring (tests/conftest.py) and are fine.
- To set a secret, the person types it in Terminal: `keyring set banknifty_radar <name>`. Never ask for it in chat.
- `.claude/settings.local.json` on the Mac denies reading token / secret / .env / .session files and asks before
  every shell command: don't edit or loosen it.

## Rules

- **Never open the app's live SQLite files from the Cowork VM / any other machine, not even read-only** (3 Dec 2026:
  live.db's shared WAL index broke at 13:08 while it was being read from the VM over the shared folder; the app saved
  no alert or paper trade until it was closed and started again, and the copy of the file itself was fine). SQLite's
  WAL index is shared memory and does not work across a VM or network boundary. To read data/live.db, bench.db or a
  day's recording sqlite: `cp` the .db and its -wal (never the -shm) into data/archive/<folder>/ and open the copy, or
  use the app's own API. tools/ scripts take the copy's path.
- **Never place real orders.** No order, modify or cancel calls to Upstox, Dhan or any broker; no algo trading;
  no access to funds, positions or holdings of a real trading account. Broker APIs are used for market data only.
- The app's job: clear entry/exit alerts (what, when, why, stop, target) and automatic **paper** trades at the same time.
- Practice sources (live/practice.py): "sim" and "replay" never touch the real paper book, real-day reviews or the real
  market's models; a replay also sends nothing to Telegram and spends no AI calls. A new practice source is added to
  PRACTICE, not handled one place at a time.

## Don't break what works (Mandeep, 30 Oct 2026)

"System strong aur best banana hai, jo achha chal raha hai use change nahi karte jaana; bahut testing/trials karne hain."

- **Add, don't replace.** A new idea ships next to the current logic, never over it. It starts switched off or in
  shadow mode (computes and records, changes nothing the user sees or trades) until it beats the current version on
  data it never saw. Example: the conviction model stays hidden until trusted (5+ days, holdout AUC 0.60+).
- **Champion vs challenger.** Replace a working rule, filter, exit or model only when the new one is better on the
  same out-of-sample data (Lab holdout or graded live alerts), and say by how much in the commit and README.
- **Results must not move by accident.** Before every release run the full tests and the Lab regression check:
  rescore every saved rule (data/lab/factory.json) on the same bar table (data/lab/factory_bars.parquet) with the
  new code; every train / validation / holdout result must be identical unless the change was meant to alter them.
  (2.17: 594 of 594 identical.)
- **Experiments are kept, not overwritten.** Lab runs, ebook rules, Claude ideas and live paper records accumulate;
  a failed trial is recorded as failed, not deleted.
- Defaults that work (risk check, Focus, the capital set in the app, Strategy Lab promotion bar) change only on Mandeep's
  say-so. No ₹40K anything (Mandeep, 23 Nov 2026: "pure system mein ab 40K jaisa kuch nahi hona chahiye"): size by the
  capital chosen in the app.

## Gun and bullets (Mandeep, 31 Oct 2026)

"Gun aur bullet wala scene": the technical core is the gun; everything that changes or gets tested is a bullet.

- **Gun (stable, tested, rarely touched):** data loading, bar tables, backtest/live engine, risk check, paper trading,
  costs maths, scoring/holdout, alerts, shadow grading, app UI. It knows nothing about any one strategy, style, date or lot size.
- **Bullets (dynamic, added all the time):** strategies, entry/exit styles, indicators, ML models, event / expiry
  calendars, lot sizes, cost rates, stock universe, thresholds. They live in registries or data files (with a valid-from
  date), never as constants buried inside engine code.
- **A bullet can never break the gun.** The gun loads each bullet in isolation: a bad or failing bullet is skipped,
  logged and marked failed, and everything else keeps running. A new bullet starts in shadow mode (off for the user).
- **Adding a bullet must not need an edit to gun code.** If it does, that is a bug in the gun: fix the registry.
- **Facts that change over time (lot size, expiry day, STT, events) are dated data, not code.** Old dates keep their old
  values so past backtests stay identical (Lab regression check: 594/594).
- Every change keeps the stability rules above: add don't replace, shadow first, full tests + tools/lab_regression.py.
- **Every new input gets a gun-vs-bullet split first (Mandeep, 3 Nov 2026):** a book, video, idea or screenshot is
  read and sorted before anything is built: what is gun (shared engine pieces it needs, e.g. a shape detector, a level
  test, a grader) and what is bullet (the setups, patterns, thresholds and claims to test). Say the split to Mandeep,
  build the gun piece once, then add the bullets to registries / the Lab library, on trial (live/registry.py
  "shadow": True, graded in live/trials.py) and tested in the Lab on data they never saw.

## Test after every step (Mandeep, 3 Nov 2026)

"Har step mein jab bhi kuch karo toh har bar ek test karna hai ki ensure nothing is clashing."

- After every change, however small: run the full tests, including **tests/test_no_clash.py** (shared Dhan speed
  limit and daily count, one token keeper, Upstox option budget, order-book sockets, one Lab run per folder, one live
  price feed, every Dhan data call through lab/dhan.py). A new connection, job or data source adds its check to
  live/selfcheck.py, which the System & logins page shows too.
- Open the page you changed in a headless browser (no console errors, no sideways scroll at phone width) before release.
- `docs/SYSTEM.md` explains the whole system to a developer or another AI (Mandeep, 18 Dec 2026). A change to how the
  system works updates its chapters in the same commit; its appendices are regenerated with
  `python3 tools/system_doc.py` (`tests/test_system_doc.py` fails when they are out of date).
- New connections are listed on the System & logins page with what they are used for, their limits and their login.
