# Legacy audio alarm replay

The legacy safe-media-volume timer checks every 60 seconds while the state is
`SAFE_MEDIA_VOLUME_INACTIVE`, after the user has acknowledged the warning. Its
work in that state includes tracking playback above the safe volume and
restoring volume enforcement after the threshold. A trigger outside that state
still keeps its deadline because configuration can restore the user's saved
acknowledgment before the check runs.

The candidate keeps an exact elapsed-realtime alarm for each trigger and uses
the wakeup type only in `INACTIVE`. Configuration changes the type of a pending
check at its original deadline. An overdue check is due immediately. A one-shot
pending intent distinguishes checks still pending from broadcasts already queued
or delivered. The receiver also checks the timer generation so a broadcast sent
during replacement cannot consume the new alarm or start its accounting early.
The threshold poll restores enforcement and gives its trailing
check the non-wakeup type. The acknowledgment, route change, user settings
restore, and mute paths keep their existing accounting.

## Reproduce

Use Python 3 and JDK 21. Each argument is a framework source root containing
`services/core/java/com/android/server/audio/AudioService.java` and
`SoundDoseHelper.java` in the same directory. The script verifies both source
blobs for each control checkout and logs the candidate blobs to stderr.

```sh
python3 tools/battery-audit/audioalarms/replay.py \
    --upstream "$UPSTREAM_FRAMEWORK" \
    --baseline "$PREVIOUS_FORK_FRAMEWORK" \
    --candidate "$CANDIDATE_FRAMEWORK" > results.tsv
```

The upstream revision is `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`. The previous
fork revision is `f8b030bf3e7a7be00897169fecee3bc3605e2255`. The audio files have
the same Git blobs at both revisions. The script extracts the playback callback,
device trigger, alarm receiver branch, and legacy timer, configuration,
acknowledgment, and accounting methods into a temporary Java program. Stubbed
platform services supply the clock, pending-intent state, wakeup delivery, routes,
volume, settings, and resources. Assertions check timer and accounting behavior
for each source tree.

## Results

`results.tsv` contains the complete three-way run. The controls matched on every
case. In the table, alarm counts are before and after the candidate change.

| Scenario | Wakeup alarm deliveries | Accounting messages |
|---|---:|---:|
| Legacy disabled, ten short clips starting 120 seconds apart | 10 → 0 | 0 → 0 |
| Legacy disabled, ten short clips starting 10 seconds apart | 1 → 0 | 0 → 0 |
| Legacy active, ten short clips starting 120 seconds apart | 10 → 0 | 0 → 0 |
| Legacy inactive, ten short clips on the speaker | 10 → 10 | 0 → 0 |
| Legacy inactive, above-limit wired playback for three polls, then stop | 4 → 4 | 3 → 3 |
| Restore legacy inactive while the alarm is overdue, then run two polls | 2 → 2 | 2 → 2 |
| Reach and then exceed the 20-hour threshold | 4 → 3 | 3 → 3 |

For the isolated clips with the device awake, both versions make ten alarm
requests and run ten callbacks. With sleep after a clip, the candidate defers
its callback until a simulated unrelated wake. Restoring configuration while
an alarm remains pending can add one alarm replacement. The modeled CSD
enable-and-disable sequence adds two replacements with the same accounting.
The replay also exercises a queued broadcast, a queued broadcast followed by a
new check, a send racing configuration, a fully delivered check, explicit
acknowledgment, mute and unmute, user settings restoration, a speaker-to-wired
route change, and a voice-only playback trigger.

The `wakeup_deliveries` column counts deliveries of alarms requested with the
wakeup type. The `canceled_pending` column counts alarms removed before send.
The `no_route_lookup` column includes callbacks skipped because the legacy state
did not need accounting or because the alarm was superseded.
Platform dispatch, settings persistence, and volume enforcement are represented
by stub behavior. The replay provides no measurement of hardware wakes, suspend
residency, energy, or battery life. The Android audio test covers the normal
safe-device entry point with a mocked alarm manager and requires a platform
test environment.
