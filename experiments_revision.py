#!/usr/bin/env python3
"""
VDL revision experiments (response to reviewers).

Runs, with fixed seeds, the additional analyses requested in review:
  R1  Robustness of the on-chain quality score (Algorithm 1, as implemented in
      ValuationDataLedger._calculateQualityScore) to inaccurate, strategically
      manipulated and coordinated (colluding) submissions, and to rapid market
      shifts; comparison with two alternative reference values (recent-window
      median, trend-adjusted median).
  R2  Incentive analysis of the token mechanism (mint reward + access fees, as
      implemented in ValuationDataLedger/_calculateReward/_calculateAccessCost)
      under honest, redundant (copying), Sybil and colluding behaviours, and
      under simulated mitigation rules (two of them are also implemented in contracts/CappedIncentiveToken.sol).
  R3  Parameter-sensitivity sweeps for the scoring parameters and the
      token-pricing parameters.
  R4  Valuation-model baselines (justification of XGBoost), robustness to
      missing feature values, and a label-free (realistic) verification filter
      that replaces the oracle filter used in experiments.py.

All quantities are produced by this script; nothing is hand-entered.
Run:  python3 experiments_revision.py      (writes results_revision.json and
      figures/revision/*.pdf|png)
"""
import json, time, math
from dataclasses import dataclass, replace
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

OUT = Path("results_revision.json")
FIG = Path("figures/revision"); FIG.mkdir(parents=True, exist_ok=True)
SEEDS = [42, 43, 44, 45, 46]
DAY = 1.0

# =====================================================================
#  Common: market model
# =====================================================================
def make_market(scenario, rng, days=720, regions=5):
    """Daily regional price index (log random walk). Regime changes at day 360."""
    idx = np.zeros((regions, days + 1))
    for r in range(regions):
        mu = rng.normal(0.003, 0.001) / 30.0           # ~0.3 %/month drift
        steps = mu + rng.normal(0, 0.002, size=days)   # daily noise
        if scenario == "boom":                         # +4 %/month after day 360
            steps[360:] += 0.04 / 30.0
        elif scenario == "crash":                      # -25 % over 60 days at day 360
            steps[360:420] += math.log(0.75) / 60.0
        idx[r, 1:] = np.cumsum(steps)
    return np.exp(idx)


def published_index(market, rng, lag=30, noise=0.01):
    """Index as an oracle would publish it: one-month lag + 1 % measurement noise."""
    R, D = market.shape
    pub = np.empty_like(market)
    for r in range(R):
        noisy = market[r] * np.exp(rng.normal(0, noise, size=D))
        shifted = np.concatenate([np.full(lag, noisy[0]), noisy[:-lag]])
        pub[r] = shifted
    return pub

# =====================================================================
#  Algorithm 1 (faithful port of _calculateQualityScore)
# =====================================================================
@dataclass(frozen=True)
class ScoreParams:
    base: int = 70
    rec1: int = 10; rec2: int = 5          # <30 d, <90 d
    diversity: int = 5
    first: int = 5
    inner: int = 25; outer: int = 50       # deviation bands (%)
    bonus: int = 10; pen1: int = 10; pen2: int = 20
    track: int = 5; track_n: int = 50
    min_score: int = 60

CONTRACT = ScoreParams()
TIGHT = ScoreParams(inner=10, outer=20)   # proposed revision (sensitivity-selected)


def ref_value(kind, chain, t_now, region, pub, window=180):
    vals = np.array([c[1] for c in chain], dtype=float)
    if kind == "median":
        return float(np.median(vals))
    if kind == "window":
        rec = [c[1] for c in chain if t_now - c[0] <= window]
        return float(np.median(rec)) if rec else float(np.median(vals))
    if kind == "trend":
        tn = int(min(t_now, pub.shape[1] - 1))
        adj = [c[1] * pub[region, tn] / pub[region, int(c[0])] for c in chain]
        return float(np.median(adj))
    raise ValueError(kind)


