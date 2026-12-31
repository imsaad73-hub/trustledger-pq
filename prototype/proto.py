"""TrustLedger-PQ distributed prototype.

Separate OS processes exchange messages over TCP (loopback) with injected
log-normal link delays:
  * one device emulator per aggregator (200 devices, Poisson arrivals),
  * aggregators (TL-H* batching with Algorithm 1, or per-transaction relay),
  * n PBFT validators (validator 0 leads), 3-phase PBFT on every block.
All signatures are real ML-DSA-44 (liboqs); Merkle trees use the domain-separated
encoding of Eqs. (1)-(3). Device-side signing time is charged as the pqm4 Cortex-M4
time (a sleep), because the host signs far faster than a microcontroller.

Usage: python proto.py <scheme: TL|PT> <lam per aggregator> <seed> <out.json> [T]
"""
import asyncio, hashlib, hmac, json, math, os, pickle, random, struct, sys, time
import multiprocessing as mp

N_VAL, F = 7, 2
N_AGG = 2
N_DEV = 200                 # devices per aggregator
D = 1.0                     # deadline (s)
T_BLK = 0.25                # block slot (s)
BLOCK_BYTES = 1_000_000
D_DEV, D_AGG, D_VAL = 0.020, 0.010, 0.010   # median one-way delays (s), sigma 0.5
DEV_SIGN = 0.061611265625   # ML-DSA-44 sign on Cortex-M4 @ 64 MHz (pqm4 m4f)
E = 32                      # TL-H sub-root interval
BOBJ = 64
PAYLOAD = 128
S_TX = PAYLOAD + 24
S_HDR = 82
ATT_COMMIT = 56
CTRL = dict(Delta=0.1, alpha_s=0.1, alpha_f=0.5, eta=0.5, gamma=0.1, a=0.005,
            delta0=0.05, delta_min=0.01, delta_max=0.5, W=5.0, tau_min=0.02)
BASE_PORT = 47000
ALG = 'ML-DSA-44'


def H(*parts):
    h = hashlib.sha256()
    for p in parts: h.update(p)
    return h.digest()


def merkle_root(leaves, ctx):
    level = list(leaves); d = math.ceil(math.log2(len(level))) if len(level) > 1 else 0
    while len(level) > 1:
        nxt = []
        for j in range(0, len(level), 2):
            if j + 1 < len(level):
                nxt.append(H(b'\x01', ctx, struct.pack('>H', d - 1), level[j], level[j + 1]))
            else:
                nxt.append(level[j])
        level = nxt; d -= 1
    return level[0]


def leaf(ctx, k, B, tx):
    return H(b'\x00', ctx, struct.pack('>II', k, B), tx)


def lognorm(rng, median):
    return median * math.exp(rng.gauss(0.0, 0.5))


# ---------------------------------------------------------------- networking
class Link:
    """One outgoing TCP connection with a FIFO delay line."""
    def __init__(self, writer, median, rng):
        self.w, self.median, self.rng = writer, median, rng
        self.q = asyncio.Queue(); self.last = 0.0
        asyncio.get_running_loop().create_task(self._pump())

    def send(self, obj):
        now = time.monotonic()
        due = max(self.last, now + lognorm(self.rng, self.median))
        self.last = due
        data = pickle.dumps(obj, protocol=5)
        self.q.put_nowait((due, struct.pack('>I', len(data)) + data))

    async def _pump(self):
        while True:
            due, data = await self.q.get()
            dt = due - time.monotonic()
            if dt > 0: await asyncio.sleep(dt)
            self.w.write(data)
            if self.w.transport.get_write_buffer_size() > 1 << 20:
                await self.w.drain()


async def read_msgs(reader, handler):
    try:
        while True:
            hdr = await reader.readexactly(4)
            obj = pickle.loads(await reader.readexactly(struct.unpack('>I', hdr)[0]))
            r = handler(obj)
            if asyncio.iscoroutine(r): await r
    except (asyncio.IncompleteReadError, ConnectionResetError):
        pass


async def connect(port, median, rng, hello):
    for _ in range(200):
        try:
            r, w = await asyncio.open_connection('127.0.0.1', port)
            link = Link(w, median, rng); link.w.write(b'')
            data = pickle.dumps(hello); w.write(struct.pack('>I', len(data)) + data)
            return link
        except OSError:
            await asyncio.sleep(0.05)
    raise RuntimeError(f'cannot connect to {port}')


