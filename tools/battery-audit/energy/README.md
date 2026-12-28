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


## Counterbalanced phone study

Use `plan-field` for confirmatory comparisons against upstream and the previous fork on one phone. Each cycle includes all six build orders, so each build appears equally often in each position and each ordered pair occurs equally often in adjacent runs. Select the duration, workload, primary metric, seed and number of cycles before measuring. Run two complete cycles for the primary interval. A single cycle is useful for checking the protocol and estimating variability.

```sh
python3 idle_window.py plan-field manifest.json --target-seconds 1800 \
  --offered-jobs 12 --cycles 2 --seed 42 --workload-sha256 "$WORKLOAD_SHA256" \
  --primary-metric mAh_per_completed_job --latency-budget-ms 30000
```

Compute `WORKLOAD_SHA256` over the fixed workload configuration and input data. Save the original plan and record the tested source revisions, release settings, setup and capture options with it. Pilot the workload and meter on each build before choosing the duration. Use a fuel gauge with observable changes over a typical window for `mean_mA` or `mAh_per_completed_job`. Use an individual rail's exact key, such as `[S1]:MODEM/mean_mW`, when testing a specific component. Choose a wakeup or radio-activity metric if the hardware offers no usable energy measurement.

Follow each block's explicit `order`. Install the corresponding build and reboot before every run. The defaults require at least 20 minutes after boot and 15 minutes between recorded runs. During setup, apply the same configuration, let initial jobs finish, and unplug before settling. Match signal, location, app state, and ambient temperature within a block. Keep the radio routing and wireless ADB arrangement identical. Use the same capture options at both endpoints and across all arms. Take endpoints with `snapshot --field` on the same host with a stable clock.

```sh
python3 idle_window.py snapshot before 001-prior_fork-before.json --field
# The on-device driver runs and records the prearranged workload.
# Take the after snapshot at the planned endpoint using the same options.
python3 idle_window.py snapshot after 001-prior_fork-after.json --field
python3 idle_window.py study manifest.json > study-report.json
```

Use the exact filenames generated for each run. Pre-arm the on-device driver so it starts at the same offset after the before capture and finishes before the wakeup end guard. Leave the phone alone between endpoints. Retrieve the driver's local workload record after the after capture. Each record contains a fixed workload digest, elapsed time from boot in milliseconds (`SystemClock.elapsedRealtime()`), and the trace of offered work. For example, a single job record could look like this, with the digest and timestamps supplied by the driver.

```json
{
  "workload_sha256": "<64 lowercase hex digits>",
  "started_elapsed_ms": 2040000,
  "finished_elapsed_ms": 2110000,
  "jobs": [
    {
      "id": "upload-001",
      "offered_elapsed_ms": 2050000,
      "completed_elapsed_ms": 2060000,
      "work_units": 65536
    }
  ]
}
```

Use stable job IDs and the same verifiable unit of work across runs, such as confirmed payload bytes. Record zero work units and a null completion timestamp for an unsuccessful job. Use an empty list for zero offered jobs. For a non-job scenario such as GNSS or an alarm train, retain a separate driver log confirming equivalent work. The comparison checks work by job ID and offer timing and reports completion latency, including any jobs exceeding the planned budget. Keep and investigate failures that prevent matching. A completed-only battery comparison cannot describe a build that dropped work.

The validation also checks run order using capture timestamps, distinct boots, endpoint speed, clock agreement, workload containment, comparable charge and temperature, and temperature drift. These checks use endpoint observations. Record any external disturbance, signal change, or thermal excursion you saw. Charging behavior, meter update lag, and measurement noise can differ across devices, and a counter with an unchanged reading cannot resolve consumption. Field reports omit such energy metrics from the affected runs and require the primary metric in every run.

The primary report uses one candidate-minus-baseline difference per matched block and gives exact sign intervals for the median. At 97.5% coverage per baseline the pair has at least 95% joint coverage under independent, comparable blocks with a common median paired effect. With six blocks no finite two-sided interval meets that coverage, so both intervals are null. The reported interval covers repeatability across blocks. It cannot remove bias from the chosen phone, traffic conditions, endpoint instrumentation or meter resolution. Auxiliary metrics retain descriptive medians and ranges.

## Benchmark screen-off JobScheduler changes

Use the same unplugged phone with three images built from upstream, the prior fork, and the candidate containing both JobScheduler fixes. Use images with distinct build properties, and record the exact source revisions and build settings for your results. Use wireless ADB, disable Always-on Display or keep its setting identical, and let the phone settle after each install. Match the location, signal conditions, apps, radio settings, starting battery level and temperature. Alternate the order of the builds across at least three blocks. Each block contains one run of each build for the same scenario.

