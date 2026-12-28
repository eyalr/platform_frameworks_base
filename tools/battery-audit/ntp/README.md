# Concurrent GNSS and time detector NTP refresh replay

`NtpNetworkTimeHelper` and `NetworkTimeUpdateService.EngineImpl` use the same
`NtpTrustedTime` singleton in system_server. The checked-in
`NetworkTimeHelper.create()` instantiates `NtpNetworkTimeHelper`. When the cache
is empty or stale, both callers can decide to refresh before either publishes a
successful response. The existing lock serializes both requests. The second
request can then go over cellular if the default route changed while the first
request was on Wi-Fi.

The conditional refresh rechecks the cache under that lock and reuses a newly
published result within the waiting caller's age limit. It does not change which
network a required query uses. A failed query leaves the old result in place, so
the next caller is free to try its own network. Explicit refresh calls still
perform the query. The engine schedules from the shared sample's reference time
and avoids recording cache reuse as a refresh attempt. If the reused result is
cleared or ages out before the caller consumes it, the time detector schedules
its short interval and GNSS uses its usual retry backoff.

## Run

Requires a JDK 17 or newer and Python 3.10 or newer. Pass three
`frameworks/base` checkout roots in upstream, previous and candidate order.

```sh
python3 -B tools/battery-audit/ntp/replay.py /upstream /previous /candidate --rounds 100
```

The runner compiles the complete framework `NtpTrustedTime`, GNSS helper, its
factory and backoff class. It compiles the engine and engine interface directly
from the source service, with a minimal outer class and Android boundary stubs.
It drives the real GNSS network-available and demand entry points and the real
time detector automatic and explicit refresh engine entry points. The fixture
holds the first NTP operation until the second worker is blocked on the refresh
lock after observing the old cache. It then advances the simulated clock and
releases both. Both request orders and four transport pairs run with a mix of
missing and stale caches. Negative controls cover failure before the second
attempt, a new result at the waiting consumer's age limit, both explicit force
operations, offline recovery, fresh cache, different age limits, failure
logging, GNSS backoff and time detector's retry floor. Candidate controls also
clear the reused result before either consumer reads it.

Upstream was pinned at `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`.
The prior baseline was pinned at `1a5a8b512e0662a139b25159df166baaa8b39d93`.
The NTP and service sources used here are identical in those two revisions.

## Results

For each initial worker and transport pair, 100 overlapping successful refreshes
gave the following counts. Both worker orders produced the same results.

| First transport | Waiting transport | Total queries, baseline → candidate | Cellular queries | Modeled cellular activations | Modeled cellular active time at 5 s tail |
| --- | --- | ---: | ---: | ---: | ---: |
| Wi-Fi | Wi-Fi | 200 → 100 | 0 → 0 | 0 → 0 | 0 → 0 s |
| Wi-Fi | Cellular | 200 → 100 | 100 → 0 | 100 → 0 | 515 → 0 s |
| Cellular | Wi-Fi | 200 → 100 | 100 → 100 | 100 → 100 | 515 → 515 s |
| Cellular | Cellular | 200 → 100 | 200 → 100 | 100 → 100 | 530 → 515 s |

Query counts come from the executed source. The modem metrics are a model with
a 150 ms cellular round trip, a 600 ms Wi-Fi round trip, one packet stimulus at
request and one at successful response, a fixed tail refreshed by each cellular
packet, and an initially idle radio in each trial. CSV rows include 1 s, 5 s, and
10 s tails. The same-radio savings in this workload shorten the modeled active
window by one cellular round trip but leave the activation count unchanged.
The replay excludes other app traffic, DNS, modem and carrier policies, and
device power measurements. Its metrics describe a forced overlap and do not
estimate how often time refreshes overlap in the field.

The host replay does not execute the Android test targets. Run the native tests
from a configured Android build environment.

```sh
atest FrameworksCoreTests:android.util.NtpTrustedTimeTest \
  FrameworksTimeServicesTests:com.android.server.timedetector.NetworkTimeUpdateServiceTest \
  FrameworksServicesRoboTests:com.android.server.location.gnss.NtpNetworkTimeHelperTest
```
