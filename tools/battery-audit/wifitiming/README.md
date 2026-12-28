# Wi-Fi capture timing import

The [WiFi-Dataset-SU-Airties](https://github.com/receptemelli/WiFi-Dataset-SU-Airties)
README describes seven applications with 30 captures each and an active interval from
seconds 60 to 660. The source paper has DOI
[10.1016/j.adhoc.2021.102608](https://doi.org/10.1016/j.adhoc.2021.102608).

Use a checkout at `7580395d498462fded4c868b5bcce2237f0ce725` with the Git LFS objects
materialized for captures 1, 11, and 21 of each application. The importer checks the
checkout revision and compares each file's byte count and SHA-256 to its pinned Git LFS
pointer before publishing the normalized outputs. Run from the framework checkout
with Python 3.11 or newer and Git LFS. Set `out` to a directory outside the checkout.

```bash
mkdir -p "${out:?set out to the output directory}"
GIT_LFS_SKIP_SMUDGE=1 git clone --no-checkout \
  https://github.com/receptemelli/WiFi-Dataset-SU-Airties.git "$out/wifi-field"
GIT_LFS_SKIP_SMUDGE=1 git -C "$out/wifi-field" checkout --detach 7580395d498462fded4c868b5bcce2237f0ce725
git -C "$out/wifi-field" lfs pull --include='*/*_1.csv,*/*_11.csv,*/*_21.csv'
python3 -B tools/battery-audit/wifitiming/import_traces.py \
  "$out/wifi-field" "$out/traceswifi" "$out/traceswifi.json"
python3 -B -m unittest discover -s tools/battery-audit/wifitiming
```

Each normalized CSV contains `elapsed_ms,duration_ms,window_ms`. The importer reads
only `Time`, keeps `60 <= Time < 660`, subtracts 60 seconds, and floors to integer
milliseconds. It sorts the timestamps and retains all tied rows. The duration
is zero because each row is a frame arrival observation. The window is the nominal
600,000 ms for all traces. No frame arrivals are interpolated or padded.

The separate manifest records observed frame counts and time bounds, timestamps
that go backwards in the input, ties after normalization, interior gaps over one
second, and maximum interior gap. A trace with no frame at or after 660 seconds
is listed explicitly and contributes only its observed in-window timestamps.
A gap or missing boundary observation does not establish when a capture ended.

These are downlink Wi-Fi QoS data arrivals at the MAC layer. They provide a
background arrival timeline for replay. The captures do not establish smartphone
traffic, sync-adapter activity, radio awake times, or energy consumption. Keep the
raw captures outside the Android repository.
