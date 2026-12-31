
"""TrustLedger-PQ discrete-event ledger simulator (numpy, event-ordered by block slots).
Every random draw comes from numpy default_rng(seed) streams; see run_one().
"""
import numpy as np, math

# ---------------- calibration (filled by calibrate.py) ----------------
CAL = {}          # set by caller: dict with keys described in calibrate.py

S_HDR = 82        # ctx(20)+B(4)+seq_G(8)+t_open(8)+t_close(8)+alg(2)+R(32)
S_IDX = 4
H = 32
MAC = 16
RECEIPT = 64      # tx_id(32)+header ref(32)
ATTEST_FIX = 48
ATTEST_COMMIT = 56   # dev_id(8) + first/last seq(16) + H(attestation)(32)
MTL_HDR = 16       # MTL condensed-signature header: series id + index
WIN_RECEIPT = 96   # header ref(32) + root ref(32) + first/last seq(16) + window MAC(16); plus a 1-bit-per-tx commit bitmap
# Succinct lattice aggregation of per-transaction Falcon-512 signatures (LaBRADOR, via the LaZer library).
# Proof size: 73.5 KB for 1,024 signatures (Lyubashevsky, Seiler, Steuer, CCS 2024, Table 2); it varies little with N.
# Prover and verifier times: least-squares lines through the LaZer measurements for 100, 1,000 and 10,000 signatures
# (prover 0.102 / 0.590 / 5.56 s; verifier 0.081 / 0.396 / 3.22 s; single thread with AVX-512).
AGG_PROOF = 73.5 * 1024
def agg_prove(n): return 0.04278 + 0.00055168 * n
def agg_verify(n): return 0.06411 + 0.00031574 * n

def step_factor(P, t):
    st = P.get('step')
    if st is None: return 1.0 if np.ndim(t) == 0 else np.ones_like(t, float)
    return np.where(np.asarray(t) >= st[0], st[1], 1.0) if np.ndim(t) else (st[1] if t >= st[0] else 1.0)

def lognorm(rng, median, sigma, size):
    return median * np.exp(sigma * rng.standard_normal(size))

# ---------------- traffic ----------------
def arrivals(rng, lam, T, burst=0.0, sojourn=10.0, trace=None):
    """creation times. burst b: MMPP-2 with rates lam(1+b), lam(1-b), exp. sojourn mean `sojourn` s in each state.
    trace: array of per-second rates (overrides lam)."""
    if trace is not None:
        cnt = rng.poisson(trace)
        t = np.repeat(np.arange(len(trace), dtype=float), cnt) + rng.uniform(0, 1, cnt.sum())
        return np.sort(t)
    if burst <= 0:
        n = rng.poisson(lam * T)
        return np.sort(rng.uniform(0, T, n))
    edges = [0.0]; st = [int(rng.integers(2))]
    while edges[-1] < T:
        edges.append(edges[-1] + rng.exponential(sojourn)); st.append(1 - st[-1])
    out = []
    for k in range(len(edges) - 1):
        a, b = edges[k], min(edges[k + 1], T)
        r = lam * (1 + burst) if st[k] == 0 else lam * (1 - burst)
        n = rng.poisson(r * (b - a))
        out.append(rng.uniform(a, b, n))
    return np.sort(np.concatenate(out))

def mmpp_idc(lam, burst, sojourn):
    """asymptotic index of dispersion, Eq. (12), symmetric MMPP-2."""
    r = 1.0 / sojourn; l1, l2 = lam * (1 + burst), lam * (1 - burst)
    return 1 + 2 * r * r * (l1 - l2) ** 2 / (lam * (2 * r) ** 3)

# ---------------- queues ----------------
def fifo_done(start, service):
    """d_n = max(start_n, d_{n-1}) + s_n, vectorised (start must be in service order)."""
    S = np.cumsum(service)
    Sprev = S - service
    return S + np.maximum.accumulate(start - Sprev)

def pbft_phase(rng, n, f, median, sigma, size):
    """delay until 2f+1 matching messages (incl. own): (2f)-th smallest of n-1 one-way delays."""
    d = lognorm(rng, median, sigma, (size, n - 1))
    d.sort(axis=1)
    return d[:, 2 * f - 1]

