# Mixed screen-off wake replay

A two-hour synthetic session combines one 612-second screen-off location recording, one JobScheduler idleness opportunity, and one canceled last wakeup alarm. The script uses the existing source replays for [GNSS](../../gnssbatch/README.md), [JobScheduler idleness](../../idledemand/README.md) and [AlarmManager disarm](../../disarm/README.md). It verifies equal GNSS starts and stops with 122 delivered fixes per arm, matched alarm rounds and non-wakeup expiry counts, and matched idleness trial counts. GNSS uses the short source fixture's initial flush, 30-second software alarms and 300-second FIFO fill times. The modeled idleness alarm uses the source replay's 10-minute threshold plus its one-minute no-demand window. The alarm cancellation occurs once per qualifying session.

The common awake intervals represent screen-off setup, location start and stop, and a few unrelated background tasks. The cancel-last opportunity occurs after GNSS has stopped and the idleness timer has completed. The model assumes no other wakeup alarms are armed when the last alarm is canceled and no new wakeup alarm is armed before its stale deadline. An independent incoming packet starts a common awake interval 500 ms after that deadline. An event adds one second of awake residence by default. The shared interval model unions that residence with common activity and with every other event in the arm. A group of overlapping or adjacent intervals has one resume unless the session starts awake. Attribution averages each component's marginal change over all orders of applying the candidate changes. Fractional allocations distribute overlap and add up to the joint change.

## Results

These aggregate results use one-second residence. Upstream and prior fork had identical outcomes for these inputs.

| Session | Upstream and prior resumes each | Candidate resumes | Upstream and prior awake seconds each | Candidate awake seconds |
| --- | ---: | ---: | ---: | ---: |
| Mixed | 26 | 8 | 37.5 | 19 |
| Mixed with alarm deadline shifted away from packet activity | 27 | 8 | 38 | 19 |
| Five-minute screen-off interval | 0 | 0 | 3 | 3 |
| Already idle, no GNSS session or canceled alarm | 2 | 2 | 8 | 8 |
| Explicit idle job demand | 3 | 3 | 9 | 9 |
| Mixed with always-awake host | 0 | 0 | 7200 | 7200 |

In the mixed session the 18 modeled resumes saved versus each baseline allocate 17.5 to GNSS and 0.5 to idleness. The stale alarm overlaps the packet's awake interval, so disarming it saves 0.5 modeled awake seconds and zero resumes. Moving only its expiry 15.5 seconds later gives it one resume and one awake second of the joint savings. The opportunities and their timing are scenario assumptions.

At 250 ms residence, the mixed profile saves 19 modeled resumes and 4.75 awake seconds. At two seconds, it saves 18 resumes and 36.5 awake seconds. All four controls retain zero deltas at both settings.

## Reproduce

Run from the candidate checkout with the shared `apf/wifimix/awake.py` model, Python 3.10 or later, a Java compiler, and a C++ compiler.

```sh
python3 tools/battery-audit/energy/wakemix/replay.py --sources /path/upstream /path/prior /path/candidate
python3 tools/battery-audit/energy/wakemix/replay.py --smoke-log /path/broad-legacy.log
python3 -m unittest discover -s tools/battery-audit/energy/wakemix
```

Use `--residence-ms` to vary the model. Optional `--mj-per-resume` and `--extra-awake-mw` add an assumed transition and active-residence cost. The timer expiries and reported batches are host replay observations. Awake windows, residence, and any energy cost are model inputs. The replay excludes GNSS chipset power, location fix energy, vendor HAL differences, and actual system suspend and battery behavior.
