# Mixed cellular timing replay

This host benchmark pairs pinned Android 17 QPR2 sources with the cumulative `perf/android17-battery` framework candidate at `099dc18919e35d0432fab157d771bc3689cd92eb` and the IPsec candidate at `3c039a98639cabb0036dcc83db3294185882bf12`. Each side receives the same background timing. The model takes the union of overlapping cellular activity from all senders.

## Reproduce

Run from the framework fork root with Python 3.10 or newer. The checked event ledger lets you repeat the comparison without a Java build. Set `PROBAIT` to the [verified capture checkout](../probait/README.md). Keep the generated CSVs and packet times outside the framework tree.

```sh
set -eu
m=tools/battery-audit/mixedradio
out=$(mktemp -d)
echo "$out"
python3 -B "$m/replay.py" --out "$out/synthetic"
for key in probait15 probait_full; do
  set --
  if [ "$key" = probait_full ]; then set -- --full; fi
  traces="$out/$key-timing"
  python3 -B "$m/../probait/import_timing.py" "$PROBAIT" "$traces" "$traces.json" "$@"
  python3 -B "$m/replay.py" --trace-dir "$traces" --out "$out/$key"
  python3 -B "$m/sync_phases.py" --trace-dir "$traces" --out "$out/$key/sync_phases.csv"
  for table in summary sensitivity; do
    awk -F, 'NR == 1 || $1 ~ /^all_/' "$out/$key/$table.csv" > "$out/$key/$table-groups.csv"
    cmp "$out/$key/$table-groups.csv" "$m/results/$key/$table-groups.csv"
  done
  cmp "$out/$key/sync_phases.csv" "$m/results/$key/sync_phases.csv"
done
(cd "$m" && python3 -B -m unittest -v)
```

### Refresh the host event ledger

The collector adds logging to temporary copies of the existing host fixtures, runs their original assertions and records the decisions on their scripted clocks. Use Git, JDK 21 and available localhost UDP ports. Supply source directories at these revisions, including the candidate's existing host fixtures. The upstream framework tree also supplies the pinned SNTP wire sources.

| Variable | Source | Revision |
| --- | --- | --- |
| `BASE` | Framework Android 17 QPR2 | `008444ab4b0b846a884dcbe6de97d8d5cd4e7451` |
| `SYNC_PRIOR` | Framework before periodic sync fix | `69370fa7df33d9098089894d4a58dc3d2fea3b38` |
| `PSDS_PRIOR` | Framework before assistance data fix | `1260bd168963224bf8c7d9b95e9e46cd78c02348` |
| `NTP_PRIOR` | Framework before NTP fix | `1a5a8b512e0662a139b25159df166baaa8b39d93` |
| `CANDIDATE` | Framework with all fixes | `099dc18919e35d0432fab157d771bc3689cd92eb` |
| `IPSEC_BASE` | IPsec Android 17 QPR2 | `931e45a1d714cf3fd95755045746791890d0a092` |

```sh
python3 -B "$m/collect.py" --upstream "$BASE" --sync-prior "$SYNC_PRIOR" \
  --psds-prior "$PSDS_PRIOR" --ntp-upstream "$BASE" --ntp-prior "$NTP_PRIOR" \
  --candidate "$CANDIDATE" --ipsec "$IPSEC_BASE" --wire "$BASE" --out "$out/live-events.json"
cmp "$out/live-events.json" "$m/fixture-events.json"
```

The collector checks IPsec source blobs and applies the published patch in a temporary directory. For each feature the earlier fork produced the same relevant timing as upstream. The earlier sync fork already includes the NTP and PSDS changes, so there is no single intermediate image represented by those combined controls.

Only NTP cases used by the workload enter the ledger. The original host checks still exercise both cache-clear orderings. GNSS can consume the sample before a concurrent clear or find the cache empty afterwards. In the first-request failure case, the detector can observe the replacement GNSS sample immediately or consume it on retry. The collector checks that both consumers ultimately receive that sample with the same two network queries.

The checked [fixture-events.json](fixture-events.json) carries the decision times, useful-work counts, source digests, and full IKE and wire results. It lets the model run without Java. Repeat `--trace FILE` or pass `--trace-dir DIR` to supply timing CSVs. Files require integer `elapsed_ms` since the observation start. Optional `duration_ms` defaults to zero, and optional `window_ms` records the constant observation duration, including silence after the final packet. `--window-ms` supplies a common explicit duration. With neither duration setting the span ends at the last recorded packet or burst. The ProBait results use paired idle and mixed-usage traces from 10 devices. The primary run uses the first 15 minutes of each and the secondary run uses the full recorded windows. The normalized packet timings preserve equal-time stimuli, and each packet is treated as an instantaneous activity indication.

