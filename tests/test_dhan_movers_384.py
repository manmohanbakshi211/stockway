"""3.84: Dhan's market movers as a sixth list in the mover-timing shadow. live/dhanintel.py records each refresh (with
the time it came) to data/dhan_movers/<day>.jsonl; live/mover_shadow.py replays them like the other lists - at each
minute the last refresh received by then (no look-ahead), the lists taken in turn until dhan_top names - only on days
that have a recording. Recorded only: no live list, alert or account changes."""
import datetime as dt
import json
import types

from live import dhanintel as DI
from live import mover_shadow as M

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def test_each_refresh_is_recorded_with_its_time(tmp_path):
    d = DI.DhanIntel(types.SimpleNamespace(), tmp_path, log=lambda m: None)
    d._record_movers({"price_gainers": [f"S{i}" for i in range(30)], "opt_volume": ["A", "B"]})
    day = dt.datetime.now(IST).date().isoformat()
    lines = (tmp_path / "dhan_movers" / f"{day}.jsonl").read_text().splitlines()
    r = json.loads(lines[0])
    assert len(r["lists"]["price_gainers"]) == 20 and r["lists"]["opt_volume"] == ["A", "B"] and r["ts"] > 0
    d._record_movers({"price_losers": ["Z"]})
    assert len((tmp_path / "dhan_movers" / f"{day}.jsonl").read_text().splitlines()) == 2


def test_the_list_is_what_dhan_showed_by_then_taken_in_turn(tmp_path):
    day = "2026-12-21"
    t = lambda hm: M._epoch(day, hm)
    f = tmp_path / "dhan_movers"
    f.mkdir()
    (f / f"{day}.jsonl").write_text("\n".join(json.dumps(x) for x in [
        {"ts": t("09:16") + 20, "lists": {"price_gainers": ["AAA", "BBB", "CCC"], "price_losers": ["XXX", "AAA"],
                                          "opt_volume": ["NIFTY", "DDD"]}},
        {"ts": t("09:31") + 5, "lists": {"price_gainers": ["EEE"], "price_losers": [], "opt_volume": []}},
        "not json"]) + "\n")
    recs = M.dhan_records(tmp_path, day)
    assert len(recs) == 2
    lists = ["price_gainers", "price_losers", "opt_volume"]
    assert M.dhan_listed(recs, t("09:16"), lists, 10) == set()                    # nothing had come yet
    assert M.dhan_listed(recs, t("09:20"), lists, 4) == {"AAA", "XXX", "BBB", "DDD"}   # rank by rank; no index, no repeat
    assert M.dhan_listed(recs, t("09:31"), lists, 10) == {"AAA", "XXX", "BBB", "CCC", "DDD"}   # 09:31:05 not yet
    assert M.dhan_listed(recs, t("09:32"), lists, 10) == {"EEE"}
    assert M.dhan_records(tmp_path, "2026-12-22") == []


def test_only_days_with_a_recording_count_for_it():
    row = lambda lists, listed: {"day": "d", "lists": lists, "variants": {"AAA": {v: {"listed": listed, "min_from_start": 5.0,
                                                                                     "left_at_list": 0.5, "breaks_noticed": 1,
                                                                                     "breaks_total": 2} for v in lists}}}
    old = {k: v for k, v in row(M.VARIANTS[:5], True).items() if k != "lists"}          # a day made before 3.84
    new = row(M.VARIANTS, True)
    s = M.summarise([old, new])
    assert s["days"] == 2 and s["inplay_static"]["days"] == 2 and s["dhan_movers"]["days"] == 1
    assert s["dhan_movers"]["movers_listed_per_day"] == 1.0 and s["dhan_movers"]["breaks_total"] == 2
    assert "dhan_movers" not in M.summarise([old])
    c = json.loads(M.RULES.read_text())
    assert c["dhan_top"] == 10 and "price_gainers" in c["dhan_lists"]
