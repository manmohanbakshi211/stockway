"""Phase 3 research, step 2 (cloud): can the facts known now say that an at-the-money option will gain 20% before it
loses 20% in the next 60 minutes? Train on the older days, pick thresholds on the middle days, judge on the newest days
the model never saw. Writes /home/claude/rp/bm_feat.parquet (model table) and prints the report."""
import glob, sys, json
import numpy as np, pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

SRC = "/mnt/user-data/uploads/banknifty_radar/data/archive/bm_5dec/bm2_part*.parquet"
TRAIN_END, VALID_END = "2025-10-01", "2026-04-01"
COST = {"stock": 0.02, "index": 0.01}     # round-trip costs + spread, share of the premium
INDEX = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX"}


KEEP = ["sym", "day", "m", "exp", "is_index", "spot", "e_CE", "e_PE", "win_CE", "win_PE", "loss_CE", "loss_PE", "y_any",
        "res_CE", "res_PE", "hold_CE", "hold_PE", "tr_CE", "tr_PE", "h60c_CE", "h60c_PE", "live_CE", "live_PE",
        "good_CE", "good_PE", "peakc_CE", "peakc_PE", "mfe_CE", "mfe_PE", "fx_up", "fx_dn", "r30", "rng30n", "r30n", "r10n",
        "daymove_n", "vol30_rel", "med_dr"]


def load():
    """Per part file (whole symbols in each): labels and per-symbol features, kept lean."""
    out = []
    for f in sorted(glob.glob(SRC)):
        d = pd.read_parquet(f)
        for c in ("sym", "day", "exp"):
            d[c] = d[c].astype(str)
        d = d[(d.sym != "INDIAVIX") & (d.day >= "2024-09-01")]
        d = features(label(d))
        d = d[d.med_dr.notna() & d.ok_CE & d.ok_PE]
        cols = list(dict.fromkeys(KEEP + [c for c in FEATS if c in d.columns]))
        d = d[cols].copy()
        for c in d.columns:
            if d[c].dtype == np.float64:
                d[c] = d[c].astype(np.float32)
        out.append(d)
        print(f[-20:], len(d), flush=True)
    d = pd.concat(out, ignore_index=True)
    return market(d)


def label(d):
    for s in ("CE", "PE"):
        tw, tl = d[f"tw_{s}"], d[f"tl_{s}"]
        d[f"win_{s}"] = ((tw < tl) & (tw <= 60)).astype(np.int8)
        d[f"loss_{s}"] = ((tl < tw) & (tl <= 60)).astype(np.int8)
        known = (d[f"win_{s}"] == 1) | (d[f"loss_{s}"] == 1) | (d[f"cov_{s}"] >= 50)
        d[f"ok_{s}"] = known & d[f"e_{s}"].notna() & (d[f"e_{s}"] > 0) & d[f"trail_{s}"].notna()
        res = np.where(d[f"win_{s}"] == 1, 0.20, np.where(d[f"loss_{s}"] == 1, -0.20, d[f"ret60_{s}"].clip(-0.2, 0.2)))
        cost = np.where(d.sym.isin(INDEX), COST["index"], COST["stock"])
        d[f"res_{s}"] = res - cost                      # first-touch exit or time exit at 60 min, after costs
        d[f"hold_{s}"] = d[f"ret60_{s}"].clip(-0.6, 3) - cost   # plain 60-minute hold, close to close
        # honest versions: bought at the next minute's open, Best-buy-like exit on minute closes, capped at +200%
        d[f"tr_{s}"] = d[f"trail_{s}"].clip(-0.6, 2.0) - cost
        d[f"h60c_{s}"] = d[f"h60_{s}"].clip(-0.6, 2.0) - cost
        d[f"live_{s}"] = (d[f"v0_{s}"] > 0) & (d[f"v1_{s}"] > 0) & ((d[f"e2_{s}"] / d[f"e_{s}"] - 1).abs() < 0.08)
        d[f"good_{s}"] = (d[f"tr_{s}"] >= 0.05).astype(np.int8)
    d["y_any"] = ((d.win_CE == 1) | (d.win_PE == 1)).astype(np.int8)
    return d


