"""Summarise prototype runs and compare with the discrete-event simulator at the same configuration."""
import json, glob, os, sys, statistics as st
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'campaign2'))
import numpy as np

runs = [json.load(open(f)) for f in sorted(glob.glob(os.path.join(HERE, 'results', '[PT][TL]_*_*.json')))]
rows = {}
for r in runs:
    k = (r['scheme'], int(r['lam']))
    rows.setdefault(k, []).append(r)

# simulator at the prototype's configuration (2 aggregators, Poisson, n = 7, ideal radio, D = 1 s)
import experiments2 as ex, tlsim2
cal = ex.add_cal(json.load(open(os.path.join(HERE, '..', 'campaign2', 'calibration.json'))))
sim = {}
for (sch, lam) in rows:
    name = 'TLs-MLDSA44' if sch == 'TL' else 'PT-MLDSA44'
    res = []
    for seed in (1, 2, 3):
        over = dict(n_agg=2, lam=lam, T=45, warm=5, drain=10)
        res.append(ex._job((cal, name, over, seed)))
    sim[(sch, lam)] = res

def mean(xs): return sum(xs) / len(xs)
table = []
for (sch, lam) in sorted(rows, key=lambda k: (k[1], k[0])):
    rr = rows[(sch, lam)]
    T = rr[0]['T'] - rr[0]['warm']
    ledger_tps = mean([r['tps'] for r in rr])
    ver_ms = mean([sum(r['val_ver_cpu_s']) / len(r['val_ver_cpu_s']) / (r['T'] + 4.5) * 1e3 for r in rr])  # ms of verification per second per validator
    s = sim[(sch, lam)]
    row = dict(scheme=sch, lam=lam, total=2 * lam, seeds=len(rr),
               tps=mean([r['tps'] for r in rr]),
               p50=mean([r['p50'] for r in rr]), p95=mean([r['p95'] for r in rr]),
               viol=100 * mean([r['violation'] for r in rr]),
               bytes=mean([r['bytes_per_tx'] for r in rr]),
               ver_ms_per_s=ver_ms,
               sim_bytes=mean([x.get('onchain_B', float('nan')) for x in s]),
               sim_p95=mean([x.get('p95', float('nan')) for x in s]),
               sim_viol=100 * mean([x.get('viol', float('nan')) for x in s]),
               sim_keys=sorted(s[0].keys()))
    table.append(row)
for t in table:
    print({k: (round(v, 4) if isinstance(v, float) else v) for k, v in t.items() if k != 'sim_keys'})
print(table[0]['sim_keys'])
json.dump(table, open(os.path.join(HERE, 'results', 'prototype_vs_sim.json'), 'w'), indent=1)
