"""Measure real post-quantum signing/verification on THIS computer and write calibration.json.

Optional: a calibration.json from the paper's runs is already included. Run this only if you
want aggregator/validator timings from your own machine (needs liboqs-python; see README).

    python calibrate.py                  # writes calibration.json (old one kept as calibration_paper.json)

It also checks the Merkle layer: builds a 64-transaction batch for every scheme, signs the root,
verifies all 64 inclusion proofs, and confirms that a wrong index, an altered transaction and a
changed sequence number are rejected.
"""
import hashlib
import json
import math
import os
import platform
import shutil
import statistics
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
H = hashlib.sha256


def leaf(ctx, k, B, tx):
    return H(b"\x00" + ctx + k.to_bytes(4, "big") + B.to_bytes(4, "big") + tx).digest()


def node(ctx, d, L, R):
    return H(b"\x01" + ctx + d.to_bytes(1, "big") + L + R).digest()


def build(ctx, txs):
    """Algorithm 2: domain-separated tree; an unpaired node is promoted, never duplicated."""
    B = len(txs)
    lvl = [leaf(ctx, k, B, t) for k, t in enumerate(txs)]
    levels = [lvl]
    d = math.ceil(math.log2(B)) if B > 1 else 0
    while len(lvl) > 1:
        nxt = []
        for j in range(0, len(lvl), 2):
            nxt.append(node(ctx, d - 1, lvl[j], lvl[j + 1]) if j + 1 < len(lvl) else lvl[j])
        lvl = nxt
        levels.append(lvl)
        d -= 1
    return levels


def proof(levels, k):
    pi, idx = [], k
    for lvl in levels[:-1]:
        sib = idx ^ 1
        pi.append(("R" if sib > idx else "L", lvl[sib]) if sib < len(lvl) else None)
        idx //= 2
    return pi


def verify_path(ctx, k, B, tx, pi, R):
    """Algorithm 3, path part."""
    x = leaf(ctx, k, B, tx)
    d = math.ceil(math.log2(B)) if B > 1 else 0
    for p in pi:
        if p is not None:
            side, s = p
            x = node(ctx, d - 1, x, s) if side == "R" else node(ctx, d - 1, s, x)
        d -= 1
    return x == R


def rootmsg(ctx, R, B, seq=1, alg=b"\x00\x01"):
    """Eq. (3): the message that is actually signed."""
    return H(b"\x02" + ctx + R + B.to_bytes(4, "big") + seq.to_bytes(8, "big") + b"\x00" * 16 + alg).digest()


