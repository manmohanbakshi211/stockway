"""Bank Nifty Radar - local web app (FastAPI). Start with:  python app.py"""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import shutil
import threading
import time
import traceback
import uuid
import warnings
from pathlib import Path

# Library deprecation notices (yfinance on newer pandas) flood the Terminal and hide real problems: keep them out.
warnings.filterwarnings("ignore", message=r".*inplace keyword.*")
warnings.filterwarnings("ignore", category=FutureWarning, module=r"yfinance(\..*)?")
warnings.filterwarnings("ignore", category=DeprecationWarning, module=r"yfinance(\..*)?")
import radar  # noqa: E402,F401  (installs the quiet warning printer for every thread)

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from radar import features, model, news, pipeline, report
from radar.dates import ns_col, ns_frame
from radar.config import ROOT, SECRET_KEYS, editable_values, load_config, save_user_settings

STATIC = Path(__file__).resolve().parent / "static"
app = FastAPI(title="Bank Nifty Radar", docs_url=None, redoc_url=None)
from webapp.fastjson import FastJSONRoute         # noqa: E402  3.00: JSON made in the worker thread, not the event loop
app.router.route_class = FastJSONRoute
try:                                    # 2.50 (Mandeep #7, speed): big JSON answers go compressed (the alerts list is
    from starlette.middleware.gzip import GZipMiddleware      # ~2.7 MB plain, a few hundred KB zipped; phone / tunnel)
    app.add_middleware(GZipMiddleware, minimum_size=4096, compresslevel=5)
except Exception:
    pass


# ----------------------------------------------------------------- helpers
def cfg() -> dict:
    return load_config()


def out_dir() -> Path:
    return Path(cfg()["output_dir"])


def rcfg(idx: str | None = None) -> dict:
    """2.67: the radar config for one index (radar/indices.py); no index or the main one = the original radar."""
    c = cfg()
    if not idx:
        return c
    from radar import indices
    e = indices.entry(idx)
    if e is None or not e.get("on"):
        raise HTTPException(404, f"Unknown or switched-off radar index: {idx}")
    return indices.index_cfg(c, e)


def rnice(f: str, c: dict) -> str:
    """Factor names for another index read with its own name ("Bank Nifty vs Nifty" -> "Sensex vs Nifty")."""
    n = report.nice(f)
    ri = c.get("radar_index")
    return n.replace("Bank Nifty", ri["name"]) if ri else n


def clean(o):
    return pipeline._jsonable(o)


def read_json(p: Path, default=None):
    try:
        return json.loads(p.read_text()) if p.exists() else default
    except Exception:
        return default


def _num(v):
    try:
        v = float(v)
        return v if np.isfinite(v) else None
    except Exception:
        return None


def bn_labels(c: dict) -> pd.DataFrame | None:
    f = Path(c["output_dir"]) / "banknifty.parquet"
    if not f.exists():
        return None
    return features.labels({"banknifty": ns_frame(pd.read_parquet(f))}, c)


def outcome(flag, big):
    if big is None or pd.isna(big):
        return "Pending"
    if flag:
        return "Caught" if big else "False alarm"
    return "Missed" if big else "Quiet, as expected"


# ----------------------------------------------------------------- jobs
class _LogWriter(io.TextIOBase):
    def __init__(self, job):
        self.job, self.buf = job, ""

    def write(self, s):
        self.buf += s
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            if line.strip():
                self.job["log"].append(line.rstrip())
        return len(s)


class Jobs:
    def __init__(self):
        self.lock = threading.Lock()
        self.current: dict | None = None

    def busy(self) -> bool:
        return bool(self.current and self.current["status"] == "running")

    def start(self, kind: str, label: str, fn) -> dict:
        with self.lock:
            if self.busy():
                raise HTTPException(409, "Another job is running. Wait for it to finish or stop it.")
            stop = threading.Event()
            job = {"id": uuid.uuid4().hex[:8], "kind": kind, "label": label, "status": "running",
                   "started": dt.datetime.now().isoformat(timespec="seconds"), "finished": None,
                   "log": [], "error": None, "_stop": stop}
            self.current = job

        def run():
            w = _LogWriter(job)
            try:
                with contextlib.redirect_stdout(w):
                    fn(lambda m: print(m), stop.is_set)
                job["status"] = "done"
            except news.Stopped:
                job["status"] = "stopped"
                job["log"].append("Stopped. Anything already downloaded is saved.")
            except Exception as e:
                job["status"] = "failed"
                job["error"] = str(e) or type(e).__name__
                job["log"].append("Error: " + job["error"])
                job["log"].extend(l for l in traceback.format_exc().splitlines()[-6:])
            finally:
                if w.buf.strip():
                    job["log"].append(w.buf.strip())
                job["finished"] = dt.datetime.now().isoformat(timespec="seconds")

        threading.Thread(target=run, daemon=True).start()
        return job

    def stop(self) -> bool:
        j = self.current
        if j and j["status"] == "running":
            j["_stop"].set()
            j["log"].append("Stopping…")
            return True
        return False


JOBS = Jobs()


def start_train(demo: bool, use_news: bool = True, label: str | None = None):
    lab = label or ("Training on demo data" if demo else "Training on 10 years of real data")
    return JOBS.start("train", lab, lambda log, stop: pipeline.train(cfg(), demo=demo, use_news=use_news,
                                                                    log=log, should_stop=stop))


def start_forecast(label="Updating forecast"):
    return JOBS.start("forecast", label, lambda log, stop: pipeline.forecast(cfg(), log=log, should_stop=stop))


def start_indices(mode: str, keys=None, demo: bool = False, label: str | None = None, after_main: str | None = None):
    """2.67: the Daily Radar for every other index, in a low-priority child process. after_main: run the original
    Bank Nifty radar first ('forecast' / 'train'), unchanged, so the scheduler keeps one job at a time."""
    from lab import proc
    names = ", ".join(keys) if keys else "all indices"
    lab = label or (f"Training the radar: {names}" if mode == "train" else f"Updating the forecast: {names}")

    def fn(log, stop):
        if after_main == "forecast":
            pipeline.forecast(cfg(), log=log, should_stop=stop)
        elif after_main == "train":
            pipeline.train(cfg(), demo=demo, use_news=True, log=log, should_stop=stop)
        if stop():
            raise news.Stopped()
        proc.run("radar_indices", ROOT / "data", log=log, should_stop=stop, mode=mode, keys=keys, demo=demo)
    return JOBS.start("forecast" if mode == "forecast" else "train", lab, fn)


def start_news(label="Downloading news"):
    return JOBS.start("news", label, lambda log, stop: pipeline.download_news(cfg(), log=log, should_stop=stop))


# ----------------------------------------------------------------- scheduler
SCHED_FILE = "scheduler_state.json"


_sched = {}


def scheduler_loop():
    while True:
        _sched["tick"] = time.time()
        try:
            c = cfg()
            s = c.get("schedule", {})
            state_f = Path(c["output_dir"]) / SCHED_FILE
            state = read_json(state_f, {}) or {}
            now = dt.datetime.now()
            hh, mm = (int(x) for x in str(s.get("time", "18:30")).split(":"))
            due = now.hour * 60 + now.minute >= hh * 60 + mm
            today = now.date().isoformat()
            has_model = model.load_bundle(c) is not None
            # stock option history: after the close, fetch any newly expired month (only once stocks were downloaded)
            if (now.weekday() < 5 and now.hour >= 17 and state.get("last_stock_hist") != today
                    and any((ROOT / "data" / "history").glob("*/meta.json")) and not STOCK_HIST.running()):
                state["last_stock_hist"] = today
                state_f.write_text(json.dumps(state))
                try:
                    STOCK_HIST.start(months=2, why="nightly")
                except Exception:
                    pass
            # 3.47: the index members' recent 5-minute bars, once per complete session (the 5-year download is cut)
            if time.time() - _sched.get("members", 0) > 120:
                _sched["members"] = time.time()
                try:
                    if MEMBERS.should_auto_start():
                        MEMBERS.start(why="auto")
                except Exception:
                    pass
            try:                                  # Dhan token: renew before it expires (24 h tokens), no PIN / TOTP involved
                from lab import dhan_token
                dhan_token.maybe_renew(log=lambda m: print(f"[dhan] {m}"))
            except Exception:
                pass
            if s.get("enabled") and due and has_model and not JOBS.busy():
                if now.weekday() < 5 and state.get("last_forecast") != today:
                    state["last_forecast"] = today
                    state_f.write_text(json.dumps(state))
                    start_indices("forecast", label="Scheduled daily forecast (all indices)", after_main="forecast")   # 2.67
                elif now.weekday() == 5 and s.get("weekly_retrain") and state.get("last_retrain") != today:
                    state["last_retrain"] = today
                    state_f.write_text(json.dumps(state))
                    demo = bool(model.load_bundle(c).get("demo"))
                    start_indices("train", demo=demo, label="Scheduled weekly retrain (all indices)", after_main="train")
            if has_model and not JOBS.busy() and state.get("last_index_setup") != today and (now.hour >= 17 or now.weekday() >= 5):
                from radar import indices as _ix                     # 2.67: a newly listed index learns once by itself
                new = [e["key"] for e in _ix.others() if not _ix.has_model(c, e)]
                state["last_index_setup"] = today
                state_f.write_text(json.dumps(state))
                if new:
                    start_indices("train", keys=new, demo=bool(model.load_bundle(c).get("demo")),
                                  label=f"First training for {', '.join(new)}")
        except Exception:
            pass
        time.sleep(30)


@app.on_event("startup")
def _startup():
    import sys
    if "pytest" not in sys.modules:                       # 3.47: once, before anything opens a database (live/freshstart.py)
        try:
            from live import freshstart
            freshstart.run(ROOT / "data", log=lambda m: print(f"[fresh start] {m}"))
        except Exception as e:
            print(f"[fresh start] not done: {e}")
        try:                                              # 3.58: the learnings copied once before the window runs
            from live import freshstart
            freshstart.snapshot_learnings(ROOT / "data", log=lambda m: print(f"[fresh start] {m}"))
        except Exception as e:
            print(f"[fresh start] learnings not copied: {e}")
    vendor = STATIC / "vendor" / "plotly.min.js"
    if not vendor.exists():
        from plotly.offline import get_plotlyjs
        vendor.parent.mkdir(parents=True, exist_ok=True)
        vendor.write_text(get_plotlyjs(), encoding="utf-8")
    from lab import dhan_budget, dhan_token
    dhan_budget.setup(ROOT / "data" / "dhan_calls.json")
    dhan_token.setup(ROOT / "data", lambda: (_lab_cfg().get("dhan_client_id"), _lab_cfg().get("dhan_token")),
                     lambda tok: save_user_settings({"lab.dhan_token": tok}))

    def _dead_note(msg):
        from webapp.live_api import engine as _eng
        if _lab_cfg().get("dhan_api_key"):
            msg = ("Stockway: the Dhan token has expired. On the Mac open http://127.0.0.1:8765/dhan/login (or Strategy desk → "
                   "Log in with Dhan) and log in on Dhan's page. News, movers and the index-member refresh resume by themselves.")
        _eng().telegram.send("🔑 " + msg)
    dhan_token.on_dead = _dead_note
    threading.Thread(target=scheduler_loop, daemon=True).start()


# ----------------------------------------------------------------- API: status & jobs
def app_version():
    import subprocess
    name = (ROOT / "VERSION").read_text().strip() if (ROOT / "VERSION").exists() else "1.0"
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%H|%h|%cd", "--date=format:%d %b %Y"], cwd=ROOT,
                             capture_output=True, text=True, timeout=5)
        full, h, d = out.stdout.strip().split("|")
        return {"name": name, "commit": h, "full": full, "date": d}
    except Exception:
        return {"name": name, "commit": None, "full": None, "date": None}


_VERSION_CHECK = {"at": 0.0, "result": None}
RUNNING_VERSION = app_version()       # what this running app was started with


