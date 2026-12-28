# Paired cellular and Wi-Fi event replay

Replay the upstream, fork and candidate event schedules from the sync,
refresh and IKE host harnesses on the same observed packet backgrounds. This
model estimates marginal activity and energy under fixed assumptions. It has
no radio measurements from the host harnesses or Android power-rail data.

See [the three-way results](RESULTS.md) for the checked workloads and
regressions. Use the [cellular importer](../probait/README.md) in its
default 900-second mode and the [Wi-Fi importer](../wifitiming/README.md).
Set the input paths below to their normalized output directories. Run from
the directory holding the framework, NetworkStack and IPsec checkouts.

```sh
PYTHONDONTWRITEBYTECODE=1 python3 framework/tools/battery-audit/requestradio/replay.py \
  --events framework/tools/battery-audit/syncreduce/events.csv \
    ns/tools/battery-audit/refreshreduce/events.csv \
    ipsec/tools/battery-audit/keepalivereduce/events.csv \
  --cell-dir t15 --wifi-dir twifi --out reduce/outputs/radio
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s framework/tools/battery-audit/requestradio
```

Use the normalized inputs from the earlier field timing replay. The ProBait
cellular collection has ten idle and ten mixed 900-second windows. The Wi-Fi
downlink collection has 21 600-second windows. The runner requires every
window and scores DHCP on Wi-Fi only. It also runs one isolated placement per
eligible case and transport. For each capture it shares 120 evenly spaced
offsets across arms and tail choices. The offsets leave room for the full
longest event and maximum modeled tail. The background is the same for each
pair and remains within the original capture window. Neighboring offsets and
captures from the same device can share traffic patterns.

A network event keeps the radio active for its input duration plus the test
tail. Each observed packet has zero transmission duration and the same tail.
The model merges touching or overlapping intervals, then subtracts the
background's wall time and activation count. One activation is one merged
interval. Activity can connect two background episodes and produce a negative
marginal activation count. Energy in mJ is marginal seconds times modeled
power in mW plus marginal activations times modeled mJ per activation.

| Transport | Tail in ms | Modeled power in mW | Energy per activation in mJ |
| --- | --- | --- | --- |
| Cellular | 1,000 / 5,000 / 10,000 / 15,000 | 300 | 100 |
| Wi-Fi | 50 / 200 / 500 / 1,000 | 100 | 5 |

The separate applications-processor proxy uses network events and alarm
deliveries with 100 ms of residence after each event. Background packets use
the same proxy residence. Event duration is included in both proxies.
Alarm expiry counts are reported directly. The proxy does not estimate CPU
energy or observe wakeups from suspend. Byte totals in the work inventory
reflect the host harness inputs. They neither measure radio frames on the
air nor drive the energy formula.

`comparisons.csv` reports candidate minus each baseline, averaged over paired
placements. It includes absolute deltas and the reduced, equal and worse
counts for activations and estimated energy. `by-trace.csv` keeps individual
captures visible. `work.csv` records every input case and arm, including
zero-work arms declared by a `none` marker or a neighboring `scenarios.csv`
inventory. The upstream application IKE replacement cases miss required
keepalives. The baseline DHCP infinite-lease case drops a valid lease. Those
pairs show changes in modeled activity with energy columns blank and status
`recovery`. Additional unequal-work pairs can be marked with
`--recovery scenario` or `--recovery upstream:scenario`. Check functional
work equivalence against the source harness before interpreting a matched
comparison.
