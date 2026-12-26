"""Summarise the campaign CSVs and draw Figs. 9-14 of the TrustLedger-PQ paper.

    python make_figures.py            # reads ./data, writes ./figures and data/T_default_summary.csv

Needs the CSVs written by campaign.py (all experiments, or the --quick versions).
"""
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy import stats  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tlsim  # noqa: E402
import experiments as ex  # noqa: E402

DATA = os.path.join(HERE, "data")
FIG = os.path.join(HERE, "figures")
os.makedirs(FIG, exist_ok=True)
CAL = json.load(open(os.path.join(HERE, "calibration.json")))
tlsim.CAL.clear(); tlsim.CAL.update(CAL)
plt.rcParams.update({"font.size": 9, "axes.labelsize": 9, "axes.titlesize": 9, "legend.fontsize": 7,
                     "xtick.labelsize": 7, "ytick.labelsize": 7, "axes.spines.top": False,
                     "axes.spines.right": False, "savefig.dpi": 400, "savefig.bbox": "tight",
                     "axes.titlelocation": "left", "legend.frameon": False})
ACC = "#1F5FBF"
GREYS = ["#4D4D4D", "#7A7A7A", "#9E9E9E", "#B5B5B5"]
S_TX = 152


def ci(x):
    """mean and half-width of the 95% Student-t interval."""
    x = np.asarray(x, float); x = x[np.isfinite(x)]; n = len(x)
    if n < 2:
        return (float(x.mean()) if n else np.nan, np.nan, n)
    return x.mean(), stats.t.ppf(0.975, n - 1) * x.std(ddof=1) / np.sqrt(n), n


def letter(ax, s, dx=-0.18):
    ax.text(dx, 1.04, s, transform=ax.transAxes, fontsize=10, fontweight="bold", va="bottom")


nice = {"ECDSA": "ECDSA P-256 (classical)", "PT-MLDSA44": "Per-tx ML-DSA-44", "PT-MLDSA65": "Per-tx ML-DSA-65",
        "PT-MLDSA87": "Per-tx ML-DSA-87", "PT-SLH128s": "Per-tx SLH-DSA-128s", "PT-Falcon512": "Per-tx Falcon-512",
        "FIX-128": "Fixed B = 128", "TW-0.5": "Window 0.5 s", "TL-MLDSA44": "TL-PQ, ML-DSA-44",
        "TL-MLDSA65": "TL-PQ, ML-DSA-65", "TL-MLDSA87": "TL-PQ, ML-DSA-87", "TL-Falcon512": "TL-PQ, Falcon-512",
        "TL-SLH128s": "TL-PQ, SLH-DSA-128s", "NTRU-PQBC": "NTRU-PQBC [20]*"}

# ---------------- Table VIII: default scenario ----------------
E2 = pd.read_csv(os.path.join(DATA, "E2_default.csv"))
E2["D"] = E2["D"].fillna(1.0) if "D" in E2 else 1.0
rows = []
for (sch, D), g in E2.groupby(["scheme", "D"], sort=False):
    r = dict(scheme=sch, D=D, n=len(g))
    for m in ["viol", "p95", "mean_lat", "tps", "val_cpu", "agg_cpu_per_tx", "B_txw", "proof_levels", "sig_per_tx"]:
        if m in g and g[m].notna().any():
            r[m], r[m + "_ci"], _ = ci(g[m])
    pt = ex.SCHEMES[sch]["kind"] == "PT"
    r["onchain_B"] = ex.onchain_per_tx(sch, CAL, S_TX, 1.0 if pt else r["sig_per_tx"])
    r.update(ex.device_per_tx(sch, CAL, S_TX, proof_levels=0.0 if pt else r["proof_levels"]))
    r["ledger_MB_h"] = r["tps"] * r["onchain_B"] * 3600 / 1e6
    rows.append(r)