# ---------------- block engine ----------------
class Ledger:
    def __init__(self, rng, P):
        self.rng, self.P = rng, P
        self.cap = P['block_bytes']; self.cores = P['val_cores']
        self.vdone = 0.0
        # pending units
        self.p_arr = []; self.p_bytes = []; self.p_work = []; self.p_id = []
        self.blocks = []   # (cut, commit, n_units)
        self.unit_commit = {}
    def add(self, ids, arr, nbytes, work):
        arr = np.asarray(arr, float); keep = arr <= self.P['T'] + self.P['drain']
        ids = np.asarray(ids)[keep]; nbytes = np.asarray(nbytes, float)[keep]; work = np.asarray(work, float)[keep]; arr = arr[keep]
        self.p_id.append(np.asarray(ids)); self.p_arr.append(np.asarray(arr, float))
        self.p_bytes.append(np.asarray(nbytes, float)); self.p_work.append(np.asarray(work, float))
    def cut(self, t):
        P = self.P
        if not self.p_id:
            ids = np.empty(0, int)
        else:
            ids = np.concatenate(self.p_id); arr = np.concatenate(self.p_arr)
            nb = np.concatenate(self.p_bytes); wk = np.concatenate(self.p_work)
            o = np.argsort(arr, kind='stable'); ids, arr, nb, wk = ids[o], arr[o], nb[o], wk[o]
            avail = np.searchsorted(arr, t, 'right')
            capn = np.searchsorted(np.cumsum(nb), self.cap, 'right')
            take = min(avail, capn)
            if take == 0 and avail > 0 and nb[0] > self.cap:
                take = 1  # oversize unit gets its own block
            keep = slice(take, None)
            self.p_id = [ids[keep]]; self.p_arr = [arr[keep]]; self.p_bytes = [nb[keep]]; self.p_work = [wk[keep]]
            ids = ids[:take]; V = wk[:take].sum()
        if ids.size == 0:
            return
        d = pbft_phase(self.rng, P['n_val'], P['f'], P['d_val'] * step_factor(P, t), 0.5, 3)
        self.vdone = max(t + d[0], self.vdone) + V / self.cores
        commit = self.vdone + d[1] + d[2]
        self.blocks.append((t, commit, ids.size, V))
        return ids, commit

