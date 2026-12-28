# Notification timeout replay

The replay compiles the actual `TimeToLiveHelper.java` from upstream
`008444ab4b0b846a884dcbe6de97d8d5cd4e7451`, fork baseline
`f8b030bf3e7a7be00897169fecee3bc3605e2255`, and the working tree. Both historical versions have
source blob `ee15b11bd0c99ecc66848e6e0e5ada122024b6e7`. The runner verifies both hashes.

Run `./run.sh` with Java 21, Python 3, Git, and both revisions present locally. In a partial
checkout, pass two paths to extracted source with
`./run.sh /path/to/upstream/TimeToLiveHelper.java /path/to/baseline/TimeToLiveHelper.java`.
Supply a third path to the candidate Java source to run the replay outside a Git checkout.

| Scenario | Exact sets, upstream and baseline → candidate | Sets already due | Alarm deliveries | Timeout callbacks |
|---|---:|---:|---:|---:|
| 16 distinct deadlines, timely delivery | 16 → 16 | 0 → 0 | 16 → 16 | 16 → 16 |
| 16 distinct deadlines, first delivery after all deadlines | 16 → 1 | 15 → 0 | 16 → 1 | 16 → 16 |
| 16 distinct keys with the same deadline | 1 → 1 | 0 → 0 | 1 → 1 | 1 → 16 |

The replay also checks that stale broadcasts and early delivery preserve future timeouts.
The candidate's worker test models canceling or replacing a notification between the helper
callback and the worker's claim. Only the unaffected ticket can be claimed, and the replacement
expires at its new deadline. The Android tests exercise the real worker and timeout exclusions.

The stub counts API calls and modeled alarm deliveries. Android alarm scheduling and broadcast
latency, downstream cancellation, scenario frequency, physical wakeups and battery drain are
outside the replay. See `results.txt` for the observed output.

The [worker replay](worker/README.md) also compiles the production timeout dispatch
and cancellation worker with deterministic queue delivery. It checks both flag modes,
including cancellation, repost, replacement and protected notifications.
