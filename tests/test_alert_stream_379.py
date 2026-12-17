"""3.79 (rules/alert_stream.json): when a directional alert with an option idea fires, that option is SUBSCRIBED to
the Upstox option stream and seeded in the background, so its price is live from the first second - the alert's own
option is NOT guaranteed to be streaming yet: _suggest returns any option with a last price in the state, which can be
a REST seed or a stale print (17 Dec: the VBL options were not streaming, 420 CE frozen at 7.65 while the stock went
418 -> 438). It is kept streaming for keep_min minutes (at most max_extra alert options at once, inside the Upstox
option budget), then dropped by the next strike-window recenter - unless a paper trade holds it, in which case the
paper account keeps it live on its own (live/engine.py _recenter). The option is NEVER pinned (a pin would stay live
all session and the alert options would grow toward the option limit) and never seeded with a synchronous REST quote
(that would block the alert path and spend REST budget on every alert). Shadow: off when the rules file is missing /
broken, and sessions before valid_from replay as they were traded. An old alert is not re-offered when its quote
arrives - offers fire only on a new alert (self.cool dedupes); this only keeps a price live."""
import contextlib
import datetime as dt
import json
import types
from pathlib import Path

from live import engine as E
from live.clock import IST

ROOT = Path(__file__).resolve().parents[1]
_REAL_STREAM_CFG = E.alert_stream_cfg          # the real config reader, captured on module load (before any test patches it)


def _now():
    return dt.datetime(2026, 12, 18, 10, 0, tzinfo=IST)          # a Friday session, on/after the bullet's valid_from


def _cfg(max_extra=None, keep_min=15, on=True):
    base = {"on": True, "keep_min": keep_min, "max_extra": 12, "valid_from": "2026-12-18"}
    if max_extra is not None:
        base["max_extra"] = max_extra
    base["on"] = on
    return base


@contextlib.contextmanager
def _patched(cfg):
    E.alert_stream_cfg = lambda: cfg
    try:
        yield
    finally:
        E.alert_stream_cfg = _REAL_STREAM_CFG


class _Clock:
    def __init__(self, t0):
        self.t0 = t0.timestamp()

    def now(self):
        return dt.datetime.fromtimestamp(self.t0, IST)

    def ts(self):
        return self.t0

    def advance_min(self, m):
        self.t0 += m * 60


class _Feed:
    def __init__(self):
        self.sub, self.unsub = [], []

    def subscribe(self, keys, mode):
        self.sub.append((list(keys), mode))

    def unsubscribe(self, keys):
        self.unsub.append(list(keys))


class _State:
    def __init__(self):
        self.b = {}

    def get(self, k, d=None):
        return self.b.get(k, d)

    def set_baselines(self, base):
        pass

    def apply(self, ticks, ts):
        pass


def _eng(opt_subs=None):
    """A bare LiveEngine (no __init__) with just what _alert_stream / _recenter need. rest.quotes and _seed_later
    record their calls so the tests can assert which one _alert_stream used (it must seed in the background, never
    spend a synchronous REST quote, and never pin)."""
    e = object.__new__(E.LiveEngine)
    e.opt_subs = set(opt_subs or [])
    e.pinned = set()
    e._alert_stream_holds = {}
    e.feed = _Feed()
    rest = types.SimpleNamespace()
    rest.rest_quotes_calls = []                                    # a synchronous quotes() call would land here
    rest.quotes = lambda keys: (rest.rest_quotes_calls.append(list(keys)),
                                {k: {"last_price": 10.0} for k in keys})[1]
    e.rest = rest
    e.seed_later_calls = []
    e._seed_later = lambda keys, why: e.seed_later_calls.append((list(keys), why))
    e.state = _State()
    e.clock = _Clock(_now())
    e.cfg = lambda: {"live": {"option_budget": 1900, "index_strikes": 0, "top_stock_strikes": 0}}
    e.log = lambda m: None
    e._seed = lambda quotes, newer_than=None: None            # the REST seed is not the point here
    e.paper = None
    e.books = None
    e.desk = None
    e.expiry = None
    e.uni = types.SimpleNamespace(indices=[], underlyings={})
    e._rank_stocks = lambda: []
    return e


def _alert(key, direction="up", kind="orb"):
    return {"id": 1, "sym": "NIFTY", "kind": kind, "severity": 3, "direction": direction,
            "option": {"key": key, "label": "NIFTY 23800 CE"}, "data": {}}


def test_a_directional_alert_starts_streaming_its_option_at_once():
    e = _eng(opt_subs={"K1"})                        # the alert's option may already be streaming or may not be
    n = _now()
    with _patched(_cfg()):
        E.LiveEngine._alert_stream(e, _alert("K1"), n, {"option_budget": 1900})
        assert e._alert_stream_holds and abs(e._alert_stream_holds["K1"] - (n.timestamp() + 15 * 60)) < 2
        # a new option the alert mentions gets the subscribe call; a non-directional alert starts nothing
        E.LiveEngine._alert_stream(e, _alert("K2"), n, {"option_budget": 1900})
        assert "K2" in e.opt_subs and (["K2"], "option_greeks") in e.feed.sub
        E.LiveEngine._alert_stream(e, _alert("K9", direction=None, kind="oi_buildup"), n, {"option_budget": 1900})
        assert "K9" not in e.opt_subs


