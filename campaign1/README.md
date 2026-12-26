# TrustLedger-PQ simulator

Reproduces the experiments (Section VIII) of "TrustLedger-PQ: Aggregation-Aware Post-Quantum
Authentication for Blockchain-Enabled IoT Using Adaptive Merkle Batching".

| File | What it does |
| --- | --- |
| `tlsim.py` | Discrete-event ledger simulator: traffic, aggregator batching (Algorithm 1), PBFT blocks, validators |
| `experiments.py` | Scheme definitions, default parameters (Table VII), device energy/bytes model (Eqs. 6, 7, 23) |
| `calibration.json` | Timings and constants used in the paper (Table VII-a) |
| `campaign.py` | Runs all experiments E1-E7 and writes CSVs to `data/` |
| `make_figures.py` | Builds Table VIII (`data/T_default_summary.csv`) and Figs. 9-14 (`figures/`) |
| `calibrate.py` | Optional: measures real ML-DSA / SLH-DSA / Falcon / ECDSA timings on your machine |

Quick start:

```
python -m venv .venv
.venv\Scripts\activate            (Windows)   or   source .venv/bin/activate   (macOS/Linux)
pip install -r requirements.txt
python campaign.py --quick        # 2-4 minutes, checks everything works
python make_figures.py
python campaign.py                # full campaign: 1,938 runs, roughly 25-60 min
python make_figures.py
```

Seeds are fixed (1..30 per experiment), so the full campaign with the included `calibration.json`
reproduces the paper's numbers. Re-running `calibrate.py` replaces the host timings with yours, so
CPU numbers change; bytes and energy do not (they come from standards and published benchmarks).

Optional real-signature check (`calibrate.py`): `pip install liboqs-python`. The first `import oqs`
downloads and compiles liboqs (5-15 min) and needs git, CMake and a C compiler:
Windows - Visual Studio Build Tools (C++ workload) + CMake + Git; macOS - `xcode-select --install`
and `brew install cmake`; Linux - `sudo apt install build-essential cmake git`.
