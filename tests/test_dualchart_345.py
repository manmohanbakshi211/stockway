"""3.45 Dual-chart hand-off exit (lab/handoff_exit.py), the challenger account Best buy · dual chart, and the open
trade's option chart on the chart page (live/optbars.py, /api/live/trade_chart). Paper only."""
import datetime as dt
import json
from pathlib import Path

from lab.handoff_exit import Handoff, words
from live.optbars import OptBars, from_minutes, merged
from live.paper import PaperBook
from live.store import Store
from tests.test_best_buy_330 import MAIN, OPT, Inst, _t

H = {"slabs": [[10, 0.55], [45, 0.85]], "climax": 2.2, "div": 0.9, "persist_s": 2, "nomove_min": 20, "nomove_r": 0.3,
     "stock_cap": 20}
T0 = _t(10, 0).timestamp()


def _ho(sym="NIFTY", side="CE", h=None, ustop=490.0):
    return Handoff(h or H, 100.0, T0, side, sym, 500.0, ustop)


def test_the_ladder_keeps_more_once_the_gain_is_big_and_needs_2_seconds_on_an_index():
    ho = _ho()
    assert ho.check(130, 130, 505, T0 + 60) is None and ho.keep_now() == 0.55
    assert ho.check(160, 160, 510, T0 + 120) is None and ho.keep_now() == 0.85     # +60%: keeps 85% = 151
    assert ho.check(150, 150, 509, T0 + 121) is None                                # below 151 for 0 s
    assert ho.check(150, 150, 509, T0 + 123) == "ladder"                            # still below after 2 s
    ho2 = _ho()
    ho2.check(160, 160, 510, T0 + 120)
    ho2.check(150, 150, 509, T0 + 121)
    assert ho2.check(155, 155, 510, T0 + 122) is None                               # a flicker: back above
    assert ho2.below_since is None


def test_a_stock_option_counts_a_minutes_last_price():
    ho = _ho(sym="INFY")
    ho.check(130, 130, 505, T0 + 60)
    assert ho.check(115, 115, 504, T0 + 70) is None                                 # below 116.5 inside the minute
    assert ho.check(118, 118, 505, T0 + 110) is None                                # minute ends at 118
    assert ho.check(118, 118, 505, T0 + 125) is None                                # 10:01 closed above: kept
    ho.check(114, 114, 503, T0 + 170)
    assert ho.check(114, 114, 503, T0 + 181) == "ladder"                            # 10:02 closed at 114 < 116.5


def test_climax_floor():
    h = dict(H, slabs=[[200, 0.9]], persist_s=0)                                    # only the climax here
    ho = _ho(h=h)
    for i in range(1, 9):                                                           # +1 a minute to 108
        ho.check(100 + i, 100 + i, 500, T0 + 60 * i)
    ho.check(120, 120, 500, T0 + 60 * 9)                                            # a +12 jump in minute 9
    assert ho.check(120, 120, 500, T0 + 60 * 10) is None and ho.floor == 114       # floor = 108 + 12 / 2
    assert ho.check(113, 113, 500, T0 + 60 * 10 + 5) == "climax"


def test_divergence_raises_the_keep():
    ho = _ho()
    ho.check(140, 140, 510, T0 + 60)                                                # +40%, chart +10
    assert ho.keep_now() == 0.55
    assert ho.check(138, 138, 512, T0 + 70) is None                                 # chart new best, option below its own
    assert ho.div and ho.keep_now() == 0.9                                          # keeps 90% of 40 = 136
    ho.check(135, 135, 511, T0 + 75)
    assert ho.check(135, 135, 511, T0 + 78) == "ladder"


def test_no_move_and_the_stock_cap():
    ho = _ho(sym="INFY")
    assert ho.check(96, 96, 500.5, T0 + 60) is None
    assert ho.check(95, 95, 501, T0 + 20 * 60) == "nomove"                         # moved 1 of 10 risk (< 3), red
    ho2 = _ho(sym="INFY")
    assert ho2.check(97, 97, 504, T0 + 60) is None
    assert ho2.check(97, 97, 503, T0 + 20 * 60) is None                             # moved 4 (>= 3): kept
    assert ho2.check(79, 79, 497, T0 + 21 * 60) == "stock_cap"
    idx = _ho()
    assert idx.check(79, 79, 497, T0 + 60) is None                                  # the index keeps the -30% cap
    put = _ho(side="PE", ustop=510.0)
    assert put.check(96, 96, 499.5, T0 + 60) is None
    assert put.check(95, 95, 499, T0 + 20 * 60) == "nomove"                         # a put moves with the chart down
    assert "keep 55% from +10%" in words(H) and "capped at -20%" in words(H)


