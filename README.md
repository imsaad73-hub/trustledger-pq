# TrustLedger-PQ

Simulator, calibration data, raw results and figure scripts for the paper

> M. AboSelek, M. H. Almourish, A. N. Alhejoj, I. M. Darwish and L. Mamdouh, "TrustLedger-PQ: Aggregation-Aware
> Post-Quantum Authentication for Blockchain-Enabled IoT Using Adaptive Merkle Batching," submitted to
> *IEEE Transactions on Mobile Computing*, 2026.

Every number, table and figure in Section VIII of the paper can be regenerated from this repository. The raw
per-run results are included, so the figures can be redrawn in seconds without re-running the simulations.

## Contents

| Folder | What it holds | Paper |
| --- | --- | --- |
| `campaign1/` | First campaign: ideal device link. Simulator `tlsim.py`, schemes and defaults `experiments.py`, `campaign.py` (experiments E1–E7), `make_figures.py`, optional `calibrate.py` | Sections VIII-A to VIII-G, Figs. 8–14 (TMC Figs. 5–11) |
| `campaign1/data/` | 1,938 runs as CSV files (`E1_rate.csv` … `E7_sweeps.csv`) | |
| `campaign2/` | Second campaign: lossy IEEE 802.15.4 radio (`radio.py`), handovers, TL-H\* and window receipts, new baselines. Simulator `tlsim2.py`, `experiments2.py`, `campaign2.py` (N1–N10), `make_figures2.py` | Sections IV-H, VIII-H to VIII-L, Tables VIII–IX, Figs. 15–17 (TMC Figs. 12–14) |
| `campaign2/data/` | 3,610 runs as CSV files (`N1_fab_tuning.csv` … `N10b_throughput.csv`) and `FAB_choice.json` (the tuned static cutter) | |
| `campaign2/tables/` | `table8_default.csv`, `table9_security_matched.csv` | Tables VIII, IX |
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
cd campaign2 && python make_figures2.py && cd ..     # Figs. 15-17, Tables VIII and IX
```

## Re-run the simulations

Seeds are fixed, so a re-run with the included `calibration.json` reproduces the CSV files.

```
cd campaign1
python campaign.py --quick       # 2-4 minutes, smoke test
python campaign.py               # 1,938 runs, about 25-60 minutes on a laptop
cd ../campaign2
python campaign2.py N1           # tunes the static cutter first (writes data/FAB_choice.json)
python campaign2.py N2 N2b N3 N4 N5 N6b N7 N8 N9 N10   # 3,360 further runs, about 30-40 minutes on 2 cores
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

Notes on the second campaign:

- In `N2_default.csv` the tuned cutter stored device attestations on-chain; `make_figures2.py` uses its
  commitment-mode run from `N2b_default_commit.csv` instead.
- `N7_step.csv` runs every scheme with 56-byte attestation commitments (`att_mode='commit'` in the scenario),
  so its `TL-MLDSA44` rows are TL-H\*.

## License

Code is released under the MIT License (see `LICENSE`). The result files may be reused with attribution to
the paper.

## How to cite

See `CITATION.cff`, or cite the paper above.
