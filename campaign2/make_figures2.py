"""Tables VIII-IX and Figs. 15-17 (Figs. 12-14 in the IEEE TMC numbering) from the second campaign.

    python make_figures2.py      # reads ./data (and ../campaign1/data for peak TPS), writes ./figures and ./tables
"""
import json, os, sys
import numpy as np, pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import NullFormatter
from scipy import stats

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import experiments2 as ex
D = os.path.join(HERE, "data"); D1 = os.path.join(HERE, "..", "campaign1", "data")
FIG = os.path.join(HERE, "figures"); TAB = os.path.join(HERE, "tables")
os.makedirs(FIG, exist_ok=True); os.makedirs(TAB, exist_ok=True)
L = lambda f: pd.read_csv(os.path.join(D, f + ".csv"))
plt.rcParams.update({"font.size": 9, "axes.labelsize": 9, "axes.titlesize": 9, "legend.fontsize": 7, "xtick.labelsize": 7,
                     "ytick.labelsize": 7, "axes.spines.top": False, "axes.spines.right": False, "savefig.dpi": 400,
                     "savefig.bbox": "tight", "axes.titlelocation": "left", "legend.frameon": False, "xtick.direction": "out",
                     "ytick.direction": "out", "pdf.fonttype": 42})

def ci(x):
    x = np.asarray(x, float); x = x[np.isfinite(x)]
    return x.mean(), (stats.t.ppf(.975, len(x) - 1) * x.std(ddof=1) / np.sqrt(len(x)) if len(x) > 1 else np.nan)

def letter(ax, s):
    ax.text(-0.28, 1.02, s, transform=ax.transAxes, fontsize=10, fontweight="bold", va="bottom")

# ---------------- Table VIII (default scenario) and Table IX (matched security) ----------------
cal = ex.add_cal(json.load(open(os.path.join(HERE, "calibration.json")))); cpb = cal["sha_cpb"]; S = 152
def dev(s, pl):
    sc = ex.SCHEMES[s]; cyc = cal["dev_cycles"]
    if sc["kind"] == "PT":
        c = cyc[sc["sig"]]["sign"] + S * cpb; up = S + cal["sig_bytes"][sc["sig"]]; dn = 64
    else:
        c = (S + 128) * cpb + (S + 29) * cpb + 69 * cpb * 31 / 32 + cyc["ML-DSA-44"]["sign"] / 32
        up = S + 16 + (2420 + 48) / 32
        dn = (96 + 4) / 32 if sc.get("rx_mode") == "window" else 64 + 4 + 32 * pl
    e = c / cal["f_mcu"] * cal["P_cpu"] + up * 8 / cal["bitrate"] * cal["P_tx"] + dn * 8 / cal["bitrate"] * cal["P_rx"]
    return up + dn, e * 1e3
peak = {}
for df in (pd.read_csv(os.path.join(D1, "E3_throughput.csv")), L("N10b_throughput")):
    for s, g in df.groupby("scheme"): peak[s] = g.groupby("lam").tps.mean().max()
n2 = L("N2_default"); n2 = n2[~n2.scheme.str.startswith("FAB")]          # N2's cutter row stored attestations on-chain; N2b has it with commitments
dd = pd.concat([n2, L("N2b_default_commit"), L("N10a_default")]); dd["D"] = dd["D"].fillna(1.0)
rad = pd.concat([L("N4a_loss"), L("N9a_loss")]); rad = rad[rad.loss == 0.05].groupby("scheme").E_dev_mJ.mean()
rows = []
for (s, Dl), g in dd.groupby(["scheme", "D"], sort=False):
    v, vc = ci(g.viol); pl = g.proof_levels.mean() if g.proof_levels.notna().any() else 0
    w, e = dev(s, pl); on = g.onchain_B.mean()
    rows.append(dict(scheme=s, D=Dl, n=len(g), viol_pct=v * 100, viol_ci_pct=vc * 100, p95_s=g.p95.mean(), peak_tps=peak.get(s, np.nan),
                     onchain_B=on, wire_B=w, ledger_GB_h=g.tps.mean() * on * 3600 / 1e9, val_cpu_pct=g.val_cpu.mean() * 100,
                     dev_mJ_ideal=e, dev_mJ_radio=rad.get(s, np.nan), B_txw=g.B_txw.mean()))
