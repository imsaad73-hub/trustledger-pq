# Cross-check of the IEEE 802.15.4 model with ns-3

`val.py` builds the same link in ns-3.44 (`lr-wpan` + `sixlowpan`, header compression with a 64-bit context,
UDP, link-layer acknowledgements, unslotted CSMA/CA with ns-3's defaults) and drops frames with a
`RateErrorModel` on every receiver, data frames and acknowledgements alike.

```
pip install ns3==3.44.post0          # prebuilt Linux wheel
python val.py all                    # one sender at 5 datagrams/s; 10 senders on one channel
python val.py cap                    # 10 senders, 5% frame loss, 168- and 1,024-byte datagrams
```

| File | Content |
| --- | --- |
| `ns3_results_all.json`, `ns3_results_cap.json` | Raw ns-3 runs |
| `compare_single.csv` | One sender: mean one-hop latency in ns-3 vs the model's channel time per datagram (`ms_peff` uses p_eff = 1 - (1 - p)^2, the probability that a data frame or its acknowledgement is lost) |
| `compare_contention.csv` | Ten senders on one channel: datagram loss and delay vs offered load |