def test_the_alert_option_is_seeded_in_the_background_never_synchronously():
    """3.79 fix (2): the new option is seeded in the background (_seed_later) and never spends a synchronous
    rest.quotes() call on the alert path - that would block it and spend the REST budget on every alert."""
    e = _eng()
    n = _now()
    with _patched(_cfg()):
        E.LiveEngine._alert_stream(e, _alert("K2"), n, {"option_budget": 1900})
        assert "K2" in e.opt_subs and (["K2"], "option_greeks") in e.feed.sub
        assert e.seed_later_calls == [(["K2"], "alert")]          # one background seed, and nothing else
        assert e.rest.rest_quotes_calls == []                     # no synchronous REST quote on the alert path
        # the same hold, re-fired on an already-streaming option, adds no seed and no quote
        E.LiveEngine._alert_stream(e, _alert("K2"), n, {"option_budget": 1900})
        assert e.seed_later_calls == [(["K2"], "alert")] and e.rest.rest_quotes_calls == []


def test_the_alert_option_is_never_pinned_and_drops_from_the_kept_set_after_keep_min():
    """3.79 fix (1): the option is NOT added to self.pinned, so it is not in _kept_option_keys() once the keep
    window is over; the next _recenter run un-subscribes it (it is in the drop list, not pinned, not kept)."""
    e = _eng()
    n = _now()
    with _patched(_cfg()):
        E.LiveEngine._alert_stream(e, _alert("K1"), n, {"option_budget": 1900})
        assert "K1" in e.opt_subs
        assert "K1" not in e.pinned                               # no pin: a pin would stay live all session
        assert e._kept_option_keys() == {"K1"}                    # only kept while inside the keep window
        e.clock.advance_min(16)                                  # past keep_min (15)
        assert "K1" not in e._kept_option_keys()                  # the keep window is over: no longer kept
        # a recenter now drops it: it is in the drop list, not pinned, not in the kept set
        e.paper = None
        e.books = None
        E.LiveEngine._recenter(e)
        assert "K1" not in e.opt_subs
        assert any("K1" in d for d in e.feed.unsub)               # it went into the unsubscribe list
        assert "K1" not in e.pinned and "K1" not in e._kept_option_keys()


def test_the_cap_is_max_extra_and_inside_the_option_budget():
    n = _now()
    e = _eng()
    with _patched(_cfg(max_extra=2)):
        for k in ("A1", "A2", "A3"):
            E.LiveEngine._alert_stream(e, _alert(k), n, {"option_budget": 1900})
        assert {"A1", "A2"} <= e.opt_subs and "A3" not in e.opt_subs          # at most max_extra alert options at once
        # the cap is INSIDE the Upstox option budget: with the budget already full, no new option is force-added
        e2 = _eng()
        e2.opt_subs = {f"W{j}" for j in range(1900)}            # the strike window already streams the whole budget
        E.LiveEngine._alert_stream(e2, _alert("B1"), n, {"option_budget": 1900})
        assert "B1" not in e2.opt_subs and len(e2.opt_subs) == 1900
        # an option already streaming is only held longer, never re-counted against the cap / budget
        e3 = _eng(opt_subs={"B1", "B2", "B3"})
        E.LiveEngine._alert_stream(e3, _alert("B1"), n, {"option_budget": 1900})
        assert len(e3.opt_subs) == 3 and "B1" in e3._alert_stream_holds


def test_the_option_drops_after_keep_min_minutes():
    e = _eng()
    n = _now()
    with _patched(_cfg()):
        E.LiveEngine._alert_stream(e, _alert("K1"), n, {"option_budget": 1900})
        assert e._alert_stream_want() == {"K1"}                              # inside the window: kept
        e.clock.advance_min(14)
        assert e._alert_stream_want() == {"K1"}
        e.clock.advance_min(2)                                               # 16 min > keep_min (15)
        assert e._alert_stream_want() == set() and e._alert_stream_holds == {}   # pruned: the recenter drops it


def test_a_paper_trade_keeps_its_option_live_past_the_alert_keep_time():
    e = _eng()
    n = _now()
    with _patched(_cfg()):
        E.LiveEngine._alert_stream(e, _alert("K1"), n, {"option_budget": 1900})
    e.paper = types.SimpleNamespace(open_trades=lambda: [{"opt_key": "K1"}])   # a paper account took it
    e.opt_subs = {"WIN1", "WIN2", "K1", "STALE"}                        # STALE is no one's option: it drops
    e.clock.advance_min(16)                                              # the alert's keep window is over
    E.LiveEngine._recenter(e)
    assert "K1" in e.opt_subs                                             # the paper trade holds it, past the keep time
    assert "STALE" not in e.opt_subs                                      # the recenter dropped what nothing holds
    assert any("STALE" in d for d in e.feed.unsub) and not any("K1" in d for d in e.feed.unsub)


def test_before_valid_from_the_day_replays_as_it_was_traded():
    e = _eng()
    old = _Clock(dt.datetime(2026, 12, 17, 10, 0, tzinfo=IST))
    e.clock = old
    with _patched(_cfg()):
        E.LiveEngine._alert_stream(e, _alert("K1"), old.now(), {"option_budget": 1900})
        assert "K1" not in e.opt_subs and e._alert_stream_holds == {}      # 17 Dec < valid_from (18 Dec): off
    e2 = _eng()
    with _patched(_cfg()):
        E.LiveEngine._alert_stream(e2, _alert("K1"), _now(), {"option_budget": 1900})
        assert "K1" in e2.opt_subs                                           # 18 Dec: on


def test_the_rules_file_missing_or_broken_means_off():
    e = _eng()
    with _patched(_cfg(on=False)):
        E.LiveEngine._alert_stream(e, _alert("K1"), _now(), {"option_budget": 1900})
        assert "K1" not in e.opt_subs and e._alert_stream_holds == {}
    j = json.loads((ROOT / "rules" / "alert_stream.json").read_text())      # the shipped bullet
    assert j["on"] and j["keep_min"] == 15 and j["max_extra"] == 12 and j["valid_from"] == "2026-12-18"
