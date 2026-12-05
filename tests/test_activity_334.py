"""3.34: Activity (live/activity.py): every process on the page it belongs to, with its state, progress and numbers;
Lab jobs keep their last run and their progress (lab/proc.py RUNNING / HISTORY)."""
import json
import threading
import time

from lab import proc
from live import activity as A


class _E:
    pass


def test_every_page_has_its_processes_and_a_bare_engine_reads_safely(tmp_path):
    e = _E()
    e.data_dir = tmp_path
    e.status = {"state": "stopped", "message": "Not started"}
    v = A.view(e)
    pages = {g["page"] for g in v["groups"]}
    assert {"live", "alerts", "paper", "market", "lab", "system"} <= pages
    kinds = {r["kind"] for g in v["groups"] for r in g["items"]}
    assert kinds == {"live", "shadow", "background", "nightly"}
    assert all(r.get("state") for g in v["groups"] for r in g["items"])
    assert v["problems"] == 0                                  # nothing unreadable on a bare engine
    only = A.view(e, "moves")                                  # a route maps to its category
    assert [g["page"] for g in only["groups"]] == ["market"]


def test_shadow_counts_and_job_outputs(tmp_path):
    import datetime as dt
    from live.clock import IST
    day = dt.datetime.now(IST).date().isoformat()
    e = _E()
    e.data_dir = tmp_path
    e.alerts_mem = [{"day": day, "direction": "up", "data": {"bigmove": {"p": 40}}}, {"day": day, "direction": "down", "data": {}}]
    (tmp_path / "bigmove.json").write_text(json.dumps({"ok": True, "as_of": time.time() - 3600, "symbols": 157,
                                                       "test": {"y_any": {"auc": 0.81}}}))
    rows = {r["id"]: r for g in A.view(e)["groups"] for r in g["items"]}
    assert rows["s_bigmove"]["state"] == "running" and rows["s_bigmove"]["num"] == "1/2"
    assert rows["s_peers"]["state"] == "idle" and rows["s_peers"]["num"] == "0/2"
    assert rows["job:bigmove"]["state"] == "ok" and "AUC 0.81" in rows["job:bigmove"]["num"]
    assert rows["job:reach"]["state"] == "never"


def test_lab_jobs_report_progress_and_their_last_run(tmp_path):
    seen = []
    t = threading.Thread(target=lambda: proc.run("echo", tmp_path, log=seen.append, child=False, n=3))
    t.start()
    t.join(30)
    h = proc.HISTORY.get("echo")
    assert h and h["ok"] is True and "echo" not in proc.RUNNING
    out = proc._track("x", lambda m: None)
    out("big-move moments: 40 / 160 symbols")
    assert proc.RUNNING["x"]["progress"] == 0.25 and "40 / 160" in proc.RUNNING["x"]["msg"]
    proc.RUNNING.pop("x", None)


def test_page_and_api_exist():
    from webapp import live_api
    assert hasattr(live_api, "activity_view")
    js = open("webapp/static/live.js").read()
    assert "function pageActivity" in js and "function loadBehind" in js and "activity: pageActivity" in js
    assert 'id="behind"' in open("webapp/static/index.html").read()
