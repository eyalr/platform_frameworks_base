# Sync adapter connection handoff on reconnect

On reconnect, SyncManager clears backoff and reposts scheduled one-shot syncs. The
fork already protects a matching execution once its adapter has started. The
adapter connection arrives on a separate thread and posts a message to the
SyncHandler. If reconnect runs between the callback and the start message,
the old check can cancel that same execution. When the queued connection
message is processed before the scheduler's STOP, the adapter can start a
transfer which the repost later repeats.

The connection callback now publishes its arrival before posting the message.
The reconnect sweep uses the same job ID, expected runtime, source periodic ID,
owner and operation key checks for an already connected execution. A bind
awaiting its connection callback still goes through the existing reconnect
sweep. Regular rescheduling, eligibility, adapter failure, cancellation and
periodic scheduling follow their existing paths.

## Reproduce

Use Python 3 and a JDK from the root of frameworks/base.

```sh
python3 tools/battery-audit/syncreduce/run_host.py \
    /path/to/upstream/services/core/java/com/android/server/content/SyncManager.java
```

The runner verifies the upstream SyncManager source against Android 17 QPR2
`008444ab4b0b846a884dcbe6de97d8d5cd4e7451`. It reads the fork from
`7ef7671f9597b0b070846e1f059ce633e68078b4` and the candidate from the working
tree. It compiles each separately, using the extracted connection callback,
reconnect sweep, active-context checks, cancellation and repost calls, and
connection and STOP handler cases. Java stubs model JobScheduler, the handler
mailbox and the adapter. The fixture dispatches the connected message, handles
STOP and removes the active context, then processes the repost. Other Android
delivery orderings can affect whether the repost is accepted and are outside
the transfer comparison.

| Replay | Upstream bytes | Prior fork bytes | Candidate bytes |
|---|---:|---:|---:|
| Callback handed off, fast re-dispatch | 163,840 | 163,840 | 131,072 |
| Callback handed off, delayed re-dispatch | 163,840 | 163,840 | 131,072 |
| Already running at reconnect | 163,840 | 131,072 | 131,072 |
| Ordinary reschedule, constraint STOP or timeout, each | 163,840 | 163,840 | 163,840 |

Each successful workload asserts byte-for-byte completion of the same 128 KiB
payload. The first adapter attempt moves 32 KiB before cancellation in the
repeat cases. The fast retry starts at elapsed 2 s and the delayed retry at
elapsed 20 s, following the original start at 1 s. A successful transfer
spans 600 ms on the fixture clock. The payload, re-dispatch timing and packet
activity in [events.csv](events.csv) are modeled inputs for paired cellular and
Wi-Fi analysis. Real adapter traffic, radio wakeups and device energy require
device measurements. Queue-only controls assert the original repost behavior
for queued, awaiting-connection and replaced jobs, and verify that periodic
jobs remain scheduled. The replay also covers explicit cancellation ahead of
a stale connection message and scheduler STOP retry and timeout backoff.

The Android regression is
`SyncManagerTest#testReconnectRetainsConnectedSyncsAndRepostsOtherJobs` in
`FrameworksServicesTests`. It creates the connected callback's pending
handler state and checks the cancellation and repost boundaries directly.
Run with `atest FrameworksServicesTests:com.android.server.content.SyncManagerTest`
from an Android build environment.