def _remote_head():
    import subprocess
    remote = None
    try:
        out = subprocess.run(["git", "ls-remote", "origin", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                             timeout=12, env={**__import__("os").environ, "GIT_TERMINAL_PROMPT": "0"})
        remote = out.stdout.split()[0] if out.returncode == 0 and out.stdout.strip() else None
    except Exception:
        remote = None
    _VERSION_CHECK.update(at=time.time(), result=remote, busy=False)


_DISK_VERSION = {"at": 0.0, "v": None}


@app.get("/api/version")
def version_check(force: bool = False):
    """Compare this copy with the latest version on GitHub (checked at most every 15 minutes).
    3.00: the copy on disk is read at most once a minute (it started git for every page's call: ~0.65 s each), and the
    GitHub check runs in the background (a page never waits up to 12 s for it); force=1 still waits for it."""
    if force or time.time() - _DISK_VERSION["at"] > 60 or not _DISK_VERSION["v"]:
        _DISK_VERSION.update(at=time.time(), v=app_version())
    disk = _DISK_VERSION["v"]
    if force:
        _remote_head()
    elif time.time() - _VERSION_CHECK["at"] > 900 and not _VERSION_CHECK.get("busy"):
        _VERSION_CHECK["busy"] = True
        _VERSION_CHECK["at"] = time.time()
        threading.Thread(target=_remote_head, daemon=True, name="version-check").start()
    remote = _VERSION_CHECK["result"]
    running = RUNNING_VERSION or {}
    if not running.get("full"):
        state = "unknown"
    elif remote and remote != running["full"]:
        state = "update"            # newer version on GitHub
    elif disk.get("full") and disk["full"] != running["full"]:
        state = "restart"           # downloaded but this window still runs the old one
    elif remote:
        state = "latest"
    elif _VERSION_CHECK.get("busy"):
        state = "checking"          # 3.00: the GitHub check is still running in the background
    else:
        state = "offline"
    return {**running, "state": state, "checked_at": _VERSION_CHECK["at"], "latest": remote[:7] if remote else None}


VIEW_CACHE = ROOT / "data" / "view_cache"                  # 2.94: answers kept until their files change (webapp/memo.py)


def _model_meta(c: dict):
    """The Daily Radar model's dates: the model file (and the ML libraries) is loaded only when that file changes."""
    from webapp import memo
    f = Path(c["model_dir"]) / model.MODEL_FILE

    def load():
        b = model.load_bundle(c)
        return clean(None if b is None else {k: b.get(k) for k in ("trained_at", "data_end", "demo", "news")})
    import hashlib
    tag = hashlib.md5(str(f).encode()).hexdigest()[:10]
    return memo.memo("status_model|" + str(f), memo.stamp(f), load, disk=VIEW_CACHE / f"status_model_{tag}.json")


def _market_files(c: dict) -> list:
    """Days and date range of each downloaded market file, read again only when a file changes."""
    from webapp import memo
    items = [(name, sym, Path(c["cache_dir"]) / f"mkt_{name}.parquet") for name, sym in c["tickers"].items()]

    def load():
        data = []
        for name, sym, f in items:
            if f.exists():
                d = ns_frame(pd.read_parquet(f))
                data.append({"name": name, "symbol": sym, "days": len(d),
                             "from": str(d.index.min().date()), "to": str(d.index.max().date())})
            else:
                data.append({"name": name, "symbol": sym, "days": 0, "from": None, "to": None})
        return clean(data)
    fp = [[n, s] for n, s, _ in items] + memo.stamp(*[f for _, _, f in items])
    import hashlib
    tag = hashlib.md5(str(c["cache_dir"]).encode()).hexdigest()[:10]
    return memo.memo("status_data|" + str(c["cache_dir"]), fp, load, disk=VIEW_CACHE / f"status_data_{tag}.json")


def _csv_rows(f: Path) -> int:
    from webapp import memo
    return memo.memo("csv_rows|" + str(f), memo.stamp(f), lambda: int(len(pd.read_csv(f))))


@app.get("/api/status")
def status(idx: str | None = None):
    if idx:                                               # 2.67: one index's model and training only
        ci = rcfg(idx)
        return clean({"model": _model_meta(ci),
                      "training": read_json(Path(ci["output_dir"]) / "last_training.json"),
                      "has_forecast": (Path(ci["output_dir"]) / "forecast_latest.json").exists(), "job": job_summary()})
    c = cfg()
    out = Path(c["output_dir"])
    hl = Path(c["news"]["headlines_csv"])
    ev = Path(c["events_csv"]) if c.get("events_csv") else None
    s = c.get("schedule", {})
    return clean({
        "model": _model_meta(c),
        "training": read_json(out / "last_training.json"),
        "has_forecast": (out / "forecast_latest.json").exists(),
        "job": job_summary(),
        "data": _market_files(c),
        "news": {"gdelt": news.gdelt_progress(c), "gdelt_queries": len(c["news"].get("gdelt_queries", {})),
                 "headlines_file": hl.exists(), "headlines_mb": round(hl.stat().st_size / 1e6, 1) if hl.exists() else 0,
                 "events_file": bool(ev and ev.exists()),
                 "events_rows": _csv_rows(ev) if ev and ev.exists() else 0},
        "schedule": {"enabled": s.get("enabled"), "time": s.get("time"), "weekly_retrain": s.get("weekly_retrain")},
        "version": app_version(),
        "research_from": _research_from(),
    })


def _research_from() -> str | None:
    """3.74: the first recorded day research reads (rules/history_window.json), so a page can mark a result made on
    older history ("an older study, kept as a learning") instead of showing it as if it were today's."""
    try:
        from lab import histwin as _hw
        return _hw.since().isoformat()
    except Exception:
        return None


def job_summary(since: int = 0):
    j = JOBS.current
    if not j:
        return None
    steps = [l for l in j["log"] if l.startswith("Step ")]
    return {k: j[k] for k in ("id", "kind", "label", "status", "started", "finished", "error")} | {
        "step": steps[-1] if steps else None, "lines": j["log"][since:], "total_lines": len(j["log"])}


@app.get("/api/jobs/current")
def job_current(since: int = 0):
    return job_summary(since) or {}


@app.post("/api/jobs")
async def job_start(req: Request):
    body = await req.json()
    kind = body.get("kind")
    idx = body.get("idx")
    from radar import indices as _ix
    if idx and _ix.entry(idx) and not _ix.entry(idx).get("main"):     # 2.67: one other index
        rcfg(idx)
        if kind == "forecast" and not _ix.has_model(cfg(), _ix.entry(idx)):
            raise HTTPException(400, "Train this index first, then update the forecast.")
        if kind not in ("train", "forecast"):
            raise HTTPException(400, "Unknown job")
        job = start_indices(kind, keys=[idx.upper()], demo=bool(body.get("demo")))
        return {"id": job["id"]}
    if kind in ("train_indices", "forecast_indices"):    # 2.67: every other index (the main radar untouched)
        job = start_indices(kind.split("_")[0], demo=bool(body.get("demo")))
        return {"id": job["id"]}
    if kind == "forecast_all":                            # 2.67: the main radar's forecast, then every other index
        main_ok = model.load_bundle(cfg()) is not None
        job = start_indices("forecast", label="Updating the forecast: all indices", after_main="forecast" if main_ok else None)
        return {"id": job["id"]}
    if kind == "train":
        job = start_train(bool(body.get("demo")), True)
    elif kind == "forecast":
        if model.load_bundle(cfg()) is None:
            raise HTTPException(400, "Train the model first, then update the forecast.")
        job = start_forecast()
    elif kind == "news":
        job = start_news()
    else:
        raise HTTPException(400, "Unknown job")
    return {"id": job["id"]}


@app.post("/api/jobs/stop")
def job_stop():
    return {"stopping": JOBS.stop()}


# ----------------------------------------------------------------- API: forecast
@app.get("/api/forecast")
def forecast(idx: str | None = None):
    c = rcfg(idx)
    out = Path(c["output_dir"])
    fc = read_json(out / "forecast_latest.json")
    calls = []
    logf = out / "forecast_log.csv"
    if logf.exists():
        lg = pd.read_csv(logf, dtype={"for_date": str}).sort_values("for_date", ascending=False).head(30)
        lab = bn_labels(c)
        for _, r in lg.iterrows():
            d = pd.Timestamp(r["for_date"])
            big = rng = None
            if lab is not None and d in lab.index:
                big = lab.at[d, "big_move"]
                rng = lab.at[d, "range_pct"]
            calls.append({"date": r["for_date"], "prob_big": r["prob_big"], "flag": bool(r["flag"]),
                          "range_pct": _num(rng), "big": None if big is None or pd.isna(big) else bool(big),
                          "outcome": outcome(bool(r["flag"]), big), "demo": bool(r.get("demo", 0))})
    return clean({"forecast": fc, "calls": calls})


# ----------------------------------------------------------------- API: history
@app.get("/api/history")
def history(idx: str | None = None):
    c = rcfg(idx)
    out = Path(c["output_dir"])
    f = out / "banknifty.parquet"
    if not f.exists():
        return {"dates": []}
    bn = ns_frame(pd.read_parquet(f))
    lab = features.labels({"banknifty": bn}, c)
    oos_f = out / "oos_predictions.csv"
    oos = pd.read_csv(oos_f, parse_dates=["date"]).assign(date=lambda d: ns_col(d["date"])) if oos_f.exists() else pd.DataFrame(columns=["date", "target"])
    bm = oos[oos["target"] == "big_move"].set_index("date")
    df = bn.join(lab[["big_move", "range_pct"]]).join(bm[["prob", "flag", "threshold"]])
    return clean({
        "dates": [str(d.date()) for d in df.index],
        "open": df["Open"].round(2).tolist(), "high": df["High"].round(2).tolist(),
        "low": df["Low"].round(2).tolist(), "close": df["Close"].round(2).tolist(),
        "big": df["big_move"].tolist(), "range": df["range_pct"].tolist(),
        "prob": df["prob"].tolist(), "flag": df["flag"].tolist(), "threshold": df["threshold"].tolist(),
    })


@app.get("/api/day/{date}")
def day(date: str, idx: str | None = None):
    c = rcfg(idx)
    out = Path(c["output_dir"])
    d = pd.Timestamp(date)
    bn_f = out / "banknifty.parquet"
    if not bn_f.exists():
        raise HTTPException(404, "No data yet. Train the model first.")
    bn = ns_frame(pd.read_parquet(bn_f))
    if d not in bn.index:
        raise HTTPException(404, f"{date} is not a trading day in the data.")
    lab = features.labels({"banknifty": bn}, c)
    row = lab.loc[d]
    oos_f = out / "oos_predictions.csv"
    prob = flag = None
    if oos_f.exists():
        o = pd.read_csv(oos_f, parse_dates=["date"]).assign(date=lambda d: ns_col(d["date"]))
        o = o[(o["target"] == "big_move") & (o["date"] == d)]
        if len(o):
            prob, flag = float(o["prob"].iloc[0]), bool(o["flag"].iloc[0])
    drivers, cues, news_rows = [], [], []
    X = ns_frame(pd.read_parquet(out / "features.parquet")) if (out / "features.parquet").exists() else None
    bundle = model.load_bundle(c)
    if X is not None and d in X.index:
        xr = X.loc[[d]]
        if bundle is not None:
            drivers = [{"feature": f, "label": rnice(f, c), "value": v, "effect": e}
                       for f, v, e in model.drivers(bundle, xr, top=8)[0]]
        cues = [{"feature": f, "label": rnice(f, c), "value": _num(xr[f].iloc[0])}
                for f in pipeline.KEY_FEATURES if f in xr.columns]
        news_rows = [{"feature": f, "label": report.nice(f), "value": _num(xr[f].iloc[0])}
                     for f in xr.columns if f.startswith("gd_") and f.endswith(("_tone_1d", "_vol_z3"))]
    heads = []
    hp = Path(c["cache_dir"]) / "headlines_scored.parquet"
    if hp.exists():
        h = ns_frame(pd.read_parquet(hp))
        h = h[(h["date"] >= d - pd.Timedelta(days=1)) & (h["date"] <= d)]
        h = h.reindex(h["score"].abs().sort_values(ascending=False).index).head(8)
        heads = [{"date": str(r["date"].date()), "text": r["headline_text"], "score": float(r["score"])}
                 for _, r in h.iterrows()]
    big = row["big_move"]
    return clean({
        "date": date, "open": row["open"], "close": row["close"],
        "high": float(bn.at[d, "High"]), "low": float(bn.at[d, "Low"]),
        "range_pct": row["range_pct"], "oc_pct": row["oc_pct"], "gap_pct": row["gap_pct"],
        "ret_pct": row["ret_pct"], "threshold": row["big_threshold"],
        "big": None if pd.isna(big) else bool(big), "prob": prob, "flag": flag,
        "outcome": outcome(flag, big) if flag is not None else None,
        "drivers": drivers, "cues": cues, "news": news_rows, "headlines": heads,
    })


@app.get("/api/biggest")
def biggest(idx: str | None = None):
    f = Path(rcfg(idx)["output_dir"]) / "biggest_days.csv"
    if not f.exists():
        return []
    df = pd.read_csv(f)
    return clean(df.replace({np.nan: None}).to_dict(orient="records"))


@app.get("/api/factors")
def factors(idx: str | None = None):
    c = rcfg(idx)
    out = Path(c["output_dir"])
    fac = pd.read_csv(out / "crucial_factors.csv") if (out / "crucial_factors.csv").exists() else pd.DataFrame()
    imp = pd.read_csv(out / "importance.csv", index_col=0)["importance"] if (out / "importance.csv").exists() else pd.Series(dtype=float)
    lab_path = out / "labels.parquet"
    base = float(ns_frame(pd.read_parquet(lab_path))["big_move"].mean()) if lab_path.exists() else None
    rows = []
    if not fac.empty:
        hi_col = [c for c in fac.columns if "when high" in c][0]
        lo_col = [c for c in fac.columns if "when low" in c][0]
        for _, r in fac.iterrows():
            rows.append({"feature": r["feature"], "label": rnice(r["feature"], c),
                         "high": _num(r[hi_col]), "low": _num(r[lo_col])})
    return clean({"base": base, "factors": rows,
                  "importance": [{"feature": f, "label": rnice(f, c), "value": _num(v)}
                                 for f, v in imp.head(20).items()]})


@app.get("/api/performance")
def performance(idx: str | None = None):
    out = Path(rcfg(idx)["output_dir"])
    mets = read_json(out / "metrics.json")
    if not mets:
        return {}
    bt_f = out / "backtest_proxy.csv"
    eq = {}
    if bt_f.exists():
        bt = ns_frame(pd.read_csv(bt_f, index_col=0, parse_dates=True))
        fl = bt[bt["flag"] == 1]
        eq = {"all_dates": [str(d.date()) for d in bt.index], "all": (bt["pnl_pct"].cumsum() * 100).round(3).tolist(),
              "flag_dates": [str(d.date()) for d in fl.index], "flag": (fl["pnl_pct"].cumsum() * 100).round(3).tolist()}
    return clean({"metrics": mets, "backtest": read_json(out / "backtest_summary.json", []), "equity": eq,
                  "training": read_json(out / "last_training.json")})


# ----------------------------------------------------------------- API: all indices (2.67)
@app.get("/api/radar/indices")
def radar_indices():
    from radar import indices
    c = cfg()
    st = indices.load_status(c)
    return clean([{"key": e["key"], "name": e["name"], "on": bool(e.get("on")), "main": bool(e.get("main")),
                   "trained": (model.load_bundle(c) is not None) if e.get("main") else (e.get("on") and indices.has_model(c, e)),
                   "error": (st.get(e["key"]) or {}).get("error"), "why_off": e.get("why_off")} for e in indices.registry()])


@app.get("/api/radar/grand")
def radar_grand():
    from radar import indices
    return clean(indices.grand(cfg()))


# ----------------------------------------------------------------- API: settings & uploads
def masked_settings():
    v = editable_values(cfg())
    for k in SECRET_KEYS:
        if v.get(k):
            v[k] = "••••" + str(v[k])[-4:]
    return clean(v)


@app.get("/api/settings")
def get_settings():
    return masked_settings()


@app.post("/api/settings")
async def post_settings(req: Request):
    body = await req.json()
    try:
        if "schedule.time" in body:
            hh, mm = str(body["schedule.time"]).split(":")
            assert 0 <= int(hh) < 24 and 0 <= int(mm) < 60
        body = {k: v for k, v in body.items() if not (isinstance(v, str) and v.startswith("••••"))}
        # one capital for the whole app: paper trades, the risk check and the strategy desk size from the same money
        for a, b in (("lab.capital", "live.paper.capital"), ("live.paper.capital", "lab.capital")):
            if a in body and b not in body:
                body[b] = body[a]
        save_user_settings(body)
    except (ValueError, AssertionError) as e:
        raise HTTPException(400, str(e) or "Time must look like 18:30")
    return masked_settings()


@app.post("/api/upload/{kind}")
async def upload(kind: str, req: Request):
    c = cfg()
    if kind == "headlines":
        dest, need = Path(c["news"]["headlines_csv"]), {"publish_date", "headline_text"}
    elif kind == "events":
        dest, need = Path(c["events_csv"]), {"date", "event"}
    else:
        raise HTTPException(400, "Unknown upload")
    tmp = dest.with_suffix(".uploading")
    with open(tmp, "wb") as f:
        async for chunk in req.stream():
            f.write(chunk)
    try:
        head = pd.read_csv(tmp, nrows=5)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise HTTPException(400, "That file isn't a readable CSV.")
    missing = need - set(head.columns)
    if missing:
        tmp.unlink(missing_ok=True)
        raise HTTPException(400, f"The CSV needs these columns: {', '.join(sorted(need))}. Missing: {', '.join(sorted(missing))}.")
    tmp.replace(dest)
    if kind == "headlines":
        (Path(c["cache_dir"]) / "headlines_scored.parquet").unlink(missing_ok=True)
    return {"ok": True, "mb": round(dest.stat().st_size / 1e6, 1)}


@app.post("/api/telegram/test")
def telegram_test():
    lines = []
    ok = pipeline.send_telegram(cfg(), "Bank Nifty Radar: test message. Alerts are working.", lines.append)
    if not ok:
        raise HTTPException(400, (lines[-1] if lines else "Telegram failed").strip())
    return {"ok": True}


@app.get("/report")
def full_report():
    f = out_dir() / "report.html"
    if not f.exists():
        raise HTTPException(404, "Train the model first to create the report.")
    return FileResponse(f)


# ----------------------------------------------------------------- strategy lab
def _lab_cfg():
    return cfg().get("lab") or {}


def _lab_progress(log, label):
    state = {"last": -1}
    def p(done, total):
        pct = int(done / max(1, total) * 100)
        if pct // 5 != state["last"]:
            state["last"] = pct // 5
            log(f"Step 1/2: {label} {pct}%")
    return p


def _clear_synthetic():
    from lab.data import hist_dir
    hd = hist_dir(ROOT / "data")
    if (hd / "SYNTHETIC").exists():
        import shutil
        for d in hd.iterdir():
            if d.is_dir():
                shutil.rmtree(d, ignore_errors=True)
        (hd / "SYNTHETIC").unlink(missing_ok=True)


def _lab_reload():
    try:
        from webapp.live_api import engine as _eng
        _eng().desk.load_plan()
    except Exception:
        pass


@app.get("/api/lab/status")
def lab_status():
    from lab.data import have_data, hist_dir
    from lab.walk import lab_dir
    c = _lab_cfg()
    d = lab_dir(ROOT / "data")
    res = None
    if (d / "results.json").exists():
        r = json.loads((d / "results.json").read_text())
        res = {"generated": r.get("generated"), "summary": r.get("summary"), "period": r.get("period")}
    return clean({"data": have_data(ROOT / "data"), "synthetic": (hist_dir(ROOT / "data") / "SYNTHETIC").exists(),
                  "dhan": bool(c.get("dhan_client_id") and c.get("dhan_token")), "upstox": bool(_upstox_token()), "results": res,
                  "dhan_token": _dhan_token_status(),
                  "years": c.get("years", 3), "window_from": _lab_window_from()})


def _lab_window_from() -> str:
    from lab import histwin as _hw                        # 3.58: downloads start at the recorded days
    return _hw.since().isoformat()


@app.get("/api/lab/results")
def lab_results():
    from lab.walk import lab_dir
    f = lab_dir(ROOT / "data") / "results.json"
    if not f.exists():
        raise HTTPException(404, "No backtest yet.")
    r = json.loads(f.read_text())
    from lab.data import hist_dir
    r["synthetic"] = (hist_dir(ROOT / "data") / "SYNTHETIC").exists()
    return clean(r)


@app.get("/api/lab/eod/status")
def lab_eod_status():
    from lab.bhav import Bhavcopy
    return Bhavcopy(ROOT / "data").status()


@app.post("/api/lab/eod/download")
def lab_eod_download():
    from lab.bhav import Bhavcopy

    def job(log, stop):
        from lab import histwin as _hw                    # 3.58: the recorded days only (was 2015)
        Bhavcopy(ROOT / "data", log).download(_hw.since(), should_stop=stop, progress=_lab_progress(log, "Downloading end-of-day files"))
    return {"id": JOBS.start("lab_eod", "Downloading NSE end-of-day F&O data of the recorded days", job)["id"]}


@app.post("/api/lab/eod/run")
def lab_eod_run():
    from lab.eod_study import run

    def job(log, stop):
        run(ROOT / "data", log=log)
        try:
            from webapp.live_api import engine as _eng
            _eng().expiry.load_plan()
        except Exception:
            pass
        try:
            from lab.scenario import run as scen
            scen(ROOT / "data", log=log)
        except Exception as ex:
            log(f"Days-like-today check skipped: {ex}")
    return {"id": JOBS.start("lab_eod", "Testing strategies on 10+ years of end-of-day data", job)["id"]}


@app.get("/api/lab/scenario")
def lab_scenario():
    """Days like today: refreshed automatically when a newer end-of-day file or a new 10-year test exists."""
    from lab import scenario
    from lab.walk import lab_dir
    f = lab_dir(ROOT / "data") / "scenario.json"
    if scenario.stale(ROOT / "data"):
        try:
            return clean(scenario.run(ROOT / "data", log=lambda m: None))
        except Exception as ex:
            if not f.exists():
                return {"error": str(ex)}
    if not f.exists():
        return None
    return clean(json.loads(f.read_text()))


@app.post("/api/lab/scenario/run")
def lab_scenario_run():
    from lab import scenario
    try:
        return clean(scenario.run(ROOT / "data", log=lambda m: None))
    except Exception as ex:
        raise HTTPException(400, str(ex))


# ----------------------------------------------------------------- 2.73: market situation picker (lab/situation.py)
@app.get("/api/lab/situation")
def lab_situation():
    """Which live Strategy Lab rule fits which market situation: the holdout proof (every signal vs the picked ones),
    each rule's best / worst situations, and today's situation of the indices with each rule's verdict."""
    from lab import factory, situation
    try:
        from webapp.live_api import engine as _eng
        e = _eng()
        now = dict(getattr(e, "sit_now", None) or {})
    except Exception:
        e, now = None, {}
    meta = {r["id"]: {"rule": r.get("rule")} for r in factory.promoted(ROOT / "data")}
    out = situation.view(ROOT / "data", now, meta)
    out["busy"] = bool(getattr(e, "_sit_busy", False)) if e is not None else False
    return clean(out)


@app.post("/api/lab/situation/learn")
def lab_situation_learn():
    """Learn the picker now (its own low-priority process; about a minute on the Lab's bar table)."""
    import threading
    from webapp.live_api import engine as _eng
    e = _eng()
    if getattr(e, "_sit_busy", False):
        return {"busy": True}
    threading.Thread(target=e.situation_learn, args=(True,), daemon=True, name="situation-learn").start()
    return {"started": True}


# ----------------------------------------------------------------- 2.87: Trend Rider in the Lab (lab/rider_lab.py)
_RIDER_LAB: dict = {}


@app.get("/api/lab/rider")
def lab_rider():
    """Trend Rider's Lab test: the year of stock and index days (3.47: the 5-year run is cut)."""
    import json as _json
    out = {"busy": bool(_RIDER_LAB.get("busy")), "error": _RIDER_LAB.get("error")}
    try:                                                 # 2.90: the live record by confidence (graded trial alerts)
        from live.rider import Rider
        from webapp.live_api import engine as _eng
        e = _eng()
        out["live_by_conf"] = Rider.by_confidence(e.store, e.source or "upstox")
    except Exception as ex:
        out["live_by_conf"] = {"error": str(ex)}
    for name, d in (("1y", ROOT / "data"),):
        f = d / "lab" / "rider_lab.json"
        try:
            out[name] = _json.loads(f.read_text()) if f.exists() else None
        except Exception as ex:
            out[name] = {"error": str(ex)}
    return clean(out)


@app.post("/api/lab/rider/run")
def lab_rider_run():
    """Run the Trend Rider test now on the year of data (its own low-priority process; minutes)."""
    import threading
    from lab import proc
    if _RIDER_LAB.get("busy"):
        return {"busy": True}

    def go():
        _RIDER_LAB.update(busy=True, error=None)
        try:
            proc.run("rider", ROOT / "data", log=lambda m: None)
        except Exception as ex:
            _RIDER_LAB["error"] = str(ex)
        finally:
            _RIDER_LAB["busy"] = False
    threading.Thread(target=go, daemon=True, name="rider-lab").start()
    return {"started": True}


@app.get("/api/debug/where")
def debug_where(secs: float = 20):
    """2.97: a short look at every thread of the running app: which code is busy (webapp/sampler.py). Read-only."""
    from webapp import sampler
    return clean(sampler.look(secs))


# ----------------------------------------------------------------- 2.93: pattern learning (lab/pattern_learn.py)
_PAT_LAB: dict = {}


@app.get("/api/lab/patlearn")
def lab_patlearn():
    """Which candle patterns pay, in which situation: years of history, the live test bench, the learning curve and the
    forward check of the live quality scores (shadow)."""
    from lab import pattern_learn
    out = {"busy": bool(_PAT_LAB.get("busy")), "error": _PAT_LAB.get("error")}
    try:
        out.update(pattern_learn.view(ROOT / "data"))
    except Exception as ex:
        out["error"] = str(ex)
    return clean(out)


@app.post("/api/lab/patlearn/run")
def lab_patlearn_run():
    """Run the pattern learner now (its own low-priority process; about a minute)."""
    import threading
    from lab import proc
    if _PAT_LAB.get("busy"):
        return {"busy": True}

    def go():
        _PAT_LAB.update(busy=True, error=None)
        try:
            proc.run("patlearn", ROOT / "data", log=lambda m: None)
        except Exception as ex:
            _PAT_LAB["error"] = str(ex)
        finally:
            _PAT_LAB["busy"] = False
    threading.Thread(target=go, daemon=True, name="pattern-learn").start()
    return {"started": True}


# ----------------------------------------------------------------- Strategy Lab (lab/factory.py, lab/ebooks.py)
@app.get("/api/factory")
def factory_view():
    from lab import ebooks, factory
    out = factory.view(ROOT / "data")
    out["books"] = ebooks.books(ROOT / "data")
    try:
        from lab import mlstrat
        out["ml"] = mlstrat.load(ROOT / "data")
    except Exception:
        out["ml"] = {}
    from lab import histwin as _hw                        # 3.58: the Lab reads the recorded days only
    out["has_history"] = bool(_hw.files(sorted((ROOT / "data" / "history").glob("*/raw_*.parquet"))))
    out["window"] = {"from": _hw.since().isoformat(), "min_days": _hw.lab_min_days()}
    try:
        from webapp.live_api import engine as _eng
        e = _eng()
        out["live_rules"] = [{"id": r["id"], "rule": r["rule"]} for r in e.factory_rules()]
        out["ai"] = e.ai.enabled()
    except Exception:
        out["live_rules"], out["ai"] = [], False
    return clean(out)


@app.post("/api/factory/run")
async def factory_run(req: Request):
    from lab import factory
    b = await req.json() if (await req.body()) else {}
    n = max(500, min(int(b.get("n") or 6000), 30000))

    def job(log, stop):
        try:
            from lab import library
            q = factory.queue_untested(ROOT / "data", library.rules(), source="library")
            if q["queued"]:
                log(f"{q['queued']} untested library / book rules queued")
        except Exception as e:
            log(f"Library not queued: {e}")
        from lab import proc                              # 2.38: in its own low-priority process (the app stays quick)
        proc.run("factory", ROOT / "data", log=log, should_stop=stop, n_random=n, n_mutate=n // 2)
        if not stop():
            try:
                log("Training model-based strategies (3 models) on the same periods…")
                proc.run("mlstrat", ROOT / "data", log=log, should_stop=stop)
            except Exception as e:
                log(f"ML strategies failed: {e}")
        try:
            from webapp.live_api import engine as _eng
            _eng()._fact_rules = (0.0, [])
        except Exception:
            pass
    return {"id": JOBS.start("factory", f"Strategy Lab: testing {n + n // 2:,} rules on train / validation / holdout", job)["id"]}


@app.post("/api/factory/library")
def factory_library():
    """Queue the strategy library (famous setups, every exit and setting) for the next research run."""
    from lab import factory, library
    return factory.add_ideas(ROOT / "data", library.rules(), source="library")


@app.post("/api/factory/ideas")
def factory_ideas():
    from lab import factory
    from webapp.live_api import engine as _eng
    try:
        return factory.ask_ideas(ROOT / "data", _eng().ai, auto=False)
    except PermissionError as ex:
        raise HTTPException(401, str(ex))


@app.post("/api/factory/ebook")
async def factory_ebook_upload(req: Request, name: str):
    """Upload one ebook (PDF / EPUB / TXT) into data/ebooks."""
    from lab import ebooks
    import re as _re
    safe = _re.sub(r"[^A-Za-z0-9._ ()-]", "_", Path(name).name)[:120]
    if not safe.lower().endswith((".pdf", ".epub", ".txt", ".md")):
        raise HTTPException(400, "PDF, EPUB or TXT only.")
    data = await req.body()
    if len(data) > 80e6:
        raise HTTPException(400, "File too large (80 MB max).")
    (ebooks.book_dir(ROOT / "data") / safe).write_bytes(data)
    return {"ok": True, "name": safe}


@app.post("/api/factory/ebook/read")
async def factory_ebook_read(req: Request):
    from lab import ebooks
    from webapp.live_api import engine as _eng
    b = await req.json()
    name = Path(str(b.get("name", ""))).name
    e = _eng()
    if not e.ai.enabled():
        raise HTTPException(401, "Connect Claude (your Pro plan) in Live setup → AI first.")

    def job(log, stop):
        ebooks.extract(ROOT / "data", name, e.ai, log=log, should_stop=stop)
    return {"id": JOBS.start("factory_book", f"Reading {name} with Claude", job)["id"]}


@app.post("/api/factory/rule/{rid}")
async def factory_rule_live(rid: str, req: Request):
    from lab import factory
    b = await req.json()
    try:
        r = factory.set_live(ROOT / "data", rid, bool(b.get("on")))
    except KeyError:
        raise HTTPException(404, "Unknown rule")
    except PermissionError as ex:                          # 2.43: strategy-file rules stay on the bench
        raise HTTPException(403, str(ex))
    from webapp.live_api import engine as _eng
    _eng()._fact_rules = (0.0, [])
    return {"ok": True, "live": r.get("live")}


# ---- 2.45 trade journeys (live/paths.py): bench signals held to 15:15, built from the day's recording
@app.get("/api/paths")
def paths_view(days: int = 60):
    """2.94: worked out again only when the journeys change (a nightly job) or a new day starts; kept across restarts."""
    from live import paths
    from webapp import memo
    days = max(1, min(int(days), 365))
    db = paths.db_path(ROOT / "data")
    fp = [days, dt.date.today().isoformat()] + memo.stamp(db, Path(str(db) + "-wal"))
    return memo.memo(f"paths|{days}", fp, lambda: clean(paths.view(ROOT / "data", days=days)),
                     disk=VIEW_CACHE / f"paths_{days}.json")


@app.post("/api/paths/run")
def paths_run():
    from lab import proc

    def job(log, stop):
        proc.run("paths", ROOT / "data", log=log, should_stop=stop)
    return {"id": JOBS.start("paths", "Trade journeys: replaying recorded days", job)["id"]}


# ---- 2.58 multiverse (lab/multiverse.py): every bench signal down every timeline, judged walk-forward
@app.get("/api/multiverse")
def multiverse_view():
    from lab import multiverse
    return clean(multiverse.view(ROOT / "data"))


@app.post("/api/multiverse/run")
def multiverse_run():
    from lab import proc

    def job(log, stop):
        proc.run("multiverse", ROOT / "data", log=log, should_stop=stop)
    return {"id": JOBS.start("multiverse", "Multiverse: every signal down every timeline", job)["id"]}


# ---- 2.66 day-type forecaster (lab/daytype.py): trend / range / quiet day from the 09:45 facts, walk-forward by month
@app.get("/api/daytype")
def daytype_view():
    from lab import daytype
    return clean(daytype.view(ROOT / "data", [ROOT / "data"]))


@app.post("/api/daytype/run")
def daytype_run():
    from lab import proc

    def job(log, stop):
        for d in (ROOT / "data",):
            try:
                proc.run("daytype", d, log=log, should_stop=stop)
            except Exception as e:
                log(f"{d.name}: {e}")
    return {"id": JOBS.start("daytype", "Day-type forecaster: learning from the Lab's bar tables", job)["id"]}


# ---- 3.16 Day Router (live/router.py) + direction read (lab/disha.py) + its sources (lab/disha_facts.py) + Router Lab
@app.get("/api/router")
def router_view():
    from lab import disha, router_lab
    from live import books as _bk, router as RT
    d0 = ROOT / "data"
    labs = {}
    r = router_lab.load(d0)                               # 3.47: one Lab (the 5-year Lab is cut)
    if r:
        labs["1y"] = r
    c = RT.cfg()
    out = {"labs": labs, "disha": disha.view(d0, [d0]),
           "rules": {"target_pct": c.get("target_pct"), "checkpoints": c.get("checkpoints"), "plays": c.get("plays"),
                     "buy_budget_pct": c.get("buy_budget_pct")}, "today": {}, "accounts": []}
    try:
        from lab import daytype as DT
        day = dt.date.today().isoformat()
        for sym in c.get("syms") or []:
            out["today"][sym] = RT.reads(sym, day)
            dtn = DT.NOW.get(sym) or {}
            out["today"][sym]["dt_trend_call"] = bool(dtn.get("trend")) if dtn.get("day") == day else None
    except Exception:
        pass
    try:
        from webapp.live_api import engine as _eng
        e = _eng()
        bs = getattr(e, "books", None)
        now = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30)))
        for bid, sp in (_bk.cfg().get("books") or {}).items():
            if not (sp.get("pick") or {}).get("router") or not sp.get("on", True):
                continue
            row = {"id": bid, "name": sp.get("name"), "variant": (sp.get("pick") or {}).get("variant") or "router"}
            if bs is not None and bid in getattr(bs, "books", {}):
                row["meter"] = RT.meter(bs.day_state(bid, e.state, now), c)
                row["capital"] = float(bs.books[bid].cfg.get("capital") or 0)
            out["accounts"].append(row)
    except Exception as ex:
        out["accounts_error"] = str(ex)[:120]
    return clean(out)