T8 = pd.DataFrame(rows); T8.to_csv(os.path.join(TAB, "table8_default.csv"), index=False)
sec = [("1", "Falcon-512", "PT-Falcon512", "TLs-Falcon512", 1.0), ("1 (hash-based), D = 5 s", "SLH-DSA-SHA2-128s", "PT-SLH128s", "TLs-SLH128s", 5.0),
       ("2", "ML-DSA-44", "PT-MLDSA44", "TLs-MLDSA44", 1.0), ("3", "ML-DSA-65", "PT-MLDSA65", "TLs-MLDSA65", 1.0), ("5", "ML-DSA-87", "PT-MLDSA87", "TLs-MLDSA87", 1.0)]
rows = []
for cat, sig, p, t, Dl in sec:
    a = T8[(T8.scheme == p) & (T8.D == Dl)].iloc[0]; b = T8[(T8.scheme == t) & (T8.D == Dl)].iloc[0]
    rows.append(dict(category=cat, signature=sig, pt_onchain_B=a.onchain_B, pt_viol_pct=a.viol_pct, tl_onchain_B=b.onchain_B, tl_viol_pct=b.viol_pct,
                     reduction=a.onchain_B / b.onchain_B, pt_ledger_tps=4e6 / a.onchain_B, tl_ledger_tps=4e6 / b.onchain_B))
pd.DataFrame(rows).to_csv(os.path.join(TAB, "table9_security_matched.csv"), index=False)
print(T8.round(3).to_string()); print(pd.DataFrame(rows).round(2).to_string())

# ---------------- Fig. 15: adaptive vs tuned static ----------------
r = pd.concat([L("N3_rate"), L("N8b_rate")]); r = r[r.burst == 0.9]
g15 = r.groupby(["scheme", "lam"]).agg(viol=("viol", "mean"), on=("onchain_B", "mean")).reset_index()
F = json.load(open(os.path.join(D, "FAB_choice.json")))["scheme"]
sh = []
a = L("N8a_deadline"); sh += [("D = 0.5 s", s, g.viol.mean()) for s, g in a[a.D == 0.5].groupby("scheme")]
d = L("N8d_delay"); sh += [("Delays x5", s, g.viol.mean()) for s, g in d[d.d_agg == 0.05].groupby("scheme")]
s7 = pd.concat([L("N7_step"), L("N8c_step")]).replace({"TL-MLDSA44": "TLs-MLDSA44"})   # N7 runs TL with commitments (att_mode in the scenario)
sh += [("Delay step", s, g.viol.mean()) for s, g in s7.groupby("scheme") if s in ("TLs-MLDSA44", "TLs-MLDSA44-B256", F)]
SH = pd.DataFrame(sh, columns=["case", "scheme", "viol"])
NM = {"TLs-MLDSA44": "TL-H*, B_obj = 64", "TLs-MLDSA44-B256": "TL-H*, B_obj = 256", F: "Tuned static cutter", "TWs-0.5": "Window 0.5 s"}
COL = {"TLs-MLDSA44": "#1F5FBF", "TLs-MLDSA44-B256": "#0B8A6F", F: "#7A7A7A", "TWs-0.5": "#B5B5B5"}
MK = {"TLs-MLDSA44": "o", "TLs-MLDSA44-B256": "s", F: "^", "TWs-0.5": "D"}
fig, ax = plt.subplots(1, 3, figsize=(7.2, 2.7), gridspec_kw=dict(width_ratios=[1, 1, 1.1], wspace=0.5))
for s in [F, "TWs-0.5", "TLs-MLDSA44", "TLs-MLDSA44-B256"]:
    q = g15[g15.scheme == s].sort_values("lam")
    ax[0].plot(q.lam, np.maximum(q.viol * 100, 1e-3), marker=MK[s], ms=4, color=COL[s], lw=1.2, label=NM[s])
    ax[1].plot(q.lam, q.on, marker=MK[s], ms=4, color=COL[s], lw=1.2)
