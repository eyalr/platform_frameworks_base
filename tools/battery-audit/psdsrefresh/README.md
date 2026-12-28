# GNSS PSDS refresh replay

A failed PSDS request schedules a retry. If that retry runs offline, the provider defers it until the network comes back. A newer download may already have obtained data before connectivity was lost. Preserving the deferred retry's identity lets success retire that retry and keep any independently deferred request. If the newer download fails, reconnect still dispatches the deferred work.

On watches with periodic PSDS enabled, a successful long-term download replaces the 24-hour callback. The provider checks the callback's token under its download-dispatch lock, including when the replaced callback has already left the Handler queue.

Run from the directory containing the upstream and framework repositories with Git, Python 3, and OpenJDK 21.

```sh
python3 framework/tools/battery-audit/psdsrefresh/replay.py upstream framework \
    --output source-eval/refresh/events.csv
```

The runner compiles actual provider methods from upstream `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`, prior fork `df60a40bd50cfe8d8b176b31e4ded11370150913` and the working checkout. It checks that the production backoff and PSDS downloader sources match across all arms. The downloader runs against a local HTTP server with 503 and deterministic 200 responses. The harness checks every downloaded byte against its response and every injected byte against the expected data. Scheduling, connectivity, GNSS HAL and wake-lock interactions use deterministic host fixtures.

| Scenario | Upstream requests | Prior fork requests | Candidate requests | Response body bytes removed vs either baseline |
| --- | ---: | ---: | ---: | ---: |
| Retry deferred offline while newer download succeeds | 3 | 3 | 2 | 65,536 |
| Retry deferred offline while newer download fails | 3 | 3 | 3 | 0 |
| Late explicit offline request immediately before retry | 3 | 3 | 3 | 0 |
| Late explicit offline request immediately after retry | 3 | 3 | 3 | 0 |
| Watch callback dequeued before schedule replacement | 2 | 2 | 1 | 65,537 |

The offline scenarios share an initial download request at 0 ms and a newer request at 299,800 ms. The retry sees the outage at 300,000 ms after the newer worker has received its HTTP response and before it finishes updating provider state. The provider receives a reconnect notification for the same transport at 312,000 ms. The warm-reconnect variant assumes the network is usable before that notification and inserts a common, synthetic 128-byte data exchange lasting 1 ms at 311,950 ms. This variant models the same requests with different surrounding traffic.

The watch ledger starts 200 ms before the old callback's 24-hour deadline. The fixture has already run the setup download, and it verifies that the replacement callback still downloads changed content on the next day. The fixture models a callback that has left the queue and checks connectivity before the newer worker finishes. The watch timer uses Handler uptime.

The CSV network rows contain the HTTP request start in virtual time and the returned response body size. The synthetic durations are 100 ms for failures and 200 ms for successes. The rows exclude HTTP headers and transport overhead. Loopback establishes downloader calls and response bytes. Physical packet timing, radio activity and battery energy are outside the replay. The two avoided requests would have injected the exact payload already supplied by the newer success. Timing and content for required requests match all three arms.

`GnssPsdsPendingDownloadsTest` covers pending retry and explicit-request identity in the Android mocking services test suite. The host replay additionally checks failure recovery, normal periodic success, wake-lock accounting and native injection logging.