@app.post("/api/router/run")
def router_run():
    from lab import proc

    def job(log, stop):
        d0 = ROOT / "data"
        try:
            proc.run("disha_data", d0, log=log, should_stop=stop)
        except Exception as e:
            log(f"sources: {e}")
        try:
            from webapp.live_api import engine as _eng
            e = _eng()
            cap = float((e.paper.cfg if e.paper else {}).get("capital") or 500000)
        except Exception:
            cap = 500000.0
        for d in (d0,):
            for jb in ("disha", "router_lab"):
                try:
                    proc.run(jb, d, log=log, should_stop=stop, **({"capital": cap} if jb == "router_lab" else {}))
                except Exception as e:
                    log(f"{d.name} {jb}: {e}")
    return {"id": JOBS.start("router_lab", "Day Router: sources, direction read and the Router Lab", job)["id"]}


# ---- 3.11 index volume from its member stocks (lab/idxflow.py): the recent member data (3.47: the 5-year study is cut)
@app.get("/api/lab/idxflow")
def idxflow_view():
    from lab import idxflow
    return clean({"members": idxflow.status(ROOT / "data"), "refresh": MEMBERS.view(),
                  "indexes": {i: {"members": len(idxflow.members(i)), "since": idxflow.entry(i).get("since"),
                                  "source": idxflow.entry(i).get("source")} for i in idxflow.indexes()}})


