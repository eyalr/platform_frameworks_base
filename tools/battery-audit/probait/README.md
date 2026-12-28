# ProBait packet timing for mixed radio replay

Import the ProBait captures from the [pinned dataset revision](https://github.com/questorbyte/cellular_network_dataset/tree/86d6c1ddb1f444816fe3a6049e10925a58fa1825), published by the ProBait dataset authors under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Keep the original CSV exports locally. The importer checks the Git blob hashes in `blobs.txt` and writes a separate provenance and capture-quality manifest.

```sh
python3 import_timing.py /path/to/cellular_network_dataset traces15 traces15.json
python3 import_timing.py /path/to/cellular_network_dataset tracesall tracesall.json --full
```

The default uses the first 900 seconds from each capture's earliest observed packet. Each selected UE contributes an idle and mixed capture from the same context. A fixed window requires a source packet at or beyond its end. Set a different common span with `--window-ms`, or repeat `--ue` to select complete device pairs. `--full` keeps all packets and uses each capture's observed duration, rounded up to include the last packet. Treat the full-duration run as a sensitivity analysis since the windows vary in length.

Output contains elapsed milliseconds, event duration and total window length. Each observed packet is an instantaneous event. The importer sorts timestamps, floors to milliseconds and preserves simultaneous arrivals. The manifest records timestamp inversions, same-millisecond arrivals, the retained range and largest gap between retained arrivals, the gap to the cutoff, and source hashes. A long gap describes timing in the source trace. Packet timestamps do not establish transfer duration, signal strength, server latency, or application job eligibility. The replay uses the trace as a traffic timing input.

```sh
python3 -m unittest discover -s .
```