# ---------------------------------------------------------------- validator
def validator(i, scheme, pks, port0, t_stop, out_q, seed):
    import oqs
    async def main():
        rng = random.Random(seed * 100 + i)
        ver = oqs.Signature(ALG)
        peers = {}
        state = {}            # height -> dict(block, prep, comm, done)
        archive = {}
        aggs = {}
        stats = dict(blocks=0, committed_tx=0, bytes=0, ver_time=0.0)
        leader = i == 0
        pending = []

        def on_hello(obj, writer):
            pass

        def check_block(blk):
            t = time.process_time(); ok = True
            for item in blk['items']:
                if scheme == 'PT':
                    tx, sig, dev = item['tx'], item['sig'], item['dev']
                    ok &= ver.verify(tx, sig, pks['dev'][dev % len(pks['dev'])])
                else:
                    ctx = item['ctx']; B = len(item['txs'])
                    R = merkle_root([leaf(ctx, k, B, tx) for k, tx in enumerate(item['txs'])], ctx)
                    ok &= R == item['R']
                    m = H(b'\x02', ctx, R, struct.pack('>IQdd', B, item['seq'], item['t_open'], item['t_close']), ALG.encode())
                    ok &= ver.verify(m, item['sig'], pks['agg'][item['agg']])
                    for att in item['atts']:
                        dev, r_i, s_i, first, last = att
                        mm = H(b'\x03', struct.pack('>QQQ', dev, first, last), r_i)
                        ok &= ver.verify(mm, s_i, pks['dev'][dev % len(pks['dev'])])
                        archive[H(b'\x04', pickle.dumps(att))] = att
            stats['ver_time'] += time.process_time() - t
            return ok

        def phase(h):
            if h not in state: state[h] = dict(block=None, prep=set(), comm=set(), sent_c=False, done=False)
            return state[h]

        def broadcast(msg):
            for p in peers.values(): p.send(msg)

        def try_progress(h):
            s = state[h]
            if s['block'] is None or s['done']: return
            if not s['sent_c'] and len(s['prep']) >= 2 * F + 1:
                s['sent_c'] = True; s['comm'].add(i); broadcast(('COMMIT', h, i))
            if s['sent_c'] and len(s['comm']) >= 2 * F + 1:
                s['done'] = True
                blk = s['block']
                stats['blocks'] += 1; stats['bytes'] += blk['bytes']; stats['committed_tx'] += blk['ntx']
                if leader:
                    by_agg = {}
                    for item in blk['items']:
                        by_agg.setdefault(item['agg'], []).append((item.get('seq'), item['ids']))
                    for g, lst in by_agg.items():
                        aggs[g].send(('RECEIPT', h, lst))

        def on_block(blk):
            h = blk['h']; s = phase(h)
            if s['block'] is not None: return
            check_block(blk)
            s['block'] = blk; s['prep'].add(i)
            broadcast(('PREPARE', h, i)); try_progress(h)

        def handle(obj):
            kind = obj[0]
            if kind == 'PREPREPARE': on_block(obj[1])
            elif kind == 'PREPARE': phase(obj[1])['prep'].add(obj[2]); try_progress(obj[1])
            elif kind == 'COMMIT': phase(obj[1])['comm'].add(obj[2]); try_progress(obj[1])
            elif kind == 'SUBMIT': pending.append(obj[1])

        async def serve(reader, writer):
            hdr = await reader.readexactly(4)
            hello = pickle.loads(await reader.readexactly(struct.unpack('>I', hdr)[0]))
            if hello[0] == 'AGG':
                aggs[hello[1]] = await connect(port0 + 100 + hello[1], D_AGG, rng, ('V', i))
            await read_msgs(reader, handle)

        server = await asyncio.start_server(serve, '127.0.0.1', port0 + i)
        await asyncio.sleep(0.5)
        for j in range(N_VAL):
            if j != i: peers[j] = await connect(port0 + j, D_VAL, rng, ('VAL', i))
        out_q.put(('ready', 'V', i))
        h = 0
        if leader:
            nxt = time.monotonic()
            while time.monotonic() < t_stop + 4.0:
                nxt += T_BLK
                await asyncio.sleep(max(0.0, nxt - time.monotonic()))
                items, size, keep = [], 120, []
                for it in pending:
                    if size + it['bytes'] <= BLOCK_BYTES: items.append(it); size += it['bytes']
                    else: keep.append(it)
                pending[:] = keep
                if not items: continue
                h += 1
                blk = dict(h=h, items=items, bytes=size, ntx=sum(len(it['ids']) for it in items))
                broadcast(('PREPREPARE', blk)); on_block(blk)
        else:
            await asyncio.sleep(max(0.0, t_stop + 4.5 - time.monotonic()))
        await asyncio.sleep(0.5)
        stats['cpu'] = time.process_time()
        out_q.put(('val', i, stats))
    asyncio.run(main())


