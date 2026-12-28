# Exact radio replay at every integer offset

Run from the workspace containing the checkouts and normalized traces. The
runner uses the [shared event schema and radio model](README.md).

```sh
python3 -B framework/tools/battery-audit/requestradio/all_offsets.py \
  --events path/to/events.csv \
  --cell-dir t15 --wifi-dir twifi --later-dir work-op/later \
  --out batch-eval/results/radio
```

Capture directories are optional. Each eligible transport also gets one
isolated placement at offset 0. Prefixes `cell_` and `cell-` select cellular,
and `wifi_`, `wifi-`, and `dhcp` select Wi-Fi, irrespective of case. Other
scenario names select both transports. Use repeatable `--scenario NAME` to
select individual workloads.

Each observed capture uses the same inclusive offset range across arms and
tail choices. The range starts at the maximum modeled residence for that
transport and ends at the window length minus the full workload extent and
that same margin. Both the injected events and their tails fit inside the
window. The runner sums interval overlap and touching exactly with integer
arithmetic. Model energy uses the shared active power and activation cost
for the selected transport.

All three arms need equal total network bytes by default. The checked bytes
are the input ledger totals. Existing scenarios with different required work
can be marked with `--recovery BASELINE:SCENARIO` for one pair or
`--recovery SCENARIO` for both. Recovery rows report wall time and activations
with blank energy and break-even fields. `--skip-unmatched` omits unequal
pairs from the comparison CSVs and records them in `work.csv`.

Use repeatable `--equivalent-outcome BASELINE:SCENARIO` for a pair whose
useful work has been independently verified as equivalent despite different
network byte totals. Use `--equivalent-outcome SCENARIO` to select both
baselines. These pairs retain their byte counts, carry the `equivalent_outcome`
status in the CSVs, and include modeled energy and break-even results.
Explicit equivalence takes precedence over `--skip-unmatched`. A pair can
have only one of the recovery and equivalence designations.

- `work.csv` records network events, network bytes, alarm expiries and pair status.
- `by-trace.csv` records phase bounds and exact sums, with means per phase. Deltas
  are candidate minus baseline. Wall is in milliseconds and energy sums are
  in microjoules. Energy means are in millijoules.
- `by-group.csv` pools the sums and divides by the number of phases. It counts
  capture means that decrease, tie or increase for each metric and names the
  capture with the largest signed mean delta. The counts and worst trace
  rankings use exact sums before rounding. Ties in worst capture names end up
  in alphabetical order.
- `break_even_mj_per_activation` gives the activation cost at which the modeled
  energy delta is zero when wall time falls and activations rise.

Run the scalar-oracle and CSV tests with:

```sh
python3 -B -m unittest discover -s framework/tools/battery-audit/requestradio
```

From the prior capture workspace, set `ALL_OFFSETS_ARCHIVE_ROOT="$PWD"` on
that command. The archive test checks the later trace hashes, all 912 prior
capture comparisons, and the earlier exhaustive 2 ms IKE check over
5,759,992 phases. It explicitly tags the older fork comparisons as recovery
because their byte totals differ and reconstructs the archived energy
arithmetic within the test.