T2 = pd.DataFrame(rows)
T2.to_csv(os.path.join(DATA, "T_default_summary.csv"), index=False)
print(T2[["scheme", "D", "n", "viol", "p95", "tps", "onchain_B", "wire_bytes", "ledger_MB_h", "val_cpu", "E_dev_mJ"]]
      .round(4).to_string())
T2d = T2[T2.D == 1.0].set_index("scheme")

# ---------------- Fig 9: latency vs rate ----------------
E1 = pd.read_csv(os.path.join(DATA, "E1_rate.csv"))
E1["arr"] = np.where(E1["burst"] > 0, "MMPP", "Poisson")
g1 = E1.groupby(["arr", "scheme", "lam"]).agg(viol=("viol", "mean"), p95=("p95", "median")).reset_index()
lab = {"TL-MLDSA44": "TrustLedger-PQ", "FIX-8": "Fixed B = 8", "FIX-32": "Fixed B = 32", "FIX-128": "Fixed B = 128",
       "FIX-512": "Fixed B = 512", "TW-0.5": "Window 0.5 s", "PT-MLDSA44": "Per-tx ML-DSA-44"}
sty = {"TL-MLDSA44": (ACC, "o", "-", 2.0), "FIX-8": (GREYS[3], "v", "--", 1), "FIX-32": (GREYS[2], "^", "--", 1),
       "FIX-128": (GREYS[1], "s", "--", 1), "FIX-512": (GREYS[0], "D", "--", 1), "TW-0.5": ("#8C6D1F", "P", ":", 1.2),
       "PT-MLDSA44": ("#6A3D9A", "x", "-.", 1.2)}
fig, axs = plt.subplots(2, 2, figsize=(7.2, 4.8), sharex=True)
for j, arr in enumerate(["Poisson", "MMPP"]):
    gg = g1[g1.arr == arr]
    for s in lab:
        d = gg[gg.scheme == s].sort_values("lam"); c, m, ls, lw = sty[s]
        axs[0, j].plot(d.lam, 100 * d.viol, color=c, marker=m, ls=ls, lw=lw, ms=3.5, label=lab[s])
        axs[1, j].plot(d.lam, np.minimum(d.p95, 10), color=c, marker=m, ls=ls, lw=lw, ms=3.5)
    axs[1, j].axhline(1.0, color="#C0392B", lw=0.8)
    axs[1, j].text(1.1, 1.12, "D = 1 s", fontsize=7, color="#A93226")
    axs[0, j].set_title("Poisson arrivals" if arr == "Poisson" else "Bursty arrivals (MMPP-2)")
    axs[1, j].set_xscale("log"); axs[1, j].set_yscale("log")
    axs[1, j].set_xlabel("Arrival rate per aggregator (tx/s)")
    axs[1, j].set_yticks([0.3, 1, 3, 10]); axs[1, j].set_yticklabels(["0.3", "1", "3", "≥10"] if j == 0 else [])
    axs[1, j].set_xticks([1, 10, 100, 1000]); axs[1, j].set_xticklabels(["1", "10", "100", "1k"])
    axs[0, j].set_ylim(-4, 104)
axs[0, 1].set_yticklabels([])
axs[0, 0].set_ylabel("Deadline violations (%)"); axs[1, 0].set_ylabel("p95 latency (s)")
fig.legend(*axs[0, 0].get_legend_handles_labels(), loc="lower center", ncol=4, bbox_to_anchor=(0.5, -0.06))
fig.tight_layout(rect=(0, 0.06, 1, 1)); fig.savefig(os.path.join(FIG, "fig09_latency_vs_rate.png")); plt.close(fig)

# ---------------- Fig 10: throughput and bytes ----------------
E3 = pd.read_csv(os.path.join(DATA, "E3_throughput.csv"))
pk = E3.groupby(["scheme", "lam"]).tps.mean().groupby("scheme").max().to_dict()
pk["NTRU-PQBC"] = 4e6 / 3072          # from the ~3 KB transaction size reported in [20]; not simulated
ordr = sorted(pk, key=lambda k: pk[k])
fig, axs = plt.subplots(1, 2, figsize=(7.2, 3.3))
ax = axs[0]; ys = np.arange(len(ordr))
ax.barh(ys, [pk[k] for k in ordr], color=[ACC if k == "TL-MLDSA44" else ("white" if k == "NTRU-PQBC" else GREYS[1])
                                          for k in ordr], edgecolor=[GREYS[1] if k == "NTRU-PQBC" else "none" for k in ordr])