Use a workload driver that can schedule the same work locally, verify successes, and record offered jobs, successful jobs, and relevant timing. Check the installed scheduler flags and thresholds before the window with `battery_baseline.py`. Keep the display off and leave the phone alone throughout each recording. The scripts read existing state twice over ADB and leave no polling or trace running.

- **Charging-blocked periodic jobs.** Schedule the same periodic jobs requiring charging in each run and leave the phone unplugged for enough periods to exercise the old deadline behavior. Begin before the first relevant deadline and record zero successful completions on each build. Run a one-off control separately.
- **Cellular burst with a delayed eligibility timer.** Use metered-permitted one-off jobs, enable per-network connectivity batching, and keep batches below the count-based release threshold before the burst. Arrange for a job's minimum latency to elapse while its nonwakeup timer can be delayed during suspend, then trigger a fresh activity burst on the same active cellular network. Log offered jobs, exact alarm or burst timing from the driver, actual completion times, and successful execution count to distinguish same-wake dispatch from delayed execution. Finish the same work by the end of each window. Verify that cellular is the system default network and carries the workload during the burst. One possible management setup is an isolated Wi-Fi LAN for ADB while validated cellular remains the system default. Verify that routing arrangement on each build before interpreting the result.

Run two separate three-way cellular studies. In the first, use upstream, the prior fork, and the candidate with its experimental activation path at the default setting. For the second, use fresh windows for all three arms and opt in on the same candidate build using the [internal activation experiment configuration](../activation/README.md). Record the gate state with each study and keep the per-network batching flag, thresholds, workload, and radio setup matched across them. Apply and verify any configuration changes before taking the first snapshot. Test both the delayed-callback case and a case where the ordinary callback already overlaps a warm radio period. The host model shows that earlier dispatch can save radio time in the former case and add radio-active time in the latter. Measure both on the device.

Use Python 3.10 or later and Platform Tools. This example takes a 30-minute window on a POSIX host. Adjust the duration for the scenario and keep it below the reported wakeup retention, normally one day. Start with 30–60 minutes for the cellular case and extend when charge deltas are noisy. Put `-s DEVICE` before `snapshot` when selecting an authorized ADB transport.

```sh
umask 077
python3 idle_window.py snapshot before run-before.json &&
  sleep 1800 &&
  python3 idle_window.py snapshot after run-after.json
python3 idle_window.py compare run-before.json run-after.json --completed 12 > run-report.json
```

Use the same rail mode at both endpoints and across every build. Where the live Power Stats HAL meter is unavailable, pass `--no-rails` to both snapshot commands. The other reads still run. Keep snapshots local because they contain device and boot digests and boot-relative event times. The report contains aggregate metrics, rail labels and endpoint temperature and level. Raw dumps, package names, UIDs and IRQ details are excluded.

### Match three builds and report paired differences

Use one manifest per workload and repeat the block for each matched set. Paths are relative to the manifest. `offered_jobs` is the fixed work offered per window, and `completed_jobs` is the successful count from the workload driver. Use `0` in all arms for deliberately blocked work. Start phase, work unit and completion criterion must be the same across all arms.

```json
{
  "target_seconds": 1800,
  "offered_jobs": 12,
  "blocks": [
    {
      "upstream": {"before": "upstream-1-before.json", "after": "upstream-1-after.json", "completed_jobs": 12},
      "prior_fork": {"before": "prior-1-before.json", "after": "prior-1-after.json", "completed_jobs": 12},
      "candidate": {"before": "candidate-1-before.json", "after": "candidate-1-after.json", "completed_jobs": 12}
    }
  ]
}
```

```sh
python3 idle_window.py study manifest.json > study-report.json
```

The study verifies one phone, distinct and stable builds, no reused or overlapping intervals from a boot, matching sources and completions, and window duration within 2% or 2 seconds of the target, whichever is larger. Within each block, starting levels must be within five percentage points and starting temperatures within 2 °C. It reports per-build medians and ranges and calculates candidate-minus-control differences within each block against both upstream and the prior fork. Treat differences comparable to run-to-run spread as inconclusive. A study of the combined candidate tests its net effect. Use the separate scenarios to exercise each path, and include individual-fix builds in separate runs if causal isolation is needed.

### Read the measurements