# ---------------------------------------------------------------- aggregator
def aggregator(g, scheme, sk, dev_keys_mac, port0, t_start, t_stop, warm, out_q, seed):
    import oqs
    async def main():
        rng = random.Random(seed * 1000 + 50 + g)
        signer = oqs.Signature(ALG, sk)
        leader = None
        open_b = []; atts_q = []
        lat = []                    # (t0, t_commit) for measured txs
        created = {}                # tx id -> t0
        closed = {}                 # batch seq -> close time
        ctrl = dict(lam=0.0, delta=CTRL['delta0'], tfix=0.25, arr=0, t_open=None, B=1, tau=0.5)
        recent = []                 # (t_receipt, latency)
        seq = [0]
        stats = dict(batches=0, sig_time=0.0, tx_in=0)

        def close_batch():
            nonlocal open_b
            if not open_b: return
            txs = [x[1] for x in open_b]; ids = [x[0] for x in open_b]
            B = len(txs); ctx = struct.pack('>HQ', g, seq[0]).ljust(20, b'\0')
            t = time.process_time()
            R = merkle_root([leaf(ctx, k, B, tx) for k, tx in enumerate(txs)], ctx)
            t_close = time.monotonic()
            m = H(b'\x02', ctx, R, struct.pack('>IQdd', B, seq[0], ctrl['t_open'], t_close), ALG.encode())
            sig = signer.sign(m)
            stats['sig_time'] += time.process_time() - t
            atts = atts_q[:]; atts_q.clear()
            nbytes = B * S_TX + len(sig) + S_HDR + len(atts) * ATT_COMMIT
            leader.send(('SUBMIT', dict(agg=g, ctx=ctx, txs=txs, ids=ids, R=R, sig=sig, seq=seq[0],
                                        t_open=ctrl['t_open'], t_close=t_close, atts=atts, bytes=nbytes)))
            closed[seq[0]] = t_close; seq[0] += 1; stats['batches'] += 1
            open_b = []; ctrl['t_open'] = None

        def on_tx(obj):
            _, tid, dev, tx, tag_or_sig, t0 = obj
            created[tid] = t0; stats['tx_in'] += 1; ctrl['arr'] += 1
            if scheme == 'PT':
                leader.send(('SUBMIT', dict(agg=g, ids=[tid], tx=tx, sig=tag_or_sig, dev=dev,
                                            bytes=S_TX + len(tag_or_sig))))
                return
            key = dev_keys_mac[dev]
            if not hmac.compare_digest(hmac.new(key, tx, 'sha256').digest()[:16], tag_or_sig): return
            if ctrl['t_open'] is None: ctrl['t_open'] = time.monotonic()
            open_b.append((tid, tx))
            if len(open_b) >= ctrl['B']: close_batch()

        def on_receipt(obj):
            _, h, lst = obj
            now = time.monotonic()
            for bseq, ids in lst:
                if scheme == 'TL' and bseq in closed:
                    ctrl['tfix'] = 0.9 * ctrl['tfix'] + 0.1 * (now - closed.pop(bseq))
                for tid in ids:
                    t0 = created.pop(tid, None)
                    if t0 is None: continue
                    l = now - t0
                    recent.append((now, l))
                    if warm <= t0 - t_start and t0 <= t_stop: lat.append(l)

        def handle(obj):
            if obj[0] == 'TX': on_tx(obj)
            elif obj[0] == 'ATT': atts_q.append(obj[1])
            elif obj[0] == 'RECEIPT': on_receipt(obj)

        async def serve(reader, writer):
            hdr = await reader.readexactly(4); pickle.loads(await reader.readexactly(struct.unpack('>I', hdr)[0]))
            await read_msgs(reader, handle)

        await asyncio.start_server(serve, '127.0.0.1', port0 + 100 + g)
        leader = await connect(port0, D_AGG, rng, ('AGG', g))
        out_q.put(('ready', 'A', g))
        c = CTRL
        while time.monotonic() < t_stop + 5.0:
            await asyncio.sleep(c['Delta'])
            if scheme == 'PT': continue
            # Algorithm 1
            r = ctrl['arr'] / c['Delta']; ctrl['arr'] = 0
            a = c['alpha_f'] if abs(r - ctrl['lam']) > c['eta'] * max(ctrl['lam'], 1e-9) else c['alpha_s']
            ctrl['lam'] = a * r + (1 - a) * ctrl['lam']
            now = time.monotonic()
            while recent and recent[0][0] < now - c['W']: recent.pop(0)
            if len(recent) >= 20:
                l95 = sorted(x[1] for x in recent)[int(0.95 * (len(recent) - 1))]
                if l95 > (1 - c['gamma']) * D: ctrl['delta'] = min(c['delta_max'], 2 * ctrl['delta'])
                else: ctrl['delta'] = max(c['delta_min'], ctrl['delta'] - c['a'])
            ctrl['tau'] = max(c['tau_min'], D - ctrl['tfix'] - ctrl['delta'])
            ctrl['B'] = int(max(1, min(BOBJ, math.floor(ctrl['lam'] * ctrl['tau']) + 1)))
            if open_b and (len(open_b) >= ctrl['B'] or now - ctrl['t_open'] >= ctrl['tau']):
                close_batch()
        stats['cpu'] = time.process_time()
        out_q.put(('agg', g, dict(stats, lat=lat, unreceipted=sum(1 for t in created.values()
                                                                  if warm <= t - t_start and t <= t_stop))))
    asyncio.run(main())