for y, k in zip(ys, ordr):
    ax.text(pk[k] + 250, y, f"{pk[k] / 1000:.1f}k", va="center", fontsize=7)
ax.set_yticks(ys); ax.set_yticklabels([nice[k] for k in ordr]); ax.set_xlabel("Peak throughput (TPS)")
ax.set_xlim(0, max(pk.values()) * 1.2); ax.set_title("Peak committed throughput"); letter(ax, "a", -0.75)
comp = []
for k in ["PT-MLDSA44", "PT-Falcon512", "ECDSA", "FIX-128", "TW-0.5", "TL-MLDSA44"]:
    r = T2d.loc[k]; sig = CAL["sig_bytes"][ex.SCHEMES[k]["sig"]]
    if ex.SCHEMES[k]["kind"] == "PT":
        comp.append((k, S_TX, sig, 0))
    else:
        comp.append((k, S_TX, (sig + tlsim.S_HDR) * r["sig_per_tx"], (CAL["sig_bytes"]["ML-DSA-44"] + tlsim.ATTEST_FIX) / 32))
comp = comp[::-1]; ax = axs[1]; ys = np.arange(len(comp))
p1 = [c[1] for c in comp]; p2 = [c[2] for c in comp]; p3 = [c[3] for c in comp]
ax.barh(ys, p1, color="#D9D9D9", label="Transaction")
ax.barh(ys, p2, left=p1, color=[ACC if c[0] == "TL-MLDSA44" else GREYS[1] for c in comp], label="Signature + header")
ax.barh(ys, p3, left=np.add(p1, p2), color="#E8B04B", label="Device attestation")
for y, c in zip(ys, comp):
    ax.text(sum(c[1:]) + 40, y, f"{sum(c[1:]):.0f}", va="center", fontsize=7)
ax.set_yticks(ys); ax.set_yticklabels([nice[c[0]] for c in comp]); ax.set_xlim(0, 3000)
ax.set_xlabel("On-chain bytes per transaction"); ax.set_title("On-chain size per transaction")
ax.legend(loc="upper center", bbox_to_anchor=(0.35, -0.2), ncol=3); letter(ax, "b", -0.62)
fig.tight_layout(w_pad=2.5); fig.savefig(os.path.join(FIG, "fig10_throughput_bytes.png")); plt.close(fig)

# ---------------- Fig 11: ledger growth and validator CPU ----------------
fig, axs = plt.subplots(1, 2, figsize=(7.2, 3.0))
k11 = [k for k in ["PT-MLDSA87", "PT-MLDSA65", "PT-MLDSA44", "PT-Falcon512", "ECDSA", "TL-SLH128s", "TL-MLDSA87",
                   "TL-MLDSA65", "TL-MLDSA44", "TL-Falcon512", "TW-0.5", "FIX-128"] if k in T2d.index]
k11 = sorted(k11, key=lambda k: T2d.loc[k, "ledger_MB_h"])
ax = axs[0]; ys = np.arange(len(k11)); vals = [T2d.loc[k, "ledger_MB_h"] / 1000 for k in k11]
ax.barh(ys, vals, color=[ACC if k == "TL-MLDSA44" else GREYS[1] for k in k11])
for y, v in zip(ys, vals):
    ax.text(v + 0.2, y, f"{v:.1f}", va="center", fontsize=7)
