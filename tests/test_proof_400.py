"""4.00 Proof: a made-up recorded market, the setups' grammar, no look-ahead, the verdict, the AI's weekly cards."""
import copy
import datetime as dt
import inspect
import json
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import pytest

from lab import proc, proof as P
from live import session

DAYS = ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"]
TEST = DAYS[-1]
C = P.cfg()
PLAIN = C["cards"][0]["setup"]


def write_day(rec, day, vol, up=("UPP",), brk=50, prem=20.0, end=40.0, spread=0.01, n=375, late=None):
    """Stocks move in the first 30 minutes, break at minute `brk`; the options go from prem to end in a straight line."""
    start = int(session.bounds(day)[0])
    rows, chain, quotes, metrics = [], [], [], []
    for sym in ("UPP", "DWN", "AAA", "BBB", "CCC", "NIFTY"):
        d = 1 if sym in (*up, "NIFTY") else -1
        px = 100.0
        for m in range(n):
            last, px = px, 100 + d * (min(m, 29) * 0.03 + (1.5 if m >= brk else 0))
            rows.append((sym, start + 60 * m, last, max(last, px) + 0.05, min(last, px) - 0.05, px, vol.get(sym, 1000) if m < 30 else 200))
        for k in (95.0, 100.0, 105.0):
            for side in ("CE", "PE"):
                key = f"{sym}{k:g}{side}"
                chain.append((sym, "2026-12-29", k, side, key))
                for m in range(n):
                    mid = prem + (end - prem) * max(0, m - brk) / (n - brk)
                    quotes.append((start + 60 * m + 30, key, round(mid * (1 - spread / 2), 2), round(mid * (1 + spread / 2), 2)))
        metrics.append((sym, json.dumps({"lot": 100})))
    pd.DataFrame(rows, columns=["sym", "t", "o", "h", "l", "c", "v"]).to_parquet(rec / f"upstox_{day}_bars.parquet")
    pd.DataFrame(chain, columns=["sym", "expiry", "strike", "side", "key"]).to_parquet(rec / f"upstox_{day}_chains.parquet")
    pd.DataFrame(quotes, columns=["ts", "key", "bid", "ask"]).to_parquet(rec / f"upstox_{day}_minutes.parquet")
    pd.DataFrame(metrics, columns=["sym", "data"]).to_parquet(rec / f"upstox_{day}_metrics.parquet")
    pd.DataFrame([(start + 60 * 20, start + 60 * 20, "UPP", 1.0), (start + 60 * 200, start + 60 * 200, "UPP", -1.0)],
                 columns=["ts", "seen", "syms", "tone"]).to_parquet(rec / f"upstox_{day}_news.parquet")


@pytest.fixture(scope="module")
def market(tmp_path_factory):
    d = tmp_path_factory.mktemp("proof")
    rec = d / "recordings"
    rec.mkdir()
    for day in DAYS[:-1]:
        write_day(rec, day, {})
    write_day(rec, TEST, {"UPP": 5000, "DWN": 3000, "AAA": 500, "BBB": 500, "CCC": 500})
    (d / "context_cache.json").write_text(json.dumps({"sectors": {s: "Auto" for s in ("UPP", "DWN", "AAA", "BBB", "CCC")}}))
    return d


def test_a_trade_buys_at_the_next_ask_sells_at_the_bid_and_pays_every_charge(market):
    from live.paper import costs
    d = P.Day(market, TEST, C)
    got = {t["sym"]: t for t in P.trades(d, PLAIN, C)}
    assert set(got) == {"UPP", "DWN"} and got["UPP"]["side"] == 1 and got["DWN"]["side"] == -1       # below the usual volume: no
    t = got["UPP"]
    bid, ask = d.quotes(["UPP100CE"])["UPP100CE"]
    assert t["in"] == 51 and t["entry"] == ask[51] and t["out"] == 360 and t["exit"] == bid[360] and t["why"] == "time"
    assert t["strike"] == 100.0 and t["net"] == round((bid[360] - ask[51]) * 100 - costs(ask[51], bid[360], 100))
    assert t["f"]["rank"] == 1 and t["f"]["ratio"] == 5 and t["f"]["sector"] == 0 and t["f"]["nifty"] > 0
    assert got["DWN"]["f"]["nifty"] < 0 and got["DWN"]["f"]["sector"] == 75


