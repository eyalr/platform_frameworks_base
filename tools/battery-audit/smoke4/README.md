# Android battery-audit host smoke tests

The [local integration check](sparse-verification.txt) used sparse repositories built from the pinned source files. A second check read the published files from GitHub. All 19 output blobs matched the local replay, including the platform tests. The framework references for that check were `4e0333b209c06e2ea5524fa7e8b958f8fc91da23` for the performance branch, `cb522832a461f8300a798efcec3d856c8f092f99` for lists and the sync publication below. A one-byte change to a published source was rejected in a negative test.

Run from a checkout that contains `tools/battery-audit/smoke4` and its sibling fixture directories. Use Python 3, Git with `GIT_NO_LAZY_FETCH` support, and OpenJDK 21. Pass the two local Git checkouts. Their worktrees can be sparse, but Git must have the pinned commits, trees, and tested blobs locally.

```sh
python3 /path/to/frameworks/base/tools/battery-audit/smoke4/smoke.py \
    /path/to/frameworks/base /path/to/packages/apps/Launcher3
```

By default the runner checks the locally available `origin/perf/android17-battery` and `origin/perf/android17-list-stretch` framework refs. Use `--framework-perf` or `--list-perf` to select a local branch or a specific commit. Use `--fixtures /path/to/battery-audit` if the fixture directories live elsewhere. The runner reads Git objects into temporary directories, checks full-index patch input and output blobs, and compares patched files with the published commit trees. A missing object or a source change fails the run. It neither fetches objects nor alters either checkout.

| Role | Commit |
| --- | --- |
| Stock frameworks/base | `008444ab4b0b846a884dcbe6de97d8d5cd4e7451` |
| Earlier framework stretch base | `e4383d5b6508c8114e7d58c5a7e0e9d8197d7394` |
| Sync reconnect publication | `fd893a2a54e13c15702335a11990f944a9117c6f` |
| Prior framework battery branch before the activation and periodic-deadline changes | `060bfa8cdb62efb3359229883a97ad06cfa649a2` |
| Stock Launcher3 | `91b64952f67240db038e90bfeed2c7e297697d9c` |
| Launcher3 width fix before instrumented test | `c59b50a73046edb3100a361912e69746cfc61769` |
| Launcher3 publication with regression test | `63a5b821c5c9e3f38f957c61616c4c016bd84e3b` |

The suite checks both scroll axes, ListView and GridView stretch, the solid text cursor, Launcher3 notification dots and fast scrolling, GNSS PSDS retry, network activity handoff, and sync reconnect. Published Android test files are verified by blob hash. The host replays exercise extracted Java methods and modeled Android dependencies. Device tests require an Android build and device.

When the sibling [combined sync patch](../sync8/combined-after-reconnect.patch) is present, the runner also applies it to the pinned reconnect revision and checks the resulting four files against the selected performance ref. The [additional sparse verification](sync8-sparse-verification.txt) includes deliberate one-byte changes in each output and an explicit skip test with the patch missing. Use the [full scheduler comparison](../sync8/README.md) to exercise the final decoder and key formatter.

The handoff replay uses a temporary copy that stops at its existing benchmark boundary. Sync reconnect uses the original runner with `--forks 1`, which includes one round of its built-in timings. This suite reports no benchmark conclusions.

For a performance ref containing the two revised JobScheduler paths, the runner checks the original handoff patch against the pinned prior battery revision. It then verifies the selected ref's JobScheduler service, two controllers, two platform test files, AlarmManagerService, and AlarmDeliveryWindow against [jobscheduler-blobs.txt](jobscheduler-blobs.txt). It runs the [activation replay](../activation/README.md) and [periodic deadline replay](../deadlines/README.md) with all three staged source trees and runs the [energy harness](../energy/README.md) unit tests. The activation replay checks the candidate with the experiment both disabled and enabled. For the deadline replay, the runner stages AlarmManagerService from the prior fork and candidate, and AlarmDeliveryWindow from the candidate. Selecting an older performance ref with the original handoff blobs preserves its original handoff check.

For the wakeup fixes, the runner verifies the changed AlarmManager, GNSS, and
JobScheduler paths against [wakeup-blobs.txt](wakeup-blobs.txt). It verifies the
original PSDS patch against the prior battery revision
`080151fb57a0237e1917680aab92bd17c7d0076d` and runs the PSDS tests on the selected
provider. It stages upstream, prior, and candidate sources for the
[alarm disarm](../disarm/README.md), [GNSS batching](../gnssbatch/README.md), and
[idle tracking](../idledemand/README.md) replays. This mode requires Linux
timerfds and a C++17 compiler for the alarm replay. Selecting the pinned prior
revision keeps the previous suite.