## Workload and model

Every replay tests one scripted opportunity at a time. The default sweeps 12 evenly spaced phases in each observation with padding for the preceding background and the last tail. The clustered layout aligns the first Sync, NTP and IKE inputs and places the PSDS reconnect 650 ms later. The spread layout starts IKE at zero, then Sync, NTP and PSDS at 20, 55 and 90 seconds. The within-feature timestamps remain unchanged.

| Case | Selected host scenarios |
| --- | --- |
| Ordinary | Uncontested periodic Sync, cellular NTP refresh subsequently consumed by GNSS, real offline PSDS demand fulfilled on reconnect, steady software keepalives |
| Failure recovery | Sync retries adapter I/O failure, timed-out Wi-Fi NTP lets GNSS get the cellular sample and timedetector gets it on retry, failed PSDS download recovered on cellular, steady software keepalives |
| Stale | Ineligible Sync preemptor, redundant Wi-Fi-to-cellular NTP query, stale PSDS boot reconnect, late IKE callback after teardown while the old socket is open |
| Stale, same-radio NTP | Stale Sync, cellular-to-cellular NTP overlap, dequeued stale PSDS reconnect, late IKE callback against a closed socket |
| Restored | Ordinary Sync, NTP and PSDS with failed IKE replacement offload and required software keepalives restored |
| Stale and restored | Stale Sync, NTP and PSDS plus restored IKE software keepalives |
| Sync only | Stale Sync with the same background timing |

Sync checks successful content and retry lineage, then logs each modeled 32 KiB chunk. NTP logs requests and successful replies, assuming 150 ms cellular and 600 ms Wi-Fi round trips. The separate Android SNTP loopback rerun confirms one redundant 48-byte exchange on success and a required second exchange after first-reply rejection or timeout. PSDS logs actual fixture downloads and HAL injections, with a 200 ms modeled cellular transfer of the 64 KiB payload. IKE logs one-byte software UDP receives on loopback, timer activity and hardware start requests for both alarm backends. Hardware-accepted migration stays in the keepalive results because hardware radio activity is unknown. The RF model includes observed software traffic from the scenario with a failed replacement offload, including three restored periodic packets on the newest endpoint. Retired hardware traffic can further share the modeled intervals.

Each cellular stimulus starts an interval that extends through its duration and the assumed inactivity tail. Active time counts overlapping intervals once, capped by the observation boundary. The radio starts idle in each observation and each disjoint interval counts as one activation. Added traffic can bridge a gap, raising elapsed active time while lowering activation count. Illustrative energy uses 300 mW during active intervals and 100 mJ per activation. Payload counts are recorded separately. The model excludes per-byte energy, CPU, unobserved modem firmware behavior, actual carrier policies and power-rail readings.

Synthetic packet gaps are 60, 20, 10, 5, 2 and 0.5 seconds as well as a no-background case. Default tails are 1, 5, 10 and 15 seconds. Profiles give each trace equal weight, with equally weighted phases per trace.

| Hypothetical profile | Ordinary | Failure recovery | Stale | Stale, same-radio | Restored |
| --- | ---: | ---: | ---: | ---: | ---: |
| Zero eligible | 90% | 10% | 0% | 0% | 0% |
| Low incidence | 88% | 10% | 1% | 0% | 1% |
| Savings tilted | 75% | 10% | 7.5% | 5% | 2.5% |
| Recovery tilted | 75% | 10% | 2.5% | 2.5% | 10% |

The input traces record background packet timings. The incidence of these Android scenarios is unknown. The weighted profiles show sensitivity to the chosen exposure and cannot provide daily battery estimates. The break-even restored share interpolates the mean delta between stale and restored cases, holding total affected incidence fixed. A missing crossover indicates both endpoints are zero or the sign cannot change between them.

## Results

At a five-second tail with clustered inputs, the primary 15-minute run averages 120 matched placements per background condition. Values are candidate minus upstream. Parenthesized proportions are the shares that save active time, are equal or increase active time, respectively.

