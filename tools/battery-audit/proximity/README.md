# SystemUI proximity replay

Run the replay from the frameworks/base checkout.

```sh
python3 tools/battery-audit/proximity/replay.py /path/to/upstream /path/to/prior .
```

The first two arguments may be checkouts or source-only directories with the original
`packages/SystemUI/src` paths. Checkouts supply committed baseline files via `git show`.
The third argument supplies candidate files from its working tree. A JDK with `java` and `javac`
and Python 3 are required. The replay compiles the selected snapshot's production proximity
classes verbatim and reads its check deadline from DozeTriggers. It substitutes a deterministic
executor, test sensors, and platform stubs.

| Input | Both baselines | Candidate |
| --- | --- | --- |
| 120 one-shot checks with Doze's 500 ms deadline, all answered by a sensor event at 50 ms | 120 timeout callbacks, 120 near/far results | 0 timeout callbacks, 120 near/far results |
| 60 secondary-FAR disagreements whose primary reports FAR before the retry | 60 retry callbacks, 61 primary and 120 secondary activations, 1 FAR result | 0 retry callbacks, 1 primary and 60 secondary activations, 1 FAR result |
| Continuing disagreement with a confirmed NEAR at the second retry and a subsequent FAR | 2 retry callbacks, 3 primary and 3 secondary activations, FAR/NEAR/FAR | 2 retry callbacks, 3 primary and 3 secondary activations, FAR/NEAR/FAR |

The replay also force-delivers a canceled timeout after a callback starts another check and a
canceled secondary ping after a new disagreement. It asserts the new work retains its scheduled
deadline and that coalesced check callbacks each receive the timeout result once. An expired
timeout completes its batch without attempting to remove itself from the queue. The switch to
secondary-safe mode cancels a pending retry and retains near/far reports. After returning to
primary-gated mode, a fresh primary NEAR starts immediate confirmation even if the primary's
pre-switch value was also NEAR. Both baselines reproduce a premature timeout of a newer check
and suppress that fresh primary sample.

The counts describe scheduling and registration operations in these scripted inputs. A sensor
activation is a transition from paused to active in the fixture. They do not measure device
power, hardware residency, system suspend exits, or the real frequency of these inputs. Real
secondary retry activity requires a device configured with a dual sensor in primary-gated mode.
