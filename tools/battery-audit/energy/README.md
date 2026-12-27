# Pixel battery measurements

## Start with the baseline

With Python 3.10 or later and Android SDK Platform Tools on your PATH, connect the phone via authorized ADB. The baseline works over USB or Wi-Fi, including while charging. It reads Android's existing statistics from the latest since-charge accounting period without resetting them.

```text
python battery_baseline.py
```

Use `python3` on macOS/Linux if needed, or `py -3` on Windows. If several devices are attached, select yours with `-s DEVICE`. The report gives durations in milliseconds, including screen-off uptime (awake time while the screen was off). It includes whole-device charge used in mAh when BatteryStats supplies those counters. Compare screen-on with screen-off charge and duration to see which state contributed more to drain during that period. Screen-doze charge is included in screen-off charge, so use it to break down screen-off drain and avoid adding the overlapping totals. Missing battery fields are omitted. The script keeps raw device output in memory and prints only selected metrics and settings. [BatteryStats output](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/os/BatteryStats.java)

### Read the scheduler settings

The report shows the current per-network batching flag, parsed transport thresholds and maximum batching delay in milliseconds when they are available from `dumpsys jobscheduler`. Missing or unrecognized values are `null`. Configured transport keys are Android enum values, where `0` is cellular. `cellular_only_batch_threshold_if_enabled` is the number of eligible batched jobs needed for the scheduler's count-based release on a cellular-only network when the flag is enabled. It is 1 when the readable map is empty, omits cellular, or sets cellular to 0. Other release conditions and networks with multiple transports can behave differently. These are current values and cannot establish how jobs ran during the since-charge period. [Settings dump](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java#L1359) · [Threshold selection](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java#L4114)

The read-only DeviceConfig query reports the threshold property's state as `absent` when it returns `null`, `present` for a recognized list or an explicit empty string, and `unknown` when the read fails or the output is unrecognized. A readable empty scheduler map plus an absent property distinguishes the observed state from an explicitly empty property. The query prints no raw property contents and cannot establish when the scheduler last refreshed. [Configuration refresh](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java#L1157)

## Measure hardware rails during a workload

Take two read-only snapshots of the Pixel Power Stats HAL and compare how much energy each exposed hardware rail used during the window. Use this to check whether a repeatable workload is associated with extra energy on a display, modem, Wi-Fi or SoC rail where your build exposes one.

## Run a window

Use an authorized ADB connection. If you already have wireless debugging paired, use it with the phone off the charger and USB cable. Google documents the setup under [Connect to a device over Wi-Fi](https://developer.android.com/tools/adb#connect-to-a-device-over-wi-fi).

Run the first command, perform the workload, then run the other two commands. Use `python3` on macOS/Linux if needed, or `py -3` on Windows.

```text
python rail_window.py snapshot before.json
python rail_window.py snapshot after.json
python rail_window.py compare before.json after.json > run.csv
```

If more than one device is connected, use `adb devices` locally and put `-s DEVICE` before `snapshot` on both commands. Use new filenames for each run. The JSON files contain cumulative rail counters, uptime, and a hash of the boot ID for matching captures. The CSV contains rail labels, deltas and interval timing. Share only the CSV. The HAL dump stays in process memory, including its separate consumer and UID sections.

## Compare like with like

- Use the same phone, boot, location, network, brightness, workload duration and wireless ADB setup. Keep the phone unplugged and at a similar temperature and battery level. If the measurement involves cellular data, confirm the test workload actually uses cellular while ADB is available on Wi-Fi. The method cannot measure normal cellular-only operation without a Wi-Fi association.
- Start with a short repeatable screen-on workload lasting 5–10 minutes or a longer screen-off window of at least 30 minutes. For screen-off runs, take both readings with the display off when the transport permits it.
- Compare the same rail across runs using `mean_mW`. Try three alternating baseline and comparison runs and report the median and spread. Treat a difference smaller than the baseline run-to-run spread as inconclusive. Report the workload and rough network conditions with the CSV.

## Interpret the output

`delta_mJ` is the difference between cumulative milliwatt-second readings, where 1 mWs = 1 mJ. `mean_mW` divides that difference by the estimated interval in seconds. The script brackets each HAL call using the device's boot-time clock, which includes suspend, and estimates the interval between the two midpoints. `timing_plus_minus_s` bounds this bracketing and clock rounding. The text dump lacks per-rail sample timestamps, so meter refresh lag is outside that bound.

Rail coverage and availability depend on the build and hardware. A single rail can cover several components, and rails can overlap in scope. Use individual rail changes to help localize a regression. Summing rows cannot establish whole-phone drain or battery-life gains. Small deltas can fall below the text dump's rounding or floating-point resolution, and a zero can also reflect a stale counter. Dumpsys and wireless ADB can perturb very short or deep-idle runs. Longer, matched windows reduce endpoint effects. This script makes two on-demand reads, with no trace running in between.

If the live HAL is unavailable, inaccessible, or returns an unexpected format, the script exits with an error. It also rejects mismatched boots, changed channel sets and decreasing counters. As a separate diagnostic, Perfetto can sample rails using `android.power` and `collect_power_rails` on supported devices. Its own polling can perturb idle measurements. [Perfetto power data sources](https://perfetto.dev/docs/data-sources/battery-counters#odpm)

## Source and verification

- The Android 17 AIDL specifies measured energy since boot per available channel. The public Pixel HAL reads its meter on demand and formats cumulative energy in `mWs`. [Android 17 interface](https://android.googlesource.com/platform/hardware/interfaces/+/android17-release/power/stats/aidl/android/hardware/power/stats/IPowerStats.aidl#104) · [Public Pixel HAL implementation](https://android.googlesource.com/platform/hardware/google/pixel/+/refs/heads/main/powerstats/PowerStatsAidl.cpp#227)
- The framework `dumpsys powerstats` provides inventories and logger statistics. Its `--proto meter` path exports logged samples, so the script requests the Pixel HAL directly for each endpoint. [Framework binder dump](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/services/core/java/com/android/server/powerstats/PowerStatsService.java) · [PowerStatsLogger](https://android.googlesource.com/platform/frameworks/base/+/17a9444321c934e85fb1db985ed2d442cb5999b7/services/core/java/com/android/server/powerstats/PowerStatsLogger.java)
- Run `python -B -m unittest -v` with the test files beside the scripts. The tests use synthetic dumps shaped like the public implementations and exercise both report commands. Hardware access and exact label formatting on a retail Pixel 9 Pro XL build are unverified.
