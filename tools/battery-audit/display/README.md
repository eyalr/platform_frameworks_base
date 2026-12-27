# Experimental AOSP ambient-lux timer deferral

This patch prototypes deferring redundant `MSG_UPDATE_AMBIENT_LUX` callbacks in the pinned Android controller. Keep stock scheduling in production. The ideal-clock replay matches brightness behavior, but deferral cannot reconstruct actual Handler dispatch after blockage or suspend, and delayed sensor samples can observe different filter history.

## When the controller can defer

Warm-up and the original weighted estimates and transition checks run first. The prototype defers only when the ring holds one reading already clipped to the long horizon, the short horizon fits within the long one, both deadlines remain in the future, and the retained raw reading and both estimates are strictly between the current thresholds. In that state each respective integral has the same inputs on every subsequent timer-only update. The prototype records the original next due time and period, then skips the Handler rearm.

On the next sensor delivery it advances the held sample to the last **nominal** timer deadline using integer phase arithmetic, then processes the event's unchanged timestamp. A mode switch or enabling diagnostic logging resumes the nominal next callback using the old cadence until the stock scheduler recomputes it. Disabling the sensor clears deferral. This leaves warm-up, threshold equality, the out-of-band transition path, and the existing zero-debounce fallback on the normal scheduling path when their conditions apply. With either debounce at zero and a strictly in-band raw reading, the corresponding deadline is already due and the prototype leaves scheduling to stock. The code adds no periodic work while deferral is active. [Pinned controller](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/services/core/java/com/android/server/display/AutomaticBrightnessController.java#L907)

`DisplayPowerController` passes the sensor timestamps to `BrightnessTracker`. The patch projects the timestamp in the returned copy to the last nominal timer cutoff while deferral is active. Reading the copy leaves internal history untouched. The raw ring dump can show an older retained timestamp, and the projection can differ from the last actual dispatch when the Handler is delayed. [Tracker call](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/services/core/java/com/android/server/display/DisplayPowerController.java#L2563)

## Host replay

The runner validates the pinned source hash and applies the patch in a temporary directory. It compiles the real method bodies for the ring buffer, filter, hysteresis, scheduling, brightness update, sensor enable/disable and mode switch. Sensor and brightness-mapping services, Handler and clock are deterministic host stubs. The replay uses illustrative 4/8-second active debounce, 8/16-second idle debounce, a 10-second long horizon and a 2-second short horizon.

| Scenario | Stock timer callbacks | Patch timer callbacks | Display updates in each |
|---|---:|---:|---:|
| 30 minutes with no new readings after the first sample, 700 ms warm-up | 450 | 4 | 1 |
| Noisy sequence of 2,000 readings | 3,092 | 3,084 | 960 |
| Zero lux on the threshold | 10 | 10 | 1 |
| Zero debounce followed by a brighter sample | 60 | 60 | 3 |

The test compares full brightness update and HBM ambient-lux histories on asserted traces, including mode changes, diagnostic logging, disable/re-enable, a delayed sample and an out-of-order sample. At equal nominal deadlines the harness processes the timer first. In a deliberately late Handler trace, the fast estimate was approximately 162.07 lux in stock and 134.12 lux in the prototype. See results.txt for the replay output. A real looper can dispatch later than its deadline, and always recomputes the next relative delay from the actual callback time. Suspend also causes the sensor's elapsed clock and Handler's uptime clock to diverge. The virtual recurrence assumes those offsets and dispatch order are stable. The measurements count looper callbacks, and provide no device CPU, suspend residency, display power or battery-life measurements. Framework integration tests, hardware sensors and the platform scheduler remain unverified.

## Apply and reproduce

Use the unmodified `AutomaticBrightnessController.java` from frameworks/base commit `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`. The host runner requires Python 3, Git and OpenJDK 21.

```sh
python3 run_host.py /path/to/frameworks/base/services/core/java/com/android/server/display/AutomaticBrightnessController.java
```

For a matching AOSP checkout, check the patch from the root of frameworks/base before applying it.

```sh
git apply --check /path/to/display/ambient-lux-timer-experiment.patch
git apply /path/to/display/ambient-lux-timer-experiment.patch
```