for a_ in ax[:2]:
    a_.set_xscale("log"); a_.set_yscale("log"); a_.set_xlabel("Rate per aggregator (tx/s)"); a_.yaxis.set_minor_formatter(NullFormatter())
ax[0].set_ylabel("Deadline violations (%)"); ax[0].set_title("Bursty load, D = 1 s")
ax[0].set_yticks([1e-3, 1e-2, 1e-1, 1]); ax[0].set_yticklabels(["≤0.001", "0.01", "0.1", "1"])
ax[1].set_ylabel("On-chain bytes per tx"); ax[1].set_yticks([150, 200, 300, 500, 1000]); ax[1].set_yticklabels(["150", "200", "300", "500", "1k"]); ax[1].set_title("Bytes the ledger stores")
cases = ["D = 0.5 s", "Delays x5", "Delay step"]
for i, s in enumerate([F, "TLs-MLDSA44", "TLs-MLDSA44-B256"]):
    v = [SH[(SH.case == c) & (SH.scheme == s)].viol.iloc[0] * 100 for c in cases]
    ax[2].bar(np.arange(3) + (i - 1) * 0.26, v, 0.26, color=COL[s], edgecolor="black" if s == F else "none", lw=0.5, hatch="///" if s == F else None)
ax[2].set_yscale("log"); ax[2].set_xticks(range(3)); ax[2].set_xticklabels(["D = 0.5 s", "Delays\n×5", "Delay step\n×5"])
ax[2].set_ylabel("Deadline violations (%)"); ax[2].set_title("After a shift"); ax[2].set_ylim(0.01, 100)
ax[2].set_yticks([0.01, 0.1, 1, 10, 100]); ax[2].set_yticklabels(["0.01", "0.1", "1", "10", "100"])
h, l = ax[0].get_legend_handles_labels(); fig.legend(h, l, loc="upper center", ncol=4, bbox_to_anchor=(0.5, 1.08), handlelength=1.6)
for a_, t in zip(ax, "abc"): letter(a_, t)
fig.savefig(os.path.join(FIG, "fig15_static_vs_adaptive.png")); plt.close(fig)

# ---------------- Fig. 16: lossy IEEE 802.15.4 radio ----------------
cap = pd.concat([L("N4b_capacity"), L("N9b_capacity"), L("N11_capacity_fine")]); los = pd.concat([L("N4a_loss"), L("N9a_loss")])
gc = cap.groupby(["scheme", "lam"]).agg(viol=("viol", "mean"), util=("chan_util", "mean")).reset_index()
gl = los.groupby(["scheme", "loss"]).agg(E=("E_dev_mJ", "mean")).reset_index()
cross = []      # largest rate meeting 1% violations, and the log-linear crossing between the two grid points around it
for s_, q in gc.groupby("scheme"):
    q = q.sort_values("lam"); bad = q[q.viol > 0.01]
    if bad.empty: continue
    hi = bad.lam.min(); ok = q[(q.viol <= 0.01) & (q.lam < hi)]
    if ok.empty: continue
    lo = ok.lam.max(); a = max(q[q.lam == lo].viol.iloc[0], 1e-5); b = q[q.lam == hi].viol.iloc[0]
    cross.append(dict(scheme=s_, last_pass=lo, first_fail=hi, crossing=lo + (hi - lo) * (np.log(0.01) - np.log(a)) / (np.log(b) - np.log(a))))
