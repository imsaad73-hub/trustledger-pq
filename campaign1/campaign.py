"""Run the TrustLedger-PQ simulation campaign.

Usage:
    python campaign.py                 # full campaign (all experiments, ~25-60 min)
    python campaign.py --quick         # short check run (~2-4 min)
    python campaign.py E2 E5           # only some experiments
    python campaign.py --procs 4       # use 4 CPU cores

Writes one CSV per experiment into ./data (or --out).
"""
import argparse
import json
import os
import sys
import time

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tlsim  # noqa: E402
import experiments as ex  # noqa: E402

MM = dict(burst=0.9, sojourn=10.0)   # bursty MMPP-2 traffic


def J(names, overs, seeds):
    return [(n, dict(o), s) for n in names for o in overs for s in seeds]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("experiments", nargs="*", default=["E2", "E1", "E5", "E6", "E7", "E3", "E4"])
    ap.add_argument("--quick", action="store_true", help="few seeds and short runs, to test the setup")
    ap.add_argument("--procs", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--out", default=os.path.join(HERE, "data"))
    args = ap.parse_args()

    ex.SCHEMES["TL-SLH128s"]["Bobj"] = 4096      # on-chain objective for the gateway-only SLH-DSA root
    with open(os.path.join(HERE, "calibration.json")) as f:
        CAL = json.load(f)
    os.makedirs(args.out, exist_ok=True)

    q = args.quick
    S30 = range(1, 3) if q else range(1, 31)     # seeds for the 30-seed experiments
    S10 = range(1, 3) if q else range(1, 11)
    S5 = range(1, 3) if q else range(1, 6)
    S3 = range(1, 2) if q else range(1, 4)
    TL = 120 if q else 600                       # long runs (s)
    TS = 60 if q else 300                        # short runs (s)

    def go(tag, jobs):
        t = time.time()
        ex.run_grid(CAL, jobs, os.path.join(args.out, f"{tag}.csv"), procs=args.procs)
        print(f"{tag}: {len(jobs)} runs in {time.time() - t:.1f} s", flush=True)

    which = args.experiments
    if "E2" in which:   # default scenario, all schemes (Table VIII; Figs 10b, 11, 13)
        names = ["ECDSA", "PT-MLDSA44", "PT-MLDSA65", "PT-MLDSA87", "PT-SLH128s", "PT-Falcon512", "FIX-128", "TW-0.5",
                 "TL-MLDSA44", "TL-MLDSA65", "TL-MLDSA87", "TL-Falcon512", "TL-SLH128s"]
        jobs = J(names, [dict(MM, T=TL, warm=TL / 10)], S30) + \
            J(["TL-SLH128s", "PT-SLH128s"], [dict(MM, T=TL, warm=TL / 10, D=5.0)], S30)
        go("E2_default", jobs)
    if "E1" in which:   # latency vs arrival rate (Fig 9)
        lams = [1, 5, 20, 100, 500, 2000] if q else [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000]
        names = ["TL-MLDSA44", "FIX-8", "FIX-32", "FIX-128", "FIX-512", "TW-0.5", "PT-MLDSA44"]
        overs = [dict(lam=l, burst=b, sojourn=10.0, T=TS, warm=TS / 10) for l in lams for b in (0.0, 0.9)]
        go("E1_rate", J(names, overs, S5))
    if "E5" in which:   # ablation: bursty traffic + 5x network-delay step half-way (Fig 14a, b)
        ov = dict(MM, lam=50, T=TL, warm=TL / 10, step=[TL / 2, 5.0])
        go("E5_ablation", J(["TL-MLDSA44", "TL-noadapt", "TL-nodeadline"], [ov], S30))
    if "E6" in which:   # sensitivity of controller parameters (Fig 14c)
        defaults = dict(alpha_s=0.1, alpha_f=0.5, eta=0.5, gamma=0.1, a=0.005, delta_min=0.01)
        overs = []
        for k, v in defaults.items():
            for m in (0.25, 0.5, 1.0, 2.0, 4.0):
                val = min(v * m, 0.99) if k in ("alpha_s", "alpha_f", "gamma") else v * m
                overs.append(dict(MM, lam=50, T=TS, warm=TS / 10, step=[TS / 2, 5.0], ctrl={k: val},
                                  sens_param=k, sens_mult=m))
        go("E6_sensitivity", J(["TL-MLDSA44"], overs, S10))
    if "E7" in which:   # sweeps: deadline, network delay, number of devices
        names = ["TL-MLDSA44", "FIX-128", "TW-0.5", "PT-MLDSA44"]
        base = dict(MM, T=TS, warm=TS / 10)
        overs = [dict(base, D=d, sweep="D") for d in (0.5, 1.0, 2.0, 5.0)] + \
                [dict(base, d_val=v, d_agg=v, sweep="net") for v in (0.001, 0.01, 0.05)] + \
                [dict(base, n_dev=nd, sweep="devices") for nd in (10, 50, 200, 1000)]
        go("E7_sweeps", J(names, overs, S5))
    if "E3" in which:   # saturation throughput (Fig 10a)
        lams = [500, 2000, 5000] if q else [500, 1000, 2000, 3000, 5000, 8000]
        names = ["ECDSA", "PT-MLDSA44", "PT-Falcon512", "FIX-128", "TW-0.5", "TL-MLDSA44"]
        go("E3_throughput", J(names, [dict(lam=l, T=60, warm=10) for l in lams], S3))
    if "E4" in which:   # controller dynamics on a 30-min trace with bursts (Fig 12)
        T = 600 if q else 1800
        t = np.arange(T)
        trace = 100 + 80 * np.sin(2 * np.pi * t / T - np.pi / 2)
        for st in (np.array([300, 700, 1100, 1450]) * T // 1800):
            trace[st:st + 30] *= 8
        tlsim.CAL.clear(); tlsim.CAL.update(CAL)
        P = json.loads(json.dumps(ex.BASE))
        P.update(T=T, warm=60, trace=trace, log=[], scheme=dict(ex.SCHEMES["TL-MLDSA44"]))
        r = tlsim.run_one(7, P)
        pd.DataFrame(P["log"], columns=["t_open", "B_real", "B_target", "lam_hat", "tau_eff", "delta", "wait"]) \
            .to_csv(os.path.join(args.out, "E4_trace_log.csv"), index=False)
        pd.DataFrame(dict(t=t, rate=trace)).to_csv(os.path.join(args.out, "E4_trace_rate.csv"), index=False)
        print("E4:", {k: round(float(r[k]), 4) for k in ("p95", "viol", "tps", "B_txw")}, flush=True)
    print("done; CSVs in", args.out)


if __name__ == "__main__":     # required on Windows and macOS, where worker processes re-import this file
    main()
