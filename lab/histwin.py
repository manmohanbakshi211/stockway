"""3.57 History window (gun): research and analysis read history only from the first live recorded day.

Mandeep, 11 Dec 2026, 01:04: "saari 5year wala code permanently cut karna hai abhi ke liye or bas live recorded days";
17:18, to the readers 3.47 missed (scenario engine, candle forecast, pattern stats, Time Machine since 2022): "haan sahi
kardo". The date is a bullet (rules/history_window.json research_from). Every research reader of data/history goes
through here: minutes() for the 1-minute files, frame() for daily tables, since() / since_ts() for downloads and
filters. The chart's own display of older candles is not research and does not use this.

3.58 (Mandeep, 18:36: "yes purana sab fix karo", to also cutting the Strategy Lab's 3-year bar table): lab_cut() for
the Lab's bar table (data/lab/factory_bars.parquet) and every job that learns from it, files() for the option-history
files, floor() for every download start, split() for a train / test date inside the window. A Lab job on fewer
recorded days than lab_min_days (a bullet) raises TooFew before it saves anything, so its earlier results stay."""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

RULES = Path(__file__).resolve().parents[1] / "rules" / "history_window.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DEFAULT = dt.date(2026, 11, 4)
_C: dict = {}


def cfg() -> dict:
    try:
        m = RULES.stat().st_mtime
        if _C.get("m") != m:
            _C.update(m=m, c=json.loads(RULES.read_text()))
        return _C["c"]
    except Exception:
        return {"research_from": DEFAULT.isoformat()}


TEST_OPEN = "STOCKWAY_TEST_OPEN_WINDOW"     # 3.58: set only by tests/conftest.py, so Lab jobs in a child process see
                                            # the same open window as the test (the self-check fails if the app has it)


def since() -> dt.date:
    """The first day research may read."""
    if os.environ.get(TEST_OPEN) == "1":
        return dt.date(2000, 1, 1)
    try:
        return dt.date.fromisoformat(str(cfg().get("research_from"))[:10])
    except Exception:
        return DEFAULT


def swing_since() -> dt.date:
    """4.07: the first day of NSE's own daily files the swing pages read (rules/history_window.json swing_from). Only daily
    candles, only lab/swingdata.py: a 200 day average, a 52-week high or a monthly RSI does not exist on recorded days."""
    try:
        return dt.date.fromisoformat(str(cfg().get("swing_from"))[:10])
    except Exception:
        return since()


def since_ts() -> float:
    """since() at 00:00 IST, as epoch seconds."""
    return dt.datetime.combine(since(), dt.time(0, 0), IST).timestamp()


def minutes(path, columns=None):
    """A data/history/<SYM>/minutes.parquet (epoch-second "ts") read for research: rows from since() on."""
    import pandas as pd
    cols = None if columns is None else list(dict.fromkeys(["ts", *columns]))
    df = pd.read_parquet(path, columns=cols)
    if "ts" in df.columns and len(df):
        df = df[df["ts"].astype(float) >= since_ts()]
        if columns is not None:
            df = df[list(columns)]
    return df.reset_index(drop=True)


def frame(df, col: str = "date"):
    """A daily table cut to since() on its date column (dates, timestamps or ISO strings); epoch seconds if col is "ts"."""
    if df is None or not len(df) or col not in df.columns:
        return df
    import pandas as pd
    if col == "ts":
        return df[df["ts"].astype(float) >= since_ts()].reset_index(drop=True)
    d = pd.to_datetime(df[col].astype(str).str[:10], errors="coerce").dt.date
    return df[d >= since()].reset_index(drop=True)


# ------------------------------------------------------------------ 3.58: the Strategy Lab and the downloads
class TooFew(RuntimeError):
    """A research job has fewer recorded days than it needs: it waits, and saves nothing (earlier results stay)."""


def lab_min_days() -> int:
    """Recorded days a Strategy Lab job needs before it learns or judges anything (bullet: lab_min_days)."""
    if os.environ.get(TEST_OPEN) == "1":
        return 0
    try:
        return int(cfg().get("lab_min_days", 60))
    except Exception:
        return 60


def days(df, col: str = "date") -> int:
    if df is None or not len(df) or col not in df.columns:
        return 0
    return int(df[col].astype(str).str[:10].nunique())


def wait_note(n: int, need: int | None = None) -> str:
    need = lab_min_days() if need is None else need
    return (f"waits for {need} recorded days from {since():%d %b %Y} (has {n}); "
            f"the earlier results stay as they are")


def lab_cut(df, col: str = "date"):
    """The Lab's bar table cut to the window. Raises TooFew when it holds rows but fewer recorded days than
    lab_min_days (an empty table passes through, so the callers' own "no history yet" messages still apply)."""
    if df is None or not len(df) or col not in df.columns:
        return df
    out = frame(df, col)
    n = days(out, col)
    if n < lab_min_days():
        raise TooFew(wait_note(n))
    return out


def files(fs: list) -> list:
    """Option-history files (raw_YYYY-MM.parquet by month, raw_YYYY-MM-DD.parquet by expiry) of the window's months."""
    m0 = since().strftime("%Y-%m")
    return [f for f in fs if str(getattr(f, "stem", f))[4:11] >= m0]


def floor(start):
    """A download's first day: never before the window (a date, or an ISO string when given one)."""
    if start is None:
        return since()
    if isinstance(start, str):
        return max(start[:10], since().isoformat())
    if isinstance(start, dt.datetime):
        start = start.date()
    return max(start, since())


def split(dates, frac: float = 0.6, wanted=None) -> str:
    """A train / test cut date: the configured one when it falls inside the window, else the day frac of the way
    through the window's dates (so a study keeps both a train and a test part on the recorded days)."""
    ds = sorted({str(d)[:10] for d in dates if d is not None})
    if wanted and str(wanted)[:10] > since().isoformat():
        return str(wanted)[:10]
    if not ds:
        return str(wanted or since().isoformat())[:10]
    return ds[min(len(ds) - 1, max(1, int(len(ds) * frac)))]