# ---- 2.65 evening AI analyst (live/analyst.py)
@app.get("/api/analyst")
def analyst_latest():
    from live import analyst
    return clean(analyst.latest(ROOT / "data"))


@app.post("/api/analyst/run")
def analyst_run():
    from live import analyst
    from webapp.live_api import engine as _eng

    def job(log, stop):
        analyst.run(_eng(), ROOT / "data", log=log)
    return {"id": JOBS.start("analyst", "Evening AI analyst: reading the day", job)["id"]}


# ---- 2.60 mass search (lab/mass.py): every single / paired condition x window x exit, walk-forward by month
def _mass_dir(lab: str = "1y"):
    return ROOT / "data"                                  # 3.47: one Lab (the 5-year Lab is cut; a "5y" asked is ignored)


@app.get("/api/lab/mass")
def mass_view(lab: str = "1y"):
    from lab import mass
    return clean(mass.view(_mass_dir(lab)))


@app.post("/api/lab/mass/run")
def mass_run(lab: str = "1y"):
    from lab import proc

    def job(log, stop):
        proc.run("mass", _mass_dir(lab), log=log, should_stop=stop)
    return {"id": JOBS.start("mass", "Mass search (Lab)", job)["id"]}


# ---- 2.43 strategy files (lab/packs.py): upload a .json, checked against a fixed vocabulary, data only
@app.get("/api/packs")
def packs_view():
    from lab import packs
    return clean(packs.view(ROOT / "data"))