def features(d):
    d = d.sort_values(["sym", "day", "m"]).reset_index(drop=True)
    d["is_index"] = d.sym.isin(INDEX).astype(np.int8)
    dd = d.groupby(["sym", "day"], sort=False).agg(o=("open", "first"), hi=("day_hi", "first"), lo=("day_lo", "first"),
                                                     r30=("rng30", "mean"), iv=("iv", "mean")).reset_index()
    dd["dr"] = (dd.hi - dd.lo) / dd.o
    g = dd.groupby("sym", sort=False)
    for c, n in (("dr", "med_dr"), ("r30", "med_r30"), ("iv", "med_iv")):
        dd[n] = g[c].transform(lambda x: x.rolling(20, min_periods=5).median().shift(1))
    d = d.merge(dd[["sym", "day", "med_dr", "med_r30", "med_iv"]], on=["sym", "day"], how="left")
    # same-time-of-day volume pace vs the previous 20 days
    for c in ("vol30", "cumvol", "vol5"):
        d[f"{c}_rel"] = d[c] / d.groupby(["sym", "m"], sort=False)[c].transform(
            lambda x: x.rolling(20, min_periods=5).median().shift(1)).replace(0, np.nan)
    s = d.med_r30
    for c in ("r5", "r10", "r30", "rng10", "rng30"):
        d[f"{c}n"] = d[c] / s
    d["dayrng_n"] = (d.dayhi - d.daylo) / d.med_dr
    d["daymove_n"] = d.daymove / d.med_dr
    d["gap_n"] = d.gap / d.med_dr
    d["pos"] = (-d.daylo / (d.dayhi - d.daylo)).where((d.dayhi - d.daylo) > 0)
    d["iv_rel"] = d.iv / d.med_iv
    d["prem_ce"] = d.e_CE / d.spot
    d["prem_pe"] = d.e_PE / d.spot
    d["pcr"] = d.pcr.clip(0, 5)
    dts = pd.to_datetime(d.day)
    d["dow"] = dts.dt.dayofweek
    expd = pd.to_datetime(d.exp, errors="coerce", format="%Y-%m-%d")
    d["dte"] = (expd - dts).dt.days.where(d.is_index == 1)
    return d


def market(d):
    """The market at the same minute: Nifty's own move and how broad the move is across all symbols."""
    n = d[d.sym == "NIFTY"][["day", "m", "r30n", "rng30n", "daymove_n", "r10n"]].rename(
        columns={"r30n": "nf_r30n", "rng30n": "nf_rng30n", "daymove_n": "nf_daymove_n", "r10n": "nf_r10n"})
    d = d.merge(n, on=["day", "m"], how="left")
    st = d[d.is_index == 0]
    b = st.groupby(["day", "m"]).agg(br30=("r30", lambda x: np.sign(x).mean()), act=("rng30n", "median"),
                                     vact=("vol30_rel", "median")).reset_index()
    d = d.merge(b, on=["day", "m"], how="left")
    d["rel_mkt"] = d.r30n - d.nf_r30n
    return d


FEATS = ["m", "r5n", "r10n", "r30n", "rng10n", "rng30n", "dayrng_n", "daymove_n", "gap_n", "pos", "iv", "iv_rel",
         "iv_chg30", "iv_chg_day", "vol30_rel", "vol5_rel", "cumvol_rel", "oi_chg_day", "oi_chg30", "pcr", "prem_ce",
         "prem_pe", "med_dr", "is_index", "dow", "dte", "nf_r30n", "nf_rng30n", "nf_daymove_n", "nf_r10n", "br30", "act",
         "vact", "rel_mkt"]


def fit(tr, y):
    m = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.06, max_leaf_nodes=48, min_samples_leaf=400,
                                       l2_regularization=1.0, random_state=1)
    m.fit(tr[FEATS].astype(np.float32), tr[y])
    return m


if __name__ == "__main__":
    d = load()
    print("rows", len(d), "symbols", d.sym.nunique(), "days", d.day.nunique(), d.day.min(), d.day.max(), flush=True)
    d.to_parquet("/home/claude/rp/bm_feat.parquet", index=False)
    tr, va, te = d[d.day < TRAIN_END], d[(d.day >= TRAIN_END) & (d.day < VALID_END)], d[d.day >= VALID_END]
    print("train", len(tr), tr.day.nunique(), "valid", len(va), va.day.nunique(), "test", len(te), te.day.nunique())
    print("base rates (test): win CE %.3f PE %.3f any %.3f; avg res CE %.4f PE %.4f" % (
        te.win_CE.mean(), te.win_PE.mean(), te.y_any.mean(), te.res_CE.mean(), te.res_PE.mean()), flush=True)
    models = {}
    for y in ("win_CE", "win_PE", "y_any", "good_CE", "good_PE"):
        models[y] = fit(tr, y)
        for nm, part in (("valid", va), ("test", te)):
            p = models[y].predict_proba(part[FEATS].astype(np.float32))[:, 1]
            part = part.assign(p=p)
            print(y, nm, "AUC %.3f" % roc_auc_score(part[y], p), flush=True)
    import joblib
    joblib.dump(models, "/home/claude/rp/bm_models.joblib")