# ---------------- one run ----------------
def run_one(seed, P):
    """P: parameter dict. returns dict of per-run metrics."""
    rng = np.random.default_rng(seed)
    C = CAL; sch = P['scheme']; kind = sch['kind']
    T, warm, D = P['T'], P['warm'], P['D']
    S_tx = P['payload'] + 24
    sig = sch['sig']; DS = P.get('dev_sig', 'ML-DSA-44'); sdev = C['sig_bytes'][DS]
    led = Ledger(rng, P)
    Tblk = P['T_blk']; nslots = int(math.ceil((T + P['drain']) / Tblk))
    th = C['t_hash_host']
    tx_c, tx_unit = [], []          # creation times, unit id per tx
    unit_B = []                     # realised batch sizes (tx per unit)
    unit_close = []; unit_open = []
    uid = 0
    agg_work_total = 0.0
    lost_c = []
    radio_on = P.get('radio', False)
    att_on = kind not in ('PT', 'AGG') and P.get('attest', True)
    ATT_UP = sdev + ATTEST_FIX
    att_chain = ATT_UP if sch.get('att_mode', P.get('att_mode', 'onchain')) == 'onchain' else ATTEST_COMMIT
    E = P['E']; cpb = C['sha_cpb']
    st = P.setdefault('_stats', dict(E_dev=0.0, ntx=0, lost=0, chan=0.0, frames=0.0, n_att=0, nb_sum=0.0, nb_tx=0))
    for g in range(P['n_agg']):
        rg = np.random.default_rng([seed, g])
        c = arrivals(rg, P['lam'], T, P.get('burst', 0.0), P.get('sojourn', 10.0), P.get('trace'))
        d_up = lognorm(rg, P['d_dev'], 0.5, c.size)
        nd = P['n_dev']
        dev = rg.integers(nd, size=c.size)
        od = np.argsort(dev, kind='stable')
        bnd = np.searchsorted(dev[od], np.arange(nd + 1))
        # ---- handover interruptions: a transaction created while its device re-associates waits for the end ----
        ready = c.copy()
        nho = np.zeros(nd, int)
        if P.get('ho_int'):
            nho = rg.poisson(T / P['ho_int'], nd)
            for dv in range(nd):
                if nho[dv] == 0: continue
                hs = np.sort(rg.uniform(0, T, nho[dv]))
                ix = od[bnd[dv]:bnd[dv + 1]]
                if ix.size == 0: continue
                j = np.searchsorted(hs, c[ix], 'right') - 1
                inint = (j >= 0) & (c[ix] < hs[np.maximum(j, 0)] + P['ho_dur'])
                ready[ix[inint]] = hs[j[inint]] + P['ho_dur']
        # ---- device processing ----
        if kind in ('PT', 'AGG'):
            s = C['dev_sign_s'][sig]
            sent = np.empty_like(ready)
            for dv in range(nd):
                ix = od[bnd[dv]:bnd[dv + 1]]
                if ix.size:
                    oo = ix[np.argsort(ready[ix], kind='stable')]
                    sent[oo] = fifo_done(ready[oo], np.full(oo.size, s))
            ready = sent
            up = np.full(c.size, S_tx + C['sig_bytes'][sig]); down = np.full(c.size, RECEIPT)
            cyc = C['dev_cycles'][sig]['sign'] + S_tx * cpb
            n_att_dev = np.zeros(nd, int); att_rate = 0.0
        else:
            up = np.full(c.size, S_tx + MAC)
            down = np.full(c.size, RECEIPT + S_IDX + H * P.get('rx_depth', 6))
            ntx_dev = np.diff(bnd)
            n_att_dev = (np.ceil(ntx_dev / E).astype(int) + nho) if att_on else np.zeros(nd, int)
            # on-chain/validator accounting: one attestation per E transactions plus one per handover (steady-state rate)
            att_rate = (1.0 / E + nho.sum() / max(1, c.size)) if att_on else 0.0
            cyc = (S_tx + 128) * cpb + (S_tx + 29) * cpb + 69 * cpb + (C['dev_cycles'][DS]['sign'] + 2 * 69 * cpb) * att_rate
        E_cpu = cyc / C['f_mcu'] * C['P_cpu'] * c.size
        # ---- radio ----
        if radio_on:
            import radio as RD
            pl = P.get('loss', 0.0)
            Cu, oku, nau, txu, rxu, fru = RD.send_app(rg, up, pl)
            lazy = kind != 'PT' and sch.get('rx_mode', P.get('rx_mode', 'per_tx')) == 'window'
            if lazy:   # no per-transaction receipt; one window receipt per attestation (below)
                Z = np.zeros(c.size); Cd, okd, nad, txd, rxd, frd = Z, np.ones(c.size, bool), np.ones(c.size), Z, Z, Z
            else:
                Cd, okd, nad, txd, rxd, frd = RD.send_app(rg, down, pl)
            serv = Cu + Cd
            jobs_t = ready.copy(); jobs_s = serv.copy(); jobs_c = dev % P['channels']
            E_rad = (txu.sum() * C['P_tx'] + rxu.sum() * C['P_rx'] + txd.sum() * C['P_rx'] + frd.sum() * RD.ACK_AIR * C['P_tx'])
            frames_tot = fru.sum() + frd.sum()
            if n_att_dev.sum() > 0:
                # attestation datagrams: one after every E-th transaction of a device and one at each handover
                at_t, at_d = [], []
                for dv in range(nd):
                    ix = od[bnd[dv]:bnd[dv + 1]]
                    k = int(n_att_dev[dv])
                    if k == 0 or ix.size == 0: continue
                    rt = np.sort(ready[ix])
                    at_t.append(rt[np.minimum(np.arange(1, k + 1) * E - 1, ix.size - 1)]); at_d.append(np.full(k, dv))
                at_t = np.concatenate(at_t); at_d = np.concatenate(at_d)
                Ca, oka, naa, txa, rxa, fra = RD.send_app(rg, np.full(at_t.size, ATT_UP), pl)
                jobs_t = np.concatenate([jobs_t, at_t]); jobs_s = np.concatenate([jobs_s, Ca]); jobs_c = np.concatenate([jobs_c, at_d % P['channels']])
                E_rad += txa.sum() * C['P_tx'] + rxa.sum() * C['P_rx']; frames_tot += fra.sum()
                if lazy:
                    Cw, okw, naw, txw, rxw, frw = RD.send_app(rg, np.full(at_t.size, WIN_RECEIPT + int(math.ceil(E / 8))), pl)
                    jobs_t = np.concatenate([jobs_t, at_t]); jobs_s = np.concatenate([jobs_s, Cw]); jobs_c = np.concatenate([jobs_c, at_d % P['channels']])
                    E_rad += txw.sum() * C['P_rx'] + frw.sum() * RD.ACK_AIR * C['P_tx']; frames_tot += frw.sum()
            done = RD.channel_fifo(jobs_t, jobs_s, jobs_c, P['channels'])[:c.size]
            a = done - Cd + P.get('rto', 0.5) * (nau - 1) + 0.002
            a[~oku] = np.inf
            st['lost'] += int((~oku).sum()); st['chan'] += jobs_s.sum() / (P['channels'] * T); st['frames'] += frames_tot
        else:
            a = ready + d_up
            lazy = kind != 'PT' and sch.get('rx_mode', P.get('rx_mode', 'per_tx')) == 'window'
            dn = (n_att_dev.sum() * (WIN_RECEIPT + math.ceil(E / 8))) if lazy else down.sum()
            E_rad = (up.sum() * 8 / C['bitrate'] * C['P_tx'] + dn * 8 / C['bitrate'] * C['P_rx']
                     + n_att_dev.sum() * ATT_UP * 8 / C['bitrate'] * C['P_tx'])
        st['E_dev'] += E_cpu + E_rad; st['ntx'] += c.size; st['n_att'] += (att_rate * c.size if kind != 'PT' else 0)
        if kind == 'PT':
            ob = np.argsort(a); a = a[ob]; cc = c[ob]
            n = a.size; ids = uid + np.arange(n)
            okk = np.isfinite(a)
            larr = a + lognorm(rg, P['d_agg'], 0.5, n) * step_factor(P, np.where(okk, a, 0))
            led.add(ids[okk], larr[okk], np.full(okk.sum(), S_tx + C['sig_bytes'][sig]), np.full(okk.sum(), C['ver_host'][sig] + th))
            st['nb_sum'] += okk.sum() * (S_tx + C['sig_bytes'][sig]); st['nb_tx'] += okk.sum()
            tx_c.append(cc); tx_unit.append(np.where(okk, ids, -1)); unit_B.append(np.ones(n)); unit_close.append(a); unit_open.append(a)
            uid += n
            continue
        AR = att_rate if kind != 'PT' else 0.0
        ob = np.argsort(a); a = a[ob]; c = c[ob]
        lostm = ~np.isfinite(a)
        if lostm.any():
            lost_c.append(c[lostm])
            a = a[~lostm]; c = c[~lostm]
        n = a.size
        tx_c.append(c)
        # unit membership computed per policy
        if kind in ('FIX', 'TW'):
            if kind == 'FIX':
                B = sch['B']; grp = np.arange(n) // B
            else:
                grp = np.floor(a / sch['tau']).astype(int)
                _, grp = np.unique(grp, return_inverse=True)
            ng = grp.max() + 1 if n else 0
            Bs = np.bincount(grp, minlength=ng).astype(float)
            last = np.searchsorted(grp, np.arange(ng), 'right') - 1
            first = np.searchsorted(grp, np.arange(ng), 'left')
            if kind == 'FIX':
                close = a[last]
                close[Bs < B] = np.inf      # last partial batch never closes
            else:
                close = (np.floor(a[first] / sch['tau']) + 1) * sch['tau']
            work = C['sign_host'][sig] + (2 * Bs - 1) * th + Bs * 2 * th
            done = fifo_done(close, work)
            larr = done + lognorm(rg, P['d_agg'], 0.5, ng) * step_factor(P, np.where(np.isfinite(done), done, 0))
            ids = uid + np.arange(ng)
            nb = Bs * S_tx + C['sig_bytes'][sig] + S_HDR + Bs * AR * att_chain
            vw = C['ver_host'][sig] + (2 * Bs - 1) * th + Bs * AR * C['ver_host'][DS] + Bs * th
            st['nb_sum'] += nb[ok_ := np.isfinite(close)].sum(); st['nb_tx'] += Bs[ok_].sum()
            ok = np.isfinite(larr)
            led.add(ids[ok], larr[ok], nb[ok], vw[ok])
            tx_unit.append(uid + grp); unit_B.append(Bs); unit_close.append(close); unit_open.append(a[first])
            agg_work_total += work[np.isfinite(close)].sum()
            uid += ng
            continue
        P.setdefault('_aggs', []).append(dict(a=a, c=c, rng=rg, i=0, uid0=None, AR=AR))
    # ---------- adaptive aggregators (TL, TL_NOADAPT, TL_NODL) in block-slot lockstep ----------
    if kind in ('TL', 'TL_NOADAPT', 'TL_NODL', 'FAB', 'MTL', 'AGG'):
        aggs = P.pop('_aggs')
        if P.get('log') is not None: P['arr0'] = aggs[0]['a'].copy(); P['cre0'] = aggs[0]['c'].copy()
        K = P['ctrl']
        Bobj = sch.get('Bobj', 64); Bmax = P['B_max']
        Bmem = int(P['M_G'] // (S_tx + H))
        Tfix0 = P['Tfix_nominal']
        for A in aggs:
            A.update(lam=None, delta=K['delta0'], Tfix=Tfix0, next_ctrl=0.0, done=0.0, Ts=(agg_prove(1) if kind == 'AGG' else None),
                     units=[], vis=[], lmax=[], fixobs=[], grp=np.full(A['a'].size, -1))
        unit_info = {}   # uid -> (agg index, start, end, close)
        for k in range(nslots):
            send = (k + 1) * Tblk
            for gi, A in enumerate(aggs):
                a = A['a']; n = a.size
                while A['i'] < n:
                    i = A['i']; t0 = a[i]
                    if t0 >= send: break
                    # ---- controller (Algorithm 1) ----
                    if kind not in ('TL_NOADAPT', 'FAB') and t0 >= A['next_ctrl']:
                        cnt = i - np.searchsorted(a, t0 - K['Delta'], 'left')
                        r = cnt / K['Delta']
                        if A['lam'] is None: A['lam'] = r
                        al = K['alpha_f'] if abs(r - A['lam']) > K['eta'] * max(A['lam'], 1e-9) else K['alpha_s']
                        A['lam'] = al * r + (1 - al) * A['lam']
                        if A['vis']:
                            vis = np.asarray(A['vis']); m = (vis <= t0) & (vis >= t0 - K['W'])
                            if m.any():
                                L95 = np.percentile(np.asarray(A['lmax'])[m], 95)
                                if L95 > (1 - K['gamma']) * D: A['delta'] = min(K['delta_max'], 2 * A['delta'])
                                else: A['delta'] = max(K['delta_min'], A['delta'] - K['a'])
                                A['Tfix'] = 0.9 * A['Tfix'] + 0.1 * float(np.mean(np.asarray(A['fixobs'])[m]))
                        A['next_ctrl'] = t0 + K['Delta']
                    if kind == 'TL_NOADAPT':
                        tau = max(0.0, D - Tfix0 - K['delta0']); B = Bobj
                    elif kind == 'FAB':
                        tau = sch['tau']; B = sch['B']
                    elif kind == 'AGG' and 'tau' in sch:   # static time-window aggregation
                        tau = sch['tau']; B = sch.get('B', Bmax)
                    else:
                        Ts = A['Ts'] if kind == 'AGG' else CAL['sign_host'][sig]   # AGG: proving time of the last batch
                        tau = max(K.get('tau_min', 0.02), Ts / K.get('rho_max', 0.8), D - A['Tfix'] - A['delta'])   # floors: overload collapse; signer stability
                        B = min(Bmem, Bobj, math.floor((A['lam'] or 0) * tau) + 1)
                        B_lo = math.ceil((A['lam'] or 0) * Ts / K.get('rho_max', 0.8))   # signer stability floor (Eq. 9 second term)
                        B = int(np.clip(max(B, B_lo), 1, Bmax))
                    ic = i + B - 1
                    if kind == 'TL_NODL':
                        if ic >= n: A['i'] = n; break
                        idx, close = ic, a[ic]
                    else:
                        it = np.searchsorted(a, t0 + tau, 'right') - 1
                        if ic <= it and ic < n: idx, close = ic, a[ic]
                        else: idx, close = min(it, n - 1), t0 + tau
                    if close >= send: break
                    Bn = idx - i + 1
                    if kind == 'AGG':
                        work = agg_prove(Bn) + Bn * th; A['Ts'] = agg_prove(Bn)
                    else:
                        work = CAL['sign_host'][sig] + (2 * Bn - 1) * th + Bn * 2 * th
                    sig_start = max(close, A['done'])
                    A['done'] = sig_start + work
                    agg_work_total += work
                    larr = A['done'] + lognorm(A['rng'], P['d_agg'], 0.5, 1)[0] * step_factor(P, A['done'])
                    if gi == 0 and P.get('log') is not None: P['log'].append((t0, Bn, B, A['lam'] or 0.0, tau, A['delta'], close - t0, close, A['done'], work, uid))
                    nb = Bn * S_tx + CAL['sig_bytes'][sig] + S_HDR + Bn * A['AR'] * att_chain
                    if kind == 'MTL': nb += Bn * (MTL_HDR + H * math.ceil(math.log2(max(Bn, 1))))
                    vw = CAL['ver_host'][sig] + (2 * Bn - 1) * th + Bn * A['AR'] * CAL['ver_host'][DS] + Bn * th
                    if kind == 'AGG':   # one succinct proof replaces the Bn Falcon signatures; no Merkle tree, no attestations
                        nb = Bn * S_tx + AGG_PROOF + S_HDR; vw = agg_verify(Bn) + Bn * th
                    st['nb_sum'] += nb; st['nb_tx'] += Bn
                    led.add([uid], [larr], [nb], [vw])
                    A['grp'][i:idx + 1] = uid
                    unit_info[uid] = (gi, i, idx + 1, close, t0)
                    uid += 1; A['i'] = idx + 1
            res = led.cut(send)
            if res is not None:
                ids, commit = res
                for u in ids.tolist():
                    gi, s0, s1, close, t0 = unit_info[u]
                    A = aggs[gi]
                    A['vis'].append(commit + P['d_agg'])
                    A['lmax'].append(commit - A['c'][s0:s1].min())
                    A['fixobs'].append(commit - close)
                    led.unit_commit[u] = commit
        for A in aggs:
            tx_unit.append(A['grp'])
            g = A['grp']; 
        ub = np.zeros(uid); uc = np.full(uid, np.inf); uo = np.full(uid, np.inf)
        for u, (gi, s0, s1, close, t0) in unit_info.items():
            ub[u] = s1 - s0; uc[u] = close; uo[u] = t0
        unit_B = [ub]; unit_close = [uc]; unit_open = [uo]
    else:
        for k in range(nslots):
            res = led.cut((k + 1) * Tblk)
            if res is not None:
                ids, commit = res
                for u in ids.tolist(): led.unit_commit[u] = commit
    # ---------------- metrics ----------------
    c = np.concatenate(tx_c + lost_c); u = np.concatenate(tx_unit + [np.full(x.size, -1) for x in lost_c])
    ucommit = np.full(uid, np.inf)
    if led.unit_commit:
        kk = np.fromiter(led.unit_commit.keys(), int); vv = np.fromiter(led.unit_commit.values(), float)
        ucommit[kk] = vv
    lat = np.where(u >= 0, ucommit[np.clip(u, 0, None)], np.inf) - c
    if P.get('log') is not None: P['ucommit'] = ucommit.copy()
    m = (c >= warm) & (c < T)
    L = lat[m]
    L = np.where(np.isfinite(L), L, 1e9)
    Bs = np.concatenate(unit_B) if kind != 'PT' else None
    blocks = np.array(led.blocks) if led.blocks else np.zeros((0, 4))
    inwin = (blocks[:, 1] >= warm) & (blocks[:, 1] < T) if blocks.size else np.zeros(0, bool)
    committed_tx = int(np.sum(np.isfinite(lat) & (c + lat >= warm) & (c + lat < T)))
    dur = T - warm
    out = dict(n_tx=int(m.sum()), mean_lat=float(np.mean(L[L < 1e9])) if (L < 1e9).any() else np.inf, committed_frac=float(np.mean(L < 1e9)),
               p95=float(np.percentile(L, 95)), p99=float(np.percentile(L, 99)),
               viol=float(np.mean(L > D)), tps=committed_tx / dur,
               val_cpu=float(blocks[inwin, 3].sum() / (dur * P['val_cores'])) if blocks.size else 0.0,
               agg_cpu_per_tx=agg_work_total / max(1, c.size))
    stt = P.pop('_stats')
    out.update(E_dev_mJ=1e3 * stt['E_dev'] / max(1, stt['ntx']), lost_frac=stt['lost'] / max(1, stt['ntx']), chan_util=stt['chan'] / P['n_agg'],
               frames_per_tx=stt['frames'] / max(1, stt['ntx']), att_per_tx=stt['n_att'] / max(1, stt['ntx']), onchain_B=stt['nb_sum'] / max(1, stt['nb_tx']))
    if kind != 'PT':
        # tx-weighted batch size and proof depth (only committed units)
        tw = np.clip(u, 0, None)
        Bt = np.concatenate(unit_B)[tw][m & (u >= 0)]
        out['B_txw'] = float(np.mean(Bt)); out['proof_levels'] = float(np.mean(np.ceil(np.log2(np.maximum(Bt, 1)))))
        out['sig_per_tx'] = float(np.mean(1.0 / Bt))
    return out
