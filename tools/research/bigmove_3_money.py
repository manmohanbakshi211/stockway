"""Phase 3, step 3b: honest money test. Entry at the next minute's open, only when the option traded in the decision
minute and the next one, Best-buy-like exit on minute closes (stop -25%, arm +10%, keep 55% of the best gain, 60 min),
gains capped at +200%, costs taken off. Thresholds from the validation days, judged on the test days."""
import sys
import numpy as np, pandas as pd, joblib
sys.path.insert(0, __import__("os").path.dirname(__file__))
from bigmove_2_model import FEATS, TRAIN_END, VALID_END  # tools/research/bigmove_2_model.py

d = pd.read_parquet("/home/claude/rp/bm_feat.parquet")
models = joblib.load("/home/claude/rp/bm_models.joblib")
X = d[FEATS].astype(np.float32)
for y, mdl in models.items():
    d["p_" + y] = mdl.predict_proba(X)[:, 1].astype(np.float32)
del X
d["part"] = np.where(d.day < TRAIN_END, "train", np.where(d.day < VALID_END, "valid", "test"))
d.to_parquet("/home/claude/rp/bm_scored.parquet", index=False)
va, te = d[d.part == "valid"], d[d.part == "test"]
from sklearn.metrics import roc_auc_score
for s in ("CE", "PE"):
    print(s, "good AUC test %.3f (base %.3f)" % (roc_auc_score(te["good_" + s], te["p_good_" + s]), te["good_" + s].mean()))
    q = pd.qcut(te["p_good_" + s], 10, labels=False, duplicates="drop")
    t = te[te["live_" + s]].groupby(q[te["live_" + s]]).agg(
        good=("good_" + s, "mean"), tr=("tr_" + s, "mean"), tr_med=("tr_" + s, "median"),
        h60=("h60c_" + s, "mean"), n=("m", "size"))
    print(t.round(4).to_string())


def rule(part, score, thr, live=True):
    p = part.copy()
    a, b = p[score + "_CE"], p[score + "_PE"]
    p["best"] = np.where(a >= b, "CE", "PE")
    p["pb"] = np.maximum(a, b)
    ce = p.best == "CE"
    p["lv"] = np.where(ce, p.live_CE, p.live_PE)
    p = p[(p.pb >= thr) & (p.lv if live else True)]
    p = p.sort_values(["sym", "day", "m"]).drop_duplicates(["sym", "day"])
    ce = p.best == "CE"
    for k in ("tr", "h60c", "good"):
        p[k] = np.where(ce, p[f"{k}_CE"], p[f"{k}_PE"])
        p[k + "_o"] = np.where(ce, p[f"{k}_PE"], p[f"{k}_CE"])
    p["tr100"] = p.tr.clip(upper=1.0)
    return p


def flip_p(x, n=4000, seed=7):
    x = np.asarray(x)
    sims = (np.random.default_rng(seed).choice([-1, 1], size=(n, len(x))) * x).mean(1)
    return (sims >= x.mean()).mean()


rows = []
for score in ("p_good", "p_win"):
    for qq in (0.99, 0.995, 0.998, 0.999):
        thr = float(np.quantile(np.maximum(va[score + "_CE"], va[score + "_PE"]), qq))
        for nm, part in (("valid", va), ("test", te)):
            p = rule(part, score, thr)
            byday = p.groupby("day").tr.sum()
            diff = p.groupby("day").apply(lambda g: (g.tr - g.tr_o).sum())
            rows.append(dict(score=score, q=qq, part=nm, n=len(p), per_day=round(len(p) / part.day.nunique(), 1),
                             good=round(p.good.mean(), 3), tr=round(p.tr.mean(), 4), tr_med=round(p.tr.median(), 4),
                             tr_cap100=round(p.tr100.mean(), 4), h60=round(p.h60c.mean(), 4),
                             other=round(p.tr_o.mean(), 4), pos_share=round((p.tr > 0).mean(), 3),
                             p_gt0=round(flip_p(byday), 4), p_vs_other=round(flip_p(diff), 4)))
r = pd.DataFrame(rows)
print(r.to_string())
r.to_csv("/home/claude/rp/bm_rule.csv", index=False)
# the best-looking rule on VALID, then its test months / kinds / times
v = r[r.part == "valid"].sort_values("tr", ascending=False).iloc[0]
thr = float(np.quantile(np.maximum(va[v.score + "_CE"], va[v.score + "_PE"]), v.q))
p = rule(te, v.score, thr)
print("\nchosen on valid:", v.score, v.q, "thr %.3f" % thr, "-> test n", len(p), "tr %.4f" % p.tr.mean())
p["mon"] = p.day.str[:7]
print(p.groupby("mon").agg(n=("tr", "size"), tr=("tr", "mean"), med=("tr", "median"), good=("good", "mean")).round(3).to_string())
print(p.groupby("is_index").agg(n=("tr", "size"), tr=("tr", "mean")).round(4).to_string())
print(p.groupby(pd.cut(p.m, [0, 45, 105, 165, 225, 320])).agg(n=("tr", "size"), tr=("tr", "mean")).round(4).to_string())
# random moment, same symbol-day and side
pool = te.merge(p[["sym", "day", "best"]], on=["sym", "day"])
pool = pool[np.where(pool.best == "CE", pool.live_CE, pool.live_PE)]
rnd = pool.groupby(["sym", "day"]).sample(1, random_state=3)
print("random moment same sym-day & side: tr %.4f" % np.where(rnd.best == "CE", rnd.tr_CE, rnd.tr_PE).mean())
p.to_parquet("/home/claude/rp/bm_rule_test.parquet", index=False)
