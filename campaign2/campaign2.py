"""Second evaluation campaign (N1-N10). Usage: python campaign2.py N1 N2 ...  writes CSVs to $TL_OUT (default ./data).
Run order: N1 first (it picks the tuned static cutter), then N2 N2b N3 N4 N5 N6b N7 N8 N9 N10."""
import sys, os, json, time
import numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import experiments2 as ex
ex.SCHEMES['TL-SLH128s']['Bobj'] = 4096; ex.SCHEMES['TLs-SLH128s']['Bobj'] = 4096
CAL = ex.add_cal(json.load(open(os.path.join(HERE, 'calibration.json'))))
OUT = os.environ.get('TL_OUT', os.path.join(HERE, 'data')); os.makedirs(OUT, exist_ok=True)
MM = dict(burst=0.9, sojourn=10.0)
def J(names, overs, seeds): return [(n, dict(o), s) for n in names for o in overs for s in seeds]
def go(tag, jobs):
    t = time.time(); df = ex.run_grid(CAL, jobs, f'{OUT}/{tag}.csv'); print(tag, len(jobs), 'runs', round(time.time() - t, 1), 's', flush=True); return df
def fab_star():
    p = os.path.join(OUT, 'FAB_choice.json')
    return json.load(open(p))['scheme'] if os.path.exists(p) else 'FAB-64-0.5'
which = sys.argv[1:]
if 'N1' in which:   # tune the static size-or-timeout cutter at the default scenario
    names = [k for k in ex.SCHEMES if k.startswith('FAB-')]
    df = go('N1_fab_tuning', J(names, [dict(MM, T=600, warm=60, att_mode='commit')], range(1, 11)))
    g = df.groupby('scheme').agg(viol=('viol', 'mean'), onchain=('onchain_B', 'mean'), p95=('p95', 'median')).reset_index()
    ok = g[g.viol <= 0.01].sort_values('onchain')
    best = ok.iloc[0].scheme; print(g.sort_values('onchain').to_string()); print('FAB* =', best)
    json.dump(dict(scheme=best), open(os.path.join(OUT, 'FAB_choice.json'), 'w'))
if 'N2' in which:   # default scenario, all schemes, 30 seeds (ideal channel, as in the first submission)
    names = ['ECDSA', 'ECDSA-opt', 'PT-MLDSA44', 'PT-MLDSA65', 'PT-MLDSA87', 'PT-SLH128s', 'PT-Falcon512', 'FIX-128', 'TW-0.5',
             fab_star(), 'MTL', 'TL-MLDSA44', 'TL-MLDSA65', 'TL-MLDSA87', 'TL-Falcon512', 'TL-SLH128s',
             'TLs-MLDSA44', 'TLs-MLDSA65', 'TLs-MLDSA87', 'TLs-Falcon512', 'TLs-SLH128s']
    jobs = J(names, [dict(MM, T=600, warm=60)], range(1, 31)) + \
           J(['TL-SLH128s', 'TLs-SLH128s', 'PT-SLH128s'], [dict(MM, T=600, warm=60, D=5.0)], range(1, 31))
    go('N2_default', jobs)
if 'N3' in which:   # does the tuned static cutter generalise across load?
    lams = [5, 20, 50, 100, 200, 500, 1000, 2000]
    go('N3_rate', J(['TLs-MLDSA44', fab_star(), 'TWs-0.5'], [dict(lam=l, burst=b) for l in lams for b in (0.0, 0.9)], range(1, 11)))
if 'N4' in which:   # lossy 802.15.4 radio: loss sweep at the default load, and capacity sweep at 5% loss
    sch = ['ECDSA-opt', 'PT-MLDSA44', 'PT-MLDSA65', 'TL-MLDSA44', 'TLs-MLDSA44']
    ovl = [dict(MM, T=300, warm=30, radio=True, loss=p, lam=50) for p in (0.0, 0.01, 0.05, 0.1, 0.2, 0.3)]
    go('N4a_loss', J(sch, ovl, range(1, 11)))
    ovc = [dict(MM, T=300, warm=30, radio=True, loss=0.05, lam=l) for l in (10, 25, 50, 100, 200, 400, 800)]
    go('N4b_capacity', J(sch, ovc, range(1, 11)))
if 'N5' in which:   # mobility: Poisson handovers with 0.5 s re-association
    ov = [dict(MM, T=600, warm=60, radio=True, loss=0.05, ho_int=h, ho_dur=0.5) for h in (None, 600, 120, 30)]
    go('N5_handover', J(['TL-MLDSA44', 'TLs-MLDSA44', 'PT-MLDSA44', 'ECDSA-opt'], [dict(o, lam=50) for o in ov], range(1, 11)))
if 'N7' in which:   # 5x network-delay step at t = 300 s: adaptive vs tuned static
    ov = dict(MM, lam=50, T=600, warm=60, step=[300.0, 5.0], att_mode='commit')
    go('N7_step', J(['TL-MLDSA44', 'TL-noadapt', 'TL-nodeadline', fab_star(), 'TW-0.5'], [ov], range(1, 31)))