def test_stop_target_time_and_a_wide_spread(tmp_path):
    rec = tmp_path / "recordings"
    rec.mkdir()
    for day in DAYS[:-1]:
        write_day(rec, day, {}, n=375)
    write_day(rec, TEST, {"UPP": 5000}, end=5.0)
    t = P.trades(P.Day(tmp_path, TEST, C), PLAIN, C)[0]
    assert t["why"] == "stop" and -34 < t["pct"] < -30
    write_day(rec, TEST, {"UPP": 5000}, end=60.0)
    d = P.Day(tmp_path, TEST, C)
    assert P.trades(d, {**PLAIN, "exit": {"target": 50}}, C)[0]["why"] == "target"
    t = P.trades(d, {**PLAIN, "exit": {"minutes": 30}}, C)[0]
    assert t["out"] - t["in"] == 30
    write_day(rec, TEST, {"UPP": 5000}, spread=0.03)
    assert P.trades(P.Day(tmp_path, TEST, C), PLAIN, C) == []


def test_nothing_after_the_buy_changes_what_a_card_sees(market, tmp_path):
    import shutil
    shutil.copytree(market, tmp_path / "x")
    rec = tmp_path / "x" / "recordings"
    b = pd.read_parquet(rec / f"upstox_{TEST}_bars.parquet")
    start = session.bounds(TEST)[0]
    late = b.t >= start + 60 * 52
    b.loc[late, ["o", "h", "l", "c"]] *= 1.2
    b.loc[late, "v"] *= 9
    b.to_parquet(rec / f"upstox_{TEST}_bars.parquet")
    n = pd.read_parquet(rec / f"upstox_{TEST}_news.parquet")
    n.loc[1, "tone"] = 5.0
    n.to_parquet(rec / f"upstox_{TEST}_news.parquet")
    a, z = (P.trades(P.Day(p, TEST, C), PLAIN, C) for p in (market, tmp_path / "x"))
    assert a == z and a[0]["f"]["news_n"] == 1 and a[0]["f"]["news_tone"] == 1       # the later headline is not seen


@pytest.mark.parametrize("rank", list(P.RANKS))
@pytest.mark.parametrize("go", list(P.GO))
def test_every_word_of_the_grammar_runs(market, rank, go):
    d = P.Day(market, TEST, C)
    for side in P.SIDES:
        s = {"at": 30, "rank": rank, "top": 5, "side": side, "go": go, "until": 200}
        assert P.valid_setup(s) is None
        for t in P.trades(d, s, C):
            assert t["in"] >= 30 and t["out"] > t["in"]


def test_a_day_without_a_whole_recording_is_left_out_with_the_reason(market, tmp_path):
    import shutil
    shutil.copytree(market, tmp_path / "x")
    rec = tmp_path / "x" / "recordings"
    b = pd.read_parquet(rec / f"upstox_{TEST}_bars.parquet")
    b[b.t >= session.bounds(TEST)[0] + 600].to_parquet(rec / f"upstox_{TEST}_bars.parquet")
    P.run(tmp_path / "x", log=lambda m: None)
    v = P.view(tmp_path / "x")
    assert "incomplete" in v["left_out"][TEST] and TEST not in v["days"] and v["days"] == DAYS[:-1]
    shutil.copy(market / "recordings" / f"upstox_{TEST}_bars.parquet", rec / f"upstox_{TEST}_bars.parquet")
    P.run(tmp_path / "x", log=lambda m: None)                                         # whole again: read on the next run
    assert TEST in P.view(tmp_path / "x")["days"]


def test_run_keeps_each_day_and_counts_only_days_after_the_card(market):
    P.run(market, log=lambda m: None)
    v = P.view(market)
    x = {c["id"]: c for c in v["cards"]}["ov_all"]
    assert v["ok"] and x["verdict"]["before"]["trades"] >= 2 and x["verdict"]["now"]["trades"] == 0 and x["verdict"]["state"] == "trial"
    assert v["groups"][v["shown"]]["sector"][0]["name"] == "Auto" and v["groups"][v["shown"]]["sector"][0]["few"]
    seen = []
    P.run(market, log=seen.append)
    assert len(seen) == 1                                                             # every day came from its kept file


