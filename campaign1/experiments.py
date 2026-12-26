
"""Experiment driver for TrustLedger-PQ. Each experiment writes one CSV of per-run rows (seed-level)."""
import numpy as np, pandas as pd, json, math, os, time, itertools
from multiprocessing import Pool
import tlsim

BASE = dict(T=300, warm=30, drain=20, D=1.0, payload=128, n_agg=4, n_dev=200, lam=200, burst=0.0, sojourn=10.0,
            d_dev=0.02, d_agg=0.01, d_val=0.01, n_val=7, f=2, T_blk=0.25, block_bytes=1e6, val_cores=4, E=32,
            B_max=4096, M_G=64e6, Tfix_nominal=0.25,
            ctrl=dict(Delta=0.1, alpha_s=0.1, alpha_f=0.5, eta=0.5, gamma=0.1, a=0.005, delta0=0.05,
                      delta_min=0.01, delta_max=0.5, W=5.0))
BOBJ = {'ML-DSA-44': 64, 'ML-DSA-65': 64, 'ML-DSA-87': 128, 'SLH-DSA-SHA2-128s': 128, 'Falcon-512': 16}  # integer optimum of Eq.(6)

SCHEMES = {
 'ECDSA':        dict(kind='PT', sig='ECDSA-P256'),
 'PT-MLDSA44':   dict(kind='PT', sig='ML-DSA-44'),
 'PT-MLDSA65':   dict(kind='PT', sig='ML-DSA-65'),
 'PT-MLDSA87':   dict(kind='PT', sig='ML-DSA-87'),
 'PT-SLH128s':   dict(kind='PT', sig='SLH-DSA-SHA2-128s'),
 'PT-Falcon512': dict(kind='PT', sig='Falcon-512'),
 'FIX-8':   dict(kind='FIX', sig='ML-DSA-44', B=8),
 'FIX-32':  dict(kind='FIX', sig='ML-DSA-44', B=32),
 'FIX-128': dict(kind='FIX', sig='ML-DSA-44', B=128),
 'FIX-512': dict(kind='FIX', sig='ML-DSA-44', B=512),
 'TW-0.1':  dict(kind='TW', sig='ML-DSA-44', tau=0.1),
 'TW-0.5':  dict(kind='TW', sig='ML-DSA-44', tau=0.5),
 'TW-1':    dict(kind='TW', sig='ML-DSA-44', tau=1.0),
 'TL-MLDSA44': dict(kind='TL', sig='ML-DSA-44', Bobj=64),
 'TL-MLDSA65': dict(kind='TL', sig='ML-DSA-65', Bobj=64),
 'TL-MLDSA87': dict(kind='TL', sig='ML-DSA-87', Bobj=128),
 'TL-SLH128s': dict(kind='TL', sig='SLH-DSA-SHA2-128s', Bobj=128),
 'TL-Falcon512': dict(kind='TL', sig='Falcon-512', Bobj=16),
 'TL-noadapt': dict(kind='TL_NOADAPT', sig='ML-DSA-44', Bobj=64),
 'TL-nodeadline': dict(kind='TL_NODL', sig='ML-DSA-44', Bobj=64),
}

def _job(args):
    cal, name, over, seed = args
    tlsim.CAL.clear(); tlsim.CAL.update(cal)
    P = json.loads(json.dumps(BASE)); 
    ctrl_over = over.pop('ctrl', None) if isinstance(over, dict) else None
    P.update(over)
    if ctrl_over: P['ctrl'].update(ctrl_over)
    if 'trace' in P and P['trace'] is not None: P['trace'] = np.asarray(P['trace'])
    P['scheme'] = dict(SCHEMES[name])
    t = time.time()
    r = tlsim.run_one(seed, P)
    r.update(scheme=name, seed=seed, wall=time.time() - t)
    for k, v in over.items():
        if k not in ('trace',): r[k] = json.dumps(v) if isinstance(v, (dict, list, tuple)) else v
    return r

def run_grid(cal, jobs, out_csv, procs=2):
    """jobs: list of (scheme, override dict, seed)."""
    args = [(cal, n, dict(o), s) for n, o, s in jobs]
    with Pool(procs) as pool:
        rows = pool.map(_job, args, chunksize=1)
    df = pd.DataFrame(rows); df.to_csv(out_csv, index=False); return df

# ---------------- device-side model (Eq. 23) ----------------
def device_per_tx(name, cal, S_tx, B_txw=None, proof_levels=None, E=32, mode='TL-H', Bdev=1.0):
    """returns dict: cycles, up_bytes, down_bytes, energy_mJ (cpu, radio)."""
    sch = SCHEMES[name]; cyc = cal['dev_cycles']; cpb = cal['sha_cpb']
    if sch['kind'] == 'PT':
        cycles = cyc[sch['sig']]['sign'] + (S_tx) * cpb
        up = S_tx + cal['sig_bytes'][sch['sig']]; down = tlsim.RECEIPT
    else:
        leaf = (S_tx + 29) * cpb; mac = (S_tx + 128) * cpb; node = 69 * cpb
        sd = cal['sig_bytes']['ML-DSA-44']
        if mode == 'TL-H':
            cycles = mac + leaf + node * (E - 1) / E + cyc['ML-DSA-44']['sign'] / E
            up = S_tx + tlsim.MAC + (sd + tlsim.ATTEST_FIX) / E
        elif mode == 'TL-G':
            cycles = mac; up = S_tx + tlsim.MAC
        elif mode == 'TL-D':   # device signs its own small batch of mean size Bdev
            cycles = leaf + node + cyc['ML-DSA-44']['sign'] / Bdev
            up = S_tx + (sd + tlsim.S_HDR) / Bdev + 32 * math.log2(max(Bdev, 1))
        down = tlsim.RECEIPT + tlsim.S_IDX + 32 * (proof_levels or 0)
    e_cpu = cycles / cal['f_mcu'] * cal['P_cpu']
    e_tx = up * 8 / cal['bitrate'] * cal['P_tx']; e_rx = down * 8 / cal['bitrate'] * cal['P_rx']
    return dict(dev_cycles=cycles, up_bytes=up, down_bytes=down, wire_bytes=up + down,
                E_cpu_mJ=e_cpu * 1e3, E_radio_mJ=(e_tx + e_rx) * 1e3, E_dev_mJ=(e_cpu + e_tx + e_rx) * 1e3)

def onchain_per_tx(name, cal, S_tx, sig_per_tx=1.0, E=32):
    sch = SCHEMES[name]
    if sch['kind'] == 'PT': return S_tx + cal['sig_bytes'][sch['sig']]
    return S_tx + (cal['sig_bytes'][sch['sig']] + tlsim.S_HDR) * sig_per_tx + (cal['sig_bytes']['ML-DSA-44'] + tlsim.ATTEST_FIX) / E
