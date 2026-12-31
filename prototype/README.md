# Distributed prototype

`proto.py` runs device emulators, aggregators and seven PBFT validators (n = 7, f = 2) as separate processes that exchange messages over TCP (loopback) with log-normal link delays. Signatures are real ML-DSA-44 (liboqs-python 0.17.0); device signing is released after the Cortex-M4 signing time.

    pip install liboqs-python==0.17.0
    python proto.py TL 200 1 TL_200_1.json 45    # TL-H*, 200 tx/s per aggregator, seed 1, 45 s
    python proto.py PT 200 1 PT_200_1.json 45    # per-transaction ML-DSA-44

`summarize.py` aggregates `results/*.json` and runs the simulator (../campaign2) at the same configuration; `results/prototype_vs_sim.json` is its output.
