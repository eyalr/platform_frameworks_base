# IKE NAT-T keepalive lifecycle

The IPsec control is `android17-qpr2-release` at
`931e45a1d714cf3fd95755045746791890d0a092` in
`eyalr/platform_packages_modules_IPsec`. Both the stock Android 17
and previous battery branches use this same IPsec source. The candidate
is the [IPsec battery commit](https://github.com/eyalr/platform_packages_modules_IPsec/commit/3c039a98639cabb0036dcc83db3294185882bf12)
on `perf/android17-battery`. The [complete replay output](host-results.csv)
includes both alarm implementations.
`ipsec-keepalive-lifecycle.patch` reproduces the candidate on the
pinned control and includes the Android tests.

## Why an overdue callback matters

The IKE controller starts hardware keepalive and runs stop, migration and alarm
dispatch on the IKE state-machine thread. `HardwareKeepaliveImpl` hands
`SocketKeepalive` its own single-thread executor. A callback can already be
queued there when the IKE thread requests a stop or changes networks.

Connectivity can terminate an offload by delivering either `onStopped` or
`onError`. In `KeepaliveTracker.cleanupStoppedKeepalive`, the terminated offload
is removed from the slot map before the callback. A rejected start may also
report an error before occupying a slot. This makes an error such as
`ERROR_UNSUPPORTED` a reachable way to finish a pending migration, including
when the old start fails just before a migration and its error is delivered
after the IKE thread requests a restart. The old offload error can replace the
new software bridge with the old address and socket. A network error can stop
the new bridge and lose the pending migration.

After teardown or a move away from an IPv4 encapsulation socket, the
controller stops and releases its keepalive owner. A late offload failure
can try one stale send and schedule one extra wakeup alarm. The send can
succeed if the old socket remains open. The system listener dispatches to
the IKE state machine, whose controller ignores the alarm without an owner.
The application broadcast receiver also checks for a registered session.
With the owner gone, neither path dispatches work that can rearm the alarm.

The patch checks the originating hardware instance and serializes the
decision with the keepalive lifecycle. A terminal callback from the hardware
being retired completes the migration with the latest configuration. Only the
current hardware can request fallback or stop the current keepalive. A stopped
owner ignores an already queued alarm. Once a software timer has been armed,
its original interval, immediate first send and one-shot rearming still apply.

In a system-UID process, `IkeAlarm` uses a `WakeupMessage` listener.
Cancelling that listener unschedules it and suppresses pending delivery if
the message has yet to begin. Other UIDs use an exact allow-while-idle
broadcast with a per-session `PendingIntent`. Software replacements cancel
the scheduled timer and retain the reusable token. The connection controller
revokes it on teardown or reset. This lets future software fallback on the
same IKE session schedule a valid alarm after a migration, including a
temporary move away from IPv4 encapsulation. Other `IkeAlarm` consumers retain
the original `cancel()` behavior.

Connectivity references use `0aadd7d299818ab59e0b8e231dd280e5bf214e2e` in
`msft-mirror-aosp/platform.packages.modules.Connectivity`. See
`framework/src/android/net/SocketKeepalive.java`,
`framework/src/android/net/NattSocketKeepalive.java` and
`service/src/com/android/server/connectivity/KeepaliveTracker.java`.

## Reproduce

With Python 3.9+, JDK 21, Git, and loopback UDP port 4500
available, pass a checkout or source tree of the pinned IPsec revision.

```sh
git -C /path/to/IPsec rev-parse HEAD
PYTHONDONTWRITEBYTECODE=1 python3 tools/battery-audit/keepalive/run_host.py /path/to/IPsec
```

The script copies the pinned inputs to a temporary directory, checks the
patch with `git apply --check`, and compiles the actual hardware, software,
owner and alarm classes with host Android API boundaries. It runs each
variant with both UID-selected alarm paths, and asserts the comparison
before emitting the CSV. The replay uses a deterministic 50-second clock,
supplies callback events to the actual per-hardware executor, and receives
each software UDP packet on loopback. It checks the byte payload, destination
and source socket. It omits VPN data, NAT expiry, modem firmware and hardware
transmissions. `hardware_requests` lists the endpoints and requested
interval in seconds. The replay models the controller's IKE alarm routing
at the host boundary and compiles and runs the production teardown's
keepalive statements in a minimal controller shell. The Android
`IkeConnectionControllerTest` covers full controller teardown. A model
expiry against a revoked broadcast token has no IKE delivery. Whether an
Android device wakes for that failed broadcast depends on alarm service
behavior and policy.

Native Android coverage is in `IkeNattKeepaliveTest`, `IkeAlarmTest` and
`IkeConnectionControllerTest`. It covers stale errors, both terminal error
categories during repeated restart, a delayed duplicate completion, queued
alarms after stop, retaining the broadcast token during timer cancellation,
and revoking the real token on controller teardown. These tests belong to
the platform IPsec test suite and require an Android build and runner.

## Results

Each cell is software UDP receives / alarm schedule calls / modeled
one-shot expiries. Stock and previous are identical in all 24 cases.
The hardware-only control records the same single hardware start request at
50 seconds on all variants. The software-only control receives at 0, 50, 100
and 150 seconds, at the same destination on both alarm backends.

| Scenario | Alarm backend | Stock and previous | Candidate |
| --- | --- | --- | --- |
| Stable hardware | Both | 0 / 0 / 0 | 0 / 0 / 0 |
| Stable software fallback | Both | 4 / 4 / 3 | 4 / 4 / 3 |
| Ordinary hardware migration | Both | 2 / 2 / 1 | 2 / 2 / 1 |
| Late failure after teardown, old socket still open | Both | 1 / 1 / 1 | 0 / 0 / 0 |
| Late failure after teardown, old socket closed | Both | 0 / 1 / 1 | 0 / 0 / 0 |
| Two migrations, old offload failure, replacement accepts offload | System | 6 / 6 / 3 | 2 / 2 / 0 |
| Two migrations, old offload failure, replacement accepts offload | Application | 3 / 3 / 1 | 2 / 2 / 0 |
| Two migrations, old network error, replacement accepts offload | Both | 2 / 2 / 0 | 2 / 2 / 0 |
| Two migrations, old network error, replacement needs software | Both | 2 / 2 / 0 | 6 / 6 / 3 |
| Two migrations from software, each new hardware start needs software | System | 5 / 5 / 2 | 5 / 5 / 2 |
| Two migrations from software, each new hardware start needs software | Application | 3 / 3 / 1 | 5 / 5 / 2 |

The closed-socket case records one failed stock send attempt as well as the
undelivered one-shot, and zero of either on the candidate. In the system
pending-offload-error case, four stock packets go to old endpoint A and
three are sent due to the rearmed software timer during the 160-second
active window. In the application case, there is one wrong immediate send
and no later delivery because stock has already revoked the shared token.
The candidate requests hardware for the newest endpoint C in both cases.
The replacement-needs-software replay records the four restored current
endpoint packets for C as well as three valid expiries. Repeated
application-UID fallback also restores the next two sends for endpoint C.

The CSV additionally includes `late_after_replacement` and
`late_network_after_replacement` as defensive controls. They inject an error
after the same retired hardware has already delivered its successful terminal
callback. The modeled savings exclude these duplicate-terminal sequences,
whose occurrence in production has not been established.

## Energy interpretation

For a given device and eligible event, let `C` be incremental energy from
an alarm expiry that actually wakes a suspended CPU and `R` incremental energy
from sending one obsolete UDP packet. Values depend on sleep state, existing
traffic and radio state. The teardown/open-socket case removes up to
`C + R`. The closed-socket case removes up to `C` plus the small cost of the
failed send. Both are one-time opportunities. The system-UID pending
offload failure removes up to `3C + 4R` over the replay window when the new
hardware path accepts the offload. The application-UID case removes one
obsolete send and up to one failed broadcast alarm opportunity, which may
cost no wake energy. The model omits the energy of the restored hardware
path, which keeps the active session alive.

Normal operation and sessions with no eligible callback race have zero
savings from the ownership fix in this model. A packet can incur negligible
incremental radio cost when the radio is active, and an alarm can incur no
incremental wake cost when the CPU is already awake. Restoring missed
software keepalives can add legitimate traffic. The replay is a count-based
model without exposure frequency or measured battery percentages.