if 'N8' in which:   # tuned static cutter vs adaptive with the same on-chain objective: deadline, load and delay shifts
    F = fab_star()
    go('N8a_deadline', J(['TLs-MLDSA44', 'TLs-MLDSA44-B256', F], [dict(MM, T=600, warm=60, D=d) for d in (0.5, 1.0, 2.0)], range(1, 11)))
    lams = [5, 20, 50, 100, 200, 500, 1000, 2000]
    go('N8b_rate', J(['TLs-MLDSA44-B256'], [dict(lam=l, burst=b) for l in lams for b in (0.0, 0.9)], range(1, 11)))
    go('N8c_step', J(['TLs-MLDSA44-B256'], [dict(MM, lam=50, T=600, warm=60, step=[300.0, 5.0])], range(1, 31)))
    go('N8d_delay', J(['TLs-MLDSA44', 'TLs-MLDSA44-B256', F], [dict(MM, T=300, warm=30, d_agg=m, d_val=m) for m in (0.01, 0.05)], range(1, 11)))
if 'N2b' in which:   # default scenario for the commit-mode batching baselines
    go('N2b_default_commit', J([fab_star(), 'TWs-0.5', 'FIXs-128', 'TLs-MLDSA44-B256'], [dict(MM, T=600, warm=60)], range(1, 31)))
if 'N9' in which:   # window receipts (TL-H* + lazy receipts) on the lossy radio
    sch = ['TLs-lazy', 'TLs-lazy-B256']
    go('N9a_loss', J(sch, [dict(MM, T=300, warm=30, radio=True, loss=p, lam=50) for p in (0.0, 0.01, 0.05, 0.1, 0.2, 0.3)], range(1, 11)))
    go('N9b_capacity', J(sch + ['TLs-MLDSA44-B256'], [dict(MM, T=300, warm=30, radio=True, loss=0.05, lam=l) for l in (10, 25, 50, 100, 200, 400, 800)], range(1, 11)))
    go('N9c_handover', J(sch, [dict(MM, T=600, warm=60, radio=True, loss=0.05, ho_int=h, ho_dur=0.5, lam=50) for h in (None, 600, 120, 30)], range(1, 11)))
if 'N6b' in which:   # attestation period E below radio saturation (50 tx/s per aggregator)
    ov = [dict(MM, T=600, warm=60, radio=True, loss=0.05, lam=50, E=e) for e in (8, 16, 32, 64, 128, 256)]
    go('N6b_E', J(['TL-MLDSA44', 'TLs-MLDSA44', 'TLs-lazy'], ov, range(1, 11)))
if 'N10' in which:   # default scenario and saturation for the window-receipt variants and new baselines
    go('N10a_default', J(['TLs-lazy', 'TLs-lazy-B256'], [dict(MM, T=600, warm=60)], range(1, 31)))
    lams = [500, 1000, 2000, 3000, 5000, 8000]
    go('N10b_throughput', J(['ECDSA-opt', 'TLs-MLDSA44', 'TLs-MLDSA44-B256', fab_star(), 'MTL'], [dict(lam=l, T=60, warm=10) for l in lams], range(1, 4)))
if 'N11' in which:   # finer capacity grid around each scheme's 1% crossing (5% frame loss)
    jobs = J(['PT-MLDSA44'], [dict(MM, T=300, warm=30, radio=True, loss=0.05, lam=l) for l in (12, 14, 16, 18, 20, 22)], range(1, 11)) + \
           J(['TLs-lazy', 'ECDSA-opt'], [dict(MM, T=300, warm=30, radio=True, loss=0.05, lam=l) for l in (225, 250, 275, 300, 325, 350, 375)], range(1, 11)) + \
           J(['TLs-MLDSA44'], [dict(MM, T=300, warm=30, radio=True, loss=0.05, lam=l) for l in (110, 125, 140, 155, 170, 185)], range(1, 11))
    go('N11_capacity_fine', jobs)
if 'N12' in which:   # succinct lattice aggregation of Falcon-512 (LaBRADOR) against TL-H*: default load, deadlines and load sweep
    A = ['AGG-Falcon512', 'AGG-TW-0.25', 'AGG-TW-0.5', 'AGG-TW-1.0', 'AGG-TW-2.0']
    go('N12a_agg_default', J(A, [dict(MM, T=600, warm=60)], range(1, 31)) +
       J(A + ['TLs-MLDSA44'], [dict(MM, T=600, warm=60, D=d) for d in (2.0, 5.0)], range(1, 11)))
    lams = [5, 20, 50, 100, 200, 500, 1000, 2000]
    go('N12b_agg_rate', J(A, [dict(lam=l, burst=0.9) for l in lams], range(1, 11)) +
       J(A + ['TLs-MLDSA44'], [dict(lam=l, burst=0.9, D=5.0) for l in lams], range(1, 11)))