@app.get("/api/factory/rules_detail")
def factory_rules_detail(ids: str = "", lab: str = "1y"):
    """2.49 (Lab page): saved rules by id with their results split by stock / index (factory_sym.json). Read-only."""
    from lab import factory as F
    d = ROOT / "data"                                     # 3.47: one Lab (the 5-year Lab is cut)
    rules = F.load(d).get("rules", {})
    syms = F.load_by_sym(d)
    out = {}
    for i in [x for x in ids.split(",") if x][:60]:
        r = rules.get(i)
        if not r:
            out[i] = {"id": i, "missing": True}
            continue
        out[i] = {"id": i, "name": r.get("name"), "rule": r.get("rule"), "stage": r.get("stage"), "evidence": r.get("evidence"),
                  "exit": F.exit_words(r.get("exit", "")), "syms": r.get("syms"), "train": r.get("train"), "valid": r.get("valid"),
                  "hold": r.get("hold"), "by_sym": syms.get(i)}
    return clean({"lab": "1y", "rules": out, "period": F.load(d).get("period")})


@app.get("/api/packs/vocabulary")
def packs_vocabulary():
    from lab import packs
    return clean(packs.vocabulary())


@app.get("/api/lines/status")
def lines_status():
    """2.54 smart chart lines: which line book is in use and the live record (all symbols)."""
    from lab import levelbook
    out = levelbook.status(ROOT / "data")
    try:
        from webapp.live_api import engine as _eng
        lg = getattr(_eng(), "linegrade", None)
        out["live"] = lg.summary() if lg is not None else None
    except Exception:
        out["live"] = None
    return clean(out)


@app.post("/api/lines/rebuild")
def lines_rebuild():
    """Rebuild your own line book from the Mac's 1-minute history (background, one at a time)."""
    from lab import levelbook
    if not (ROOT / "data" / "history" / "NIFTY" / "minutes.parquet").exists():
        raise HTTPException(400, "No Nifty 1-minute history on this Mac yet.")
    started = levelbook.rebuild_async(ROOT / "data", log=lambda m: None)
    return {"ok": True, "started": started, "note": None if started else "already rebuilding"}


@app.post("/api/packs/upload")
async def packs_upload(req: Request, name: str = ""):
    from lab import packs
    if not str(name).lower().endswith(".json"):
        raise HTTPException(400, "A strategy file is a .json file.")
    data = await req.body()
    if len(data) > packs.MAX_BYTES:
        raise HTTPException(400, f"File too large ({packs.MAX_BYTES // 1000} KB max).")
    try:
        out = packs.store(ROOT / "data", data, name)
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    try:                                                   # the test bench picks the new rules up at once
        from webapp.live_api import engine as _eng
        _eng().charts._lib_cache = None
    except Exception:
        pass
    return clean(out)


@app.post("/api/packs/{pack_id}/on")
async def packs_on(pack_id: str, req: Request):
    from lab import packs
    b = await req.json()
    try:
        out = packs.set_on(ROOT / "data", pack_id, bool(b.get("on")))
    except KeyError:
        raise HTTPException(404, "Unknown strategy file")
    try:
        from webapp.live_api import engine as _eng
        _eng().charts._lib_cache = None
    except Exception:
        pass
    return out


# ---- stock option history: its own background worker (hours long), so Lab runs and other jobs aren't blocked
class StockHist:
    def __init__(self):
        self.st = {"status": "idle", "log": [], "done": 0, "total": 0, "started": None, "finished": None, "error": None}
        self._stop = threading.Event()
        self._t = None

    def running(self):
        return bool(self._t and self._t.is_alive())

    def start(self, months=12, syms=None, why="manual"):
        if self.running():
            raise HTTPException(409, "The stock history download is already running.")
        tok = _upstox_token()
        if not tok:
            raise HTTPException(401, "Log in to Upstox first (Live setup page). Stock option history needs Upstox Plus.")
        self._stop.clear()
        self.st = {"status": "running", "log": [], "done": 0, "total": 0, "why": why, "months": months,
                   "started": dt.datetime.now().isoformat(timespec="seconds"), "finished": None, "error": None}

        def log(m):
            self.st["log"] = (self.st["log"] + [f"{dt.datetime.now():%H:%M:%S} {m}"])[-200:]

        def prog(d, t):
            self.st["done"], self.st["total"] = d, t

        def run():
            from lab import stock_hist
            try:
                keys = stock_hist.stock_keys(ROOT / "data", syms)
                log(f"{len(keys)} F&O stocks: {', '.join(keys)}")
                stock_hist.download(tok, ROOT / "data", keys, months=months, log=log, should_stop=self._stop.is_set, progress=prog)
                self.st["status"] = "stopped" if self._stop.is_set() else "done"
            except Exception as e:
                self.st["status"], self.st["error"] = "failed", str(e) or type(e).__name__
                log("Error: " + self.st["error"])
            finally:
                self.st["finished"] = dt.datetime.now().isoformat(timespec="seconds")
        self._t = threading.Thread(target=run, daemon=True)
        self._t.start()
        return self.view()

    def stop(self):
        self._stop.set()
        return self.view()

    def view(self):
        from lab import stock_hist
        from lab.data import register_stocks
        hd = ROOT / "data" / "history"
        syms = register_stocks(ROOT / "data") or []
        have = {p.parent.name for p in hd.glob("*/meta.json")}
        expiries = sum(len(list((hd / s).glob("raw_*.parquet"))) for s in have)
        return {**{k: v for k, v in self.st.items() if k != "log"}, "log": self.st["log"][-12:], "running": self.running(),
                "stocks_on_disk": sorted(have), "expiries_on_disk": expiries, "default": stock_hist.DEFAULT}


STOCK_HIST = StockHist()


class MembersRefresh(StockHist):
    """3.47: the index members' 5-minute bars of the last idxflow.MEMBER_DAYS days (lab/idxflow.py download), once a
    day outside market hours while Dhan is logged in: the live index volume's 20-day profile and the index charts'
    volume on earlier days. It replaced the 5-year download, cut with all the 5-year code on Mandeep's order of
    11 Dec 2026 ("saari 5year wala code permanently cut karna hai abhi ke liye"). Market data only."""

    @staticmethod
    def data_day(now: dt.datetime | None = None) -> dt.date:
        """The last session whose bars are complete: today after 15:40, otherwise yesterday."""
        now = now or dt.datetime.now()
        return now.date() if now.time() >= dt.time(15, 40) else now.date() - dt.timedelta(days=1)

    def start(self, months=None, syms=None, why="manual"):
        if self.running():
            raise HTTPException(409, "The index-member refresh is already running.")
        c = _lab_cfg()
        if not (c.get("dhan_client_id") and c.get("dhan_token")):
            raise HTTPException(400, "Log in with Dhan first (System & logins).")
        from lab import dhan_token
        if dhan_token.is_dead():
            raise HTTPException(401, "The Dhan login has expired: log in with Dhan again (System & logins).")
        self._stop.clear()
        day = self.data_day()
        self.st = {"status": "running", "log": self.st.get("log", [])[-50:], "done": 0, "total": 0, "why": why,
                   "started": dt.datetime.now().isoformat(timespec="seconds"), "finished": None, "error": None,
                   "data_day": day.isoformat()}

        def log(m):
            self.st["log"] = (self.st["log"] + [f"{dt.datetime.now():%H:%M:%S} {m}"])[-200:]

        def run():
            from lab import idxflow
            from lab.dhan import Dhan
            try:
                d = Dhan(c["dhan_client_id"], c["dhan_token"])
                d.background = True                 # gives way to charts, news and movers on the shared Dhan pace
                stop = lambda: self._stop.is_set() or _market_pause()      # never during market hours
                res = idxflow.download(d, ROOT / "data", log=log, should_stop=stop, today=day)
                self.st["calls"], self.st["fetched"] = res.get("calls"), res.get("fetched")
                if not self._stop.is_set() and _market_pause():
                    self.st["status"] = "paused"
                else:
                    self.st["status"] = "stopped" if self._stop.is_set() else res.get("result", "done")
                self.st["result_day"] = day.isoformat()
            except PermissionError as e:
                self.st["status"], self.st["error"] = "token", str(e)
                log("Dhan login expired: log in with Dhan again (System & logins); the refresh resumes by itself.")
            except Exception as e:
                self.st["status"], self.st["error"] = "failed", str(e) or type(e).__name__
                log("Error: " + self.st["error"])
            finally:
                self.st["finished"] = dt.datetime.now().isoformat(timespec="seconds")
        self._t = threading.Thread(target=run, daemon=True, name="members-refresh")
        self._t.start()
        return self.view()

    def should_auto_start(self, now: dt.datetime | None = None) -> bool:
        """Once per complete session (after 15:40, or the next morning before the pause), outside market hours, with
        Dhan logged in and the day's background budget left; a failed or interrupted run tries again after 15 minutes."""
        from lab import dhan_budget, dhan_token
        c = _lab_cfg()
        if self.running() or not (c.get("dhan_client_id") and c.get("dhan_token")) or dhan_token.is_dead():
            return False
        if _market_pause() or dhan_budget.used() >= dhan_budget.DOWNLOAD_CAP:
            return False
        now = now or dt.datetime.now()
        st = self.st.get("status")
        if st in ("done", "budget") and self.st.get("result_day") == self.data_day(now).isoformat():
            return False
        if st not in ("idle", "done", "budget") and self.st.get("finished") and \
                (now - dt.datetime.fromisoformat(self.st["finished"])).total_seconds() < 900:
            return False
        return True

    def view(self):
        return {**{k: v for k, v in self.st.items() if k != "log"}, "log": self.st["log"][-12:], "running": self.running()}

    def brief(self) -> dict:
        return {"running": self.running(), "status": self.st.get("status"), "result_day": self.st.get("result_day"),
                "fetched": self.st.get("fetched")}


def _market_pause() -> bool:
    """2.95: heavy background work waits in market hours, like the nightly Lab (engine.lab_paused: config.yaml lab:
    pause_in_market)."""
    try:
        return bool(live_engine().lab_paused())
    except Exception:
        return False


MEMBERS = MembersRefresh()


@app.get("/api/factory/stocks")
def factory_stocks():
    return clean(STOCK_HIST.view())


@app.post("/api/factory/stocks/download")
async def factory_stocks_download(req: Request):
    b = await req.json() if (await req.body()) else {}
    return clean(STOCK_HIST.start(months=max(1, min(36, int(b.get("months") or 12))), syms=b.get("syms") or None))


@app.post("/api/factory/stocks/stop")
def factory_stocks_stop():
    return clean(STOCK_HIST.stop())


@app.get("/api/lab/expiry")
def lab_expiry():
    from webapp.live_api import engine as _eng
    return clean(_eng().expiry.view())


@app.get("/api/lab/eod")
def lab_eod_results():
    from lab.walk import lab_dir
    f = lab_dir(ROOT / "data") / "eod_results.json"
    if not f.exists():
        return None                      # not run yet: the page shows how to run it
    return clean(json.loads(f.read_text()))


@app.get("/api/lab/edge")
def lab_edge():
    from lab.walk import lab_dir
    f = lab_dir(ROOT / "data") / "meta.json"
    if not f.exists():
        return None                      # runs with the backtest
    return clean(json.loads(f.read_text()))