pd.DataFrame(cross).to_csv(os.path.join(TAB, "radio_capacity_crossing.csv"), index=False); print(pd.DataFrame(cross).round(1).to_string())
S16 = {"PT-MLDSA65": ("Per-tx ML-DSA-65", "#9E9E9E", "v"), "PT-MLDSA44": ("Per-tx ML-DSA-44", "#4D4D4D", "^"),
       "ECDSA-opt": ("ECDSA P-256, optimised (classical)", "#C9822B", "x"), "TLs-MLDSA44": ("TL-H*, per-tx receipts", "#7FA7DF", "s"),
       "TLs-lazy": ("TL-H*, window receipts", "#1F5FBF", "o")}
fig, ax = plt.subplots(1, 3, figsize=(7.2, 2.7), gridspec_kw=dict(wspace=0.5))
for s, (nm, c, m) in S16.items():
    q = gc[gc.scheme == s].sort_values("lam"); p = gl[gl.scheme == s].sort_values("loss"); kw = dict(marker=m, ms=4, color=c, lw=1.2, label=nm)
    ax[0].plot(q.lam, np.clip(q.viol * 100, 1e-2, 100), **kw); ax[2].plot(q.lam, q.util, **kw); ax[1].plot(p.loss * 100, p.E, **kw)
ax[0].set_xscale("log"); ax[0].set_yscale("log"); ax[0].set_ylim(5e-3, 200); ax[0].set_yticks([1e-2, 1e-1, 1, 10, 100]); ax[0].set_yticklabels(["≤0.01", "0.1", "1", "10", "100"])
ax[0].axhline(1, color="#6B6B6B", lw=0.6, ls=":"); ax[0].set_xlabel("Rate per aggregator (tx/s)"); ax[0].set_ylabel("Deadline violations (%)"); ax[0].set_title("Capacity at 5% frame loss")
ax[1].set_yscale("log"); ax[1].set_xlabel("Frame loss probability (%)"); ax[1].set_ylabel("Device energy per tx (mJ)"); ax[1].set_title("Energy at 50 tx/s")
ax[1].yaxis.set_minor_formatter(NullFormatter()); ax[1].set_yticks([0.2, 0.5, 1, 2, 5]); ax[1].set_yticklabels(["0.2", "0.5", "1", "2", "5"])
ax[2].set_xscale("log"); ax[2].set_yscale("log"); ax[2].axhline(1, color="#6B6B6B", lw=0.6, ls=":"); ax[2].set_xlabel("Rate per aggregator (tx/s)")
ax[2].set_ylabel("Channel utilisation (16 channels)"); ax[2].set_title("Airtime demand"); ax[2].set_yticks([0.01, 0.1, 1, 10]); ax[2].set_yticklabels(["0.01", "0.1", "1", "10"])
h, l = ax[0].get_legend_handles_labels(); fig.legend(h, l, loc="upper center", ncol=3, bbox_to_anchor=(0.5, 1.13), handlelength=1.6)
for a_, t in zip(ax, "abc"): letter(a_, t)
fig.savefig(os.path.join(FIG, "fig16_radio.png")); plt.close(fig)

# ---------------- Fig. 17: mobility and attestation period ----------------
ho = pd.concat([L("N5_handover"), L("N9c_handover")]); ho["ho_int"] = ho["ho_int"].fillna(np.inf)
ho["rate_h"] = np.where(np.isinf(ho.ho_int), 0, 3600 / ho.ho_int)
gh = ho.groupby(["scheme", "rate_h"]).agg(viol=("viol", "mean")).reset_index()
ge = L("N6b_E").groupby(["scheme", "E"]).agg(on=("onchain_B", "mean"), En=("E_dev_mJ", "mean")).reset_index()
S17 = {"ECDSA-opt": ("ECDSA P-256, optimised", "#C9822B", "x"), "PT-MLDSA44": ("Per-tx ML-DSA-44", "#4D4D4D", "^"),
       "TL-MLDSA44": ("TL-H, on-chain attestations", "#9E9E9E", "D"), "TLs-MLDSA44": ("TL-H*, per-tx receipts", "#7FA7DF", "s"),
       "TLs-lazy": ("TL-H*, window receipts", "#1F5FBF", "o")}
