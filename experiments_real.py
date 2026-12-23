#!/usr/bin/env python3
"""
Experiments of the second revision (public transaction data and privacy components).

  avm        valuation models and verification filters on King County sales
  fraud      fraud triage with label-free, cross-fitted residuals (synthetic + King County)
  scoring    quality-score behaviour on real repeat-sale chains (HM Land Registry)
  incentive  token incentives on parcels, sales and indices from HM Land Registry
  federated  multi-round federated training, secure aggregation, record-level DP
  dp         differentially private release of regional price aggregates
  fraud_patterns    fraud triage under five fraud patterns (King County)
  federated_attack  federated training with one malicious institution

Real:       prices, dates, property attributes, repeat-sale chains, regional indices.
Simulated:  the valuation fraud, the appraisers and their behaviour. No public
            data set links individual appraisals to later sales or to proven fraud.
Usage: python3 experiments_real.py [stage ...]     (see data/README.md for the data)
"""
import json, math, sys, time, glob
from pathlib import Path
import numpy as np, pandas as pd
import experiments_revision as rev
from sklearn.model_selection import GroupShuffleSplit, train_test_split, GroupKFold, KFold
from sklearn.metrics import mean_absolute_percentage_error as mape, r2_score, roc_auc_score, average_precision_score, precision_score, recall_score, f1_score, roc_curve

DATA = Path("data"); OUT = Path("results/results_real.json"); OUT.parent.mkdir(exist_ok=True)
SEEDS = [42, 1, 2, 3, 4]
ms = lambda a: {"mean": float(np.mean(a)), "sd": float(np.std(a))}

# ------------------------------------------------------------------ data
KC_COLS = ["id","price","bedrooms","bathrooms","sqft_living","sqft_lot","floors","waterfront","view","condition","grade","sqft_above","sqft_basement","yr_built","yr_renovated","zipcode","lat","long","sqft_living15","sqft_lot15","year","month","day"]
def king_county():
    lines = (DATA / "kc.arff").read_text().split("@DATA")[1].strip().splitlines()
    d = pd.DataFrame([l.split(",") for l in lines if l.strip()], columns=KC_COLS).astype(float)
    d["age"] = d.year - d.yr_built; d["renovated"] = (d.yr_renovated > 0).astype(float)
    d["t"] = (d.year - 2014) * 12 + d.month
    return d
KC_F = ["bedrooms","bathrooms","sqft_living","sqft_lot","floors","waterfront","view","condition","grade","sqft_above","sqft_basement","age","renovated","lat","long","sqft_living15","sqft_lot15","t"]

def inject_fraud(price, rng, rate=0.05):
    f = np.zeros(len(price), int); f[rng.choice(len(price), int(rate * len(price)), replace=False)] = 1
    return np.where(f == 1, price * (1 + rng.uniform(0.08, 0.20, len(price))), price), f

def xgbfit(X, y, seed):
    import xgboost as xgb
    Xa, Xv, ya, yv = train_test_split(X, y, test_size=0.1, random_state=seed)
    m = xgb.XGBRegressor(n_estimators=500, max_depth=6, learning_rate=0.1, early_stopping_rounds=20, random_state=seed, n_jobs=2)
    m.fit(Xa, ya, eval_set=[(Xv, yv)], verbose=False); return m

