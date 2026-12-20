"""Paper A display sources and replay isolation, using only temporary fixtures."""
import json
from types import SimpleNamespace as NS

import pandas as pd

from live import buyer_trial, session
from live.engine import LiveEngine
from webapp import paper_review as review

REAL_BOOKS = REAL_WINDOW = True


def test_paper_widget_never_falls_back_to_inactive_main():
    a = NS(allow_entries=True, cfg={"auto": True})
    group = NS(entry_only="five_conviction", books={"five_conviction": a})
    e = NS(source="upstox", books=group, paper=object(), running=True)
    assert LiveEngine.display_paper(e) is a
    assert review.policy(e)["ready"]
    group.books.clear()
    assert not review.policy(e)["ready"]
    assert LiveEngine.display_paper(e) is None
    e.source = "sim"
    assert LiveEngine.display_paper(e) is e.paper
    assert review.policy(e)["entry_only"] is None


def test_trial_reports_keep_sources_and_bad_data_separate(tmp_path):
    c = buyer_trial.config()
    root = tmp_path/"buyer_trial"/c["version"]
    (root/"diagnostics").mkdir(parents=True)
    for path, day, gap in ((root, "2026-12-21", True), (root, "2026-12-22", False),
                           (root/"diagnostics", "2026-12-18", False)):
        row = dict(day=day, version=c["version"], source="upstox", mode="forward",
                   net=0, a_net=0, trades=[], quote_halt=gap)
        (path/f"upstox_{day}.json").write_text(json.dumps(row))
    (root/"upstox_2026-12-23.json").write_text("{")
    assert review.results(tmp_path,"replay") == {}
    view = review.results(tmp_path,"upstox")
    assert view["errors"] == 1
    assert [r["mode"] for r in view["days"]] == ["forward", "incomplete", "diagnostic"]


def test_nazar_audits_only_the_last_completed_minute(tmp_path):
    day = "2026-12-18"
    start, _ = session.bounds(day)
    feed = [dict(what="orb_break",ts=start+16*60+1,side="up",sym="X",words="high 99.50")]
    assert review.audit(tmp_path, "upstox", day, feed)["pending"]
    path = tmp_path/"recordings"
    path.mkdir()
    rows = [dict(sym="X",t=start+i*60,o=99,h=100 if i<16 else 103,l=98,c=99.8 if i<16 else 102)
            for i in range(17)]
    pd.DataFrame(rows).to_parquet(path/f"upstox_{day}_bars.parquet")
    row, = review.audit(tmp_path, "upstox", day, feed)["rows"]
    assert row["level"] == 100 and row["saved"] == 99.5
    assert not row["match"] and row["confirmed"] is False