ax.set_yticks(ys); ax.set_yticklabels([nice[k] for k in k11]); ax.set_xlabel("Ledger growth (GB per hour)")
ax.set_title("Ledger growth at the default load"); letter(ax, "a", -0.78)
ax = axs[1]
gp = E1[E1.burst == 0].groupby(["scheme", "lam"]).val_cpu.mean().unstack(0)
for s in ["PT-MLDSA44", "FIX-128", "TW-0.5", "TL-MLDSA44"]:
    c, m, ls, lw = sty[s]
    ax.plot(gp.index, 100 * gp[s], color=c, marker=m, ls=ls, lw=lw, ms=3.5, label=lab[s])
ax.set_xscale("log"); ax.set_yscale("log"); ax.set_xlabel("Arrival rate per aggregator (tx/s)")
ax.set_ylabel("Validator CPU (%)"); ax.set_title("Validator verification load"); ax.legend(loc="lower right")
letter(ax, "b", -0.2)
fig.tight_layout(w_pad=2.0); fig.savefig(os.path.join(FIG, "fig11_ledger_cpu.png")); plt.close(fig)

# ---------------- Fig 12: controller trace ----------------
L = pd.read_csv(os.path.join(DATA, "E4_trace_log.csv")); R = pd.read_csv(os.path.join(DATA, "E4_trace_rate.csv"))
T = len(R)
L["bin"] = (L.t_open // 5) * 5; med = L.groupby("bin").median()
bursts = [st for st in (np.array([300, 700, 1100, 1450]) * T // 1800)]
fig, axs = plt.subplots(3, 1, figsize=(7.2, 4.6), sharex=True)
for ax in axs:
    for st in bursts:
        ax.axvspan(st / 60, (st + 30) / 60, color="#EFE3C6", lw=0)
axs[0].plot(R.t / 60, R.rate, color=GREYS[2], lw=1.0, label="Offered rate")
axs[0].plot(med.index / 60, med.lam_hat, color=ACC, lw=1.4, label="Estimate λ̂")
axs[0].set_ylabel("tx/s"); axs[0].legend(loc="upper left", ncol=2); axs[0].set_title("Controller dynamics")
axs[1].step(med.index / 60, med.B_real, where="post", color=ACC, lw=1.4)
axs[1].axhline(64, color=GREYS[1], lw=0.8, ls="--"); axs[1].set_ylabel("Batch size B"); axs[1].set_ylim(0, 75)
axs[2].plot(med.index / 60, med.tau_eff, color=ACC, lw=1.4, label="timer τ_eff")
axs[2].plot(med.index / 60, med.delta, color=GREYS[1], lw=1.0, ls="--", label="margin δ")
axs[2].set_ylabel("seconds"); axs[2].set_xlabel("Time (min)"); axs[2].set_ylim(0, 1.0)
axs[2].legend(loc="upper right", ncol=2)
fig.tight_layout(); fig.savefig(os.path.join(FIG, "fig12_controller_trace.png")); plt.close(fig)

# ---------------- Fig 13: device energy ----------------
ens = []
for k in ["PT-SLH128s", "PT-Falcon512", "PT-MLDSA87", "PT-MLDSA65", "ECDSA", "PT-MLDSA44", "FIX-128", "TW-0.5"]:
    r = T2d.loc[k]; ens.append((nice[k], r.E_cpu_mJ, r.E_radio_mJ, r.E_dev_mJ))
pl = T2d.loc["TL-MLDSA44", "proof_levels"]
dG = ex.device_per_tx("TL-MLDSA44", CAL, S_TX, proof_levels=pl, mode="TL-G")
ens.append(("TL-PQ, TL-G (MAC only)", dG["E_cpu_mJ"], dG["E_radio_mJ"], dG["E_dev_mJ"]))
r = T2d.loc["TL-MLDSA44"]; ens.append(("TL-PQ, TL-H (default)", r.E_cpu_mJ, r.E_radio_mJ, r.E_dev_mJ))
fig, ax = plt.subplots(figsize=(7.2, 3.2)); ys = np.arange(len(ens))
for y, (nm, c_, r_, t_) in zip(ys, ens):
    ax.hlines(y, min(c_, r_), t_, color="#D0D0D0", lw=1, zorder=1)
    ax.scatter(c_, y, marker="s", s=22, color="#9E9E9E", zorder=3, label="Computation" if y == 0 else None)
    ax.scatter(r_, y, marker="^", s=26, color="#4D4D4D", zorder=3, label="Radio" if y == 0 else None)
    ax.scatter(t_, y, marker="o", s=40, color=ACC if "TL-H" in nm else "black", zorder=4, label="Total" if y == 0 else None)
    ax.text(t_ * 1.35, y, f"{t_:.2g}" if t_ < 10 else f"{t_:.0f}", va="center", fontsize=7)
ax.set_yticks(ys); ax.set_yticklabels([e[0] for e in ens]); ax.set_xscale("log"); ax.set_xlim(0.001, 1e4)
ax.set_xlabel("Device energy per transaction (mJ, log scale)"); ax.set_title("Device energy per transaction")
ax.legend(loc="upper right")
fig.tight_layout(); fig.savefig(os.path.join(FIG, "fig13_energy.png")); plt.close(fig)

# ---------------- Fig 14: ablation and sensitivity ----------------
E5 = pd.read_csv(os.path.join(DATA, "E5_ablation.csv")); E6 = pd.read_csv(os.path.join(DATA, "E6_sensitivity.csv"))
ab = [("TL-MLDSA44", "Full"), ("TL-noadapt", "Fixed"), ("TL-nodeadline", "No timer")]
vm = [ci(E5[E5.scheme == s].viol * 100) for s, _ in ab]
sm = [ci(E5[E5.scheme == s].sig_per_tx * 100) for s, _ in ab]
cols = [ACC, GREYS[1], GREYS[2]]; xs = np.arange(3)
fig, axs = plt.subplots(1, 3, figsize=(7.2, 2.6), gridspec_kw=dict(width_ratios=[1.25, 1.25, 1.3]))
for i, (vals, yl, tt) in enumerate([(vm, "Deadline violations (%)", "Ablation"), (sm, "Signatures per 100 tx", "Amortisation")]):
    axs[i].bar(xs, [v[0] for v in vals], yerr=[0 if np.isnan(v[1]) else v[1] for v in vals], color=cols, capsize=2, width=0.7)
    for x, v in zip(xs, vals):
        axs[i].text(x, v[0] * 1.02 + 0.1, f"{v[0]:.2g}", ha="center", fontsize=7)
    axs[i].set_xticks(xs); axs[i].set_xticklabels([a[1] for a in ab]); axs[i].set_ylabel(yl); axs[i].set_title(tt)
sv = E6.groupby(["sens_param", "sens_mult"]).viol.mean().unstack() * 100
rng_ = (sv.max(axis=1) - sv.min(axis=1)).sort_values()
pnames = {"gamma": "γ (p95 target)", "a": "a (margin decrease)", "alpha_f": "α_f (fast gain)",
          "alpha_s": "α_s (slow gain)", "eta": "η (burst threshold)", "delta_min": "δ_min"}
for y, k in enumerate(rng_.index):
    axs[2].hlines(y, sv.loc[k].min(), sv.loc[k].max(), color=GREYS[1], lw=5)
    axs[2].scatter(sv.loc[k, 1.0], y, color=ACC, s=18, zorder=3)
axs[2].set_yticks(range(len(rng_))); axs[2].set_yticklabels([pnames[k] for k in rng_.index])
axs[2].set_xlabel("Violations (%), ×0.25 to ×4"); axs[2].set_title("Sensitivity")
for ax, l in zip(axs, "abc"):
    letter(ax, l, -0.3 if l != "c" else -0.8)
fig.tight_layout(); fig.savefig(os.path.join(FIG, "fig14_ablation_sensitivity.png")); plt.close(fig)

print("figures written to", FIG)
for s, (m_, h_, n_) in zip([a[1] for a in ab], vm):
    print(f"ablation {s:9s}: violations {m_:.3f}% ± {h_:.3f} (n={n_})")
