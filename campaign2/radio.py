"""IEEE 802.15.4 (2.4 GHz O-QPSK, 250 kbit/s) + 6LoWPAN uplink model for TrustLedger-PQ.
Fragmentation, per-frame loss with link-layer retries, application-level retransmission,
unslotted CSMA-CA backoff, and FIFO queueing on C shared channels per aggregator."""
import numpy as np

BYTE = 32e-6          # 8 bits at 250 kbit/s
PHY = 6               # preamble 4 + SFD 1 + PHR 1
MAC_OVH = 11          # MHR with short addresses (9) + FCS (2)
IPHC = 10             # compressed IPv6 + UDP headers (first fragment only)
MAX_PSDU = 127
FRAG1, FRAGN = 4, 5
TURN = 192e-6         # RX/TX turnaround
CCA = 128e-6
ACK_AIR = (PHY + 5) * BYTE
ACK_WAIT = 864e-6     # macAckWaitDuration (54 symbols)
UNIT_BO = 320e-6      # aUnitBackoffPeriod
BE = 3                # macMinBE

def frames(S):
    """number of 802.15.4 frames and list of frame lengths (bytes incl. MAC) for an S-byte datagram."""
    S = np.asarray(S, int)
    room1 = MAX_PSDU - MAC_OVH - IPHC                  # unfragmented payload room
    first = ((MAX_PSDU - MAC_OVH - FRAG1 - IPHC) // 8) * 8   # 96
    nxt = ((MAX_PSDU - MAC_OVH - FRAGN) // 8) * 8            # 104
    F = np.where(S <= room1, 1, 1 + np.ceil(np.maximum(S - first, 0) / nxt)).astype(int)
    return F

def frame_bytes(S):
    """total on-air MAC frame bytes for an S-byte datagram (sum over its fragments)."""
    F = frames(S)
    hdr = np.where(F == 1, MAC_OVH + IPHC, MAC_OVH + IPHC + FRAG1 + (F - 1) * (MAC_OVH + FRAGN))
    return np.asarray(S) + hdr, F

def transmit(rng, S, p, R=3, A=3):
    """simulate sending datagrams of sizes S (array) over a link with per-frame loss p.
    returns (channel_time, ok, n_app_attempts, tx_air, rx_time) per datagram.
    channel_time: total time the channel is busy (all attempts, all app retries);
    tx_air: seconds the device transmits; rx_time: seconds the device listens (CCA, turnaround, ACK)."""
    S = np.asarray(S, int); n = S.size
    totB, F = frame_bytes(S)
    Fmax = int(F.max()) if n else 0
    # per-frame airtime: split total bytes evenly across fragments (+PHY header each)
    air = ((totB / F)[:, None] + PHY) * BYTE * np.ones((1, max(Fmax, 1)))
    live = np.arange(max(Fmax, 1))[None, :] < F[:, None]
    chan = np.zeros(n); txa = np.zeros(n); rxt = np.zeros(n)
    ok = np.zeros(n, bool); napp = np.zeros(n, int)
    pending = np.ones(n, bool)
    for att in range(A):
        idx = np.where(pending)[0]
        if idx.size == 0: break
        napp[idx] += 1
        m = idx.size
        # number of transmissions per frame until success (truncated at R+1); frame fails if all lost
        u = rng.random((m, max(Fmax, 1), R + 1)) < p          # True = lost
        succ_at = np.argmin(u, axis=2)                          # first non-lost attempt index
        allLost = u.all(axis=2)
        ntx = np.where(allLost, R + 1, succ_at + 1)
        lv = live[idx]
        # a datagram aborts at its first failed frame
        fail_frame = np.where(allLost & lv, np.arange(max(Fmax, 1))[None, :], 10 ** 9).min(axis=1)
        used = lv & (np.arange(max(Fmax, 1))[None, :] <= fail_frame[:, None])
        bo = rng.integers(0, 2 ** BE, size=(m, max(Fmax, 1), R + 1)) * UNIT_BO
        a_idx = np.arange(R + 1)[None, None, :] < ntx[:, :, None]
        bo_sum = (bo * a_idx).sum(axis=2)
        nfail_tx = np.where(allLost, R + 1, ntx - 1)
        t_frame = bo_sum + ntx * (CCA + TURN) + ntx * air[idx] + nfail_tx * ACK_WAIT + np.where(allLost, 0, ACK_AIR + TURN)
        chan[idx] += (t_frame * used).sum(axis=1)
        txa[idx] += (ntx * air[idx] * used).sum(axis=1)
        rxt[idx] += ((ntx * (CCA + TURN) + nfail_tx * ACK_WAIT + np.where(allLost, 0, ACK_AIR + TURN)) * used).sum(axis=1)
        good = fail_frame >= 10 ** 9
        ok[idx[good]] = True
        pending[idx[good]] = False
    return chan, ok, napp, txa, rxt

def channel_fifo(ready, service, chan_id, C):
    """FIFO per channel: completion time of each job (jobs ordered by ready time within a channel)."""
    done = np.empty_like(ready)
    for k in range(C):
        ix = np.where(chan_id == k)[0]
        if ix.size == 0: continue
        o = ix[np.argsort(ready[ix], kind='stable')]
        S = np.cumsum(service[o]); Sprev = S - service[o]
        done[o] = S + np.maximum.accumulate(ready[o] - Sprev)
    return done

COAP_HDR = 10        # CoAP header + Block1/Uri options per block
BLOCK = 1024         # CoAP block size (SZX = 6); 6LoWPAN datagram_size is limited to 2047 bytes
COAP_ACK = 14        # CoAP ACK with Block1 option (downlink, one frame)

def send_app(rng, S, p, R=3, A=3):
    """application message of S bytes sent as CoAP blocks (if > BLOCK), each a 6LoWPAN datagram,
    each acknowledged by a one-frame CoAP ACK from the gateway. Returns per message:
    channel_time, ok, max_app_attempts, device tx_air, device rx_time, frames_sent."""
    S = np.asarray(S, int); n = S.size
    nb = np.maximum(1, np.ceil(S / BLOCK).astype(int))
    rep = np.repeat(np.arange(n), nb)
    blk = np.full(rep.size, BLOCK, int)
    last = np.cumsum(nb) - 1
    blk[last] = S - (nb - 1) * BLOCK
    blk = blk + COAP_HDR
    chan, ok, napp, txa, rxt = transmit(rng, blk, p, R, A)
    # CoAP ACK per block (gateway transmits; device listens)
    ch2, ok2, na2, tx2, rx2 = transmit(rng, np.full(rep.size, COAP_ACK), p, R, A)
    okb = ok & ok2
    C = np.bincount(rep, chan + ch2, n); TX = np.bincount(rep, txa + rx2 * 0, n)
    RX = np.bincount(rep, rxt + tx2, n)      # device receives the ACK frame (gateway's tx airtime)
    OK = np.bincount(rep, ~okb, n) == 0
    NA = np.zeros(n, int); np.maximum.at(NA, rep, napp)
    FR = np.bincount(rep, frames(blk) + 1, n)
    return C, OK, NA, TX, RX, FR