- `timers` reports screen-off elapsed, awake and suspended seconds. The suspended interval is the difference between screen-off realtime and uptime. BatteryStats real and on-battery elapsed times must agree and screen-off time must cover the interval, within 2 ms of counter rounding. Mobile-radio-active time and the aggregate partial-wakelock timer are reported when their BatteryStats fields are present. Overlapping wakelock holds can contribute to the aggregate timer. Use an available modem rail to measure energy. [BatteryStats counters](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/core/java/android/os/BatteryStats.java)
- `wakeups` counts each retained and supported CPU wakeup once. `responsible` counts events attributed to an IRQ-mapped subsystem, and `matched_activity` counts those with at least one matching activity for that subsystem. An event can contribute to several subsystems. These counters omit aborts, unsupported or unmapped reasons, and wakeups outside the guarded interval. They also omit any unexposed wakeups lost below the Android framework. The end guard allows matching activity to be recorded and reduces contamination from the after ADB connection. ADB can still disturb the idle state. [Framework attribution](../../../services/core/java/com/android/server/power/stats/wakeups/CpuWakeupStats.java)
- `charge` reports endpoint fuel-gauge change in mAh and mean current in mA. Battery voltage varies, so the report keeps charge in mAh. Zero can indicate gauge resolution or a stale reading, and an increasing gauge reading invalidates the run. Hardware `rails` report each exposed channel independently in mJ and mean mW, with separate timing bounds. The earlier rail timing and channel coverage limitations also apply here.
- Compare mode accepts a successful completion count for per-job charge, rail and supported wakeup ratios. A zero completion count yields time-normalized metrics only. Entries for the wakeup, gauge and rail sources show their own intervals. Keep the workload away from the capture brackets to give each source the same work.

### Wi-Fi and modem activity

On Android 17 QPR2, `idle_window.py` reads global Wi-Fi and modem controller activity, mobile radio timer starts, and traffic counters from the existing BatteryStats capture when its checkin schema is version 36. [BatteryStats checkin format](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/os/BatteryStats.java)

`radio_and_traffic.counts` includes `mobile_radio_active_count`, the change in Android's on-battery mobile-radio-active timer count, and separate cellular and Wi-Fi RX and TX bytes and packets. The timer counts activity as Android observes and accounts for it. Physical modem state transitions such as RRC promotions require modem telemetry. CPU wakeup attribution and kernel suspend counters come from separate measurements. The traffic counters include system and app traffic across the device, so even per-job ratios include background traffic. Compare these alongside completed work to help distinguish reduced activity from reduced traffic. [BatteryStatsImpl](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/services/core/java/com/android/server/power/stats/BatteryStatsImpl.java)

`radio_and_traffic` reports deltas per hour and, when the completion count is positive, per completed job. A missing endpoint gives a `null` delta for that counter. A decrease invalidates the window. Study summaries include a radio or traffic metric when all runs have both endpoints. Earlier snapshots without these fields remain usable.

`controller_activity.wifi` and `controller_activity.cellular` report the following deltas when available.

| Field | How to interpret the interval delta |
| --- | --- |
| `rx_ms`, `tx_ms` | Controller receive time and total transmit time. `tx_level_ms` breaks transmit time down by reported power level. |
| `idle_ms` | Controller-reported idle time. This cannot establish processor wake time, beacon counts or Wi-Fi sleep residency. |
| `controller_charge_mAh` | Charge attributed to the controller. AOSP uses controller reporting for Wi-Fi and a power-profile model for the modem. Vendor implementations may differ. |
| `monitored_rail_charge_mAh` | BatteryStats' separate rail charge estimate. Keep this separate from controller charge, fuel-gauge drain and the direct rail energy deltas. |

Missing rows and charge channels with two zero readings provide no charge estimate. A changing transmit-level count or decreasing counter invalidates the comparison. Paired summaries include an optional metric only when all runs support it. Earlier snapshots remain usable. Controller samples can lag the capture, so use repeated matched windows and report the spread. Check actual suspend cycles, Wi-Fi and cellular wakeup attribution, mobile radio active time and available rail energy alongside these counters. For replay fixtures and controls see the [radio study](../radio-study.md).

### Count kernel suspend cycles and selected alarm deliveries

For separate per-tag deltas covering audio, notification timeouts, widgets, the ambient display and five Doze alarms, use the [framework alarm diagnostic](frameworkalarms/README.md). See the [packet overlap replay](frameworkmix/README.md) for sensitivity to unrelated activity.

Add `--wake-details` at both endpoints and in every arm of a study. For example, use these commands for a window on a build without a readable rail meter.

```sh
python3 idle_window.py snapshot before before-details.json --no-rails --wake-details
# Run the same measured screen-off workload here on each build.
python3 idle_window.py snapshot after after-details.json --no-rails --wake-details
python3 idle_window.py compare before-details.json after-details.json > report-details.json
```

