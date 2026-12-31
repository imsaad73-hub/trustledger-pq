"""Experiment driver for the revised TrustLedger-PQ evaluation (radio, handover, new baselines, TL-H*)."""
import numpy as np, pandas as pd, json, time
from multiprocessing import Pool
import tlsim2 as tlsim

BASE = dict(T=300, warm=30, drain=20, D=1.0, payload=128, n_agg=4, n_dev=200, lam=200, burst=0.0, sojourn=10.0,
            d_dev=0.02, d_agg=0.01, d_val=0.01, n_val=7, f=2, T_blk=0.25, block_bytes=1e6, val_cores=4, E=32,
            B_max=4096, M_G=64e6, Tfix_nominal=0.25, radio=False, channels=16, loss=0.0, rto=0.5, rx_depth=6,
            att_mode='onchain', attest=True,
            ctrl=dict(Delta=0.1, alpha_s=0.1, alpha_f=0.5, eta=0.5, gamma=0.1, a=0.005, delta0=0.05,
                      delta_min=0.01, delta_max=0.5, W=5.0))

SCHEMES = {
 'ECDSA':        dict(kind='PT', sig='ECDSA-P256'),
 'ECDSA-opt':    dict(kind='PT', sig='ECDSA-P256-opt'),
 'PT-MLDSA44':   dict(kind='PT', sig='ML-DSA-44'),
 'PT-MLDSA65':   dict(kind='PT', sig='ML-DSA-65'),
 'PT-MLDSA87':   dict(kind='PT', sig='ML-DSA-87'),
 'PT-SLH128s':   dict(kind='PT', sig='SLH-DSA-SHA2-128s'),
 'PT-Falcon512': dict(kind='PT', sig='Falcon-512'),
 'FIX-128': dict(kind='FIX', sig='ML-DSA-44', B=128),
 'TW-0.5':  dict(kind='TW', sig='ML-DSA-44', tau=0.5),
 'TL-MLDSA44': dict(kind='TL', sig='ML-DSA-44', Bobj=64),
 'TL-MLDSA65': dict(kind='TL', sig='ML-DSA-65', Bobj=64),
 'TL-MLDSA87': dict(kind='TL', sig='ML-DSA-87', Bobj=128),
 'TL-SLH128s': dict(kind='TL', sig='SLH-DSA-SHA2-128s', Bobj=4096),
 'TL-Falcon512': dict(kind='TL', sig='Falcon-512', Bobj=16),
 'TL-noadapt':   dict(kind='TL_NOADAPT', sig='ML-DSA-44', Bobj=64),
 'TL-nodeadline': dict(kind='TL_NODL', sig='ML-DSA-44', Bobj=64),
 'MTL':       dict(kind='MTL', sig='ML-DSA-44', Bobj=64, att_mode='commit'),
}
# TL-H*: same batching, device attestations archived off-chain, 56-byte commitment on-chain
for k in ('TL-MLDSA44', 'TL-MLDSA65', 'TL-MLDSA87', 'TL-SLH128s', 'TL-Falcon512'):
    SCHEMES[k.replace('TL-', 'TLs-')] = dict(SCHEMES[k], att_mode='commit')
# Fabric-style size-or-timeout cutter with static parameters (tuning grid)
for B in (16, 32, 64, 128, 256):
    for tau in (0.1, 0.2, 0.3, 0.5, 0.7):
        SCHEMES[f'FAB-{B}-{tau}'] = dict(kind='FAB', sig='ML-DSA-44', B=B, tau=tau, att_mode='commit')

def add_cal(cal):
    cal = json.loads(json.dumps(cal))
    k = 'ECDSA-P256-opt'     # P256-Cortex-M4 (Lenngren): sign 375k, verify 976k cycles on nRF52840 @ 64 MHz
    cal['sig_bytes'][k] = 64; cal['pk_bytes'][k] = 64
    cal['sign_host'][k] = cal['sign_host']['ECDSA-P256']; cal['ver_host'][k] = cal['ver_host']['ECDSA-P256']
    cal['dev_cycles'][k] = dict(sign=375000, verify=976000)
    cal['dev_sign_s'][k] = 375000 / cal['f_mcu']
    return cal

def _job(args):
    cal, name, over, seed = args
    tlsim.CAL.clear(); tlsim.CAL.update(cal)
    P = json.loads(json.dumps(BASE))
    ctrl_over = over.pop('ctrl', None)
    sch_over = over.pop('sch', None)
    P.update(over)
    if ctrl_over: P['ctrl'].update(ctrl_over)
    if 'trace' in P and P['trace'] is not None: P['trace'] = np.asarray(P['trace'])
    P['scheme'] = dict(SCHEMES[name])
    if sch_over: P['scheme'].update(sch_over)
    t = time.time()
    r = tlsim.run_one(seed, P)
    r.update(scheme=name, seed=seed, wall=time.time() - t)
    for k, v in over.items():
        if k not in ('trace',): r[k] = json.dumps(v) if isinstance(v, (dict, list, tuple)) else v
    if sch_over: r['sch'] = json.dumps(sch_over)
    return r

def run_grid(cal, jobs, out_csv, procs=2):
    args = [(cal, n, dict(o), s) for n, o, s in jobs]
    with Pool(procs) as pool:
        rows = pool.map(_job, args, chunksize=1)
    df = pd.DataFrame(rows); df.to_csv(out_csv, index=False); return df
# TL-H* with an on-chain byte objective (proofs never reach the ledger, so B_obj can exceed the wire optimum)
SCHEMES['TLs-MLDSA44-B256'] = dict(kind='TL', sig='ML-DSA-44', Bobj=256, att_mode='commit')
SCHEMES['TWs-0.5'] = dict(SCHEMES['TW-0.5'], att_mode='commit')
SCHEMES['FIXs-128'] = dict(SCHEMES['FIX-128'], att_mode='commit')
SCHEMES['TLs-lazy'] = dict(kind='TL', sig='ML-DSA-44', Bobj=64, att_mode='commit', rx_mode='window')
SCHEMES['TLs-lazy-B256'] = dict(kind='TL', sig='ML-DSA-44', Bobj=256, att_mode='commit', rx_mode='window')
# Succinct lattice aggregation baseline: devices sign every transaction with Falcon-512; the aggregator proves the batch with LaBRADOR
SCHEMES['AGG-Falcon512'] = dict(kind='AGG', sig='Falcon-512', Bobj=4096)
for _t in (0.25, 0.5, 1.0, 2.0):
    SCHEMES[f'AGG-TW-{_t}'] = dict(kind='AGG', sig='Falcon-512', Bobj=4096, tau=_t)