| Case | Quiet Δ active time / Δ activations | Idle trace Δ active time / Δ activations | Mixed trace Δ active time / Δ activations |
| --- | ---: | ---: | ---: |
| Ordinary or failure recovery | 0 s / 0 | 0 s / 0 | 0 s / 0 |
| Stale | −5.85 s / −1 | −2.41 s / −0.30 (61%, 30%, 9%) | −0.69 s / +0.06 (28%, 56%, 16%) |
| Restored IKE | +15.00 s / +3 | +6.76 s / +0.88 (0%, 27%, 73%) | +2.14 s / −0.08 (0%, 43%, 57%) |
| Stale and restored IKE together | +9.15 s / +2 | +4.35 s / +0.58 (12%, 17%, 72%) | +1.45 s / −0.03 (14%, 32%, 54%) |
| Sync only, stale conflict | −5.00 s / −1 | −2.05 s / −0.32 (60%, 30%, 10%) | −0.57 s / +0.06 (28%, 56%, 16%) |

The quiet stale Sync case reproduces approximately 36% less modeled energy for that forced conflict. Its radio-only delta is −1,600 mJ in the quiet model, −648 mJ on idle capture timings and −164 mJ on mixed capture timings. The two latter values retain about 41% and 10% of the quiet signal. At a 15 s tail, about 94% of mixed capture stale Sync phases were neutral in the 15-minute run. With a synthetic packet every 5 s or faster, a 5 s tail leaves zero active-time and activation delta between the paired mixed workloads. Payload differences persist.

With a five-second tail, the mean active-time crossover occurs when restoration accounts for about 28% of affected opportunities in quiet, 26% on idle captures and 24% on mixed captures. Under the hypothetical 1%-each low-incidence weighting, mean active time rises by about 44 ms idle and 15 ms mixed for clustered inputs. It falls by about 17 ms idle and 5 ms mixed for spread inputs. About 98–99% of weighted outcomes have equal elapsed active time across those layouts. The full captures preserve the layout sensitivity, with +44 ms and +20 ms clustered, and −22 ms and −14 ms spread.

### Dense placement check for stale Sync

The five-second, Sync-only check repeats the 15-minute analysis with 1,200 placements per trace. The totals below include foreground and background. The device range describes mean deltas per device.

| Condition and layout | Mean stock → candidate active time | Mean Δ active time | Mean Δ activations | Device range of mean active-time deltas |
| --- | ---: | ---: | ---: | ---: |
| Idle, clustered | 505.429 → 503.322 s | −2.107 s | −0.273 | −4.597 to −0.229 s |
| Mixed, clustered | 784.925 → 784.291 s | −0.633 s | +0.030 | −1.849 to −0.015 s |
| Idle, spread | 505.604 → 503.445 s | −2.159 s | −0.285 | −4.673 to −0.231 s |
| Mixed, spread | 784.947 → 784.323 s | −0.624 s | +0.029 | −1.864 to −0.015 s |

The 12-placement clustered estimates were −2.054 s idle and −0.566 s mixed, with one device mean above zero in each condition. All device means fell below zero with 1,200 placements under both layouts. The dense clustered illustrative energy saving is 659 mJ idle and 187 mJ mixed, or 41% and 12% of the quiet forced-conflict signal. The dense check addresses sensitivity to phase sampling for the specified traces and workload. It supplies no occurrence rate for stale Sync or inference about other devices.

Using each complete capture and the dense clustered grid, the mean active-time deltas were −2.253 s idle and −1.023 s mixed. The mean activation deltas were −0.292 and −0.018. In particular, the small increase in mixed-use activations in the first 15 minutes changes sign on the longer windows. These are two analyses of the same ten devices.

## Tables

The grouped tables for the [15-minute](results/probait15/summary-groups.csv) and [full-duration](results/probait_full/summary-groups.csv) windows weight each capture equally. The [15-minute](results/probait15/sync_phases.csv) and [full-duration](results/probait_full/sync_phases.csv) phase checks also list individual devices. The local `summary.csv` files include all per-trace distributions. The `sensitivity-groups.csv` files contain stale and restored mean deltas and the crossover for active time, activation count and illustrative energy. The synthetic results include [software UDP, alarm and hardware lifecycle observations](results/synthetic/keepalive.csv) and [localhost SNTP datagrams](results/synthetic/ntpwire.csv).

Rerunning the model also writes `runs.csv` with individual matched phases, background-only activity and both totals, plus an `events.csv` feature timeline for the first phase in the first trace. Available `work.csv` rows document completion and useful-work counts. All deltas are candidate minus upstream.
