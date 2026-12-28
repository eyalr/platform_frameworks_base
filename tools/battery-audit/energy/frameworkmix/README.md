# Audio alarm wake sensitivity

The framework replay's `legacy_disabled_10_clips_120s` scenario delivers 10 wakeup alarms in
upstream and the fork baseline. The candidate makes the same 10 stream queries when the host
is already awake, with zero wakeup-type deliveries. This model uses that alarm stream to
estimate how overlapping activity changes the marginal host residency and resumes.

Run from this directory with Python 3.10 or newer.

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest -v
PYTHONDONTWRITEBYTECODE=1 python3 replay.py /path/to/t15 /path/to/twifi > summary.csv
```

The inputs are 10 idle and 10 mixed cellular captures of 900 s each, plus 21 Wi-Fi application
captures of 600 s each. The runner reads the local normalized packet timestamps and
`../../audioalarms/results.tsv`. For each capture it pairs 120 phases one second apart across
the alarm policies. Each phase starts up to ten one-second playback clips at 120 s intervals.
An alarm opportunity falls 60 s after its clip starts. Clips and alarms outside the capture
are omitted. Coincident packet timestamps share one interval.

Packets and delivered alarms contribute an interval of 250, 1000 or 2000 ms, clipped to the
capture. Playback intervals are common to every policy. Joined interval length gives awake
time; starts after a modeled gap count as resumes, with common activity at the start of the
capture treated as already awake. Upstream and baseline deliver every alarm at the deadline.

| Candidate policy | Modeled callback behavior |
|---|---|
| `removed` | Complete-removal counterfactual, with no callback |
| `due_while_awake` | Callback runs at the deadline if the common background is awake |
| `next_awake` | Callback runs at the deadline or at the next common awake interval before the next clip replaces it |

The CSV reports upstream/baseline minus candidate for awake time and resumes. Counts cover
all capture-phase pairs and the means are per pair. The last column measures additional
candidate wait/residency attributed to retained callbacks over common activity. Callback
counts separately expose work that may still execute even when its interval is fully covered.

With a 1 s residence and `next_awake`, the mean modeled awake-time reduction per capture-phase
pair is 4558 ms in cellular idle, 2710 ms in cellular mixed, and 1507 ms in Wi-Fi. The respective
resume reductions are 4.21, 2.19 and 1.32. The policy still delivers 6976 of 8400, 8381 of 8400,
and 11206 of 11340 callbacks across those three sets. On the fully awake control all callbacks
remain and residency and resumes are unchanged. The quiet control saves five modeled resumes.
In the single-alarm bridge control a later packet resumes the host after a gap that the legacy
alarm would have covered. The candidate saves 500 ms but adds one modeled resume at 1 s
residence, even though the deferred callback still runs. One Wi-Fi capture-phase pair also
adds a modeled resume under `next_awake` at 250 ms residence.

Let `A` be awake milliseconds saved, `R` resumes saved, and `C` callbacks avoided. Conditional
energy savings in mJ are `A × P / 1000 + R × E_resume + C × E_callback`, where `P` is the
incremental awake power in mW, `E_resume` is the incremental energy per transition in mJ, and
`E_callback` is callback energy in mJ beyond the time already represented by `P`. In the
1 s bridge example with one retained callback, the break-even is `E_resume = 0.5 s × P`.
The model assigns neither power nor transition cost.

## Timing sensitivity

The single Wi-Fi `next_awake` case with an extra resume occurs in `twitch-01.csv` at
phase 54,000 ms with a 250 ms residence. The second deadline is 234,000 ms. The
common awake interval ends at exactly 234,000 ms and the next interval begins at
234,013 ms. The baseline alarm bridges all 13 ms. The candidate delivers the
callback at the next interval, retaining all five callbacks in that phase.

| Deadline at the gap | Candidate delivery | Awake ms saved | Resumes saved |
|---|---:|---:|---:|
| 233,999 ms | 233,999 ms | 0 | 0 |
| 234,000 ms with the original half-open eligibility | 234,013 ms | 13 | −1 |
| 234,000 ms with inclusive endpoint eligibility | 234,000 ms | 0 | 0 |
| 234,001 ms | 234,013 ms | 12 | 0 |

`test_wifi_boundary_sensitivity` reproduces these timings. The original model lets
touching intervals form one continuous episode and considers the host asleep at the
end of a common interval for callback eligibility. The 13 ms result stays in the
summary. It depends on that exact alignment and the break-even is
`E_resume = 0.013 s × P` because the callback count is unchanged.

The main model gives playback restart priority when a pending callback could run
exactly at the next clip start. A dispatch-first sensitivity retains 1194 more
cellular-idle and 112 more Wi-Fi callbacks at 1 s residence, with no additional
awake time because playback already covers the assumed residence. At 2 s it
retains 1176 and 110 more callbacks and adds an average of about 959 ms and 43 ms
of modeled residence per capture-phase pair, respectively. Cellular mixed is
unchanged. These calculations vary dispatch ordering at the clip boundary without
assuming which callback Android runs first.

Packet timings act only as a proxy for unrelated host activity. They do not identify CPU
delivery, device suspend, AlarmManager dispatch, CPU power, or changes in radio behavior.
The reported effects are modeled under the specified timing and residence assumptions.