# ---------------------------------------------------------------- devices
def devices(g, scheme, lam, dev_sk_list, dev_keys_mac, port0, t_start, t_stop, out_q, seed):
    import oqs
    async def main():
        rng = random.Random(seed * 1000 + g)
        signers = [oqs.Signature(ALG, sk) for sk in dev_sk_list]
        link = await connect(port0 + 100 + g, D_DEV, rng, ('DEV', g))
        seqs = [0] * N_DEV; subleaves = [[] for _ in range(N_DEV)]
        out_q.put(('ready', 'D', g))
        await asyncio.sleep(max(0.0, t_start - time.monotonic()))
        t = t_start; n = 0; loop = asyncio.get_running_loop()
        while True:
            t += rng.expovariate(lam)
            if t > t_stop: break
            dt = t - time.monotonic()
            if dt > 0: await asyncio.sleep(dt)
            dev = rng.randrange(N_DEV); seqs[dev] += 1
            tx = struct.pack('>QQd', dev + g * N_DEV, seqs[dev], t) + os.urandom(PAYLOAD)
            tid = (g, n); n += 1
            if scheme == 'PT':
                sig = signers[dev % len(signers)].sign(tx)
                # the message leaves the device once the Cortex-M4 has signed it
                loop.call_later(DEV_SIGN, link.send, ('TX', tid, dev, tx, sig, t))
            else:
                tag = hmac.new(dev_keys_mac[dev], tx, 'sha256').digest()[:16]
                link.send(('TX', tid, dev, tx, tag, t))
                subleaves[dev].append(H(b'\x00', tx))
                if len(subleaves[dev]) == E:          # device attestation of its last E leaves
                    r_i = merkle_root(subleaves[dev], b'dev'); subleaves[dev] = []
                    gid = dev + g * N_DEV
                    m = H(b'\x03', struct.pack('>QQQ', gid, seqs[dev] - E + 1, seqs[dev]), r_i)
                    s_i = signers[gid % len(signers)].sign(m)
                    att = (gid, r_i, s_i, seqs[dev] - E + 1, seqs[dev])
                    loop.call_later(DEV_SIGN, link.send, ('ATT', att))
        await asyncio.sleep(2.0)
        out_q.put(('dev', g, dict(sent=n, cpu=time.process_time())))
    asyncio.run(main())