xs = {0: 0, 6: 1, 30: 2, 120: 3}
fig, ax = plt.subplots(1, 3, figsize=(7.2, 2.7), gridspec_kw=dict(wspace=0.5))
for s in ["PT-MLDSA44", "ECDSA-opt", "TLs-MLDSA44", "TLs-lazy"]:
    q = gh[gh.scheme == s].sort_values("rate_h"); nm, c, m = S17[s]
    ax[0].plot([xs[v] for v in q.rate_h], np.clip(q.viol * 100, 1e-2, 100), marker=m, ms=4, color=c, lw=1.2, label=nm)
ax[0].set_yscale("log"); ax[0].set_xticks(range(4)); ax[0].set_xticklabels(["0", "6", "30", "120"]); ax[0].set_xlabel("Handovers per device-hour")
ax[0].set_ylabel("Deadline violations (%)"); ax[0].set_title("Mobility, 50 tx/s, 5% loss"); ax[0].set_ylim(5e-3, 200)
ax[0].set_yticks([1e-2, 1e-1, 1, 10, 100]); ax[0].set_yticklabels(["≤0.01", "0.1", "1", "10", "100"]); ax[0].axhline(1, color="#6B6B6B", lw=0.6, ls=":")
for s in ["TL-MLDSA44", "TLs-MLDSA44"]:
    q = ge[ge.scheme == s].sort_values("E"); nm, c, m = S17[s]; ax[1].plot(q.E, q.on, marker=m, ms=4, color=c, lw=1.2, label=nm)
for s in ["TLs-MLDSA44", "TLs-lazy"]:
    q = ge[ge.scheme == s].sort_values("E"); nm, c, m = S17[s]; ax[2].plot(q.E, q.En, marker=m, ms=4, color=c, lw=1.2)
for a_ in ax[1:]:
    a_.set_xscale("log", base=2); a_.set_xticks([8, 16, 32, 64, 128, 256]); a_.set_xticklabels(["8", "16", "32", "64", "128", "256"]); a_.set_xlabel("Attestation period E (tx)")
ax[1].set_ylabel("On-chain bytes per tx"); ax[1].set_title("Ledger cost of attestation"); ax[1].set_ylim(250, 680)
ax[2].set_ylabel("Device energy per tx (mJ)"); ax[2].set_title("Device cost of attestation"); ax[2].set_ylim(0, 0.72)
h, l = [], []
for a_ in ax:
    for x_, y_ in zip(*a_.get_legend_handles_labels()):
        if y_ not in l: h.append(x_); l.append(y_)
fig.legend(h, l, loc="upper center", ncol=3, bbox_to_anchor=(0.5, 1.13), handlelength=1.6)
for a_, t in zip(ax, "abc"): letter(a_, t)
fig.savefig(os.path.join(FIG, "fig17_mobility_E.png")); plt.close(fig)

