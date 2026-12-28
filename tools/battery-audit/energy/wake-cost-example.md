# Host wakeup sensitivity example

This example uses a unit input of 1 mJ per isolated resume. It contains no device measurements. Reproduction instructions and baseline revisions appear in the [host comparison](../README.md#screen-off-wakeups).

Input cost per isolated incremental resume = 1 mJ
An isolated signal is modeled as one resume. With full overlap, incremental resume energy and all deltas are 0 mJ. Counts are timer expiries or modeled wake signals. Physical resumes and rail energy are outside these replays.

| Scenario | Exposure | Arm | Count | Detail | Isolated mJ | Candidate delta vs upstream, mJ | Candidate delta vs prior, mJ |
| --- | --- | --- | ---: | --- | ---: | ---: | ---: |
| GNSS steady interval | 3600 seconds | upstream | 120 | 120 software + 0 FIFO | 120 |  |  |
| GNSS steady interval | 3600 seconds | prior | 120 | 120 software + 0 FIFO | 120 |  |  |
| GNSS steady interval | 3600 seconds | candidate | 12 | 0 software + 12 FIFO | 12 | -108 | -108 |
| Alarm cancel-last | 20 rounds | upstream | 20 | 0 non-wakeup expiries | 20 |  |  |
| Alarm cancel-last | 20 rounds | prior | 20 | 0 non-wakeup expiries | 20 |  |  |
| Alarm cancel-last | 20 rounds | candidate | 0 | 0 non-wakeup expiries | 0 | -20 | -20 |
| Alarm cancel-last-keep-nonwakeup | 20 rounds | upstream | 20 | 20 non-wakeup expiries | 20 |  |  |
| Alarm cancel-last-keep-nonwakeup | 20 rounds | prior | 20 | 20 non-wakeup expiries | 20 |  |  |
| Alarm cancel-last-keep-nonwakeup | 20 rounds | candidate | 0 | 20 non-wakeup expiries | 0 | -20 | -20 |
| JS idleness no-demand | 100 screen-off intervals | upstream | 100 | JS idleness deliveries | 100 |  |  |
| JS idleness no-demand | 100 screen-off intervals | prior | 100 | JS idleness deliveries | 100 |  |  |
| JS idleness no-demand | 100 screen-off intervals | candidate | 0 | JS idleness deliveries | 0 | -100 | -100 |
| JS idleness explicit-demand | 100 screen-off intervals | upstream | 100 | JS idleness deliveries | 100 |  |  |
| JS idleness explicit-demand | 100 screen-off intervals | prior | 100 | JS idleness deliveries | 100 |  |  |
| JS idleness explicit-demand | 100 screen-off intervals | candidate | 100 | JS idleness deliveries | 100 | 0 | 0 |
| JS idleness flex-demand | 100 screen-off intervals | upstream | 100 | JS idleness deliveries | 100 |  |  |
| JS idleness flex-demand | 100 screen-off intervals | prior | 100 | JS idleness deliveries | 100 |  |  |
| JS idleness flex-demand | 100 screen-off intervals | candidate | 100 | JS idleness deliveries | 100 | 0 | 0 |