# ---------------------------------------------------------------- orchestration
def run(scheme, lam, seed, T=45.0, warm=5.0):
    import oqs
    ctx = mp.get_context('spawn')
    q = ctx.Queue()
    port0 = BASE_PORT + (seed % 20) * 300 + (0 if scheme == 'TL' else 150)
    # keys: a pool of 16 device keypairs reused across devices (verification cost is per signature)
    dev_pk, dev_sk = [], []
    for _ in range(16):
        s = oqs.Signature(ALG); dev_pk.append(s.generate_keypair()); dev_sk.append(s.export_secret_key())
    agg_pk, agg_sk = [], []
    for _ in range(N_AGG):
        s = oqs.Signature(ALG); agg_pk.append(s.generate_keypair()); agg_sk.append(s.export_secret_key())
    # devices of aggregator g use pool keys; validators map global id -> pool key (gid % 16)
    macs = [[os.urandom(32) for _ in range(N_DEV)] for _ in range(N_AGG)]
    t0 = time.monotonic() + 6.0
    t_start, t_stop = t0, t0 + T
    pks = dict(dev=dev_pk, agg=agg_pk)
    procs = []
    for i in range(N_VAL):
        procs.append(ctx.Process(target=validator, args=(i, scheme, pks, port0, t_stop, q, seed)))
    for g in range(N_AGG):
        procs.append(ctx.Process(target=aggregator, args=(g, scheme, agg_sk[g], macs[g], port0, t_start, t_stop, warm, q, seed)))
    for g in range(N_AGG):
        procs.append(ctx.Process(target=devices, args=(g, scheme, lam, dev_sk, macs[g], port0, t_start, t_stop, q, seed)))
    for p in procs: p.start()
    res = dict(val={}, agg={}, dev={})
    want = N_VAL + 2 * N_AGG
    got = 0; deadline = t_stop + 40
    while got < want and time.monotonic() < deadline:
        try:
            m = q.get(timeout=1.0)
        except Exception:
            continue
        if m[0] == 'ready': continue
        res[m[0]][m[1]] = m[2]; got += 1
    for p in procs:
        p.join(timeout=5)
        if p.is_alive(): p.terminate()
    lat = sorted(l for a in res['agg'].values() for l in a['lat'])
    unr = sum(a['unreceipted'] for a in res['agg'].values())
    n_meas = len(lat) + unr
    v = res['val']
    out = dict(scheme=scheme, lam=lam, seed=seed, T=T, warm=warm, n_val=N_VAL, n_agg=N_AGG,
               n_measured=n_meas, n_committed=len(lat),
               violation=(sum(1 for l in lat if l > D) + unr) / max(n_meas, 1),
               p50=lat[len(lat) // 2] if lat else None,
               p95=lat[int(0.95 * (len(lat) - 1))] if lat else None,
               mean_lat=sum(lat) / len(lat) if lat else None,
               tps=len(lat) / (T - warm),
               bytes_per_tx=v[1]['bytes'] / max(v[1]['committed_tx'], 1) if 1 in v else None,
               val_ver_cpu_s=[v[k]['ver_time'] for k in sorted(v)],
               val_cpu_s=[v[k]['cpu'] for k in sorted(v)],
               agg_cpu_s=[res['agg'][g]['cpu'] for g in sorted(res['agg'])],
               batches=sum(a['batches'] for a in res['agg'].values()),
               blocks=v[1]['blocks'] if 1 in v else None, got=got, want=want)
    return out


if __name__ == '__main__':
    scheme, lam, seed, outp = sys.argv[1], float(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
    T = float(sys.argv[5]) if len(sys.argv) > 5 else 45.0
    r = run(scheme, lam, seed, T)
    json.dump(r, open(outp, 'w'), indent=1)
    print(json.dumps({k: r[k] for k in ('scheme', 'lam', 'n_measured', 'violation', 'p50', 'p95', 'tps', 'bytes_per_tx', 'batches', 'blocks', 'got')}))