def main():
    import oqs  # liboqs-python; first import may build liboqs (several minutes)
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec

    rng = np.random.default_rng(2026)
    ctx = b"chain01" + b"agg1" + b"ep01" + b"batch001"
    S_TX = 152
    enabled = set(oqs.get_enabled_sig_mechanisms())
    slh = "SLH_DSA_PURE_SHA2_128S" if "SLH_DSA_PURE_SHA2_128S" in enabled else "SPHINCS+-SHA2-128s-simple"
    algs = {"ML-DSA-44": "ML-DSA-44", "ML-DSA-65": "ML-DSA-65", "ML-DSA-87": "ML-DSA-87",
            "SLH-DSA-SHA2-128s": slh, "Falcon-512": "Falcon-512"}
    reps = {"ML-DSA-44": 300, "ML-DSA-65": 300, "ML-DSA-87": 300, "SLH-DSA-SHA2-128s": 10, "Falcon-512": 300}
    cal = dict(sig_bytes={}, pk_bytes={}, sign_host={}, ver_host={}, sig_bytes_measured={})
    checks = {}
    for name, mech in algs.items():
        print("measuring", name, "...", flush=True)
        with oqs.Signature(mech) as s:
            pk = s.generate_keypair()
            B = 64
            txs = [rng.bytes(S_TX) for _ in range(B)]
            lv = build(ctx, txs)
            R = lv[-1][0]
            m = rootmsg(ctx, R, B)
            ts, tv, lens = [], [], []
            for _ in range(reps[name]):
                mi = rng.bytes(32)
                t0 = time.perf_counter(); sig = s.sign(mi); ts.append(time.perf_counter() - t0)
                t0 = time.perf_counter(); ok = s.verify(mi, sig, pk); tv.append(time.perf_counter() - t0)
                assert ok
                lens.append(len(sig))
            sig = s.sign(m)
            checks[name] = dict(
                all_64_proofs_and_sig_ok=all(verify_path(ctx, k, B, txs[k], proof(lv, k), R) for k in range(B))
                and s.verify(m, sig, pk),
                wrong_index_rejected=not verify_path(ctx, 5, B, txs[4], proof(lv, 4), R),
                tampered_tx_rejected=not verify_path(ctx, 4, B, txs[4][:-1] + b"\x00", proof(lv, 4), R),
                changed_seq_rejected=not s.verify(rootmsg(ctx, R, B, seq=2), sig, pk))
            cal["sig_bytes"][name] = s.details["length_signature"]
            cal["pk_bytes"][name] = s.details["length_public_key"]
            cal["sig_bytes_measured"][name] = float(np.mean(lens))
            cal["sign_host"][name] = statistics.median(ts)
            cal["ver_host"][name] = statistics.median(tv)
    lv = build(ctx, [b"x%d" % i for i in range(37)])
    checks["odd_B37_all_proofs_ok"] = all(verify_path(ctx, k, 37, b"x%d" % k, proof(lv, k), lv[-1][0]) for k in range(37))
    cal["sig_bytes"]["Falcon-512"] = round(cal["sig_bytes_measured"]["Falcon-512"])   # Falcon is variable length

    sk = ec.generate_private_key(ec.SECP256R1()); pkk = sk.public_key(); ts, tv = [], []
    for _ in range(300):
        msg = rng.bytes(32)
        t0 = time.perf_counter(); sg = sk.sign(msg, ec.ECDSA(hashes.SHA256())); ts.append(time.perf_counter() - t0)
        t0 = time.perf_counter(); pkk.verify(sg, msg, ec.ECDSA(hashes.SHA256())); tv.append(time.perf_counter() - t0)
    cal["sig_bytes"]["ECDSA-P256"] = 64; cal["pk_bytes"]["ECDSA-P256"] = 64
    cal["sign_host"]["ECDSA-P256"] = statistics.median(ts); cal["ver_host"]["ECDSA-P256"] = statistics.median(tv)

    x = rng.bytes(S_TX); tt = []
    for _ in range(20000):
        t0 = time.perf_counter(); leaf(ctx, 3, 64, x); tt.append(time.perf_counter() - t0)
    cal["t_hash_host"] = statistics.median(tt)

    # Device-side constants (not measured here): pqm4 benchmarks.md (commit 1e8dc49), m4f/clean mean cycles;
    # ECDSA and SHA-256 from CycloneCRYPTO 2.5.0 on STM32F439 at 180 MHz; power from the nRF52840 Product Spec.
    cal["dev_cycles"] = {"ML-DSA-44": {"sign": 3943121, "verify": 1421623}, "ML-DSA-65": {"sign": 6193171, "verify": 2415944},
                         "ML-DSA-87": {"sign": 7947380, "verify": 4193104},
                         "SLH-DSA-SHA2-128s": {"sign": 7657558168, "verify": 7471794},
                         "Falcon-512": {"sign": 22469685, "verify": 396949},
                         "ECDSA-P256": {"sign": 0.066 * 180e6, "verify": 0.0592 * 180e6}}
    cal["dev_stack_bytes"] = {"ML-DSA-44": 44816, "ML-DSA-65": 68872, "ML-DSA-87": 107892,
                              "SLH-DSA-SHA2-128s": 2556, "Falcon-512": 41952}
    cal["sha_cpb"] = 180e6 / 2.36e6
    cal["f_mcu"] = 64e6
    cal["P_cpu"] = 52e-6 * 64 * 3.0
    cal["P_tx"] = 4.8e-3 * 3.0
    cal["P_rx"] = 4.6e-3 * 3.0
    cal["bitrate"] = 250e3
    cal["dev_sign_s"] = {k: v["sign"] / cal["f_mcu"] for k, v in cal["dev_cycles"].items()}
    cal["host"] = dict(cpu=platform.processor() or platform.machine(), python=platform.python_version(),
                       liboqs=oqs.oqs_version(), liboqs_python=oqs.oqs_python_version())

    out = os.path.join(HERE, "calibration.json")
    keep = os.path.join(HERE, "calibration_paper.json")
    if os.path.exists(out) and not os.path.exists(keep):
        shutil.copy(out, keep)
    with open(out, "w") as f:
        json.dump(cal, f, indent=1)
    print(json.dumps(checks, indent=1))
    for k in cal["sign_host"]:
        print(f"{k:20s} sig {cal['sig_bytes'][k]:6} B  sign {cal['sign_host'][k] * 1e6:10.1f} us  "
              f"verify {cal['ver_host'][k] * 1e6:8.1f} us")
    print("wrote", out, "(paper's values kept in calibration_paper.json)")


if __name__ == "__main__":
    main()
