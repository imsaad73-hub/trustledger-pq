# TrustLedger-PQ

Simulator, calibration data, raw results and figure scripts for the paper

> M. AboSelek, A. N. Alhejoj, M. Abosaaleek, I. M. Darwish and L. Mamdouh, "TrustLedger-PQ: Burst-tolerant
> post-quantum authentication for blockchain-enabled IoT with deadline-bounded Merkle batching," manuscript, 2026.

Each GitHub release is archived on Zenodo with its own DOI. The release that matches the submitted paper is v1.3: https://doi.org/10.5281/zenodo.25841655

This version adds the third campaign: a succinct lattice aggregation baseline (LaBRADOR aggregation of Falcon-512
signatures, campaign N12) and the sample-path check of Theorem 2, the burst-tolerance bound (`bound_check.py`, N13).

Every number, table and figure in Section VIII of the paper can be regenerated from this repository. The raw
per-run results are included, so the figures can be redrawn in seconds without re-running the simulations.

## Contents

| Folder | What it holds | Paper |
| --- | --- | --- |
| `campaign1/` | First campaign: ideal device link. Simulator `tlsim.py`, schemes and defaults `experiments.py`, `campaign.py` (experiments E1–E7), `make_figures.py`, optional `calibrate.py` | Sections VIII-A to VIII-G, Figs. 8–14 (TMC Figs. 5–11) |
| `campaign1/data/` | 1,938 runs as CSV files (`E1_rate.csv` … `E7_sweeps.csv`) | |
| `campaign2/` | Second campaign: lossy IEEE 802.15.4 radio (`radio.py`), handovers, TL-H\* and window receipts, new baselines. Simulator `tlsim2.py`, `experiments2.py`, `campaign2.py` (N1–N12), `bound_check.py`, `make_figures2.py` | Sections IV-H, VIII-H to VIII-L, Tables VIII–IX, Figs. 15–17 (TMC Figs. 12–14) |
| `campaign2/data/` | 3,870 runs (N1–N11) plus 1,240 in the v1.2 files below, as CSV (`N1_fab_tuning.csv` … `N13_bound_check.csv`) and `FAB_choice.json` (the tuned static cutter) | |
| `campaign2/tables/` | `table8_default.csv`, `table9_security_matched.csv`, `table5_theorem2.csv`, `table7_aggregation.csv` | Tables 5, 6, 7 and S-tables |
| `campaign2/` (v1.2) | Third campaign: aggregation baseline (`AGG-*` schemes in `experiments2.py`, model constants in `tlsim2.py`), `campaign2.py N12`, `bound_check.py` (Theorem 2) | Sections 4.4, 8.3 and 8.11, Table 5, Table 7, Fig. 7 |
| `campaign2/data/` (v1.2) | `N12a_agg_default.csv` (270 runs), `N12b_agg_rate.csv` (880 runs), `N13_bound_check.csv` (90 runs) | |
| `calibration.json` (in each campaign folder) | Host timings, pqm4 cycle counts, nRF52840 power figures | Table VII-a (TMC Table S1) |

## Requirements

Python 3.10 or later and the packages in `requirements.txt` (NumPy, pandas, SciPy, Matplotlib, cryptography).
`liboqs-python` is needed only to re-measure signature timings with `campaign1/calibrate.py`.

```
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Redraw the figures and tables from the included results (seconds)

```
cd campaign1 && python make_figures.py && cd ..      # Figs. 9-14 and data/T_default_summary.csv
cd campaign2 && python make_figures2.py && cd ..     # Figs. 15-17 and fig_agg (Fig. 7), Tables 5-7
```

## Re-run the simulations

Seeds are fixed, so a re-run with the included `calibration.json` reproduces the CSV files.

```
cd campaign1
python campaign.py --quick       # 2-4 minutes, smoke test
python campaign.py               # 1,938 runs, about 25-60 minutes on a laptop
cd ../campaign2
python campaign2.py N1           # tunes the static cutter first (writes data/FAB_choice.json)
python campaign2.py N2 N2b N3 N4 N5 N6b N7 N8 N9 N10 N11   # 3,620 further runs, about 30-40 minutes on 2 cores
python campaign2.py N12          # aggregation baseline, 1,150 runs, about 7 minutes on 2 cores
python bound_check.py            # Theorem 2 on 90 runs, about 3 minutes
```

| Experiment | What it measures | Runs |
| --- | --- | --- |
| N1 | Grid search of the size-or-timeout cutter (B, τ) | 250 |
| N2, N2b, N10a | Default scenario, every scheme, 30 seeds | 900 |
| N3, N8b | Load sweep 5–2,000 tx/s per aggregator, Poisson and MMPP-2 | 640 |
| N7, N8a, N8c, N8d | Deadline 0.5 s, 50 ms delays, 5× delay step | 330 |
| N4, N9a, N9b | Lossy radio: frame-loss sweep and capacity sweep | 980 |
| N5, N9c | Handovers at 0–120 per device-hour | 240 |
| N6b | Attestation period E from 8 to 256 | 180 |
| N10b | Saturation throughput of the new schemes | 90 |
| N11 | Finer capacity grid around each scheme's 1% crossing | 260 |
| N12a, N12b | Succinct lattice aggregation of Falcon-512 (adaptive and 0.25-2 s windows) at the default load and across load, D = 1, 2, 5 s | 1,150 |
| N13 (`bound_check.py`) | Theorem 2: signer-delay bound per batch and burst tolerance | 90 |

Notes on the second campaign:

- In `N2_default.csv` the tuned cutter stored device attestations on-chain; `make_figures2.py` uses its
  commitment-mode run from `N2b_default_commit.csv` instead.
- The aggregation baseline is a model: proof size 73.5 KB (LaZer, CCS 2024) and proving/verification times are
  lines through LaZer's published timings for 100, 1,000 and 10,000 Falcon-512 signatures (see `tlsim2.py`).
- `N7_step.csv` runs every scheme with 56-byte attestation commitments (`att_mode='commit'` in the scenario),
  so its `TL-MLDSA44` rows are TL-H\*.

## License

Code is released under the MIT License (see `LICENSE`). The result files may be reused with attribution to
the paper.

## How to cite

See `CITATION.cff`, or cite the paper above.

## ns-3 cross-check

`validation_ns3/` rebuilds the device link in ns-3.44 (lr-wpan + sixlowpan) and compares it with the simulator's radio model. Install the ns-3 Python package (`pip install ns3`) and run `python val.py single|load|cap`. `compare_single.csv` holds one-hop latency against the model's channel time; `compare_contention.csv` holds ten senders on one channel at 5% frame loss. See `validation_ns3/README.md`.

The capacity sweep in `campaign2/data` now includes N11, a finer grid around each scheme's 1% deadline-violation crossing (`tables/radio_capacity_crossing.csv`).

## Distributed prototype (added for the FGCS version)

`prototype/` holds a multi-process implementation with seven PBFT validators that signs and verifies real ML-DSA-44 signatures over TCP, its raw results at 100 to 2,000 transactions per second, and a script that compares them with the simulator. See `prototype/README.md`.