`wake_details.kernel_suspends` reports kernel suspend successes and failures, with count deltas and rates per hour. Each source has its own elapsed-time bracket. `wake_details.alarm_deliveries` reports total deliveries and the wakeup-class subset for the system's `JS idleness` and `GnssLocationProvider` alarm tags. The GNSS tag includes navigation alarms as well as batching alarms. A wakeup-class alarm can run while the device is already awake or be delivered alongside other alarms. Kernel suspend counts, framework alarm deliveries, BatteryStats wakeup attribution, fuel-gauge charge and rail energy describe different observations. [Kernel suspend stats format](https://android.googlesource.com/platform/system/hardware/interfaces/+/refs/heads/main/suspend/1.0/default/SuspendControlService.cpp#292) · [Framework Alarm Stats](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/apex/jobscheduler/service/java/com/android/server/alarm/AlarmManagerService.java#L3298)

The alarm parser reads the full Alarm Stats section and stores only the selected counters. The study includes both count and rate summaries and paired differences. Captures reject incomplete or unrecognized dumps, detectable counter decreases and differing sets of enabled sources. The two extra service dumps can affect idle state. Keep the workload away from the capture brackets and use the same capture options for each run.

### Compare the three wakeup changes

Use the [three source revisions and host results](../README.md#screen-off-wakeups) for the comparison. Build all three images for one test device with otherwise identical settings. Use a separate study for each workload. Record the source revision, software configuration and test conditions alongside each manifest. Keep raw dumps local.

| Workload | Test setup | Checks before interpreting energy |
| --- | --- | --- |
| GNSS batching | Use an authorized location test client with a fixed fix interval. Start with a batch shorter than the device buffer. Increase the permitted delay so that a full buffer fits. Keep the receiver active and verify the merged request reaches the GNSS provider. | Verify the receiver supports batching and accepts reconfiguration. Record fix timestamps, batch sizes and callback times. Compare equal numbers of fixes and confirm delays stay within the requested limits. Include steady short-batch and hardware-only controls. |
| Last alarm cancellation | On a dedicated test image, arm and cancel the final pending wakeup before its deadline. Repeat with a separate non-wakeup alarm and with a surviving wakeup. | Confirm the wakeup slot was actually the last one, including scheduled user starts. The cancelled alarm should have zero deliveries on all builds. Check kernel suspend cycles and alarm-attributed CPU wakeups around its former expiry. |
| JobScheduler idleness | Exercise repeated screen-off intervals longer than the inactivity threshold and its full alarm window. Keep flexibility disabled and check for existing idle or restricted jobs. Repeat with an idle job and with flexibility enabled as separate controls. | Verify job eligibility and completion times, including a job added inside the window. Check wakeup-class and total `JS idleness` deliveries separately. An idle transition can be observed on a later activity without an alarm delivery. |

Use `--wake-details` on every endpoint. Omit `--no-rails` for energy measurements where the device exposes its live meters. Compare the same rail and the same completed work across arms. For a workload with no submitted jobs use zero for both job fields and compare per-hour rates. Retain the location or alarm workload log separately so that the job counts are never used as a substitute for work verification.

The [host sensitivity calculation](wake_cost.py) runs the three source replays and requires a cost per isolated resume. [Example output](wake-cost-example.md) uses 1 mJ as a unit scale. This input is arbitrary. Derive a device-specific cost in separate matched runs with and without a known isolated resume before using the calculation to interpret a meter reading. The calculation excludes the cost of any change to CPU work, peripheral activity or the time the device stays awake after a resume.

### Confirm suspend and resume in a separate Perfetto run

Run this optional diagnostic with the same phone setup to correlate the timing of suspends and resumes with the workload. The trace contains only the requested suspend tracepoint and Perfetto metadata. Keep it local. Trace collection and the open ADB connection can change idle behavior, so collect battery and wakeup figures in separate untraced windows. [Perfetto command line](https://perfetto.dev/docs/reference/perfetto-cli) · [Android suspend analysis](https://perfetto.dev/docs/analysis/stdlib-docs#android-suspend)

```sh
adb shell -T perfetto --txt -c - -o - > suspend.perfetto-trace <<'EOF'
buffers { size_kb: 2048 fill_policy: RING_BUFFER }
duration_ms: 1800000
data_sources {
  config {
    name: "linux.ftrace"
    ftrace_config { ftrace_events: "power/suspend_resume" }
  }
}
EOF
```

Open the trace with `trace_processor_shell suspend.perfetto-trace` and run these queries. Confirm a suspend track is present and check for ftrace loss, data loss, or parsing errors in `stats` before interpreting the totals. Inspect the suspend slices through both edges of the trace and treat partial edge intervals as incomplete.

```sql
SELECT name, value FROM stats WHERE severity IN ('error', 'data_loss') AND value != 0;
INCLUDE PERFETTO MODULE android.suspend;
SELECT power_state, count(*) AS intervals, sum(dur) / 1e9 AS seconds
FROM android_suspend_state
WHERE dur > 0
GROUP BY power_state;
```

The paired capture and study commands have been checked with synthetic Android dumps. Phone measurements are pending.
