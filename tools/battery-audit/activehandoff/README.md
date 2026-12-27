# Keep stale default-network activity from releasing jobs on a cold replacement

A default-network activity callback records a confirmation on the network known to the controller when the signal arrives. Stock queues an untagged message. If the default changes before that message gets the lock, the handler can release jobs on the replacement because the ordinary network-suitability check includes a max-wait fallback. That fallback prevents starvation and does not indicate a warm radio.

The patch retains the newest activity signal's existing network metadata under the controller lock. It queues only one handler message, atomically consumes the pending state, and avoids removing sibling messages from the Looper queue. The regular suitability check uses one metadata lookup. For an activity signal matching the current metadata, dispatch retains stock behavior. For a replacement, dispatch requires a recent positive confirmation or positive live connectivity query. The ordinary scheduling path keeps its max-wait fallback. Zero-initialized startup state alone cannot confirm a replacement. A successful live query remains authoritative if the configured timeout is zero or negative.

A newer signal can replace a previous one even when the handler has dequeued its message and is waiting for the lock. A return to an actually warm network can still release jobs. Losing and re-adding a network creates new metadata, even when its network ID is reused. The existing direct and VPN-underlay filters, readiness checks, flag-disabled scheduling, and urgent or foreground bypasses remain in place. [Pinned ConnectivityController.java](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/apex/jobscheduler/service/java/com/android/server/job/controllers/ConnectivityController.java#1645)

## Verification and results

The host replay compiles the pinned original and patched receiver, suitability checks, and handler case. Its warm/cold classification is synthetic. Two stock job offers on a cold replacement, one direct and one eligible VPN job, became zero in each of the ordinary handoff, unknown-at-boot, and lost/reused-ID fixtures. Truly active replacement cases retained both offers, including a live or cached confirmation and zero or negative expiry. An old signal on the same network retains the ordinary max-wait behavior.

| Fixture | Stock | Patched |
| --- | ---: | ---: |
| Cold replacement job offers | 2 | 0 |
| Warm replacement job offers | 2 | 2 |
| Messages enqueued for 256 signals before drain | 256 | 1 |
| Peak messages queued in that burst | 256 | 1 |
| Looper removal scans in that burst | 1 | 0 |
| Offers when a fresh Binder signal races a dequeued handler | 4 | 2 |

The patch includes a native Android mocking services regression test. It forces a default change under the controller lock, checks that the old activity does not release a cellular job, and checks a positive newer cellular signal releases it once. The test patch applies to the exact pinned source. Building and running the Android test still requires an AOSP test environment. The host harness separately executes the exact controller methods and checks the lock race with two Java threads.

## Reproduce

Use Python 3, JDK 21, and Git. Pass a pinned `frameworks/base` checkout, or a directory with the exported `ConnectivityController.java` and `ConnectivityControllerTest.java`. The runner verifies both Git blob IDs and runs `git apply --check`. The example pins each standalone process to CPU 6. Choose an available core on other hosts.

```sh
for run in 1 2 3; do
  taskset -c 6 python3 replay.py /checkout/frameworks/base > "handoff-$run.txt"
done
```

Each process uses non-tiered, blocking JIT compilation, warmup, and seven alternating thread-CPU samples. Medians across three process medians were 174→167 ns per one-signal warm burst, 659→498 ns for 16 signals, and 9.99→7.91 µs for 256 signals. One paired 16-signal run favored stock. Queue counts are deterministic. Timings use a host Handler model and exclude Android Message pooling, Binder, and radio costs. The patch reuses existing metadata and allocates no per-signal wrapper.

The callback upstream of this controller is untagged, so the patch can only associate it with the default observed by the controller at receipt. Handoffs after `onRunJobNow`, radio state after a cached confirmation, and actual modem transitions remain outside this measurement.
