# Recurring network jobs on a fresh activation

An inexact, non-wakeup minimum-delay alarm can arrive after a periodic job's effective flex window opens. If another app starts traffic on the direct default network during that gap, the scheduler's existing opt-in activation path can reevaluate that job using the usual controllers and app eligibility checks. The opt-in is `conn_opportunistic_network_job_reevaluation`. Its default remains off. One-shot admission is unchanged.

Periodic admission requires a previous successful run, no newer failure, no retry attempts or override, and established elapsed-time bounds. Restored jobs with uncorrected UTC bounds wait for normal dispatch or RTC correction. The controller verifies the effective earliest and finite latest times from the current JobStatus, matches the latest time to the original cadence, and leaves the final second for ordinary deadline handling. Existing activation generation, metadata identity, age and direct-network checks are reapplied at dispatch. The existing scheduler fallback rechecks normal batching if the activation expires during timing evaluation.

The experiment compiles the real ConnectivityController handler and admission, the JobSchedulerService offer and readiness checks, and TimeController timing evaluation and removal under a JDK. It also compiles the actual periodic rescheduling function to exercise four 15-minute cycles. The host fixture supplies app binding, radio timings, an alarm backend and other controller inputs. The platform test was added to the existing controller test suite. It requires the Android test environment.

| Control | Host result |
| --- | --- |
| Fresh direct cellular or Wi-Fi activation, elapsed delay and open flex window | Candidate starts three recurring jobs. Upstream and fork start on the delayed ordinary delivery. |
| Opt-in or per-network batching disabled, first run, too early or expired signal | All arms start on the ordinary path |
| Fresh notification after an expired one | Candidate uses the newer notification |
| Replaced metadata, default handoff or return, changed assignment, lost eligibility, stale dispatch | Opportunistic admission fails |
| Deadline margin, retry, override, previous failure, uncorrected RTC, VPN, quota or flexibility | Opportunistic admission fails |
| Timing becomes satisfied as signal expires | Normal batching is notified |
| Completion and rescheduling across four cycles | One start per flex window, cadence preserved, old alarms removed |

The ledger injects the same external transfer and the exact same job bytes into each arm. The ordinary job startup-to-transfer delays are 90–360 ms. The longer startup control adds 1.7 s before those transfers. Another control has an independently warm network at ordinary dispatch, so advancing transfers can split a burst that would already be shared. The ledger indicates overlap under selected traffic and delay inputs. The incidence of this activation window on devices and the battery impact require device measurements.

## Matched traffic and limits

The host replay uses upstream Android 17 QPR2 (`008444ab4b0b846a884dcbe6de97d8d5cd4e7451`), the previous battery fork (`cadb712a12921e4c1fc138ba8f44f475a4c9bf62`) and the candidate controller. The service and time evaluation methods in the fixture come from the candidate tree for all three arms. The periodic rescheduling test covers a 15-minute period with 5 minutes of flex. Other completion times can affect future windows under the existing scheduler rules.

In the delayed fixture, three apps can run when an independent transfer starts. The normal callback is scripted 39 seconds later. The [all-offset replay](../requestradio/ALL_OFFSETS.md) places each schedule at every eligible millisecond in the 20 primary cellular and 21 Wi-Fi captures. The table shows changes against either baseline per occurrence. Both baselines use the same packet timing for these workloads.

| Scenario | Traffic | Tail | Radio activations | Active time | Modeled energy |
| --- | --- | ---: | ---: | ---: | ---: |
| Delayed callback | Cellular idle | 5 s | −0.318 | −2,356 ms | −738.73 mJ |
| Delayed callback | Cellular mixed | 5 s | +0.027 | −662 ms | −196.06 mJ |
| Delayed callback | Wi-Fi | 200 ms | −0.451 | −159 ms | −18.11 mJ |
| Split burst | Cellular idle | 5 s | −0.059 | +917 ms | +269.20 mJ |
| Split burst | Cellular mixed | 5 s | −0.064 | +266 ms | +73.41 mJ |
| Split burst | Wi-Fi | 200 ms | +0.301 | +352 ms | +36.67 mJ |

These cases deliberately place a signal inside the permitted scheduling window. They cannot establish its frequency. The split-burst case shows why the change remains opt-in. An earlier start can lose overlap with a future transfer. An activity callback also gives no guarantee about radio state when the app sends its first packet. The default path and the normal delay alarm remain available.

## Reproduction

Run from the framework root with JDK 21 and Python 3. The older activation regression uses the [prior release listed in its instructions](../activation/README.md). The first step creates a local synthetic event schedule with the fixture's scripted delays and bytes. The last step reads background captures separately. Keep generated event tables and individual capture results outside the source tree.

```sh
out=$(mktemp -d)
python3 tools/battery-audit/periodicactivity/replay.py /path/to/upstream \
    --output "$out/events.csv"
python3 tools/battery-audit/activation/replay.py /path/to/upstream /path/to/prior .
python3 tools/battery-audit/requestradio/all_offsets.py \
    --events "$out/events.csv" \
    --cell-dir /path/to/t15 --wifi-dir /path/to/twifi --out "$out/periodic-radio"
```