# ---------------------------------------------------------------- the verdict
BAR = C["bar"]
MKT = [(dt.date(2026, 12, 28) + dt.timedelta(i)).isoformat() for i in range(70)]
CARD = {"id": "x", "from": MKT[0], "when": []}


def rows(days, pcts, f=None):
    return [(d, {"pct": p, "net": p * 100, "f": f or {}}) for d in days for p in pcts]


def test_proven_only_on_a_look_day_with_enough_of_everything():
    good = rows(MKT, [12, 8, -5])
    assert P.judge(CARD, good, MKT[:19], [MKT[0]], BAR)["state"] == "trial"
    v = P.judge(CARD, good, MKT[:20], [MKT[0]], BAR)
    assert v["state"] == "proven" and v["on"] == MKT[19]
    assert P.judge(CARD, good + rows(MKT[20:], [-30, -30]), MKT, [MKT[0]], BAR)["on"] == MKT[19]      # it does not change later
    few = P.judge(CARD, rows(MKT[:20], [12]), MKT[:20], [MKT[0]], BAR)
    assert few["state"] == "trial" and few["missing"] == ["20 of 40 trades"] and few["next_look"] == 40


def test_one_lucky_trade_or_many_cards_are_not_proof():
    r = rows(MKT[:20], [-1, -1]) + [(MKT[3], {"pct": 900, "net": 1, "f": {}})]
    v = P.judge(CARD, r, MKT[:20], [MKT[0]], BAR)
    assert v["state"] == "trial" and "no money without its best three trades" in v["missing"]
    rng = np.random.default_rng(2)
    r = [(d, {"pct": float(x), "net": 0, "f": {}}) for d in MKT[:20] for x in rng.normal(9, 30, 3)]
    one, many = (P.judge(CARD, r, MKT[:20], [MKT[0]] * n, BAR)["luck_all"] for n in (1, 40))
    assert many == pytest.approx(min(1, 40 * one), abs=0.01) and many > one


def test_a_loser_goes_early_and_no_proof_ends_at_the_last_look():
    v = P.judge(CARD, rows(MKT, [-10, -12, -8]), MKT[:15], [MKT[0]], BAR)
    assert v["state"] == "dropped" and v["on"] == MKT[8] and "clearly losing" in v["missing"][0]
    flat = rows(MKT[::2], [10, 5]) + rows(MKT[1::2], [-10, -4])
    assert P.judge(CARD, flat, MKT[:59], [MKT[0]], BAR)["state"] == "trial"
    v = P.judge(CARD, flat, MKT[:60], [MKT[0]], BAR)
    assert v["state"] == "dropped" and "no proof after 60" in v["missing"][0]


def test_a_condition_must_beat_the_days_it_leaves_out_and_older_days_never_count():
    card = {**CARD, "when": [["nifty", ">", 0]]}
    yes, no = rows(MKT[:20], [10, 8, 9], {"nifty": 1}), rows(MKT[:20], [20, 21, 22], {"nifty": -1})
    v = P.judge(card, yes + no, MKT[:20], [MKT[0]], BAR)
    assert v["state"] == "trial" and v["missing"] == ["no better than without the condition"]
    assert P.judge(card, yes, MKT[:20], [MKT[0]], BAR)["state"] == "proven"
    late = {**CARD, "from": MKT[30]}
    v = P.judge(late, rows(MKT[:30], [50, 50, 50]), MKT[:30], [MKT[0]], BAR)
    assert v["before"]["trades"] == 90 and v["now"]["trades"] == 0 and v["market_days"] == 0
    assert not P.fits({"f": {"nifty": None}}, card["when"])                            # an unknown fact is not a yes


# ---------------------------------------------------------------- the AI's weekly cards
IDEA = {"name": "Gap that fades", "setup": {"at": 15, "rank": "gap", "top": 10, "side": "against", "go": "now", "until": 60, "exit": {"stop": 25, "target": 40}},
        "when": [["news_n", "<", 1]], "why": "Overnight gaps without news come back.", "source": "A paper, 2020"}


class FakeAI:
    last_error = None

    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def ask(self, prompt, max_tokens=400, auto=True, budget=None, task=None, web=False):
        self.calls.append((web, task, prompt))
        return self.answers.pop(0)