def _state(at, und, o1, bid=None):
    ms = int((at - dt.timedelta(seconds=20)).timestamp() * 1000)
    s = {"O1": Inst(o1, bid), "UND": Inst(und)}
    for v in s.values():
        v.ltt = ms
    return s


def test_the_paper_account_uses_it_and_the_chart_gets_candles(tmp_path):
    from live.optbars import OB
    OB.bars.pop(("upstox", "O1"), None)                                             # other tests' candles of "O1"
    st = Store(tmp_path / "b.db")
    pb = PaperBook(st, "upstox#dual", dict(MAIN, kinds="all", stop_pct=30, reversal={"tf_min": 5, "arm_pct": 10},
                                           handoff=dict(H)), log=lambda m: None)
    opt = dict(OPT, label="NIFTY 100 CE")
    pb._open(_state(_t(10, 0), 500, 10.0), _t(10, 0), sym="NIFTY", kind="orb", opt=opt, entry=10.0, ltp=10.0, lots=1,
             direction=1, manual=0, und_key="UND", exit=[None, 30, 400, 10, 0.55])
    tid = st.trades(source="upstox#dual")[0]["id"]
    for (h, m, s), o1, und in (((10, 1, 0), 13.0, 503), ((10, 2, 0), 16.0, 506), ((10, 2, 30), 15.0, 505),
                               ((10, 2, 33), 15.0, 505)):
        pb.update(_state(_t(h, m, s), und, o1), _t(h, m, s))
        if st.trades(source="upstox#dual")[0]["status"] == "open":
            v = pb.handoff_view(tid)
            assert v and v["state"] == "runner"
    t = st.trades(source="upstox#dual")[0]
    assert t["status"] == "closed" and t["reason"] == "exit ladder (gain given back)" and t["net"] > 0
    assert pb.handoff_view(tid) is None                                             # state dropped on close
    bars = OB.get("upstox", "O1")
    assert bars and bars[-1][4] == 15.0 and max(b[2] for b in bars) == 16.0


def test_option_bars_and_recorded_minutes():
    ob = OptBars()
    for ts, px in ((600, 10), (620, 12), (650, 9), (660, 11)):
        ob.update("upstox", "K", ts, px, px - 0.1)
    b = ob.get("upstox", "K")
    assert b[0][:5] == [600, 10, 12, 9, 9] and b[1][:5] == [660, 11, 11, 11, 11]
    ob.update("replay", "K", 600, 50)
    assert ob.get("upstox", "K")[0][1] == 10                                        # a practice source stays apart
    rec = from_minutes([(480, 8.0, 7.9), (540, 9.5, 9.4), (600, 9.0, 8.9)])
    assert rec[1][:5] == [540, 8.0, 9.5, 8.0, 9.5]
    m = merged(rec, b)
    assert [x[0] for x in m] == [480, 540, 600, 660] and m[2][2] == 12              # live candles win from 600
    ob.forget_day(650)
    assert [x[0] for x in ob.get("upstox", "K")] == [660]


def test_the_challenger_account_is_best_buy_plus_the_hand_off():
    bs = json.loads(Path("rules/paper_books.json").read_text())["books"]
    bb, du = bs["best_buy"], bs["best_buy_dual"]
    assert (du["on"] or "3.52" in du.get("retired_by", "")) and du["pick"] == bb["pick"] and du["chart_rr"] == bb["chart_rr"] and du["exit_list"] == bb["exit_list"]
    assert du["conf_size"] == bb["conf_size"]
    assert {k: v for k, v in du["paper"].items() if k != "handoff"} == bb["paper"]
    assert du["paper"]["handoff"]["slabs"] == [[10, 0.55], [45, 0.85]] and "Rs38.5K" in du["explain"]


def test_the_chart_page_and_api_know_it():
    import inspect
    from webapp import live_api
    src = Path("webapp/static/live.js").read_text()
    assert 'id="optc"' in src and "optcInit();\n  fortuneInit();" in src
    assert src.index('id="optc"') < src.index('id="fortune"')                     # above the Fortune chart
    assert "/api/live/trade_chart/" in src and "def live_trade_chart" in inspect.getsource(live_api)