# ---------------- Fig. 7 (aggregation baseline) and Tables 5 and 7 of the revised manuscript ----------------
if os.path.exists(os.path.join(D, "N12b_agg_rate.csv")):
    b = L("N12b_agg_rate"); b["D"] = b["D"].fillna(1.0)
    n3 = L("N3_rate"); n3 = n3[(n3.scheme == "TLs-MLDSA44") & (n3.burst == 0.9)].copy(); n3["D"] = 1.0
    gA = pd.concat([b, n3]).groupby(["scheme", "D", "lam"]).agg(viol=("viol", "mean"), on=("onchain_B", "mean"), val=("val_cpu", "mean")).reset_index()
    SA = [("TLs-MLDSA44", 1.0, "TL-H* (ML-DSA-44), D = 1 s", "#1F5FBF", "o", "-"),
          ("AGG-Falcon512", 5.0, "Aggregation, adaptive, D = 5 s", "#4D4D4D", "^", "-"),
          ("AGG-TW-0.25", 5.0, "Aggregation, 0.25 s window, D = 5 s", "#8C8C8C", "s", "--"),
          ("AGG-TW-2.0", 5.0, "Aggregation, 2 s window, D = 5 s", "#B5B5B5", "D", ":")]
    fig, ax = plt.subplots(1, 3, figsize=(7.2, 2.6), gridspec_kw=dict(wspace=0.45))
    for s_, Dl, nm, c, m, ls in SA:
        q = gA[(gA.scheme == s_) & (gA.D == Dl)].sort_values("lam")
        kw = dict(color=c, marker=m, ls=ls, lw=1.5 if s_.startswith("TL") else 1.1, ms=3.5, label=nm)
        ax[0].plot(q.lam, np.clip(q.viol * 100, 1e-2, 100), **kw); ax[1].plot(q.lam, q.on, **kw); ax[2].plot(q.lam, np.clip(q.val * 100, 1e-2, None), **kw)
    for a_ in ax:
        a_.set_xscale("log"); a_.set_yscale("log"); a_.set_xlabel("Rate per aggregator (tx/s)")
        a_.set_xticks([5, 20, 100, 500, 2000]); a_.set_xticklabels(["5", "20", "100", "500", "2k"]); a_.xaxis.set_minor_formatter(NullFormatter())
    ax[0].set_ylim(5e-3, 200); ax[0].set_yticks([1e-2, 1e-1, 1, 10, 100]); ax[0].set_yticklabels(["≤0.01", "0.1", "1", "10", "100"])
    ax[0].set_ylabel("Deadline violations (%)"); ax[0].set_title("Missed deadlines")
    ax[1].set_ylabel("On-chain bytes per tx"); ax[1].set_title("Ledger bytes"); ax[1].set_yticks([200, 1000, 10000, 50000]); ax[1].set_yticklabels(["200", "1k", "10k", "50k"])
    ax[2].set_ylabel("Validator CPU (%)"); ax[2].set_title("Verification load"); ax[2].set_ylim(5e-3, 100)
    ax[2].set_yticks([1e-2, 1e-1, 1, 10, 100]); ax[2].set_yticklabels(["≤0.01", "0.1", "1", "10", "100"])
    for a_, t in zip(ax, "abc"): letter(a_, t)
    h, l = ax[0].get_legend_handles_labels(); fig.legend(h, l, loc="upper center", ncol=2, bbox_to_anchor=(0.5, 1.17))
    fig.savefig(os.path.join(FIG, "fig_agg.png")); plt.close(fig)
    a = L("N12a_agg_default"); a["D"] = a["D"].fillna(1.0)
    n2t = L("N2_default"); n2t["D"] = n2t["D"].fillna(1.0); n2t = n2t[n2t.scheme == "TLs-MLDSA44"]
    pd.concat([n2t, a]).groupby(["scheme", "D"], sort=False).agg(seeds=("seed", "size"), batch=("B_txw", "mean"), onchain_B=("onchain_B", "mean"),
        viol_pct=("viol", lambda x: 100 * x.mean()), committed_pct=("committed_frac", lambda x: 100 * x.mean()), val_cpu_pct=("val_cpu", lambda x: 100 * x.mean()),
        dev_mJ=("E_dev_mJ", "mean")).round(4).to_csv(os.path.join(TAB, "table7_aggregation.csv"))
if os.path.exists(os.path.join(D, "N13_bound_check.csv")):
    bc = L("N13_bound_check")
    bc["S_over_bound"] = bc.S_max / bc.S_bound
    bc["sigma_tol_dmax"] = bc.B_design * (0.5 - bc.dup_p999) / bc.w_design - bc.r * bc.tau_max
    bc.groupby(["scheme", "D", "lam", "burst"], sort=False).agg(w_ms=("w_design", lambda x: 1e3 * np.median(x)), B=("B_design", "median"),
        sigma=("sigma", "median"), sigma_tol=("sigma_tol_dmax", "median"), signer_bound_ok=("S_ok_frac", "min"), S_over_bound_max=("S_over_bound", "max"),
        viol_pct=("viol", lambda x: 100 * np.mean(x))).round(4).to_csv(os.path.join(TAB, "table5_theorem2.csv"))
print("figures and tables written to", FIG, "and", TAB)
