"""3.57 History window (gun): research and analysis read history only from the first live recorded day.

Mandeep, 11 Dec 2026, 01:04: "saari 5year wala code permanently cut karna hai abhi ke liye or bas live recorded days";
17:18, to the readers 3.47 missed (scenario engine, candle forecast, pattern stats, Time Machine since 2022): "haan sahi
kardo". The date is a bullet (rules/history_window.json research_from). Every research reader of data/history goes
through here: minutes() for the 1-minute files, frame() for daily tables, since() / since_ts() for downloads and
filters. The chart's own display of older candles is not research and does not use this."""
from __future__ import annotations

import datetime as dt
import json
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


def since() -> dt.date:
    """The first day research may read."""
    try:
        return dt.date.fromisoformat(str(cfg().get("research_from"))[:10])
    except Exception:
        return DEFAULT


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