# ------------------------------------------------------------------ AVM on real prices
def stage_avm():
    from sklearn.pipeline import make_pipeline; from sklearn.preprocessing import StandardScaler
    from sklearn.linear_model import Ridge; from sklearn.neighbors import KNeighborsRegressor
    from sklearn.ensemble import RandomForestRegressor, GradientBoostingRegressor, HistGradientBoostingRegressor
    from sklearn.neural_network import MLPRegressor
    d = king_county(); models = {}; filt = {k: [] for k in ("all", "oracle", "label_free")}; stats = []
    for s in SEEDS:
        rng = np.random.default_rng(s)
        tr, te = next(GroupShuffleSplit(1, test_size=0.2, random_state=s).split(d, groups=d.id)); tr, te = d.iloc[tr], d.iloc[te]
        ytr = np.log(tr.price.values)
        M = {"Ridge (linear hedonic)": make_pipeline(StandardScaler(), Ridge(alpha=1.0)),
             "k-NN (k=10)": make_pipeline(StandardScaler(), KNeighborsRegressor(n_neighbors=10)),
             "Random forest": RandomForestRegressor(n_estimators=300, n_jobs=2, random_state=s),
             "MLP (64-32)": make_pipeline(StandardScaler(), MLPRegressor(hidden_layer_sizes=(64, 32), max_iter=2000, early_stopping=True, random_state=s)),
             "Gradient boosting (sklearn)": GradientBoostingRegressor(n_estimators=500, max_depth=6, learning_rate=0.1, n_iter_no_change=20, validation_fraction=0.1, random_state=s),
             "HistGradientBoosting": HistGradientBoostingRegressor(max_iter=500, max_depth=6, learning_rate=0.1, early_stopping=True, validation_fraction=0.1, random_state=s),
             "XGBoost": None}
        for k, m in M.items():
            m = xgbfit(tr[KC_F], ytr, s) if m is None else m.fit(tr[KC_F].values, ytr)
            p = np.exp(m.predict(te[KC_F] if k == "XGBoost" else te[KC_F].values))
            models.setdefault(k, []).append((mape(te.price, p) * 100, r2_score(te.price, p), np.median(np.abs(p / te.price - 1)) * 100))
        rep, fr = inject_fraud(tr.price.values, rng); ly = np.log(rep)
        ev = lambda m: mape(te.price, np.exp(m.predict(te[KC_F]))) * 100
        filt["all"].append(ev(xgbfit(tr[KC_F], ly, s)))
        filt["oracle"].append(ev(xgbfit(tr[KC_F][fr == 0], ly[fr == 0], s)))
        oof = np.zeros(len(tr))
        for a, b in GroupKFold(5).split(tr, groups=tr.id): oof[b] = np.exp(xgbfit(tr[KC_F].iloc[a], ly[a], s).predict(tr[KC_F].iloc[b]))
        keep = rep <= oof * 1.10
        filt["label_free"].append(ev(xgbfit(tr[KC_F][keep], ly[keep], s)))
        stats.append((1 - keep.mean(), fr[~keep].mean(), (~keep)[fr == 1].mean()))
        print("  avm split", s, filt["all"][-1], filt["oracle"][-1], filt["label_free"][-1], flush=True)
    st = np.array(stats)
    diff = lambda k: ms(np.array(filt[k]) - np.array(filt["all"]))
    return {"n": len(d), "models": {k: {"mape": ms([x[0] for x in v]), "r2": ms([x[1] for x in v]), "median_ape": ms([x[2] for x in v])} for k, v in models.items()},
            "filters": {k: ms(v) for k, v in filt.items()}, "filter_minus_all": {k: diff(k) for k in ("oracle", "label_free")},
            "label_free_flag": {"removed_share": ms(st[:, 0]), "precision": ms(st[:, 1]), "recall": ms(st[:, 2])}}

# ------------------------------------------------------------------ fraud triage
def fraud_eval(X, reported, fraud, sqft, cond_age, nbhd, groups, log, seed):
    """Residuals come from a model trained on reported values without fraud labels
    (five-fold cross-fitted). Labels are used only to train the supervised detector."""
    from sklearn.ensemble import IsolationForest, RandomForestClassifier
    g = np.arange(len(X)) if groups is None else groups; y = np.log(reported) if log else reported; oof = np.zeros(len(X))
    for a, b in GroupKFold(5, shuffle=True, random_state=seed).split(X, groups=g):
        p = xgbfit(X.iloc[a], y[a], seed).predict(X.iloc[b]); oof[b] = np.exp(p) if log else p
    r = (reported - oof) / oof
    F = np.column_stack([r, np.abs(reported - oof), reported / np.maximum(sqft, 1), cond_age, (reported - nbhd) / nbhd])
    tr, te = next(GroupShuffleSplit(1, test_size=0.2, random_state=seed).split(F, groups=g)); out = {}; roc = {}
    for t in (0.10, 0.15):
        fl = r[te] > t; out[f"threshold_{int(t*100)}"] = dict(precision=precision_score(fraud[te], fl, zero_division=0), recall=recall_score(fraud[te], fl), f1=f1_score(fraud[te], fl))
    iso = IsolationForest(n_estimators=100, contamination=0.05, random_state=seed).fit(F[tr]); si_tr, si = -iso.score_samples(F[tr]), -iso.score_samples(F[te])
    rf = RandomForestClassifier(n_estimators=100, max_depth=10, random_state=seed, n_jobs=2).fit(F[tr], fraud[tr])
    hy = RandomForestClassifier(n_estimators=100, max_depth=10, random_state=seed, n_jobs=2).fit(np.c_[F[tr], si_tr], fraud[tr])
    for k, sc, fl in (("residual", r[te], None), ("isolation_forest", si, iso.predict(F[te]) == -1), ("random_forest", rf.predict_proba(F[te])[:, 1], rf.predict(F[te])), ("hybrid", hy.predict_proba(np.c_[F[te], si])[:, 1], hy.predict(np.c_[F[te], si]))):
        top = np.argsort(-sc)[: int(0.05 * len(sc))]
        o = dict(auc=roc_auc_score(fraud[te], sc), ap=average_precision_score(fraud[te], sc), top5_precision=fraud[te][top].mean(), top5_recall=fraud[te][top].sum() / fraud[te].sum())
        if fl is not None: o.update(precision=precision_score(fraud[te], fl, zero_division=0), recall=recall_score(fraud[te], fl), f1=f1_score(fraud[te], fl))
        out[k] = o; x, yy, _ = roc_curve(fraud[te], sc); q = np.linspace(0, 1, 51); roc[k] = np.interp(q, x, yy).tolist()
    return out, roc