@app.post("/api/lab/dhan/test")
def lab_dhan_test():
    from lab.dhan import Dhan
    from lab import dhan_token
    c = _lab_cfg()
    if not (c.get("dhan_client_id") and c.get("dhan_token")):
        raise HTTPException(400, "Add your Dhan client ID and access token first.")
    try:
        p = Dhan(c["dhan_client_id"], c["dhan_token"]).profile()
    except PermissionError as e:
        raise HTTPException(401, str(e))
    except Exception as e:
        raise HTTPException(502, f"Dhan did not answer: {e}")
    if dhan_token.plan_active(p):                      # 3.40: it works: a stale "expired" mark (plan lapsed, then renewed) goes
        dhan_token.clear_dead(c["dhan_token"])
    return {"ok": True, "profile": {k: p.get(k) for k in ("dhanClientId", "tokenValidity", "activeSegment", "dataPlan", "dataValidity")},
            "token": _dhan_token_status()}


@app.post("/api/lab/dhan/renew")
def lab_dhan_renew():
    """Renew now (to check that auto-renew works with this token). 4.08: a token of the automatic login cannot be renewed,
    a new one is made."""
    from lab import dhan_token
    r = dhan_token.maybe_renew(force=True, log=lambda m: None)
    st = dhan_token.status()
    if r not in ("renewed", "auto"):
        raise HTTPException(400, st.get("error") or (st.get("auto") or {}).get("last_error")
                            or "No new token: the last login was less than five minutes ago, or automatic login is off.")
    return {"ok": True, "token": st}


@app.post("/api/lab/dhan/auto")
async def lab_dhan_auto_on(req: Request):
    """Turn on TOTP automatic login: checks the PIN + key with Dhan first, then keeps them in the macOS Keychain."""
    from lab import dhan_auto, dhan_token
    b = await req.json()
    pin = str(b.get("pin") or "").strip()
    try:
        secret = dhan_auto.clean_secret(str(b.get("secret") or ""))
    except Exception:
        raise HTTPException(400, "That TOTP key doesn't look right: copy the text key shown under Dhan's QR code (letters A-Z and digits 2-7).")
    if len(secret) < 16:                                   # 3.51: a 6-digit Authenticator code is not the key
        raise HTTPException(400, "That is too short for a TOTP key: paste the long text key shown under Dhan's QR code, "
                                 "not the 6-digit code from the Authenticator.")
    if not pin.isdigit() or not 4 <= len(pin) <= 8:
        raise HTTPException(400, "The Dhan PIN is the 4-6 digit number you use to log in to Dhan.")
    cid = _lab_cfg().get("dhan_client_id")
    if not cid:
        raise HTTPException(400, "Save your Dhan client ID first.")
    try:
        with dhan_token.LOCK:
            res = dhan_auto.generate(cid, pin, secret)
            save_user_settings({"lab.dhan_token": res["token"]})
    except dhan_auto.AuthRefused as e:
        raise HTTPException(400, f"Dhan refused this PIN / TOTP key ({e}). Nothing was saved. Check: the client ID is the "
                                 "10-digit number on your Dhan profile; the PIN is the one you log in to Dhan with; the key is "
                                 "the text under the latest QR (after Disable / Set-up TOTP only the newest key works); TOTP "
                                 "is confirmed on web.dhan.co. If you just confirmed it, wait until your Authenticator shows "
                                 "a new code, then try again. Check key shows the code the app makes from the key: it must match your "
                                 "Authenticator.")
    except Exception as e:
        raise HTTPException(502, str(e))
    try:
        where = dhan_auto.store(pin, secret)        # 3.75: the Keychain only; no file fallback
    except Exception as e:
        raise HTTPException(500, f"The new Dhan token works, but the PIN and key could not be kept for automatic login: {e}")
    dhan_auto._set_state({"blocked": None, "last_error": None, "where": where,
                          "last_login": dt.datetime.now().strftime("%d %b %H:%M")})
    return {"ok": True, "where": where, "token": dhan_token.status()}


@app.post("/api/lab/dhan/totp-check")
async def lab_dhan_totp_check(req: Request):
    """3.51: the 6-digit code the app makes from a TOTP key right now, to compare with the Authenticator app (Mandeep,
    11 Dec 2026: "Invalid TOTP" with the key typed in). Local only: nothing goes to Dhan, nothing is saved, the key is
    not echoed back."""
    from lab import dhan_auto
    b = await req.json()
    try:
        r = dhan_auto.check_key(str(b.get("secret") or ""))
    except Exception:
        raise HTTPException(400, "Paste the long text key shown under Dhan's QR code (letters A-Z and digits 2-7), "
                                 "not the 6-digit code.")
    return {**r, "mac_time": dt.datetime.now().strftime("%H:%M:%S")}


@app.delete("/api/lab/dhan/auto")
def lab_dhan_auto_off():
    from lab import dhan_auto
    dhan_auto.clear()
    return {"ok": True}


@app.get("/dhan/login")
def dhan_login():
    """Log in with Dhan: API key + secret (12 months) -> Dhan's own login page -> back to /dhan/callback."""
    from fastapi.responses import HTMLResponse, RedirectResponse
    from lab import dhan_token
    c = _lab_cfg()
    if not (c.get("dhan_client_id") and c.get("dhan_api_key") and c.get("dhan_api_secret")):
        return HTMLResponse(_dhan_page("Add your Dhan API key first", "Strategy desk → Dhan keys: client ID, API key and API secret "
                                       "(web.dhan.co → Profile → DhanHQ Trading APIs → API Key, redirect URL "
                                       f"<code>{dhan_token.CALLBACK}</code>).", ok=False))
    try:
        return RedirectResponse(dhan_token.consent_url(c["dhan_client_id"], c["dhan_api_key"], c["dhan_api_secret"]))
    except Exception as e:
        return HTMLResponse(_dhan_page("Dhan login could not start", str(e), ok=False))


@app.get("/dhan/callback")
def dhan_callback(tokenId: str | None = None, tokenid: str | None = None):
    from fastapi.responses import HTMLResponse
    from lab import dhan_token
    tid = tokenId or tokenid
    if not tid:
        return HTMLResponse(_dhan_page("Dhan login was cancelled", "No tokenId came back from Dhan.", ok=False))
    c = _lab_cfg()
    try:
        with dhan_token.LOCK:
            res = dhan_token.consume(tid, c["dhan_api_key"], c["dhan_api_secret"])
            ch = {"lab.dhan_token": res["token"]}
            if res.get("client_id") and not c.get("dhan_client_id"):
                ch["lab.dhan_client_id"] = str(res["client_id"])
            save_user_settings(ch)
    except Exception as e:
        return HTMLResponse(_dhan_page("Dhan login failed", str(e), ok=False))
    exp = dhan_token.status().get("expires")
    return HTMLResponse(_dhan_page("Logged in to Dhan", f"Token saved{f' (valid till {exp})' if exp else ''}. "
                                   "The index-member refresh, news and movers resume by themselves. You can close this tab.", ok=True))


def _dhan_page(title, body, ok=True):
    import html as _h
    color = "#1E8A5A" if ok else "#C23B32"
    return (f"<!doctype html><meta charset=utf-8><title>{_h.escape(title)}</title><body style='font-family:system-ui;max-width:640px;"
            f"margin:60px auto;padding:0 16px'><h2 style='color:{color}'>{_h.escape(title)}</h2><p>{body}</p>"
            f"<p><a href='/#/desk'>Back to Stockway</a></p></body>")


def _dhan_token_status():
    try:
        from lab import dhan_token
        return dhan_token.status()
    except Exception:
        return None


def _upstox_token():
    from live.upstox import TokenStore
    rec = TokenStore(ROOT / "data" / "upstox_token.json").load()
    return rec and rec.get("access_token")


@app.post("/api/lab/upstox/test")
def lab_upstox_test():
    from lab.upstox_hist import UpstoxHistory, PlusRequired
    tok = _upstox_token()
    if not tok:
        raise HTTPException(401, "Log in to Upstox first (Live setup page).")
    try:
        up = UpstoxHistory(tok)
        ex = {s: up.expiries(s) for s in ("NIFTY", "BANKNIFTY")}
    except PlusRequired as e:
        raise HTTPException(402, str(e))
    except PermissionError as e:
        raise HTTPException(401, str(e))
    except Exception as e:
        raise HTTPException(502, f"Upstox did not answer: {e}")
    return {"ok": True, "expiries": {s: {"n": len(v), "first": v[0] if v else None, "last": v[-1] if v else None}
                                     for s, v in ex.items()}}


@app.post("/api/lab/download")
async def lab_download_start(req: Request):
    body = await req.json() if (await req.body()) else {}
    c = _lab_cfg()
    years = int(c.get("years") or 3)
    has_dhan = bool(c.get("dhan_client_id") and c.get("dhan_token"))
    source = body.get("source") or ("upstox" if _upstox_token() or not has_dhan else "dhan")
    if source == "upstox":
        from lab.upstox_hist import download as up_download
        tok = _upstox_token()
        if not tok:
            raise HTTPException(401, "Log in to Upstox first (Live setup page). Historical option data needs Upstox Plus.")

        def up_job(log, stop):
            _clear_synthetic()
            end = dt.date.today() - dt.timedelta(days=1)
            from lab import histwin as _hw                # 3.58: the recorded days only (lab.years no longer reaches back)
            start = _hw.floor(dt.date(end.year - years, end.month, 1))
            log(f"Downloading 1-minute Nifty and Bank Nifty options from Upstox ({start:%d %b %Y} to {end:%d %b %Y}: the recorded days)")
            up_download(tok, ROOT / "data", start=start, end=end, log=log, should_stop=stop,
                        progress=_lab_progress(log, "Downloading history"))
        return {"id": JOBS.start("lab_download", "Downloading option history from Upstox", up_job)["id"]}
    from lab.dhan import Dhan
    from lab.data import download
    if not has_dhan:
        raise HTTPException(400, "Log in to Upstox (Plus) or add Dhan keys first.")

    def job(log, stop):
        _clear_synthetic()
        d = Dhan(c["dhan_client_id"], c["dhan_token"])
        d.background = True                     # 2.38: a bulk download gives way to screens, news and movers
        end = dt.date.today() - dt.timedelta(days=1)
        from lab import histwin as _hw                    # 3.58: the recorded days only (lab.years no longer reaches back)
        start = _hw.floor(dt.date(end.year - years, end.month, 1))
        log(f"Downloading 1-minute Nifty and Bank Nifty options ({start:%d %b %Y} to {end:%d %b %Y}: the recorded days)")
        download(d, ROOT / "data", start=start, end=end, log=log, should_stop=stop,
                 progress=_lab_progress(log, "Downloading history"))
    return {"id": JOBS.start("lab_download", "Downloading option history from Dhan", job)["id"]}


@app.post("/api/lab/backtest")
def lab_backtest_start():
    from lab.walk import run_all
    c = _lab_cfg()
    ucfg = {k: float(c[k]) for k in ("capital", "risk_pct", "alloc_pct") if c.get(k)}

    def job(log, stop):
        run_all(ROOT / "data", ucfg, log=log, should_stop=stop)
        _lab_reload()
    return {"id": JOBS.start("lab_backtest", "Testing strategies on history", job)["id"]}


@app.post("/api/lab/demo")
def lab_demo_start():
    from lab.data import have_data
    from lab.synth import generate
    from lab.walk import run_all
    if any(v["months"] for v in have_data(ROOT / "data").values()) and not (ROOT / "data" / "history" / "SYNTHETIC").exists():
        raise HTTPException(400, "Real history is already downloaded. The demo would replace it, so it is disabled.")

    def job(log, stop):
        log("Step 1/5: making 15 months of synthetic (fake) option data for a demo")
        _clear_synthetic()
        generate(ROOT / "data", dt.date(2025, 1, 1), dt.date(2026, 3, 31))
        run_all(ROOT / "data", {"train_months": 4}, log=log, should_stop=stop)
        _lab_reload()
    return {"id": JOBS.start("lab_backtest", "Demo backtest on synthetic data", job)["id"]}


@app.get("/api/lab/desk")
def lab_desk(source: str | None = None):
    from webapp.live_api import engine as _eng
    return clean(_eng().desk.view(source))


# ----------------------------------------------------------------- live scanner
from webapp.live_api import engine as live_engine, router as live_router  # noqa: E402
from live import errlog  # noqa: E402  3.92: the day's error journal (never hidden)

app.include_router(live_router)


@app.on_event("startup")
def _start_live():
    threading.Thread(target=live_engine, daemon=True).start()   # starts the 9:00 auto-start watcher


def _warm_board():
    from live import bench
    e = live_engine()
    src = e.source or e.cfg()["live"].get("source") or "upstox"
    bench.day_groups(bench.db_for(e.store), src, 60, e.clock.now().date().isoformat())


