# Notification TTL service cancellation verification

With Python 3 and a Java 17 JDK on PATH, run from the worker directory.

```sh
python3 run.py /path/to/frameworks/base
```

The source tree must contain the candidate notification sources and
`tools/battery-audit/notificationttl/harness/write_stubs.py`. The runner compiles the complete
candidate `TimeToLiveHelper` and `NotificationManagerPrivate`. It takes the following declarations
verbatim from `NotificationManagerService` and compiles them together.

- Private interface implementation of `timeoutNotification`.
- Both constructors and the full body of `CancelNotificationRunnable`.
- Worker method `scheduleCancelNotification`.
- `FlagChecker` and `GroupChildChecker` interfaces.
- Exact-key lookup and list removal methods.

The reproduced flow starts at the real TTL broadcast receiver, passes the timeout through the
real NMS dispatch and worker, and reaches the cancellation path under the real worker's
notification lock. Checks run with both values of `nmRemoveMustHaveFlags`.

| Scenario | Host result |
| --- | --- |
| Posted and enqueued notifications expire together | Both workers run, and both records are removed |
| A later timeout remains after an earlier alarm | Next alarm is retained and expires at its deadline |
| Broadcast arrives early | No work is posted and its deadline is preserved |
| Replacement precedes dispatch of the old alarm | Old broadcast is ignored and the replacement expires on time |
| Replacement follows dispatch and precedes worker execution | Queued task cannot claim the replacement |
| Cancellation followed by a same-key repost | Old worker cannot claim the newer expiry after both workers queue |
| No record at broadcast time | No worker is posted, and the expired claim is cleared |
| Record disappears before worker runs | Worker consumes its claim without grouping or snooze fallback |
| Foreground service, user-initiated job, direct-reply extension, computer-control, and a combination | Each protected record survives and an ordinary control is removed |

## Fixture boundaries

The service shell provides in-memory posted and enqueued records, a deterministic worker queue,
a fake elapsed clock, alarm and broadcast stand-ins, and a synthetic post operation that updates
the record lists and schedules TTL under the notification lock. It invokes the real worker for
a posted or enqueued record, while standing in for its downstream delete-intent, attention,
grouping, snooze, history and stats effects. The cancellation stub records the reason, checks the
lock and delete-intent setting, and performs TTL cleanup. Protected-flag constants are distinct
host values. Flags, presence and handler ordering are scenario inputs. Reflection confirms
claimed timeouts are removed when the record is absent. No real Binder, broadcasts, Android
looper, whole-service compilation, system integration, or device-level wakeup measurement is
part of this check.