def stage_fraud():
    import experiments as ex
    df = ex.generate_dataset(); kc = king_county(); res = {}; R = {}
    for name in ("synthetic", "king_county"):
        runs, rocs = [], []
        for s in SEEDS:
            if name == "synthetic":
                o, c = fraud_eval(df[ex.FEATURES], df.reported.values, df.is_fraud.values, df.sqft.values, (df.condition / np.maximum(df.age, 1)).values, df.nbhd_med.values, None, False, s)
            else:
                rep, fr = inject_fraud(kc.price.values, np.random.default_rng(s))
                nb = pd.Series(rep).groupby(kc.zipcode.values).transform("median").values
                o, c = fraud_eval(kc[KC_F], rep, fr, kc.sqft_living.values, (kc.condition / np.maximum(kc.age, 1)).values, nb, kc.id.values, True, s)
            runs.append(o); rocs.append(c)
        res[name] = {k: {m: ms([r[k][m] for r in runs]) for m in runs[0][k]} for k in runs[0]}
        R[name] = {k: np.mean([r[k] for r in rocs], 0).tolist() for k in rocs[0]}
        print("  fraud", name, {k: round(v["auc"]["mean"], 3) for k, v in res[name].items() if "auc" in v}, flush=True)
    res["roc"] = R; return res

# ------------------------------------------------------------------ Land Registry
def ppd():
    f = DATA / "ppd_gm.pkl"
    if f.exists(): return pd.read_pickle(f)
    L = []
    for p in sorted(glob.glob(str(DATA / "ppd_gm_*.csv.gz"))):
        d = pd.read_csv(p, header=None, dtype=str, keep_default_na=False, usecols=[1, 2, 3, 4, 7, 8, 12, 14, 15])
        L.append(d)
    d = pd.concat(L); d.columns = ["price", "date", "pc", "type", "paon", "saon", "la", "cat", "status"]
    d = d[(d.cat == "A") & (d.type != "O") & (d.pc != "") & (d.status != "D")].copy()
    d["price"] = d.price.astype(float); d["date"] = pd.to_datetime(d.date.str[:10]); d["key"] = d.pc + "|" + d.paon + "|" + d.saon + "|" + d.type
    d = d[d.price.between(10_000, 5_000_000)].sort_values(["key", "date"]).drop_duplicates(["key", "date"]).reset_index(drop=True)
    d.to_pickle(f); return d

def hpi():
    """Monthly UK HPI per local authority, indexed by months since January 1995."""
    h = pd.read_csv(DATA / "ukhpi.csv", usecols=["Date", "RegionName", "Index"]); h["Date"] = pd.to_datetime(h.Date, dayfirst=True)
    h["m"] = (h.Date.dt.year - 1995) * 12 + h.Date.dt.month - 1; h["RegionName"] = h.RegionName.str.upper()
    return {r: g.sort_values("m")["Index"].values for r, g in h.groupby("RegionName")}
MONTH = lambda dt: (dt.dt.year - 1995) * 12 + dt.dt.month - 1
LAG = 2   # the UK HPI is published with a lag of about two months