@app.on_event("startup")
def _warm_views():
    """2.94: the screens that read the most (Daily Radar status, Strategy board, Trade journeys) are worked out once in
    the background right after the start, so the first visit after a restart doesn't wait for them."""
    import sys
    if "pytest" in sys.modules:
        return

    def go():
        time.sleep(5)
        for f in (status, _warm_board, lambda: paths_view(60)):
            try:
                f()
            except Exception:
                pass
    threading.Thread(target=go, daemon=True, name="warm-views").start()


# ----------------------------------------------------------------- UI
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def _dhan_main_view(e):
    """3.85: Dhan as the main live feed (live/feeds.py router + live/dhanmain.py): health, instruments, where ticks came
    from, Dhan vs Upstox cross-check. None when Upstox is the only feed."""
    try:
        f = getattr(e, "feed", None)
        v = (f.view() or {}).get("dhan") if f is not None and hasattr(f, "view") else None
        if v:
            return v
        from live.feeds import dhan_cfg
        return {"off": True, "rule_on": bool(dhan_cfg().get("main"))}
    except Exception:
        return None


# ---- System page: every connection, what it is for, its health, all logins, and the no-clash checks
APP_STARTED = time.time()
ROLES = {
    "upstox": ["3.85: the BACKUP live feed (Dhan is the main one): live prices of indices, 218 F&O stocks and ~1,900 "
               "options, and the option greeks / IV added to Dhan's prices; carries every price when Dhan goes quiet",
               "Live prices of indices, 218 F&O stocks and ~1,900 options (the live scanner, alerts, paper trades)",
               "Option chains, today's instrument list, 1-year daily candles",
               "3.79: when a directional alert with an option idea fires, that option is subscribed to this stream "
               "and seeded in the background, then kept for 15 minutes (rules/alert_stream.json) - at most 12 alert "
               "options at once, inside the ~1,900 option budget; it is not pinned (a paper trade that takes it "
               "holds it live on its own)",
               "Data vault (2.31): a full option chain of every F&O stock every 30 minutes, only with spare calls",
               "Login: once a day (Upstox rule)"],
    "dhan": ["3.85: the MAIN live price feed (rules/feeds.json dhan): Live Market Feed in its own process, 2 of Dhan's 5 "
             "connections (5,000 instruments each) - every index, F&O stock, future and the options Upstox streams, plus "
             "every stock's strikes +-3 and the indices' +-12 that Upstox's budget leaves out; Upstox is the backup",
             "200-level order book of Nifty / Bank Nifty futures (live); 3.86: 3 more 200-level sockets follow the newest "
             "alerts' stocks and one 20-level socket carries up to 50 books (in-play, nazar, recent alerts) - recorded to "
             "data/book/ and kept on each alert (record only)",
             "3.87: option chains (3.91: at most 9 in any 2 minutes - Dhan answers ten and refuses the eleventh whatever the gap; a rest after any \"too many\"): delta, gamma, theta, vega and IV for the options only "
             "Dhan streams (Upstox's own options keep Upstox's greeks)",
             "3.89: the closing auction (CAS Live Feed, 15:28-15:45, recorded to data/cas/), Dhan's technical values and "
             "company info (recorded), a first quote for the options only Dhan streams; not used: Expired Options "
             "(your 11 Dec order), any trading / account API, the US stocks feed", "News headlines and market movers (live)",
             "3.83: options feed in shadow (rules/dhan_feed.json): one Live Market Feed connection (Dhan allows 5 x 5,000 "
             "instruments) streams every F&O stock's strikes +-3 and the indices' +-12, near expiry, and records them with "
             "Upstox's quote next to them (data/dhanfeed/); nothing alerts or trades on it",
             "Index members' 5-minute bars of the last few months, once a day (the live index volume; 3.47: the 5-year "
             "history is cut)",
             "Chart candles for every timeframe (1-min to monthly, years back; cached on the Mac, older bars as you scroll)",
             "Login: automatic with TOTP"],
    "claude": ["Why-notes on alerts, hourly market notes, Ask Stockway", "Strategy ideas and ebook / transcript reading for the Lab",
               "Login: Claude Code on this Mac (Terminal: claude)"],
    "telegram": ["Alerts and important notices on your phone (token expired, live data stopped)"],
    "yahoo": ["World markets, India VIX history, global context (free, no login)",
              "All-time and 52-week highs / lows of the indices; chart history when Dhan isn't available",
              "Daily Radar: 10 years of daily prices for Bank Nifty, Nifty 50, Fin Nifty, Nifty Next 50 and Sensex "
              "(2.67; one small download per index after the close)"],
    "official": ["RBI press releases and notifications, SEBI orders and circulars, Government (PIB) releases, NSE circulars, "
                 "BSE notices (free RSS feeds, no login)", "Event risk on every alert; a new high-impact item to Telegram"],
    "kite": ["2.52: backup live feed and cross-check for Upstox: the same instruments, compared every few seconds; takes over "
             "when Upstox goes quiet only if you switch failover on (Live setup)", "Market data only: never orders",
             "Limits: 3,000 instruments per connection, 3 connections; Kite Connect ₹500 / month",
             "Login: once a day (Zerodha ends it at 6:00 AM)"],
    "stream": ["2.51: open charts get each new price from this app over a websocket (about 0.1 s), instead of asking every "
               "2 seconds", "Reads the app's own prices: no new connection to any broker, no login"],
    "nse": ["Insider trades and company filings, F&O ban list, end-of-day files (free, no login)",
            "Upcoming results / board meetings (event calendar, every 6 hours): warnings on alerts",
            "4.07: one daily candle of every share and index, and the stock options' closing prices, for the Swing pages: three "
            "small files after 18:15, the first time every day since January 2022 (about ten minutes)"],
}


def _ago(ts):
    if not ts:
        return None
    s = time.time() - float(ts)
    return f"{int(s)} s ago" if s < 120 else f"{int(s // 60)} min ago" if s < 7200 else f"{s / 3600:.1f} h ago" if s < 172800 else f"{s / 86400:.0f} days ago"


def _svc(id_, name, status, detail, **kw):
    return {"id": id_, "name": name, "status": status, "detail": detail, "roles": ROLES.get(id_, []), **kw}


def _perf_view():
    """2.38: how quickly the app answers, the Lab's last run (own process or not) and the Dhan download giving way."""
    try:
        from lab import dhan_budget, proc
        from webapp import perf
        return {**perf.view(), "lab_last": dict(proc.LAST) or None, "dhan_gave_way": dhan_budget.gave_way()}
    except Exception as ex:
        return {"error": str(ex)[:160]}


