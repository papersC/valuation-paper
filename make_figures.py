#!/usr/bin/env python3
"""Regenerates the data figures (2 to 9) from the results files."""
import json, sys; from pathlib import Path
import numpy as np, matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "figures"); OUT.mkdir(exist_ok=True)
B, S, O, G, R = "#0072B2", "#56B4E9", "#E69F00", "#009E73", "#B2352E"; T = "#1B7F79"
from matplotlib import font_manager as fm   # Latin Modern matches the article font (falls back to DejaVu)
FD = Path("/usr/share/texmf/fonts/opentype/public/lm"); MONO = None
if FD.exists():
    for q in ("lmroman10-regular.otf", "lmmono10-regular.otf"): fm.fontManager.addfont(FD / q)
    plt.rcParams["font.family"] = "Latin Modern Roman"; MONO = fm.FontProperties(fname=FD / "lmmono10-regular.otf", size=7)
plt.rcParams.update({"mathtext.fontset": "cm", "font.size": 8, "axes.titlesize": 8, "legend.fontsize": 7, "xtick.labelsize": 7, "ytick.labelsize": 7, "axes.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False, "axes.unicode_minus": False})
J = lambda p: json.loads(Path(p).read_text()); r = J("results/results_real.json"); v = J("results_revision.json"); g = J("results/gas.json")
save = lambda f, n: (f.savefig(OUT / n, bbox_inches="tight", pad_inches=0.03), plt.close(f))

# Fig. 2: gas
C = {"ValuationDataLedger": B, "VDLAccessControl": S, "VDLGovernance": O, "VDLIncentiveToken": G, "ValuationRangeRegistry": R}
F = [("attestRange", "ValuationRangeRegistry"), ("validateAndCommit", "ValuationDataLedger"), ("registerProperty", "ValuationDataLedger"), ("createProposal", "VDLGovernance"), ("anchorAIPrediction", "ValuationDataLedger"), ("registerParticipant", "VDLAccessControl"), ("setAccessPolicy", "VDLAccessControl"), ("grantAccess", "ValuationDataLedger"), ("castVote", "VDLGovernance"), ("checkAccess", "VDLAccessControl"), ("mint", "VDLIncentiveToken"), ("transfer", "VDLIncentiveToken"), ("certifyAppraiser", "ValuationDataLedger")]
F = sorted([(n, c, g["calls"]["validateAndCommit_first" if n == "validateAndCommit" else n] / 1e3) for n, c in F], key=lambda x: x[2])
f, a = plt.subplots(figsize=(6.0, 3.1)); a.barh(range(len(F)), [x[2] for x in F], color=[C[x[1]] for x in F], height=0.62)
for i, x in enumerate(F): a.text(x[2] + 6, i, f"{x[2]:.1f}", va="center", fontsize=7)
a.set_yticks(range(len(F)), [x[0] for x in F], fontproperties=MONO); a.set_xlabel(r"Gas per transaction ($\times 10^3$)"); a.set_xlim(0, 680)
a.legend([plt.Rectangle((0, 0), 1, 1, color=c) for c in C.values()], list(C), loc="lower right", prop=MONO); a.xaxis.grid(True, lw=0.3); a.set_axisbelow(True); save(f, "Fig2.pdf")

# Fig. 4: verification filters and models
f, ax = plt.subplots(1, 3, figsize=(7.0, 2.1), gridspec_kw={"wspace": 0.95, "width_ratios": [1, 1, 1.15]})
V = v["models"]["verification"]; s = [("Oracle", V["oracle_filter_reported_target"]), ("Label-free", V["detector_filter_reported_target"]), ("All records", V["unverified"])]
k = [("Oracle", r["avm"]["filters"]["oracle"]), ("Label-free", r["avm"]["filters"]["label_free"]), ("All records", r["avm"]["filters"]["all"])]
for a, d, m, sd, t in ((ax[0], s, "mape_mean", "mape_sd", "(a) Synthetic records"), (ax[1], k, "mean", "sd", "(b) King County sales")):
    a.errorbar([x[1][m] for x in d], range(3), xerr=[x[1][sd] for x in d], fmt="o", ms=4, color=B, capsize=2, lw=0.9); a.set_yticks(range(3), [x[0] for x in d]); a.set_ylim(-0.5, 2.5); a.set_xlabel(r"Test MAPE (%)"); a.set_title(t); a.xaxis.grid(True, lw=0.3)
ax[0].set_xlim(3.3, 3.9); ax[1].set_xlim(11.4, 12.7); M = r["avm"]["models"]; o = sorted(M, key=lambda x: -M[x]["mape"]["mean"]); N = {"Ridge (linear hedonic)": "Ridge", "k-NN (k=10)": "$k$-NN", "Random forest": "Random forest", "MLP (64-32)": "MLP", "Gradient boosting (sklearn)": "Gradient boosting", "HistGradientBoosting": "HistGB", "XGBoost": "XGBoost"}
ax[2].barh(range(7), [M[x]["mape"]["mean"] for x in o], xerr=[M[x]["mape"]["sd"] for x in o], color=[G if x == "XGBoost" else S for x in o], height=0.6, error_kw=dict(lw=0.7, capsize=1.5)); ax[2].set_yticks(range(7), [N[x] for x in o]); ax[2].set_xlabel(r"Test MAPE (%)"); ax[2].set_title("(c) Models, King County"); save(f, "Fig4.pdf")

# Fig. 5: ROC
f, ax = plt.subplots(1, 2, figsize=(6.6, 2.9), gridspec_kw={"wspace": 0.28}); q = np.linspace(0, 1, 51)
for a, d, t in ((ax[0], "synthetic", "(a) Synthetic records"), (ax[1], "king_county", "(b) King County sales")):
    for n, c, l in (("residual", B, "Residual"), ("random_forest", G, "Random forest"), ("hybrid", O, "Hybrid"), ("isolation_forest", S, "Isolation forest")):
        a.plot(q, r["fraud"]["roc"][d][n], color=c, lw=1.1, ls="--" if n == "hybrid" else "-", label=f"{l}, AUC {r['fraud'][d][n]['auc']['mean']:.3f}")
    a.plot([0, 1], [0, 1], ":", color="gray", lw=0.7); a.set_xlabel("False positive rate"); a.set_ylabel("True positive rate"); a.set_title(t); a.legend(loc="lower right", fontsize=6.5, handlelength=1.4, borderaxespad=0.2)
save(f, "Fig5.pdf")

# Fig. 7: real repeat-sale chains
E = r["scoring"]["eras"]; er = ["1995-2007", "2008-2012", "2013-2019", "2020-2024"]; K = [("median", B, r"Historical median ($b=25\%$)"), ("window", S, r"180-day window ($b=25\%$)"), ("trend", G, r"Trend-adjusted ($b=25\%$)"), ("trend_tight", O, r"Trend-adjusted ($b=10\%$)")]
f, ax = plt.subplots(1, 3, figsize=(6.8, 2.2), gridspec_kw={"wspace": 0.38})
for a, m, sc, t, y in ((ax[0], "real_loses_bonus", 100, "(a) Bonus lost", r"Genuine sales (%)"), (ax[1], "real_rejected", 100, "(b) Rejected", r"Genuine sales (%)"), (ax[2], "auc", 1, "(c) Ranking quality", "AUC")):
    for i, (n, c, l) in enumerate(K): a.bar(np.arange(4) + (i - 1.5) * 0.2, [E[e][n][m]["mean"] * sc for e in er], 0.19, color=c, label=l)
    a.set_xticks(range(4), [e.replace("-", "\u2013") for e in er], rotation=25); a.set_title(t); a.set_ylabel(y); a.yaxis.grid(True, lw=0.3); a.set_axisbelow(True)
ax[2].axhline(0.5, color="k", lw=0.7, ls="--"); ax[2].set_ylim(0, 0.7); ax[2].text(3.45, 0.515, "random ranking", ha="right", fontsize=6.5); f.legend(*ax[0].get_legend_handles_labels(), loc="upper center", ncol=4, bbox_to_anchor=(0.5, 1.09), columnspacing=1.2); save(f, "Fig7.pdf")

# Fig. 3: federated training and DP release
f, ax = plt.subplots(1, 2, figsize=(6.2, 2.4), gridspec_kw={"wspace": 0.32}); X = r["federated"]; x = np.arange(1, X["rounds"] + 1)
for n, c, l, st in (("fedavg_secagg", B, "Secure aggregation", "-"), ("fedavg_dp_eps8", G, r"$\varepsilon=8$", "--"), ("fedavg_dp_eps3", O, r"$\varepsilon=3$", "-"), ("fedavg_dp_eps1", R, r"$\varepsilon=1$", "-")): ax[0].plot(x, X["curves"][n], color=c, lw=1.1, ls=st, label=l)
ax[0].axhline(X["methods"]["centralised"]["mape_global"]["mean"], color="k", lw=0.8, ls="--"); ax[0].text(300, X["methods"]["centralised"]["mape_global"]["mean"] - 1.6, "centralised", ha="right", fontsize=7)
ax[0].axhline(X["methods"]["one_shot_average"]["mape_global"]["mean"], color="gray", lw=0.8, ls=":"); ax[0].text(300, X["methods"]["one_shot_average"]["mape_global"]["mean"] + 0.5, "one-shot averaging", ha="right", fontsize=7); ax[0].set_ylim(10, 45); ax[0].set_xlabel("Communication round"); ax[0].set_ylabel(r"Test MAPE (%)"); ax[0].set_title("(a) Federated training"); ax[0].legend(loc=(0.34, 0.3))
e = ["0.1", "0.5", "1.0", "2.0"]
for i, (n, m, c, h, l) in enumerate((("authority_quarter", "median_error_pct", B, "", "Authority, median"), ("authority_quarter", "p95_error_pct", S, "", "Authority, 95th percentile"), ("authority_type_quarter", "median_error_pct", O, "", "Authority and type, median"), ("authority_type_quarter", "p95_error_pct", R, "", "Authority and type, 95th percentile"))):
    ax[1].bar(np.arange(4) + (i - 1.5) * 0.2, [r["dp"][n]["eps"][k][m] for k in e], 0.19, color=c, label=l)
ax[1].set_yscale("log"); ax[1].set_xticks(range(4), ["0.1", "0.5", "1", "2"]); ax[1].minorticks_off(); ax[1].set_yticks([0.1, 1, 10, 100], ["0.1", "1", "10", "100"]); ax[1].set_ylim(0.1, 6000); ax[1].set_xlabel(r"Privacy budget $\varepsilon$"); ax[1].set_ylabel(r"Relative error (%)"); ax[1].set_title("(b) Private price aggregates"); ax[1].legend(loc="upper right", fontsize=6.5); save(f, "Fig3.pdf")

# Fig. 6: simulated scoring scenarios
SC, scn = v["scoring"], ["stable", "boom", "crash", "collusion"]
f, ax = plt.subplots(1, 2, figsize=(6.4, 2.3), gridspec_kw={"wspace": 0.25})
for i, (n, c, l) in enumerate(K):
    x = np.arange(4) + (i - 1.5) * 0.2; kw = dict(width=0.19, color=c, error_kw=dict(lw=0.7, capsize=1.5))
    h = [SC[f"{q}/{n}"]["honest"]["penalised_rate"] for q in scn]; m = [SC[f"{q}/{n}"]["colluder" if q == "collusion" else "manipulator"]["consistency_bonus_rate"] for q in scn]
    ax[0].bar(x, [100 * q["mean"] for q in h], yerr=[100 * q["sd"] for q in h], label=l, **kw); ax[1].bar(x, [100 * q["mean"] for q in m], yerr=[100 * q["sd"] for q in m], **kw)
for a, t in zip(ax, ("(a) Honest, bonus lost", "(b) Inflated, bonus earned")): a.set_xticks(range(4), [q.capitalize() for q in scn]); a.set_title(t); a.set_ylabel("Share (%)"); a.yaxis.grid(True, lw=0.3); a.set_axisbelow(True)
f.legend(*ax[0].get_legend_handles_labels(), loc="upper center", ncol=4, bbox_to_anchor=(0.5, 1.09), columnspacing=1.2); save(f, "Fig6.pdf")

# Fig. 8: simulated earnings per hour
IN = v["incentives"]; f, a = plt.subplots(figsize=(6.4, 2.4))
for i, (n, c, l) in enumerate((("honest", B, "Honest"), ("redundant", O, "Copying"), ("sybil", G, "Sybil"), ("colluder", R, "Collusion"))):
    q = [IN[k][n]["tokens_per_hour"] for k in IN]; a.bar(np.arange(len(IN)) + (i - 1.5) * 0.2, [z["mean"] for z in q], 0.19, yerr=[z["sd"] for z in q], color=c, label=l, error_kw=dict(lw=0.7, capsize=1.5))
a.set_xticks(range(len(IN)), ["M0", "M1a", "M1b", "M2", "M3", "M4", "All", "All, adaptive"]); a.set_ylabel("VDLT per hour of effort"); a.yaxis.grid(True, lw=0.3); a.set_axisbelow(True); a.legend(ncol=4, loc="upper right"); a.set_ylim(0, 31); save(f, "Fig8.pdf")

# Fig. 9: sensitivity of the plausibility floor
SE = v["scoring_sensitivity"]; bs, mn = [5, 10, 15, 20, 25, 30], [75, 70, 65, 60, 55]
f, ax = plt.subplots(2, 2, figsize=(6.6, 4.0), gridspec_kw={"wspace": 0.32, "hspace": 0.55}); cm = matplotlib.colors.LinearSegmentedColormap.from_list("b", ["white", S])
for a, (w, m, t) in zip(ax.flat, (("stable/median", "honest_reject", "(a) Honest rejected, stable, median"), ("boom/median", "honest_reject", "(b) Honest rejected, boom, median"), ("boom/trend", "honest_reject", "(c) Honest rejected, boom, trend"), ("stable/median", "manip_accept", "(d) Inflated accepted, stable, median"))):
    Z = np.array([[100 * SE[f"{w}/inner{b}/min{q}"][m]["mean"] for b in bs] for q in mn]); a.imshow(Z, cmap=cm, vmin=0, vmax=100, aspect="auto")
    for i in range(5):
        for j in range(6): a.text(j, i, f"{Z[i, j]:.0f}", ha="center", va="center", fontsize=7)
    a.set_xticks(range(6), bs); a.set_yticks(range(5), mn); a.tick_params(length=0); a.set_title(t); a.set_xlabel("Inner band $b$ (%)"); a.set_ylabel("Minimum score")
save(f, "Fig9.pdf")
