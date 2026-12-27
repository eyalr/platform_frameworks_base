# Retire obsolete GNSS PSDS retries

At AOSP frameworks/base commit `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`, a failed PSDS download posts an anonymous delayed retry. A newer request for the same data type can succeed while that retry is waiting. The older callback still runs unless a separate in-progress check happens to catch it. That can start an unnecessary HTTP attempt and acquire the download wake lock, or add a pending download if the callback finds the device offline. [Pinned provider](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/services/core/java/com/android/server/location/gnss/GnssLocationProvider.java#L760)

The patch assigns a Handler token to each PSDS type's pending retry generation. The worker invalidates that exact token on a successful download before releasing the in-progress state and before posting HAL injection. Each cancelled token is private to a type and generation. A stale callback already removed from the queue for dispatch must still match the generation under `mLock` before it can acquire a wake lock or add pending offline work. A delayed success injection cannot cancel a new retry. The retry map is allocated on first failure, and cancellation scans the Handler queue only when that type has a token to retire. This fix uses the provider's existing success criterion of non-null downloaded content.

Explicit HAL requests and long-term watch refreshes retain their existing behavior. Different types keep distinct retry tokens. Backoff remains shared across types and reset in the original injection callback, and repeat failures continue scheduling at their original delays. Watch refreshes use their existing separate token. If a live retry already observed an offline network and entered the shared reconnect set **before** a new worker reports success, it is retained along with any coalesced fresh HAL request. Removing that set entry would erase its origin and could lose a legitimate request.

## Host validation

The runner verifies stock source hashes, checks patch applicability and compiles extracted provider methods and the actual exponential backoff implementation. HTTP, Handler timing, worker execution, network state, native injection and power management use controlled fixtures. Tests exercise same-type recovery, delayed injection after a new failure, repeated failures, callbacks dequeued before success, offline/reconnect, already-converted offline work with and without an explicit new request, watch periodic refresh, distinct PSDS types, in-flight duplication, and ordinary successes. Wake-lock acquire/release counts and native injection/stats logging are checked.

| Recovery scenario | Stock | Patched |
|---|---:|---:|
| Downloader invocations | 3 | 2 |
| Successful fixture payload bytes | 131,072 | 65,536 |
| Download wake-lock acquisitions | 3 | 2 |
| Native injections | 2 | 1 |

The scenario includes one failed attempt, then a newer same-type success before the first retry. The fixture payload is 65,536 bytes. Failed download traffic and HTTP overhead are outside these byte counts. These are measured executions of the Java path in a harness, with no HTTP, physical modem transitions, wake-lock residency, CPU time or battery measurements. The effect depends on how often a newer success precedes a queued retry and whether a redundant transfer would otherwise hit a cold connection. Full AOSP integration and GNSS hardware testing remain open.

## Reproduce

Run with Python 3, Git and OpenJDK 21. Supply a folder containing untouched `GnssLocationProvider.java` and `ExponentialBackOff.java` from that commit under `services/core/java/com/android/server/location/gnss`.

```sh
python3 run_host.py /path/to/frameworks/base/services/core/java/com/android/server/location/gnss
```

In a matching AOSP checkout, check the patch from the root of frameworks/base before applying it.

```sh
git apply --check /path/to/psds/0001-gnss-retire-obsolete-psds-retries.patch
git apply /path/to/psds/0001-gnss-retire-obsolete-psds-retries.patch
```
