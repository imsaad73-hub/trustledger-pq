"""Sample-path check of Theorem 1 (deadline bound under bursty arrivals) on simulated runs.

    python bound_check.py        # writes data/N13_bound_check.csv

For aggregator 0 of each run it measures the arrival burst sigma(r) of the aggregator's arrivals, the smallest batch-size
target B, the longest timer tau and the longest signing work w, and compares
  (a) every batch's signer delay (close -> signature done) with  w * ((sigma + r * tau) / B + 1), and
  (b) every transaction's latency with  d_up + tau + w * ((sigma + r * tau) / B + 1) + P,
where d_up and P are the largest uplink and post-signing (network, ordering, verification) delays seen in the run.
"""
import os, sys, json
import numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import experiments2 as ex, tlsim2 as tlsim

CAL = ex.add_cal(json.load(open(os.path.join(HERE, 'calibration.json'))))
OUT = os.environ.get('TL_OUT', os.path.join(HERE, 'data'))

def sigma_r(a, r):
    """smallest sigma with A(s, t] <= sigma + r (t - s) for all s < t, for sorted arrival times a:
    max over i <= j of (j - i + 1) - r (a_j - a_i)."""
    k = np.arange(a.size)
    return float(np.max((k + 1 - r * a) - np.minimum.accumulate(k - r * a)))

def one(name, over, seed):
    tlsim.CAL.clear(); tlsim.CAL.update(CAL)
    P = json.loads(json.dumps(ex.BASE)); P.update(over); P['scheme'] = dict(ex.SCHEMES[name]); P['log'] = []
    res = tlsim.run_one(seed, P)
    L = np.array(P['log']); a = P['arr0']; cre = P['cre0']; uc = P['ucommit']
    t0, Bn, Btgt, tau, close, done, work, uid = L[:, 0], L[:, 1], L[:, 2], L[:, 4], L[:, 7], L[:, 8], L[:, 9], L[:, 10].astype(int)
    warm, T = P['warm'], P['T']
    hz = (t0 >= warm) & (t0 < T)
    lam = P['lam']; b = P.get('burst', 0.0)
    r = lam * (1 + b) if b > 0 else 1.5 * lam
    sig = sigma_r(a[(a >= warm - 5) & (a < T)], r)
    Bmin, taumax, taumin, wmax = float(Btgt[hz].min()), float(tau[hz].max()), float(tau[hz].min()), float(work[hz].max())
    u = wmax * (r / Bmin + 1.0 / taumin)   # signer utilisation bound; Theorem 1 needs u < 1
    S = done - close; Sb = wmax * ((sig + r * taumax) / Bmin + 1)
    commit = uc[uid]; ok = hz & np.isfinite(commit)
    Pd = commit - done
    ntx = int(Bn.sum()); txb = np.repeat(np.arange(Bn.size), Bn.astype(int))
    lat = commit[txb] - cre[:ntx]; dup = a[:ntx] - cre[:ntx]
    m = (cre[:ntx] >= warm) & (cre[:ntx] < T)            # uncommitted transactions keep latency = inf
    fin = m & np.isfinite(lat)
    Lb = dup[fin].max() + taumax + Sb + Pd[ok].max()     # Theorem 1 with the run's worst-case constants
    # design point: median target and timer, 99.9th percentiles of the uplink and post-signing delays
    Bd, taud = float(np.median(Btgt[hz])), float(np.median(tau[hz]))
    dupd, Pdd = float(np.percentile(dup[fin], 99.9)), float(np.percentile(Pd[ok], 99.9))
    wd = float(np.median(work[hz]))
    tol = Bd * ((P['D'] - taud - dupd - Pdd) / wd - 1) - r * taud
    return dict(scheme=name, seed=seed, D=P['D'], lam=lam, burst=b, r=r, sigma=sig, B_min=Bmin, tau_max=taumax, tau_min=taumin, w_max=wmax,
                util_bound=u, S_max=float(S[hz].max()), S_bound=Sb, S_ok_frac=float(np.mean(S[hz] <= Sb + 1e-12)),
                dup_max=float(dup[fin].max()), P_max=float(Pd[ok].max()), uncommitted=float(np.mean(~np.isfinite(lat[m]))),
                L_max=float(lat[fin].max()), L_bound=float(Lb), L_ok_frac=float(np.mean(lat[m] <= Lb + 1e-12)),
                viol0=float(np.mean(lat[m] > P['D'])), viol=res['viol'],
                B_design=Bd, tau_design=taud, w_design=wd, dup_p999=dupd, P_p999=Pdd, sigma_tol=float(tol))

if __name__ == '__main__':
    MM = dict(burst=0.9, sojourn=10.0)
    cases = [('TLs-MLDSA44', dict(MM, T=600, warm=60)), ('TLs-MLDSA44', dict(T=600, warm=60, burst=0.0)),
             ('TLs-Falcon512', dict(MM, T=600, warm=60)), ('TLs-SLH128s', dict(MM, T=600, warm=60, D=5.0)),
             ('TLs-SLH128s', dict(MM, T=600, warm=60)), ('AGG-TW-0.5', dict(MM, T=600, warm=60)), ('AGG-TW-0.5', dict(MM, T=600, warm=60, D=5.0)), ('AGG-Falcon512', dict(MM, T=600, warm=60)),
             ('TLs-MLDSA44', dict(MM, T=300, warm=30, lam=2000))]
    ex.SCHEMES['TLs-SLH128s']['Bobj'] = 4096
    rows = [one(n, dict(o), s) for n, o in cases for s in range(1, 11)]
    df = pd.DataFrame(rows); df.to_csv(os.path.join(OUT, 'N13_bound_check.csv'), index=False)
    print(df.groupby(['scheme', 'D', 'lam', 'burst']).agg(sigma=('sigma', 'median'), Bmin=('B_min', 'min'), u=('util_bound', 'max'),
          S_ok=('S_ok_frac', 'min'), Smax=('S_max', 'median'), Sb=('S_bound', 'median'), L_ok=('L_ok_frac', 'min'), unc=('uncommitted', 'max'),
          Bd=('B_design', 'median'), taud=('tau_design', 'median'), wd=('w_design', 'median'), P999=('P_p999', 'median'),
          tol=('sigma_tol', 'median'), viol=('viol0', 'mean')).round(4).to_string())