def test_ai_cards_are_checked_dated_and_capped(tmp_path):
    bad = [{**IDEA, "name": "Bad word", "setup": {**IDEA["setup"], "rank": "astrology"}}, {**IDEA, "name": "Bad fact", "when": [["moon", ">", 1]]},
           {"name": "Same as ours", "setup": PLAIN, "when": []}]
    many = [{**IDEA, "name": f"Idea {i}", "setup": {**IDEA["setup"], "at": 20 + i}} for i in range(5)]
    ai = FakeAI(["Here it is:\n" + json.dumps({"cards": [*bad, *many]})])
    n = P.ask_ideas(tmp_path, ai, today=dt.date(2026, 12, 31), log=lambda m: None)                       # a Thursday
    assert n["new"] == C["ai"]["cards"] == 3 and len(n["refused"]) == 5 and ai.calls[0][:2] == (True, "proof_ideas")
    got = P.cards(tmp_path)[len(C["cards"]):]
    assert [x["from"] for x in got] == [P.next_market_day(dt.date(2026, 12, 31))] * 3 and all(x["by"] == "Claude in the app" for x in got)
    assert P.ask_ideas(tmp_path, ai, today=dt.date(2027, 1, 5))["why"].startswith("last asked")          # once a week
    assert P.due(tmp_path, dt.date(2027, 1, 7)) is None
    p = ai.calls[0][2]
    assert "ov_all" in p and "strict JSON" in p and not any(w in p.lower() for w in ("keyring", "token", "client id", "capital"))


def test_without_web_search_it_asks_once_more_and_a_bad_answer_is_tried_again_next_day(tmp_path):
    ai = FakeAI([None, "no json"])
    n = P.ask_ideas(tmp_path, ai, today=dt.date(2026, 12, 28), log=lambda m: None)
    assert [c[0] for c in ai.calls] == [True, False] and n["new"] == 0 and n["why"] and not n["web"]
    assert P.due(tmp_path, dt.date(2026, 12, 29)) is None


def test_no_more_cards_when_enough_are_on_trial(tmp_path, monkeypatch):
    c = copy.deepcopy(C)
    c["max_open_cards"] = 4
    monkeypatch.setattr(P, "cfg", lambda: c)
    assert "on trial already" in P.due(tmp_path, dt.date(2026, 12, 28))


def test_the_weekly_job_gets_web_search_and_no_other_tool(monkeypatch, tmp_path):
    import subprocess
    from live import notify
    seen = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: seen.append((cmd, k)) or NS(returncode=0, stdout="ok", stderr=""))
    ai = notify.AI(lambda: {"ai": {"provider": "claude_pro"}}, log=lambda m: None)
    monkeypatch.setattr(ai, "cli", lambda: "claude")
    assert ai.ask("x", task="proof_ideas", budget=("proof ideas", 2), web=True) == "ok"
    cmd, k = seen[-1]
    i = cmd.index("--tools")
    assert cmd[i:] == ["--tools", "WebSearch", "--allowedTools", "WebSearch"] and "--strict-mcp-config" in cmd and k["timeout"] >= 600
    assert ai.ask("x", task="lab_ideas") == "ok" and "WebSearch" not in seen[-1][0] and seen[-1][0][-2:] == ["--tools", ""]
    free = notify.AI(lambda: {"ai": {"provider": "gemini", "api_key": "k"}}, log=lambda m: None)
    assert free.ask("x", web=True) is None and free.used == 0


# ---------------------------------------------------------------- where it is wired
def test_wired_and_paper_only():
    from live import activity
    from live.engine import LiveEngine
    src, eng = inspect.getsource(P), inspect.getsource(LiveEngine._recorded_research)
    assert "proof" in proc.JOBS and activity.JOBS["proof"][3] == P.OUT and eng.index('"fusion"') < eng.index('_p40.run("proof"') < eng.index('"replay_lab"')
    assert not any(w in src for w in ("requests.", "place_order", "sqlite3", "keyring"))
    assert all(P.valid_setup(x["setup"]) is None and P.valid_when(x["when"]) is None for x in C["cards"])
    assert {x["from"] for x in C["cards"][:4]} == {"2026-12-28"} and BAR["looks"] == [20, 40, 60]
