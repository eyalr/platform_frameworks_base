# Skip fulfilled GNSS assistance downloads when connectivity changes

GNSS registers a boot request for long-term Predicted Satellite Data Service (PSDS) data. If the
network callback runs while the GNSS provider is disabled, the request stays pending. The HAL can
later request the same data after the provider is enabled. Before the fix, a successful download
could leave the boot request pending and a later network callback could download the payload again.
The same issue applies to a request held while the active data network was disconnected.

Each reconnect request has an identity. A successful download clears the matching request that was
pending before it started. A later offline request for the same type gets a new identity and can
still retry on reconnect. One queued reconnect callback per type checks for pending demand when it
runs, including demand renewed while it waited. The worker retains the existing failure backoff and
watch periodic scheduling. The framework uses the same networking and wakelock APIs.
[Provider source](../../../services/core/java/com/android/server/location/gnss/GnssLocationProvider.java)

## Replay

Use Python 3 and JDK 21. Supply the roots of AOSP Android 17 QPR2
`008444ab4b0b846a884dcbe6de97d8d5cd4e7451`, the previous fork with provider blob
`557d279bffc0bab7929e6d93f9fa9c648ad259d7`, and the candidate.

```sh
python3 tools/battery-audit/mobiledata/replay.py /path/to/upstream /path/to/prior .
python3 tools/battery-audit/psds/run_host.py \
    /path/to/upstream/services/core/java/com/android/server/location/gnss \
    --candidate-provider services/core/java/com/android/server/location/gnss/GnssLocationProvider.java
```

The runner checks both control provider blobs and compiles their PSDS boot initialization, HAL
request, reconnect, worker, handler wakelock and retry paths. Android services, networking,
wakelock counters, the handler queue and the GNSS HAL are modeled. One case dequeues the reconnect
callback before completing the download on a worker thread, then runs the dequeued callback.
Control cases exercise an explicit request after success, another PSDS type, fresh offline demand
during the older download, demand renewed before callback delivery, receipt during an ongoing
transfer, failure with pending work, network loss or loss of PSDS support before a posted callback,
message rejection and the periodic watch schedule.

In both stale-demand scenarios, the builds finish the first 64 KiB Wi-Fi download and deliver it
to the HAL. The replay routes any follow-up request over cellular.

| Scenario | Counter | Upstream | Previous fork | Candidate |
| --- | --- | ---: | ---: | ---: |
| Both | Cellular download attempts | 1 | 1 | 0 |
| Both | Cellular response payload | 65,536 B | 65,536 B | 0 B |
| Both | Successful injections | 2 | 2 | 1 |
| Both | Download wakelock acquisitions | 2 | 2 | 1 |
| Fulfilled boot request | Handler wakelock acquisitions | 2 | 2 | 1 |
| Already-dequeued reconnect | Handler wakelock acquisitions | 2 | 2 | 2 |

The assumed 200 ms cellular transfer plus a 4 s connected-state tail occupies 4.2 s when the modem
starts idle. If an earlier packet 250 ms before the transfer already put the modem in the tail,
the same transfer adds 0.45 s to the modeled interval. For excess connected-state power of
`P` mW, these durations represent `4.2 × P` mJ and `0.45 × P` mJ respectively, excluding
transfer-specific power and setup costs. Other traffic can cover the entire interval. The payload
count covers response body bytes. Wakelock acquisitions can keep the app processor awake. Actual
resumes depend on what else is running. The tests use synthetic server responses. Real traffic
frequency, modem energy, battery life and Android platform test results are unavailable.

[Replay output](results.txt)