def quality_score(p, v, approach, age_days, chain, ref, count):
    s = p.base
    if age_days < 30: s += p.rec1
    elif age_days < 90: s += p.rec2
    if chain:
        if any(c[2] != approach for c in chain): s += p.diversity
        dev = int(abs(v - ref) * 100 // ref)          # integer % as in Solidity
        if dev > p.outer: s -= p.pen2
        elif dev > p.inner: s -= p.pen1
        else: s += p.bonus
    else:
        s += p.first
    if count > p.track_n: s += p.track
    return min(s, 100)

# =====================================================================
#  R1: scoring robustness
# =====================================================================
TYPE_MIX = {"honest": 0.80, "careless": 0.10, "manipulator": 0.10}


def make_submissions(scenario, rng, market, P=1500, collusion=False):
    R, D = market.shape
    days = D - 1
    region = rng.integers(0, R, size=P)
    v0 = rng.lognormal(12.6, 0.4, size=P)
    subs = []
    targets = set(rng.choice(P, size=int(0.15 * P), replace=False)) if collusion else set()
    for p in range(P):
        n = 1 + rng.poisson(4)
        times = np.sort(rng.uniform(0, days, size=n))
        for k, t in enumerate(times):
            typ = rng.choice(list(TYPE_MIX), p=list(TYPE_MIX.values()))
            if collusion:
                # targeted properties: submissions 2 and 3 come from a colluding ring
                if p in targets and k in (1, 2):
                    typ = "colluder"
                elif typ == "manipulator":
                    typ = "honest"      # isolate the coordinated attack
            lag = rng.uniform(0, 29) if typ in ("manipulator", "colluder") else rng.uniform(0, 120)
            ti = max(0, int(t - lag))
            truth = v0[p] * market[region[p], ti]
            if typ == "honest": f = math.exp(rng.normal(0, 0.04))
            elif typ == "careless": f = math.exp(rng.normal(0, 0.15))
            elif typ == "manipulator": f = (1 + rng.uniform(0.10, 0.30)) * math.exp(rng.normal(0, 0.02))
            else: f = 1.20 * math.exp(rng.normal(0, 0.01))   # coordinated +20 %
            subs.append(dict(prop=p, region=int(region[p]), t=float(t), age=float(t - ti),
                             value=truth * f, truth=truth, type=typ,
                             approach=int(rng.integers(1, 4)),
                             app=int(rng.integers(0, 400))))
    subs.sort(key=lambda s: s["t"])
    return subs


def run_scoring(subs, params, kind, pub, seed):
    rng = np.random.default_rng(seed)
    counts = rng.integers(0, 100, size=400)
    chains = {}
    out = []
    for s in subs:
        chain = chains.get(s["prop"], [])
        ref = ref_value(kind, chain, s["t"], s["region"], pub) if chain else None
        sc = quality_score(params, s["value"], s["approach"], s["age"], chain, ref, counts[s["app"]])
        acc = sc >= params.min_score
        dev = abs(s["value"] - ref) / ref if chain else np.nan
        out.append((s["type"], bool(chain), sc, acc, dev, ref, s["truth"]))
        if acc:
            chains.setdefault(s["prop"], []).append((s["t"], s["value"], s["approach"]))
            counts[s["app"]] += 1
    return pd.DataFrame(out, columns=["type", "has_prior", "score", "accepted", "dev", "ref", "truth"])


def scoring_metrics(df, inner):
    m = {}
    d = df[df.has_prior]
    for typ in sorted(d.type.unique()):
        x = d[d.type == typ]
        m[typ] = {"n": int(len(x)),
                  "accept_rate": float(x.accepted.mean()),
                  "consistency_bonus_rate": float((x.dev * 100 <= inner + 1).mean()),
                  "penalised_rate": float((x.dev * 100 > inner + 1).mean()),
                  "mean_score": float(x.score.mean())}
    for bad in ("careless", "manipulator", "colluder"):
        sub = d[d.type.isin(["honest", bad])]
        if (sub.type == bad).sum() > 0:
            m[f"auc_honest_vs_{bad}"] = float(roc_auc_score((sub.type == "honest").astype(int), sub.score))
    # bias of the reference value vs truth (median poisoning)
    m["ref_abs_err_pct"] = float((np.abs(d.ref - d.truth) / d.truth).mean() * 100)
    return m


def agg(list_of_dicts):
    """mean/sd across seeds for nested metric dicts"""
    def rec(ds):
        if isinstance(ds[0], dict):
            return {k: rec([d[k] for d in ds if k in d]) for k in ds[0]}
        a = np.array(ds, dtype=float)
        return {"mean": float(a.mean()), "sd": float(a.std())}
    return rec(list_of_dicts)


def experiment_scoring():
    res = {}
    for scen in ("stable", "boom", "crash", "collusion"):
        for kind in ("median", "window", "trend", "trend_tight"):
            params = TIGHT if kind == "trend_tight" else CONTRACT
            rk = "trend" if kind == "trend_tight" else kind
            runs = []
            for seed in SEEDS:
                rng = np.random.default_rng(seed)
                market = make_market("stable" if scen == "collusion" else scen, rng)
                pub = published_index(market, rng)
                subs = make_submissions(scen, rng, market, collusion=(scen == "collusion"))
                df = run_scoring(subs, params, rk, pub, seed)
                runs.append(scoring_metrics(df, params.inner))
            res[f"{scen}/{kind}"] = agg(runs)
            h = res[f"{scen}/{kind}"]["honest"]
            print(f"  {scen:9s} {kind:6s} honest pen={h['penalised_rate']['mean']:.3f} "
                  f"rej={1-h['accept_rate']['mean']:.3f}  "
                  + "  ".join(f"{k}={v['mean']:.3f}" for k, v in res[f'{scen}/{kind}'].items() if k.startswith('auc')))
    return res

# =====================================================================
#  R3a: scoring-parameter sensitivity
# =====================================================================
def experiment_scoring_sensitivity():
    res = {}
    bands = [5, 10, 15, 20, 25, 30]
    mins = [55, 60, 65, 70, 75]
    data = {}
    for scen in ("stable", "boom"):
        for seed in SEEDS[:3]:
            rng = np.random.default_rng(seed)
            market = make_market(scen, rng)
            pub = published_index(market, rng)
            data[(scen, seed)] = (make_submissions(scen, rng, market), pub)
    for scen in ("stable", "boom"):
        for kind in ("median", "trend"):
            for b in bands:
                for mn in mins:
                    p = replace(CONTRACT, inner=b, outer=2 * b, min_score=mn)
                    runs = []
                    for seed in SEEDS[:3]:
                        subs, pub = data[(scen, seed)]
                        df = run_scoring(subs, p, kind, pub, seed)
                        d = df[df.has_prior]
                        runs.append({
                            "honest_reject": float(1 - d[d.type == "honest"].accepted.mean()),
                            "honest_penalised": float((d[d.type == "honest"].dev * 100 > b + 1).mean()),
                            "manip_accept": float(d[d.type == "manipulator"].accepted.mean()),
                            "careless_accept": float(d[d.type == "careless"].accepted.mean()),
                            "auc_manip": float(roc_auc_score(
                                (d[d.type.isin(["honest", "manipulator"])].type == "honest").astype(int),
                                d[d.type.isin(["honest", "manipulator"])].score)),
                        })
                    res[f"{scen}/{kind}/inner{b}/min{mn}"] = agg(runs)
        print(f"  sensitivity {scen} done")
    # bonus / penalty magnitude sweep at contract bands
    mag = {}
    for (bo, p1, p2) in [(5, 5, 10), (10, 10, 20), (15, 15, 30), (20, 20, 40)]:
        runs = []
        for seed in SEEDS[:3]:
            subs, pub = data[("stable", seed)]
            df = run_scoring(subs, replace(CONTRACT, bonus=bo, pen1=p1, pen2=p2), "median", pub, seed)
            d = df[df.has_prior]
            runs.append({"honest_reject": float(1 - d[d.type == "honest"].accepted.mean()),
                         "manip_accept": float(d[d.type == "manipulator"].accepted.mean()),
                         "careless_accept": float(d[d.type == "careless"].accepted.mean())})
        mag[f"bonus{bo}_pen{p1}_{p2}"] = agg(runs)
    res["magnitude_sweep_stable_median"] = mag
    return res

# =====================================================================
#  R2 + R3b: incentive analysis and token-pricing sensitivity
# =====================================================================
@dataclass(frozen=True)
class Pricing:
    base_cost: float = 5.0
    rec_hi: float = 1.50; rec_lo: float = 1.25    # <30 d, <90 d
    q_prem: float = 1.20; q_thr: int = 85
    reward_unit: float = 10.0                     # mint = score*10/100 tokens


@dataclass(frozen=True)
class Mitigation:
    novelty_cap: int = 0          # >0: only first k accepted subs per property per 90 d are minted
    per_identity: bool = False    # one minted reward per (identity, property) per 90 d
    escrow: bool = False          # accuracy-settled escrow with stake slashing
    consumer: str = "recent"      # "recent" | "quality"
    trend_ref: bool = False       # trend-adjusted reference in scoring
    dup_keeps_fee: bool = False   # True: a linked duplicate loses the reward but still sells access (on-chain variant)
    dup_link: bool = False        # near-duplicate (<1 % of reference, prior record <90 d)
                                  # is stored as a confirmation: no mint, no access revenue
    copier_noise: float = 0.01    # noise a copying agent adds to the reference value


AGENTS = {  # behaviour: (n_entities, identities per entity, hours per submission)
    "honest": (40, 1, 4.0),
    "redundant": (5, 1, 0.5),
    "sybil": (5, 4, 0.5),
    "colluder": (3, 1, 4.0),
}
BUDGET_H = 20.0       # hours / entity / month


def incentive_run(seed, pricing=Pricing(), mit=Mitigation(), months=12, P=3000,
                  demand=0.3, score_params=CONTRACT, sold_share=0.30):
    rng = np.random.default_rng(seed)
    days = months * 30 + 360
    market = make_market("stable", rng, days=days)
    pub = published_index(market, rng)
    R = market.shape[0]
    region = rng.integers(0, R, size=P)
    v0 = rng.lognormal(12.6, 0.4, size=P)
    sold = rng.random(P) < sold_share
    sale_day = rng.uniform(0, days, size=P).astype(int)
    sale_noise = np.exp(rng.normal(0, 0.03, size=P))

    # identities
    idents = []   # (behaviour, entity, identity id)
    for b, (ne, ni, _) in AGENTS.items():
        for e in range(ne):
            for i in range(ni):
                idents.append((b, f"{b}{e}"))
    n_id = len(idents)
    counts = rng.integers(0, 100, size=n_id)
    ent_of = [x[1] for x in idents]
    beh_of = [x[0] for x in idents]
    entity_ids = {}
    for k, e in enumerate(ent_of):
        entity_ids.setdefault(e, []).append(k)

    chains = {p: [] for p in range(P)}        # (t, value, approach, ident, score, recid)
    records = []                              # dict per accepted record
    minted = np.zeros(n_id); revenue = np.zeros(n_id); slashed = np.zeros(n_id)
    hours = np.zeros(n_id); nsub = np.zeros(n_id); errs = {b: [] for b in AGENTS}
    last_reward = {}                          # (ident, prop) -> t ; prop -> list of t
    prop_rewards = {p: [] for p in range(P)}
    ring_targets = rng.choice(P, size=200, replace=False)

    def truth(p, t): return v0[p] * market[region[p], int(max(0, min(t, days)))]   # inspections before day 0 use day 0

    def reference(p, t):
        ch = chains[p]
        if not ch: return None
        kind = "trend" if mit.trend_ref else "median"
        return ref_value(kind, [(c[0], c[1], c[2]) for c in ch], t, region[p], pub)

    def submit(k, p, t, value, approach, age):
        ch = chains[p]
        ref = reference(p, t)
        sc = quality_score(score_params, value, approach, age,
                           [(c[0], c[1], c[2]) for c in ch], ref, counts[k])
        nsub[k] += 1
        errs[beh_of[k]].append(abs(value / truth(p, t) - 1))
        if sc < score_params.min_score:
            return
        counts[k] += 1
        reward = sc * pricing.reward_unit / 100.0
        conf = False
        if mit.dup_link and ref is not None and any(t - c[0] < 90 for c in ch) \
                and abs(value / ref - 1) < 0.01:
            conf = not mit.dup_keeps_fee; reward = 0.0
        # --- mitigation rules (simulated; not in deployed Solidity) ---
        if mit.novelty_cap:
            recent = [x for x in prop_rewards[p] if t - x < 90]
            if len(recent) >= mit.novelty_cap: reward = 0.0
        if mit.per_identity:
            lt = last_reward.get((k, p))
            if lt is not None and t - lt < 90: reward = 0.0
        if reward > 0:
            prop_rewards[p].append(t); last_reward[(k, p)] = t
        if mit.escrow:
            if sold[p]:
                e = abs(value / (truth(p, sale_day[p]) * sale_noise[p]
                                 * truth(p, t) / truth(p, sale_day[p])) - 1)
                # settlement against the (index-adjusted) realised sale price
                pay = reward * max(0.0, 1 - e / 0.10)
                if e > 0.15: slashed[k] += 10.0
                reward = pay
            else:
                reward *= 0.5
        minted[k] += reward
        rec = dict(id=len(records), p=p, t=t, ident=k, score=sc, value=value)
        records.append(rec)
        ch.append((t, value, approach, k, sc, rec["id"], conf))

    for m in range(months):
        t0 = m * 30
        events = []
        for k in range(n_id):
            b = beh_of[k]
            ne, ni, cost = AGENTS[b]
            budget = BUDGET_H / ni               # entity budget split over its identities
            n = int(budget // cost)
            for _ in range(n):
                events.append((t0 + rng.uniform(0, 30), k))
        events.sort()
        ring_queue = list(rng.choice(ring_targets, size=len([1 for e in events if beh_of[e[1]] == "colluder"]) // 3 + 1))
        ring_pos = 0
        for (t, k) in events:
            b = beh_of[k]
            hours[k] += AGENTS[b][2]
            if b == "honest":
                p = int(rng.integers(0, P)); age = rng.uniform(0, 60)
                v = truth(p, t - age) * math.exp(rng.normal(0, 0.04))
                submit(k, p, t, v, int(rng.integers(1, 4)), age)
            elif b in ("redundant", "sybil"):
                cand = [r for r in records[-2000:]]
                if not cand: continue
                rec = cand[int(rng.integers(0, len(cand)))]
                p = rec["p"]; ref = reference(p, t)
                if mit.copier_noise <= 0.01:
                    v = ref * math.exp(rng.normal(0, mit.copier_noise))
                else:   # adaptive copier: perturb just enough to evade duplicate linking
                    v = ref * (1 + rng.choice([-1, 1]) * rng.uniform(0.01, mit.copier_noise))
                used = {c[2] for c in chains[p]}
                appr = next((a for a in (1, 2, 3) if a not in used), 1)
                submit(k, p, t, v, appr, rng.uniform(0, 29))
            else:  # colluder: coordinated +20 % on shared targets
                p = int(ring_queue[min(ring_pos // 3, len(ring_queue) - 1)]); ring_pos += 1
                age = rng.uniform(0, 29)
                v = truth(p, t - age) * 1.20 * math.exp(rng.normal(0, 0.01))
                submit(k, p, t, v, int(rng.integers(1, 4)), age)
        # consumer demand at end of month
        tm = t0 + 30
        for p in range(P):
            ch = [c for c in chains[p] if not c[6]] or chains[p]
            if not ch or rng.random() > demand: continue
            if mit.consumer == "recent":
                c = max(ch, key=lambda c: (c[0], c[4]))
            else:   # highest quality within 180 d, earliest among ties
                rec_c = [c for c in ch if tm - c[0] <= 180] or ch
                c = max(rec_c, key=lambda c: (c[4], -c[0]))
            age = tm - c[0]
            cost = pricing.base_cost
            if age < 30: cost *= pricing.rec_hi
            elif age < 90: cost *= pricing.rec_lo
            if c[4] > pricing.q_thr: cost *= pricing.q_prem
            revenue[c[3]] += cost

    tot = minted + revenue - slashed
    out = {}
    for b in AGENTS:
        ks = [k for k in range(n_id) if beh_of[k] == b]
        ents = len({ent_of[k] for k in ks})
        h = hours[ks].sum()
        out[b] = {
            "tokens_per_entity_month": float(tot[ks].sum() / ents / months),
            "tokens_per_hour": float(tot[ks].sum() / h) if h else 0.0,
            "minted_share": float(minted[ks].sum() / max(minted.sum(), 1e-9)),
            "revenue_share": float(revenue[ks].sum() / max(revenue.sum(), 1e-9)),
            "total_share": float(tot[ks].sum() / max(tot.sum(), 1e-9)),
            "mape_pct": float(np.mean(errs[b]) * 100) if errs[b] else float("nan"),
            "submissions": float(nsub[ks].sum()),
        }
    hh = out["honest"]["tokens_per_hour"]
    for b in ("redundant", "sybil", "colluder"):
        out[b]["tph_ratio_to_honest"] = out[b]["tokens_per_hour"] / hh if hh else float("nan")
    out["mint_to_spend_ratio"] = float(minted.sum() / max(revenue.sum(), 1e-9))
    return out


MITIGATIONS = {
    "M0_contract": Mitigation(),
    "M1a_per_identity_cap": Mitigation(per_identity=True),
    "M1b_per_property_cap": Mitigation(novelty_cap=1),
    "M2_escrow": Mitigation(escrow=True),
    "M3_quality_consumer": Mitigation(consumer="quality"),
    "M4_duplicate_link": Mitigation(dup_link=True),
    "M_all": Mitigation(novelty_cap=1, escrow=True, consumer="quality", trend_ref=True, dup_link=True),
    "M_all_adaptive_copier": Mitigation(novelty_cap=1, escrow=True, consumer="quality", trend_ref=True,
                                        dup_link=True, copier_noise=0.03),
}


def experiment_incentives():
    res = {}
    for name, mit in MITIGATIONS.items():
        res[name] = agg([incentive_run(s, mit=mit) for s in SEEDS[:3]])
        r = res[name]
        print(f"  {name:22s} tph honest={r['honest']['tokens_per_hour']['mean']:.2f} "
              f"redund x{r['redundant']['tph_ratio_to_honest']['mean']:.2f} "
              f"sybil x{r['sybil']['tph_ratio_to_honest']['mean']:.2f} "
              f"collud x{r['colluder']['tph_ratio_to_honest']['mean']:.2f}")
    return res


def experiment_onchain_policy():
    """The two rules implemented in CappedIncentiveToken.sol: M1b and the reward side of M4."""
    res = {}
    for name, noise in (("naive", 0.01), ("adaptive", 0.03)):
        runs = [incentive_run(s, mit=Mitigation(novelty_cap=1, dup_link=True, dup_keeps_fee=True, copier_noise=noise)) for s in SEEDS[:3]]
        res[name] = agg(runs); print("  on-chain policy", name, {b: round(res[name][b]["tph_ratio_to_honest"]["mean"], 2) for b in ("redundant", "sybil")})
    return res


def experiment_settlement_sensitivity():
    """Combined mitigations for different shares of parcels with an observed sale."""
    res = {}
    for mname in ("M_all", "M_all_adaptive_copier"):
        for sh in (0.0, 0.05, 0.30, 0.60, 1.0):
            runs = [incentive_run(s, mit=MITIGATIONS[mname], sold_share=sh) for s in SEEDS[:3]]
            res[f"{mname}/sold={sh}"] = agg(runs); print("  settlement", mname, sh, round(res[f"{mname}/sold={sh}"]["redundant"]["tph_ratio_to_honest"]["mean"], 2))
    return res


def experiment_pricing_sensitivity():
    grid = {
        "base_cost": [2.5, 5.0, 10.0],
        "rec_hi": [1.0, 1.25, 1.5, 2.0],
        "q_prem": [1.0, 1.2, 1.5],
        "q_thr": [80, 85, 90, 95],
    }
    res = {}
    for mname in ("M0_contract", "M_all"):
        for par, vals in grid.items():
            for v in vals:
                kw = {par: v}
                if par == "rec_hi": kw["rec_lo"] = 1 + (v - 1) / 2
                pr = replace(Pricing(), **kw)
                r = agg([incentive_run(s, pricing=pr, mit=MITIGATIONS[mname]) for s in SEEDS[:2]])
                res[f"{mname}/{par}={v}"] = r
        print(f"  pricing sweep {mname} done")
    return res

# =====================================================================
#  R4: model baselines, missing data, label-free verification
# =====================================================================
def experiment_models():
    import importlib.util, sys
    spec = importlib.util.spec_from_file_location("exp", "experiments.py")
    exp = importlib.util.module_from_spec(spec); spec.loader.exec_module(exp)
    import xgboost as xgb
    from sklearn.model_selection import train_test_split, KFold
    from sklearn.linear_model import Ridge
    from sklearn.neighbors import KNeighborsRegressor
    from sklearn.ensemble import RandomForestRegressor, GradientBoostingRegressor, HistGradientBoostingRegressor
    from sklearn.neural_network import MLPRegressor
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.impute import SimpleImputer
    from sklearn.metrics import mean_absolute_percentage_error as mape, r2_score

    F = exp.FEATURES
    df_lin = exp.generate_dataset()    # identical dataset to experiments.py (seed 42)
    # Non-linear variant: same features and fraud rows, fair value from a hedonic
    # function with interactions, saturation and threshold effects.
    rng_nl = np.random.default_rng(7)
    d = df_lin
    fv = (d.nbhd_med * (0.6 + 0.4 * np.exp(-d.dist_cbd / 8.0))
          + d.sqft * (90 + 25 * (d.condition - 1)) * (1 - 0.006 * np.minimum(d.age, 60))
          + 40_000 * np.log1p(d.lot_size / 5_000)
          + 6_000 * d.bathrooms + 15_000 * (d.bedrooms >= 4)
          - 30_000 * (d.age > 70) * (d.condition < 2.5)
          + rng_nl.normal(0, 15_000, size=len(d)))
    fv = np.clip(fv, 60_000, None)
    rep = fv * rng_nl.normal(1.0, 0.025, size=len(d))
    rep = np.where(d.is_fraud == 1, rep * rng_nl.uniform(1.08, 1.20, size=len(d)), rep)
    df_nl = d.copy(); df_nl["fair_value"] = fv; df_nl["reported"] = rep

    def models(seed):
        return {
            "Ridge (linear hedonic)": make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), Ridge(alpha=1.0)),
            "k-NN (k=10)": make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), KNeighborsRegressor(n_neighbors=10)),
            "Random forest": make_pipeline(SimpleImputer(strategy="median"), RandomForestRegressor(n_estimators=300, n_jobs=-1, random_state=seed)),
            "MLP (64-32)": make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                                         __import__("sklearn.compose", fromlist=["TransformedTargetRegressor"]).TransformedTargetRegressor(
                                             regressor=MLPRegressor(hidden_layer_sizes=(64, 32), max_iter=2000, early_stopping=True, random_state=seed),
                                             transformer=StandardScaler())),
            "Gradient boosting (sklearn)": make_pipeline(SimpleImputer(strategy="median"),
                                                         GradientBoostingRegressor(n_estimators=500, max_depth=6, learning_rate=0.1,
                                                                                   n_iter_no_change=20, validation_fraction=0.1, random_state=seed)),
            "HistGradientBoosting": HistGradientBoostingRegressor(max_iter=500, max_depth=6, learning_rate=0.1,
                                                                 early_stopping=True, validation_fraction=0.1, random_state=seed),
            "XGBoost": "xgb",
        }

    def fit_predict(name, m, Xtr, ytr, Xte, seed):
        if m == "xgb":
            Xa, Xv, ya, yv = train_test_split(Xtr, ytr, test_size=0.1, random_state=seed)
            mm = xgb.XGBRegressor(n_estimators=500, max_depth=6, learning_rate=0.1,
                                  early_stopping_rounds=20, random_state=seed)
            mm.fit(Xa, ya, eval_set=[(Xv, yv)], verbose=False)
            return mm.predict(Xte)
        m.fit(Xtr, ytr); return m.predict(Xte)

    res = {"baselines": {}, "baselines_nonlinear": {}, "verification": {}}
    split_seeds = [42, 1, 2, 3, 4]
    for dgp, df in (("baselines", df_lin), ("baselines_nonlinear", df_nl)):
      rows = {k: {"clean": [], "missing20": [], "time": []} for k in models(0)}
      for ss in split_seeds:
          tr, te = train_test_split(df, test_size=0.2, random_state=ss, stratify=df["is_fraud"])
          trv = tr[tr.is_fraud == 0]
          rng = np.random.default_rng(ss)
          def mask(X):
              X = X.astype(float)
              M = rng.random(X.shape) < 0.20
              return X.mask(M)
          Xtr_m, Xte_m = mask(trv[F]), mask(te[F])
          for name, m in models(ss).items():
              t1 = time.time()
              p = fit_predict(name, m, trv[F], trv["reported"], te[F], ss)
              rows[name]["time"].append(time.time() - t1)
              rows[name]["clean"].append((mape(te.fair_value, p) * 100, r2_score(te.fair_value, p)))
              m2 = models(ss)[name]
              p2 = fit_predict(name, m2, Xtr_m, trv["reported"], Xte_m, ss)
              rows[name]["missing20"].append(mape(te.fair_value, p2) * 100)
          print(f"  model baselines {dgp} split {ss} done")
      for name, r in rows.items():
        c = np.array(r["clean"])
        res[dgp][name] = {"mape_mean": float(c[:, 0].mean()), "mape_sd": float(c[:, 0].std()),
                                  "r2_mean": float(c[:, 1].mean()),
                                  "mape_missing20_mean": float(np.mean(r["missing20"])),
                                  "mape_missing20_sd": float(np.std(r["missing20"])),
                                  "fit_time_s_mean": float(np.mean(r["time"]))}

    df = df_lin
    # ---- label-free verification filter (realistic) vs oracle filter -------
    ver = {k: [] for k in ("unverified", "oracle_filter_reported_target",
                           "detector_filter_reported_target", "oracle_filter_fair_target")}
    flag_stats = []
    for ss in split_seeds:
        tr, te = train_test_split(df, test_size=0.2, random_state=ss, stratify=df["is_fraud"])
        def xgbfit(X, y, seed=ss):
            Xa, Xv, ya, yv = train_test_split(X, y, test_size=0.1, random_state=seed)
            mm = xgb.XGBRegressor(n_estimators=500, max_depth=6, learning_rate=0.1,
                                  early_stopping_rounds=20, random_state=seed)
            mm.fit(Xa, ya, eval_set=[(Xv, yv)], verbose=False); return mm
        def ev(mm): return mape(te.fair_value, mm.predict(te[F])) * 100
        ver["unverified"].append(ev(xgbfit(tr[F], tr.reported)))
        o = tr[tr.is_fraud == 0]
        ver["oracle_filter_reported_target"].append(ev(xgbfit(o[F], o.reported)))
        ver["oracle_filter_fair_target"].append(ev(xgbfit(o[F], o.fair_value)))
        # cross-fitted residual detector, no fraud labels used
        oof = np.zeros(len(tr))
        for a, b in KFold(5, shuffle=True, random_state=ss).split(tr):
            mm = xgbfit(tr.iloc[a][F], tr.iloc[a].reported)
            oof[b] = mm.predict(tr.iloc[b][F])
        resid = (tr.reported.values - oof) / oof
        keep = resid <= 0.10                                    # flag over-valuation > 10 %
        kept = tr[keep]
        flag_stats.append({"flagged_frac": float(1 - keep.mean()),
                           "fraud_recall": float((~keep[tr.is_fraud.values == 1]).mean()),
                           "flag_precision": float(tr.is_fraud.values[~keep].mean())})
        ver["detector_filter_reported_target"].append(ev(xgbfit(kept[F], kept.reported)))
    res["verification"] = {k: {"mape_mean": float(np.mean(v)), "mape_sd": float(np.std(v))} for k, v in ver.items()}
    res["verification"]["detector_flag_stats"] = agg(flag_stats)
    return res

# =====================================================================
#  Figures
# =====================================================================
def figures(R):
    import matplotlib; matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 9, "font.family": "serif"})
    # Fig R1: honest penalised rate & manipulator acceptance, per scenario/reference
    sc = ["stable", "boom", "crash", "collusion"]; kinds = ["median", "window", "trend", "trend_tight"]
    lab = {"median": "Median, b=25 (deployed)", "window": "180-d window median, b=25",
           "trend": "Trend-adj. median, b=25", "trend_tight": "Trend-adj. median, b=10"}
    fig, ax = plt.subplots(1, 2, figsize=(7.2, 2.8))
    w = 0.2
    for i, k in enumerate(kinds):
        hp = [R["scoring"][f"{s}/{k}"]["honest"]["penalised_rate"]["mean"] * 100 for s in sc]
        hpe = [R["scoring"][f"{s}/{k}"]["honest"]["penalised_rate"]["sd"] * 100 for s in sc]
        bad = []
        for s in sc:
            key = "colluder" if s == "collusion" else "manipulator"
            bad.append(R["scoring"][f"{s}/{k}"][key]["consistency_bonus_rate"]["mean"] * 100)
        x = np.arange(len(sc)) + (i - 1.5) * w
        ax[0].bar(x, hp, w, yerr=hpe, label=lab[k], capsize=2)
        ax[1].bar(x, bad, w, label=lab[k])
    for a, t in zip(ax, ["(a) Honest submissions penalised (%)",
                         "(b) Manipulated/colluding subs. given\nconsistency bonus (%)"]):
        a.set_xticks(range(len(sc))); a.set_xticklabels(["Stable", "Boom", "Crash", "Collusion"])
        a.set_title(t, fontsize=9)
    h, l = ax[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=4, fontsize=7, frameon=False)
    fig.tight_layout(rect=(0, 0.08, 1, 1)); fig.savefig(FIG / "scoring_robustness.pdf"); fig.savefig(FIG / "scoring_robustness.png", dpi=200)
    plt.close(fig)

    # Fig R2: tokens per hour by behaviour under mitigations
    names = list(MITIGATIONS)
    labels = ["M0\ncontract", "M1a\nper-ident.\ncap", "M1b\nper-prop.\ncap", "M2\nescrow", "M3\nquality\nconsumer",
              "M4\ndup.\nlink", "All", "All, adapt.\ncopier"]
    behs = ["honest", "redundant", "sybil", "colluder"]
    fig, ax = plt.subplots(figsize=(7.4, 3.0))
    w = 0.2
    for i, b in enumerate(behs):
        y = [R["incentives"][n][b]["tokens_per_hour"]["mean"] for n in names]
        e = [R["incentives"][n][b]["tokens_per_hour"]["sd"] for n in names]
        ax.bar(np.arange(len(names)) + (i - 1.5) * w, y, w, yerr=e, capsize=2, label=b.capitalize())
    ax.set_xticks(range(len(names))); ax.set_xticklabels(labels, fontsize=8)
    ax.set_ylabel("VDLT earned per hour of effort"); ax.legend(fontsize=8, ncol=4)
    fig.tight_layout(); fig.savefig(FIG / "incentives.pdf"); fig.savefig(FIG / "incentives.png", dpi=200)
    plt.close(fig)

    # Fig R3: sensitivity heatmaps (stable & boom, median ref): honest reject & manip accept
    bands = [5, 10, 15, 20, 25, 30]; mins = [55, 60, 65, 70, 75]
    fig, ax = plt.subplots(1, 4, figsize=(7.4, 2.4), sharey=True)
    panels = [("stable", "median", "honest_reject", "Honest rejected\n(stable, median)"),
              ("boom", "median", "honest_reject", "Honest rejected\n(boom, median)"),
              ("boom", "trend", "honest_reject", "Honest rejected\n(boom, trend-adj.)"),
              ("stable", "median", "manip_accept", "Manipulated accepted\n(stable, median)")]
    for a, (s, k, met, title) in zip(ax, panels):
        M = np.array([[R["scoring_sensitivity"][f"{s}/{k}/inner{b}/min{m}"][met]["mean"] * 100 for b in bands] for m in mins])
        im = a.imshow(M, cmap="viridis", vmin=0, vmax=100, aspect="auto", origin="lower")
        for i in range(len(mins)):
            for j in range(len(bands)):
                a.text(j, i, f"{M[i,j]:.0f}", ha="center", va="center", fontsize=6,
                       color="white" if M[i, j] < 60 else "black")
        a.set_xticks(range(len(bands))); a.set_xticklabels(bands, fontsize=7)
        a.set_title(title, fontsize=8); a.set_xlabel("Inner band $b$ (%)", fontsize=7)
    ax[0].set_yticks(range(len(mins))); ax[0].set_yticklabels(mins, fontsize=7); ax[0].set_ylabel("Min. score", fontsize=8)
    fig.tight_layout(); fig.savefig(FIG / "scoring_sensitivity.pdf"); fig.savefig(FIG / "scoring_sensitivity.png", dpi=200)
    plt.close(fig)


if __name__ == "__main__":
    import sys
    t0 = time.time()
    stages = sys.argv[1:] or ["scoring", "scoring_sensitivity", "incentives", "pricing_sensitivity", "settlement_sensitivity", "onchain_policy", "models"]
    R = json.loads(OUT.read_text()) if OUT.exists() and sys.argv[1:] else {}
    fns = {"scoring": experiment_scoring, "scoring_sensitivity": experiment_scoring_sensitivity,
           "incentives": experiment_incentives, "pricing_sensitivity": experiment_pricing_sensitivity,
           "settlement_sensitivity": experiment_settlement_sensitivity,
           "onchain_policy": experiment_onchain_policy,
           "models": experiment_models}
    for st in stages:
        if st == "figures": continue
        print(f"=== {st} ==="); R[st] = fns[st]()
    R["meta"] = {"seeds": SEEDS, "last_run_stages": stages, "last_runtime_s": time.time() - t0}
    OUT.write_text(json.dumps(R, indent=1))
    if {"scoring", "scoring_sensitivity", "incentives", "models"} <= set(R): figures(R)   # needs all main stages
    print(f"done in {time.time()-t0:.0f}s")