@app.get("/api/system")
def system_view():
    from lab import dhan_auto, dhan_budget, dhan_token
    from live import selfcheck
    from webapp.live_api import engine as _eng
    from webapp import perf as _perf
    mark = _perf.Marks("system")                         # 2.94: which piece of this page is slow
    e = _eng()
    c = cfg()
    lc = e.cfg()["live"]
    svcs = []
    # Upstox
    rec = e.tokens.load() if e.tokens else None
    feed = getattr(e, "feed", None)
    tick = getattr(e.state, "last_tick", 0) if getattr(e, "state", None) else 0
    if not (lc.get("upstox_api_key") and lc.get("upstox_api_secret")):
        st, msg = "bad", "API key and secret not set (Live setup)"
    elif not rec:
        st, msg = "warn", "Not logged in today: Log in with Upstox (needed before 9:15)"
    elif e.running and feed is not None and not getattr(feed, "connected", True):
        st, msg = "bad", "Logged in, but the live feed is disconnected (reconnecting)"
    else:
        st, msg = "ok", (f"Logged in{' as ' + rec.get('user_name') if rec.get('user_name') else ''}, valid till "
                         f"{str(rec.get('expires_at', ''))[11:16]} tomorrow" if rec else "")
    svcs.append(_svc("upstox", "Upstox", st, msg, logged_in=bool(rec), scanner=e.status.get("state"),
                     scanner_msg=e.status.get("message"), last_tick=_ago(tick), streaming=len(getattr(e, "opt_subs", None) or [])))
    # Dhan
    tk, au = dhan_token.status(), dhan_auto.status()
    lab = c.get("lab") or {}
    if not lab.get("dhan_client_id"):
        st, msg = "bad", "Client ID not set"
    elif tk.get("dead") and not (au.get("on") and not au.get("blocked")):
        st, msg = "bad", "Token expired: turn on automatic login (TOTP) or paste a new token"
    elif au.get("blocked"):
        st, msg = "bad", f"Automatic login stopped: {au.get('last_error')}"
    elif tk.get("dead"):
        st, msg = "warn", "Token expired: automatic login is making a new one"
    elif tk.get("expires"):
        st, msg = "ok", f"Token valid till {tk['expires']} ({tk.get('hours_left')} h); " + (
            "a new one is made by itself once a day, after the close" if au.get("on") else "renews by itself")
    else:
        st, msg = ("warn", "No token yet") if not dhan_token.latest() else ("ok", "Token saved")
    dp = getattr(e, "depth", None)
    intel = getattr(e, "dhan_intel", None)
    svcs.append(_svc("dhan", "Dhan (Data API Pro)", st, msg, token=tk, auto=au, client_id=("••••" + str(lab["dhan_client_id"])[-4:]) if lab.get("dhan_client_id") else None,   # 3.75: masked
                     calls_today=dhan_budget.used(), cap=dhan_budget.DAY_LIMIT,
                     depth={k: v for k, v in (dp.status.items() if dp else [])},
                     book=(e.book.state() if getattr(e, "book", None) is not None else None),                 # 3.86
                     chains=(e.dhanchain.view() if getattr(e, "dhanchain", None) is not None else None),      # 3.87
                     records=(e.dhanrec.view() if getattr(e, "dhanrec", None) is not None else None),         # 3.89
                     cas=(e.dhancas.view() if getattr(e, "dhancas", None) is not None else None),             # 3.89
                     next_expiry=(e.nextexp.view() if getattr(e, "nextexp", None) is not None else None),     # 4.04
                     news_movers=("on" + (f", no answer from Dhan for {intel.missing()}" if intel.missing() else "") if intel else "off"),   # 3.95
                     movers_at=_ago(getattr(intel, "movers_at", 0)) if intel else None,
                     options_feed=(e.dhanfeed.view() if getattr(e, "dhanfeed", None) is not None else None),   # 3.83 shadow
                     main_feed=_dhan_main_view(e),                                                            # 3.85
                     intel_errors=dict(getattr(intel, "errors", {}) or {}) if intel else {},
                     errors_today=errlog.today("Dhan")))                                              # 3.92: never hidden
    # Claude
    ai = e.ai
    on = ai.enabled()
    err = ai.last_error
    svcs.append(_svc("claude", "Claude (AI)", "ok" if on and not err else "warn" if on else "off",
                     (err if err else f"{ai.label()} ready") if on else "Not set: Data & settings → AI",
                     used=ai.used, provider=ai.provider(),
                     routing=(e.cfg().get("ai") or {}).get("routing") is not False,
                     tasks={k: {"n": v["n"], "avg_s": round(v["secs"] / max(1, v["n"]), 1), "model": v.get("model"),
                                "tier": v.get("tier"), "error": v.get("error")} for k, v in (getattr(ai, "tasks", {}) or {}).items()}))
    # Telegram
    try:                                                   # 2.52: Kite backup feed + cross-check
        lc_ = e.cfg()["live"]
        ktok = e.kite_tokens.load()
        rv = e.feed.view() if getattr(e, "feed", None) is not None and hasattr(e.feed, "view") else None
        kb = (rv or {}).get("backup") or {}
        cr = (rv or {}).get("cross") or {}
        if not lc_.get("kite_api_key"):
            kst, kmsg = "off", "Not set up (optional): Live setup → Kite"
        elif not ktok:
            kst, kmsg = "warn", "Log in with Kite today (Live setup) to start the backup feed"
        elif rv is None:
            kst, kmsg = "ok", f"Logged in as {ktok.get('user')}; starts with the live scanner"
        else:
            kst = "ok" if kb.get("connected") else "warn"
            kmsg = (f"{kb.get('message') or ''}"
                    + (f" · cross-check: {cr.get('match_pct')}% of {cr.get('compared')} prices agree, "
                       f"Upstox behind on {cr.get('upstox_behind')}" if cr.get("compared") else "")
                    + f" · failover {rv.get('failover')}" + (f" · now from {rv.get('active')}" if rv.get("active") == "Kite" else ""))
        svcs.append(_svc("kite", "Kite (Zerodha) backup feed", kst, kmsg, logged_in=bool(ktok)))
    except Exception:
        pass
    try:                                                   # 2.51: the chart's live stream (inside the app)
        from live import stream as _ST
        sv = _ST.view()
        svcs.append(_svc("stream", "Chart live stream (inside the app)", "ok" if e.running else "off",
                         f"{sv['open']} chart(s) open · {sv['served']:,} prices sent · checks every {sv['every_ms']} ms"
                         + ("" if e.running else " · starts with the live scanner"), **sv))
    except Exception:
        pass
    svcs.append(_svc("telegram", "Telegram", "ok" if e.telegram.enabled() else "off",
                     "Messages go to your phone" if e.telegram.enabled() else "Not set: Data & settings → Telegram"))
    # Yahoo / world
    wu = getattr(e.world, "updated", {}) or {}
    last = max([v for v in wu.values() if v] or [0])
    svcs.append(_svc("yahoo", "Yahoo Finance", "ok" if last and time.time() - last < 3 * 3600 else "warn",
                     f"World data updated {_ago(last)}" if last else "Not fetched yet", updated=_ago(last)))
    ins = getattr(getattr(e, "insiders", None), "updated", None)
    cal = getattr(getattr(e, "context", None), "events_cal", None) or []
    cal_at = ((getattr(getattr(e, "context", None), "updated", None) or {}).get("events"))
    cal_txt = (f" · results calendar: {len(cal):,} board meetings ({sum(1 for x in cal if x.get('results')):,} results), "
               f"updated {_ago(cal_at)}" if cal else " · results calendar: not loaded yet")
    try:                                                                          # 4.07: the Swing pages' daily files
        sw = e.swing_account().status()
        sw_txt = f" · swing candles up to {sw['day'] or 'not read yet'}" + (", reading now" if sw["loading"] else "") + (
            f" · swing error: {sw['error']}" if sw["error"] else "")
    except Exception as ex:
        sw, sw_txt = {"error": True}, f" · swing: {str(ex)[:120]}"
    svcs.append(_svc("nse", "NSE (free files)", "ok" if ins and time.time() - ins < 2 * 86400 and not sw.get("error") else "warn",
                     (f"Filings read {_ago(ins)}" if ins else "Not read yet") + cal_txt + sw_txt, updated=_ago(ins)))
    # 2.35 official feeds (event engine)
    evs = getattr(e, "events", None)
    if evs is not None:
        srcs = list(evs.status.items())
        ok = sum(1 for _, v in srcs if v.get("ok"))
        bad_src = [n for n, v in srcs if v.get("ok") is False]
        st = "warn" if not srcs else "ok" if not bad_src else "warn"
        msg = (f"{ok} of {len(srcs)} feeds read, last {_ago(max(v.get('at') or 0 for _, v in srcs))}"
               + (f"; not reachable: {', '.join(bad_src)}" if bad_src else "")) if srcs else "First read within a minute of starting"
        svcs.append(_svc("official", "Official feeds (RBI, SEBI, Govt, NSE, BSE)", st, msg,
                         sources=[{"name": n, **v} for n, v in srcs]))
    mark("services")
    # jobs
    mb = MEMBERS.brief()                                  # 3.47: the index-member refresh (the 5-year download is cut)
    cur = JOBS.current or {}
    from lab import factory
    from webapp import memo
    try:                                                  # 2.94: the 5 MB results file is parsed only when it changes
        ff = ROOT / "data" / "lab" / "factory.json"
        lab_last = memo.memo("lab_updated", memo.stamp(ff), lambda: factory.load(ROOT / "data").get("updated"))
    except Exception:
        lab_last = None
    jobs = {"scheduler_age_s": time.time() - _sched["tick"] if _sched.get("tick") else None}
    job_rows = [
        {"name": "Live scanner", "state": e.status.get("state"), "detail": e.status.get("message")},
        {"name": "Index members refresh (Dhan)", "state": "running" if mb.get("running") else mb.get("status"),
         "detail": (f"last complete day {mb['result_day']}, {mb.get('fetched') or 0} stocks updated" if mb.get("result_day")
                    else "once a day outside market hours, after the Dhan login") + f" · {dhan_budget.used():,} Dhan calls today"},
        {"name": "Strategy Lab research", "state": cur.get("status") if cur.get("kind", "").startswith("factory") else "idle",
         "detail": f"last result {lab_last[:16].replace('T', ' ')}" if lab_last else "no run yet"},
        {"name": "Other job", "state": cur.get("status") if cur and not cur.get("kind", "").startswith("factory") else "idle",
         "detail": cur.get("label") if cur and not cur.get("kind", "").startswith("factory") else ""},
    ]
    from lab import proc as _lp                          # 2.80: the automatic (nightly) Lab work and its market pause
    st_ = dict(_lp.STATE)
    if st_:
        job_rows.append({"name": "Nightly Lab (automatic)", "state": "paused" if st_.get("paused") else "running",
                         "detail": (f"{st_.get('job')}: " + (
                             "waiting for the market to close" if st_.get("waiting") else
                             f"paused for market hours since {time.strftime('%H:%M', time.localtime(st_.get('paused_at') or time.time()))}; "
                             "continues after the close, nothing lost" if st_.get("paused") else
                             f"running since {time.strftime('%H:%M', time.localtime(st_.get('since') or time.time()))}"))})
    # recent problems from the app log (last hour)
    import re as _re
    now = dt.datetime.now()
    probs = {}
    for line in list(e.logs)[-400:]:
        m = _re.match(r"(\d\d):(\d\d):(\d\d)\s+(.*)", line)
        if not m or not _re.search(r"fail|error|rejected|refused|stopped|disconnected", m.group(4), _re.I):
            continue
        if _re.search(r" error \(\d+x today\): ", m.group(4)):
            continue                                 # 3.92: a journal line - the journal below lists it (with its count)
        t = now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=int(m.group(3)))
        if (now - t).total_seconds() > 3600 or (now - t).total_seconds() < -60:
            continue
        key = _re.sub(r"\d+", "#", m.group(4))[:70]
        p = probs.setdefault(key, {"text": m.group(4)[:180], "n": 0, "last": line[:8]})
        p["n"] += 1
        p["last"], p["text"] = line[:8], m.group(4)[:180]
    for r in errlog.today():                     # 3.92: every error of the day stays listed (the log scan: last hour)
        key = r["source"] + ": " + r["text"][:60]
        probs[key] = {"text": f"{r['source']}: {r['text']}"[:180], "n": r["n"], "last": r["last"], "first": r["first"]}
    mark("jobs and log")
    # 2.94: the static checks (settings, rule files, the Lab's reports) at most once a minute; the live ones every call
    checks = memo.memo("static_checks", None, lambda: selfcheck.static_checks(e.cfg()), ttl=60)
    mark("checks (settings and reports)")
    checks = checks + selfcheck.runtime_checks(e, ROOT / "data", jobs)
    mark("checks (live)")
    bad = [x for x in svcs if x["status"] == "bad"] + [x for x in checks if x["ok"] is False]
    warn = [x for x in svcs if x["status"] == "warn"]
    free = shutil.disk_usage(ROOT / "data").free / 1e9
    bullets, rules_ = _registry_list(), _rules_check()
    mark("bullets and rules")
    vault = _vault_view(e)
    mark("data vault")
    health = e.health.view() if getattr(e, "health", None) is not None else None
    events = _events_view(e)
    mark("health and events")
    return clean({"version": RUNNING_VERSION, "up_since": _ago(APP_STARTED), "free_gb": round(free, 1),
                  "overall": "bad" if bad else "warn" if warn else "ok", "services": svcs, "jobs": job_rows,
                  "checks": checks, "problems": sorted(probs.values(), key=lambda p: p["last"], reverse=True)[:25],
                  "bullets": bullets, "rules": rules_, "vault": vault, "health": health,
                  "perf": {**_perf_view(), "guard": _speed_view(e)},
                  "events": events})


def _speed_view(e):
    """3.13: the speed guard's budgets (live/speedguard.py): what each live part takes now and today vs its budget."""
    try:
        g = getattr(e, "speed", None)
        if g is None:
            return None
        v = g.view()
        if not v.get("day"):                                 # not checked yet today: the last saved day
            from live import speedguard
            d = Path(e.data_dir) / speedguard.FOLDER
            fs = sorted(d.glob("????-??-??.json")) if d.exists() else []
            if fs:
                v = {**json.loads(fs[-1].read_text()), "saved_day": True}
        return v
    except Exception as ex:
        return {"error": str(ex)[:160]}


def _events_view(e):
    try:
        v = e.events.view() if getattr(e, "events", None) is not None else None
        return {"sources": v["sources"], "error": v.get("error")} if v else None
    except Exception as ex:
        return {"error": str(ex)[:160], "sources": []}


def _vault_view(e):
    from webapp import memo
    try:                                                  # 2.94: the recording folders are measured at most every 30 s
        return memo.memo("vault_view", None, e.vault_view, ttl=30)
    except Exception as ex:
        return {"error": str(ex)[:160]}


def _registry_list():
    from live import registry
    return registry.view()


def _rules_check():
    from lab import rules
    return rules.check()


@app.get("/api/registry")
def registry_view():
    """The bullet catalogue (live/registry.py) for the screens."""
    from live import registry
    return {"kinds": registry.view()}


@app.post("/api/system/check")
def system_check():
    """Live checks against each service (one small call each; no AI call, no Telegram message)."""
    from lab import dhan_token
    from lab.dhan import Dhan
    from webapp.live_api import engine as _eng
    e = _eng()
    out = []
    t0 = time.time()
    try:
        if not e.tokens.load():
            out.append({"id": "upstox", "ok": None, "detail": "not logged in today"})
        else:
            from live.upstox import UpstoxREST
            rest = getattr(e, "rest", None) or UpstoxREST(e.tokens.load()["access_token"])   # the scanner's own client if running
            p = rest.profile()
            out.append({"id": "upstox", "ok": True, "detail": f"answered as {p.get('user_name') or p.get('user_id') or 'you'} ({time.time() - t0:.1f} s)"})
    except Exception as ex:
        out.append({"id": "upstox", "ok": False, "detail": str(ex)[:160]})
    t0 = time.time()
    c = _lab_cfg()
    try:
        if not (c.get("dhan_client_id") and dhan_token.latest()):
            out.append({"id": "dhan", "ok": None, "detail": "no token"})
        else:
            p = Dhan(c["dhan_client_id"], dhan_token.latest()).profile()
            out.append({"id": "dhan", "ok": True, "detail": f"answered ({time.time() - t0:.1f} s), data plan: {p.get('dataPlan') or '–'}"})
    except Exception as ex:
        out.append({"id": "dhan", "ok": False, "detail": str(ex)[:160]})
    return {"checks": out, "at": dt.datetime.now().strftime("%H:%M:%S")}


@app.middleware("http")
async def _no_stale_ui(request, call_next):
    """The browser must re-check the app's own files on every load, so an update is never hidden by its cache.
    2.38: every /api call is timed (webapp/perf.py), so slow screens show on the System page."""
    t0 = time.perf_counter()
    p = request.url.path
    tok = None
    try:                                         # 3.82: a call still running after 1 s gets a look at every thread
        from webapp import perf
        tok = perf.begin(request.method, p)
    except Exception:
        pass
    try:
        resp = await call_next(request)
    finally:
        try:
            look = perf.end(tok) if tok is not None else None
        except Exception:
            look = None
    try:
        from webapp import perf
        perf.record(request.method, p, request.url.query, (time.perf_counter() - t0) * 1000, resp.status_code, look)
    except Exception:
        pass
    if p == "/" or (p.startswith("/static/") and not p.startswith(("/static/vendor/", "/static/lib/"))):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/", response_class=HTMLResponse)
def index():
    """index.html with ?v=<version> on the app's own CSS/JS, so every update loads fresh files."""
    from fastapi.responses import HTMLResponse as _H
    v = (ROOT / "VERSION").read_text().strip() if (ROOT / "VERSION").exists() else str(int(time.time()))
    html = (STATIC / "index.html").read_text()
    for f in ("app.css", "app.js", "live.js", "swing.js"):
        html = html.replace(f'/static/{f}"', f'/static/{f}?v={v}"')
    return _H(html, headers={"Cache-Control": "no-cache"})