ERAS = {"1995-2007": (1995, 2007), "2008-2012": (2008, 2012), "2013-2019": (2013, 2019), "2020-2024": (2020, 2024)}
def stage_scoring(n_parcels=60000):
    d = ppd(); H = hpi(); c = d.groupby("key").size(); keys = c[c >= 2].index
    info = {"sales": int(len(d)), "parcels": int(len(c)), "parcels_repeat": int(len(keys))}
    P = {"median": rev.CONTRACT, "window": rev.CONTRACT, "trend": rev.CONTRACT, "trend_tight": rev.TIGHT}
    allr = {}
    for s in SEEDS:
        rng = np.random.default_rng(s); pick = set(rng.choice(keys.values, n_parcels, replace=False)); x = d[d.key.isin(pick)].copy()
        x["m"] = MONTH(x.date); x["day"] = (x.date - pd.Timestamp("1995-01-01")).dt.days
        rows = []
        for k, g in x.groupby("key", sort=False):
            idx = H[g.la.iloc[0]]; pr, m, day, yr = g.price.values, g.m.values, g.day.values, g.date.dt.year.values
            ap = rng.integers(1, 4, len(g))
            for i in range(1, len(g)):
                hist = pr[:i]; med = np.median(hist); w = hist[day[i] - day[:i] <= 180]; win = np.median(w) if len(w) else med
                now = max(m[i] - LAG, 0); past = np.maximum(m[:i] - LAG, 0); tr = np.median(hist * idx[now] / idx[past])
                u, infl, a1, a2, cnt = rng.uniform(0, 120), rng.uniform(0.10, 0.30), rng.uniform(0, 29), int(rng.integers(1, 4)), int(rng.integers(0, 100))
                ch = [(0, h, a) for h, a in zip(hist, ap[:i])]
                for typ, v, age in (("real", pr[i], u), ("inflated", pr[i] * (1 + infl), a1)):
                    r = [yr[i], typ, day[i] - day[i - 1]]
                    for kind, ref in (("median", med), ("window", win), ("trend", tr), ("trend_tight", tr)):
                        p = P[kind]; sc = rev.quality_score(p, v, a2, age, ch, ref, cnt); dev = int(abs(v - ref) * 100 // ref)
                        r += [sc, dev <= p.inner, abs(ref / pr[i] - 1), sc - (p.rec1 if age < 30 else p.rec2 if age < 90 else 0)]
                    rows.append(r)
        cols = ["yr", "typ", "gap"] + [f"{a}_{k}" for k in P for a in ("score", "bonus", "err", "norec")]
        r = pd.DataFrame(rows, columns=cols)
        for era, (lo, hi) in {**ERAS, "all": (1995, 2024)}.items():
            q = r[r.yr.between(lo, hi)]; h, f = q[q.typ == "real"], q[q.typ == "inflated"]
            for k, p in P.items():
                allr.setdefault(era, {}).setdefault(k, []).append(dict(n=len(h), gap_years=h.gap.median() / 365.25, real_loses_bonus=1 - h[f"bonus_{k}"].mean(), real_rejected=(h[f"score_{k}"] < 60).mean(),
                    inflated_accepted=(f[f"score_{k}"] >= 60).mean(), inflated_bonus=f[f"bonus_{k}"].mean(), auc=roc_auc_score((q.typ == "real").astype(int), q[f"score_{k}"]), auc_without_recency=roc_auc_score((q.typ == "real").astype(int), q[f"norec_{k}"]), ref_err_median=h[f"err_{k}"].median()))
        print("  scoring seed", s, {k: round(allr["all"][k][-1]["auc"], 3) for k in P}, flush=True)
    return {"data": info, "eras": {e: {k: {m: ms([z[m] for z in v]) for m in v[0]} for k, v in kk.items()} for e, kk in allr.items()}}

def stage_incentive():
    """Replays the incentive simulation of experiments_revision.py on real parcels.
    Real: parcel values, sale dates in the window, local indices. Simulated: contributors."""
    d = ppd(); H = hpi(); d["m"] = MONTH(d.date); las = sorted(d.la[d.la.isin(H)].unique()); res = {}
    windows = {"2019 (flat)": 2019, "2021 (boom)": 2021}
    for wn, y0 in windows.items():
        m0 = (y0 - 1995) * 12; w0 = pd.Timestamp(f"{y0}-01-01"); base = d[(d.date < w0) & (d.date >= w0 - pd.DateOffset(years=10))].drop_duplicates("key", keep="last")
        fut = d[(d.date >= w0) & (d.date < w0 + pd.DateOffset(years=1))].drop_duplicates("key", keep="last").set_index("key")
        for name, mit in rev.MITIGATIONS.items():
            runs = []
            for s in rev.SEEDS[:3]:
                rng = np.random.default_rng(1000 + s); b = base.sample(3000, random_state=s)
                region = np.array([las.index(l) for l in b.la]); days = 720
                def path(la, lag):   # daily interpolation of the monthly index
                    g = H[la]; mm = np.clip(m0 - lag + np.arange(0, 26), 0, len(g) - 1); return np.interp(np.arange(days + 1) / 30.0, np.arange(26), g[mm])
                mk = np.array([path(l, 0) for l in las]); pub = np.array([path(l, LAG) for l in las]); n0 = mk[:, :1]; mk, pub = mk / n0, pub / n0
                val = b.price.values * np.array([H[l][m0] / H[l][m] for l, m in zip(b.la, b.m)])
                sold = b.key.isin(fut.index).values; sd = np.zeros(3000, int)
                for i, k in enumerate(b.key.values):
                    if sold[i]: f = fut.loc[k]; sd[i] = min((f.date - w0).days, 364); val[i] = f.price / mk[region[i], sd[i]]
                runs.append(replay(s, mit, mk, pub, region, val, sold, sd))
                runs[-1]["sold_share"] = float(sold.mean())
            res[f"{wn}/{name}"] = rev.agg(runs); r = res[f"{wn}/{name}"]
            print("  incentive", wn, name, round(r["redundant"]["tph_ratio_to_honest"]["mean"], 2), round(r["honest"]["tokens_per_hour"]["mean"], 2), flush=True)
    return res

def replay(seed, mit, mk, pub, region, val, sold, sd):
    """Runs rev.incentive_run with the market, parcels and sales replaced by real ones."""
    o = (rev.make_market, rev.published_index); D = {}
    class Rng:                      # intercepts the four draws that define parcels and sales
        def __init__(s, g): s.g, s.n = g, 0
        def __getattr__(s, a): return getattr(s.g, a)
        def integers(s, *a, **k):
            if k.get("size") == 3000 and "r" not in D: D["r"] = 1; s.g.integers(*a, **k); return region
            return s.g.integers(*a, **k)
        def lognormal(s, *a, **k): s.g.lognormal(*a, **k); return val
        def random(s, *a):
            x = s.g.random(*a)
            if a == (3000,) and "s" not in D: D["s"] = 1; return np.where(sold, 0.0, 1.0)
            return x
        def uniform(s, *a, **k):
            x = s.g.uniform(*a, **k)
            if k.get("size") == 3000 and "d" not in D: D["d"] = 1; return sd.astype(float)
            return x
    real = np.random.default_rng
    try:
        rev.make_market = lambda *a, **k: mk; rev.published_index = lambda *a, **k: pub; np.random.default_rng = lambda x: Rng(real(x))
        out = rev.incentive_run(seed, mit=mit); assert set(D) == {"r", "s", "d"}; return out
    finally: rev.make_market, rev.published_index = o; np.random.default_rng = real

# ------------------------------------------------------------------ federated training
# Public scaling constants fixed a priori (no statistic of the private records is used)
SC = dict(bedrooms=(3, 1), bathrooms=(2, 1), sqft_living=(2000, 1000), sqft_lot=(None, None), floors=(1.5, 0.5), waterfront=(0, 1), view=(0, 1), condition=(3, 1), grade=(7, 1), sqft_above=(1500, 1000), sqft_basement=(0, 500), age=(40, 30), renovated=(0, 1), lat=(47.5, 0.15), long=(-122.2, 0.15), sqft_living15=(2000, 1000), sqft_lot15=(None, None), t=(10, 4))
def scale(d):
    X = np.column_stack([(np.log(d[c]) - 9) if m is None else (d[c] - m) / s for c, (m, s) in SC.items()])
    return np.clip(X, -4, 4).astype(np.float64), (np.log(d.price.values) - 13.0) / 0.5
inv = lambda z: np.exp(np.clip(z, -8, 8) * 0.5 + 13.0)

class MLP:
    """Two hidden layers (64, 32), ReLU, squared error. Vectorised per-example gradients."""
    def __init__(s, d, rng, h=(64, 32)):
        dims = [d, *h, 1]; s.W = [np.vstack([rng.normal(0, math.sqrt(2 / a), (a, b)), np.zeros((1, b))]) for a, b in zip(dims[:-1], dims[1:])]
    def forward(s, X):
        A = [np.c_[X, np.ones(len(X))]]
        for i, W in enumerate(s.W):
            z = A[-1] @ W
            if i < len(s.W) - 1: A.append(np.c_[np.maximum(z, 0), np.ones(len(X))])
        return A, z[:, 0]
    def predict(s, X): return s.forward(X)[1]
    def grads(s, X, y, clip=None):
        A, p = s.forward(X); D = [None] * 3; D[2] = (p - y)[:, None]
        for i in (1, 0): D[i] = (D[i + 1] @ s.W[i + 1][:-1].T) * (A[i + 1][:, :-1] > 0)
        if clip:
            n = np.sqrt(sum((A[i] ** 2).sum(1) * (D[i] ** 2).sum(1) for i in range(3))); c = np.minimum(1, clip / np.maximum(n, 1e-12))[:, None]; D = [x * c for x in D]
        return [A[i].T @ D[i] for i in range(3)]      # sums over the batch
    def flat(s): return np.concatenate([w.ravel() for w in s.W])
    def load(s, v):
        o = 0
        for w in s.W: w[...] = v[o:o + w.size].reshape(w.shape); o += w.size
        return s

def sgd(m, X, y, steps, rng, lr, batch=64, dp=None):
    n = len(X)
    for _ in range(steps):
        if dp:                                        # Poisson sampling, clipping, Gaussian noise
            sig, C = dp; i = np.flatnonzero(rng.random(n) < batch / n); G = m.grads(X[i], y[i], C)
            G = [(g + rng.normal(0, sig * C, g.shape)) / batch for g in G]
        else:
            i = rng.integers(0, n, batch); G = [g / batch for g in m.grads(X[i], y[i])]
            nn = math.sqrt(sum((g ** 2).sum() for g in G)); G = [g * min(1, 5 / max(nn, 1e-12)) for g in G]
        for w, g in zip(m.W, G): w -= lr * g
    return m

def noise_multiplier(q, steps, eps, delta):
    import dp_accounting as da; from dp_accounting import rdp
    def e(sig):
        a = rdp.RdpAccountant(); a.compose(da.PoissonSampledDpEvent(q, da.GaussianDpEvent(sig)), steps); return a.get_epsilon(delta)
    lo, hi = 0.3, 50.0
    for _ in range(40):
        mid = (lo + hi) / 2
        if e(mid) > eps: lo = mid
        else: hi = mid
    return hi, e(hi)

def stage_federated(K=8, rounds=300, local=20, lr=0.05):
    from secure_aggregation import secure_sum
    from sklearn.cluster import KMeans
    d = king_county(); res = {"clients": K, "rounds": rounds, "local_steps": local, "delta": 1e-5}; M = {}; curves = {}; hetero = []; sa = []; sigs = {}
    z = d.groupby("zipcode")[["lat", "long"]].mean(); cl = dict(zip(z.index, KMeans(K, n_init=20, random_state=0).fit_predict(z)))   # public postcode geography
    d["client"] = d.zipcode.map(cl)
    for s in SEEDS:
        tr, te = next(GroupShuffleSplit(1, test_size=0.2, random_state=s).split(d, groups=d.id)); tr, te = d.iloc[tr], d.iloc[te]
        Xte, _ = scale(te); yte = te.price.values; ev = lambda m, k=None: mape(yte[k], inv(m.predict(Xte[k]))) * 100 if k is not None else mape(yte, inv(m.predict(Xte))) * 100
        N = [scale(tr[tr.client == k]) for k in range(K)]; sz = np.array([len(x[0]) for x in N]); w = sz / sz.sum(); own = [te.client.values == k for k in range(K)]
        hetero.append([sz.min(), sz.max(), tr.groupby("client").price.median().min(), tr.groupby("client").price.median().max()])
        init = lambda: MLP(len(SC), np.random.default_rng(s)); put = lambda k, v: M.setdefault(k, []).append(v)
        Xa, ya = np.vstack([x[0] for x in N]), np.concatenate([x[1] for x in N])
        c = sgd(init(), Xa, ya, rounds * local * K, np.random.default_rng(s), lr); put("centralised", (ev(c), np.average([ev(c, o) for o in own], weights=w)))
        L = [sgd(init(), *N[k], rounds * local, np.random.default_rng([s, k]), lr) for k in range(K)]
        put("local_only", (np.average([ev(m) for m in L], weights=w), np.average([ev(m, o) for m, o in zip(L, own)], weights=w)))
        one = init().load(sum(wi * m.flat() for wi, m in zip(w, L))); put("one_shot_average", (ev(one), np.average([ev(one, o) for o in own], weights=w)))
        def fed(dp_eps=None, secure=False, clip_only=False):
            g = init().flat(); R = [np.random.default_rng([s, k, 7]) for k in range(K)]; cur = []; sg = None
            if dp_eps: sg = [noise_multiplier(64 / n, rounds * local, dp_eps, 1e-5)[0] for n in sz]; sigs.setdefault(dp_eps, []).append((min(sg), max(sg)))
            if clip_only: sg = [0.0] * K
            for r in range(rounds):
                U = [sgd(init().load(g), *N[k], local, R[k], lr, dp=(sg[k], 1.0) if sg else None).flat() for k in range(K)]
                if secure:
                    t0 = time.perf_counter(); vec = [np.r_[n * u, n] for n, u in zip(sz, U)]; tot, up, cost = secure_sum(vec); dt = time.perf_counter() - t0
                    plain = sum(wi * u for wi, u in zip(w, U)); g = tot[:-1] / tot[-1]; sa.append((np.abs(g - plain).max(), dt, cost, 8 * len(vec[0])))
                else: g = sum(wi * u for wi, u in zip(w, U))
                cur.append(ev(init().load(g)))
            return init().load(g), cur
        for name, kw in {"fedavg": {}, "fedavg_secagg": dict(secure=True), "fedavg_clip_only": dict(clip_only=True), "fedavg_dp_eps8": dict(dp_eps=8.0), "fedavg_dp_eps3": dict(dp_eps=3.0), "fedavg_dp_eps1": dict(dp_eps=1.0)}.items():
            m, cur = fed(**kw); put(name, (ev(m), np.average([ev(m, o) for o in own], weights=w))); curves.setdefault(name, []).append(cur)
            if name == "fedavg":   # personalisation: 200 further local steps at a lower rate
                T = [sgd(init().load(m.flat()), *N[k], 200, np.random.default_rng([s, k, 9]), lr / 5) for k in range(K)]
                put("fedavg_finetuned", (np.average([ev(x) for x in T], weights=w), np.average([ev(x, o) for x, o in zip(T, own)], weights=w)))
        print("  federated seed", s, {k: round(v[-1][0], 2) for k, v in M.items()}, flush=True)
    res["methods"] = {k: {"mape_global": ms([x[0] for x in v]), "mape_own_region": ms([x[1] for x in v])} for k, v in M.items()}
    res["curves"] = {k: np.mean(v, 0).tolist() for k, v in curves.items()}; res["parameters"] = int(len(MLP(len(SC), np.random.default_rng(0)).flat()))
    res["noise_multiplier"] = {str(k): [min(a for a, _ in v), max(b for _, b in v)] for k, v in sigs.items()}
    h = np.array(hetero); res["client_size"] = [float(h[:, 0].min()), float(h[:, 1].max())]; res["client_median_price"] = [float(h[:, 2].mean()), float(h[:, 3].mean())]
    a = np.array(sa); res["secure_aggregation"] = {"max_abs_weight_error": float(a[:, 0].max()), "ms_per_round_all_parties": ms(a[:, 1] * 1000), "bytes_per_client": float(a[0, 2]), "plain_bytes_per_client": float(a[0, 3])}
    # dropout recovery and masking checks
    rng = np.random.default_rng(0); V = [rng.normal(size=res["parameters"]) for _ in range(K)]; out, up, _ = secure_sum(V, dropped=(1, 5)); ok = sum(V[i] for i in range(K) if i not in (1, 5))
    try: secure_sum(V, dropped=(0, 1, 5)); aborts = False
    except RuntimeError: aborts = True
    from secure_aggregation import encode
    res["secure_aggregation"].update(dropout2_max_error=float(np.abs(out - ok).max()), aborts_with_3_dropped=aborts, masked_vs_plain_correlation=float(np.corrcoef(up[0].astype(float), encode(V[0]).astype(np.int64).astype(float))[0, 1]))
    return res

# ------------------------------------------------------------------ further fraud patterns
PATTERNS = ("inflation 8-20%", "mild inflation 3-8%", "deflation 8-20%", "inflation with overstated area", "local ring")
def inject_pattern(kc, name, rng):
    """5% of the King County records become fraudulent. Returns features, reported prices, labels."""
    n = len(kc); X = kc[KC_F].copy(); price = kc.price.values.copy(); k = int(0.05 * n); f = np.zeros(n, int)
    if name == "local ring":                       # all fraud sits in ten random postcodes
        z = rng.choice(np.unique(kc.zipcode), 10, replace=False); pool = np.flatnonzero(kc.zipcode.isin(z)); f[rng.choice(pool, min(k, len(pool) // 2), replace=False)] = 1
    else: f[rng.choice(n, k, replace=False)] = 1
    i = f == 1; u = rng.uniform(0.08, 0.20, n)
    if name == "mild inflation 3-8%": u = rng.uniform(0.03, 0.08, n)
    if name == "deflation 8-20%": u = -u
    price[i] *= 1 + u[i]
    if name == "inflation with overstated area":   # the reported floor area grows with the price
        for c in ("sqft_living", "sqft_above"): X.loc[i, c] = X.loc[i, c] * (1 + u[i])
    return X, price, f

def triage_features(kc, X, reported, seed):
    y = np.log(reported); oof = np.zeros(len(X)); g = kc.id.values
    for a, b in GroupKFold(5, shuffle=True, random_state=seed).split(X, groups=g): oof[b] = np.exp(xgbfit(X.iloc[a], y[a], seed).predict(X.iloc[b]))
    nb = pd.Series(reported).groupby(kc.zipcode.values).transform("median").values; r = (reported - oof) / oof
    return np.column_stack([r, np.abs(reported - oof), reported / np.maximum(X.sqft_living.values, 1), (kc.condition / np.maximum(kc.age, 1)).values, (reported - nb) / nb])

def stage_fraud_patterns():
    """Same protocol as stage_fraud. 'transfer' trains the detector on the first pattern only."""
    from sklearn.ensemble import RandomForestClassifier
    kc = king_county(); out = {p: {"share": [], "residual": [], "matched": [], "transfer": []} for p in PATTERNS}
    for s in SEEDS:
        tr, te = next(GroupShuffleSplit(1, test_size=0.2, random_state=s).split(kc, groups=kc.id.values)); base = None
        for p in PATTERNS:
            X, rep, f = inject_pattern(kc, p, np.random.default_rng(s)); F = triage_features(kc, X, rep, s)
            m = RandomForestClassifier(n_estimators=100, max_depth=10, random_state=s, n_jobs=2).fit(F[tr], f[tr]); base = base or m
            o = out[p]; o["share"].append(f.mean()); o["residual"].append(roc_auc_score(f[te], F[te][:, 0])); o["matched"].append(roc_auc_score(f[te], m.predict_proba(F[te])[:, 1])); o["transfer"].append(roc_auc_score(f[te], base.predict_proba(F[te])[:, 1]))
        print("  patterns seed", s, {p: [round(o[k][-1], 3) for k in ("residual", "matched", "transfer")] for p, o in out.items()}, flush=True)
    return {p: {k: ms(v) for k, v in o.items()} for p, o in out.items()}

# ------------------------------------------------------------------ manipulated federated updates
def stage_federated_attack(K=8, rounds=300, local=20, lr=0.05):
    """One of eight institutions is malicious (drawn per seed). Protocol as in stage_federated.
    'labels': trains on prices inflated by 20%. 'reversed': sends the global model minus its honest update."""
    from sklearn.cluster import KMeans
    d = king_county(); z = d.groupby("zipcode")[["lat", "long"]].mean(); d["client"] = d.zipcode.map(dict(zip(z.index, KMeans(K, n_init=20, random_state=0).fit_predict(z)))); M = {}; bad = []
    for s in SEEDS:
        tr, te = next(GroupShuffleSplit(1, test_size=0.2, random_state=s).split(d, groups=d.id)); tr, te = d.iloc[tr], d.iloc[te]
        Xte, _ = scale(te); yte = te.price.values; N = [scale(tr[tr.client == k]) for k in range(K)]; sz = np.array([len(x[0]) for x in N]); w = sz / sz.sum()
        b = int(np.random.default_rng([s, 11]).integers(K)); bad.append([b, float(w[b])])
        for attack in ("none", "labels", "reversed"):
            for agg in ("mean", "median"):
                g = MLP(len(SC), np.random.default_rng(s)).flat(); R = [np.random.default_rng([s, k, 7]) for k in range(K)]
                D = [(X, y + math.log(1.2) / 0.5) if attack == "labels" and k == b else (X, y) for k, (X, y) in enumerate(N)]
                for r in range(rounds):
                    U = [sgd(MLP(len(SC), np.random.default_rng(s)).load(g), *D[k], local, R[k], lr).flat() for k in range(K)]
                    if attack == "reversed": U[b] = 2 * g - U[b]
                    g = sum(wi * u for wi, u in zip(w, U)) if agg == "mean" else np.median(U, axis=0)
                p = inv(MLP(len(SC), np.random.default_rng(s)).load(g).predict(Xte)); M.setdefault(f"{attack}/{agg}", []).append((mape(yte, p) * 100, np.median(p / yte - 1) * 100))
        print("  attack seed", s, b, {k: round(v[-1][0], 2) for k, v in M.items()}, flush=True)
    return {"malicious": bad, "methods": {k: {"mape": ms([x[0] for x in v]), "per_seed": [x[0] for x in v], "median_bias": ms([x[1] for x in v])} for k, v in M.items()}}

# ------------------------------------------------------------------ DP release of aggregates
def stage_dp(reps=2000):
    """Quarterly geometric-mean price per local authority, Laplace mechanism on the mean of
    log prices clipped to public bounds. Neighbouring data sets differ in one record's value."""
    d = ppd(); d = d[d.date.dt.year == 2022]; lo, hi = math.log(20_000), math.log(2_000_000); rng = np.random.default_rng(0); out = {"sales": int(len(d))}
    for lvl, by in (("authority_quarter", ["la"]), ("authority_type_quarter", ["la", "type"])):
        raw = [np.log(x.price.values) for _, x in d.groupby(by + [d.date.dt.quarter])]; g = [np.clip(x, lo, hi) for x in raw]; n = np.array([len(x) for x in g])
        shift = max(abs(math.expm1(c.mean() - x.mean())) for c, x in zip(g, raw)) * 100   # effect of clipping, excluded from the errors below
        out[lvl] = {"cells": len(g), "n_median": float(np.median(n)), "n_min": int(n.min()), "clipping_shift_max_pct": float(shift), "eps": {}}
        for e in (0.1, 0.5, 1.0, 2.0):
            err = np.array([np.abs(np.expm1(rng.laplace(0, (hi - lo) / (k * e), reps))) for k in n]) * 100
            out[lvl]["eps"][str(e)] = {"median_error_pct": float(np.median(err)), "p95_error_pct": float(np.quantile(err, 0.95)), "worst_cell_median_pct": float(np.median(err, 1).max())}
    print("  dp", out["authority_quarter"]["eps"]); return out

STAGES = {"avm": stage_avm, "fraud": stage_fraud, "scoring": stage_scoring, "incentive": stage_incentive, "federated": stage_federated, "dp": stage_dp,
          "fraud_patterns": stage_fraud_patterns, "federated_attack": stage_federated_attack}
if __name__ == "__main__":
    todo = sys.argv[1:] or list(STAGES); res = json.loads(OUT.read_text()) if OUT.exists() else {}
    for k in todo:
        t = time.time(); print("==", k, flush=True); res[k] = STAGES[k](); OUT.write_text(json.dumps(res, indent=1)); print(f"   {time.time()-t:.0f}s", flush=True)
