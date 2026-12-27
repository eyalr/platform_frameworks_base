# SyncManager key formatting and duplicate filtering

[combined-after-reconnect.patch](combined-after-reconnect.patch) applies directly after [sync4](../sync4/0001-sync-preserve-bound-adapters.patch). It includes the sync5 periodic/duplicate-scan improvements, the conservative prefix filter, and the follow-up improvements below. [experimental-chained-key-only.patch](experimental-chained-key-only.patch) isolates formatting on the same base.

- Append the provider, account name, user ID, and account type directly to the same StringBuilder. The resulting key retains the same characters and ordering.
- If the raw provider and account name are equal, the user ID occupies the same delimited position in both keys. Two different numeric user IDs cannot produce equal keys in this case. If either raw string differs, test the literal prefix at the candidate fields' own offsets. The fallback still admits structurally different records that can produce the same legacy key. The existing full-key comparison decides which records are duplicates.

Decoding still validates the payload before filtering. Pending-job readers outside the duplicate search continue to receive the existing result set. The new Android test covers cross-profile rejection with otherwise identical provider/account fields and retains the prior null and delimiter-alias tests. No Android build or device test ran here.

```sh
python3 run_host.py \
  /path/to/base/services/core/java/com/android/server/content \
  /path/to/base/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java \
  ../sync4/0001-sync-preserve-bound-adapters.patch \
  ../sync5/0002-sync-skip-unused-pending-work.patch \
  ../sync6/0003-sync-filter-impossible-duplicate-keys.patch --focused-c2 --forks 3
```

The runner extracts the exact parser and each variant's formatter. It checks character parity for ordinary and adversarial keys, exact scheduled queued IDs, and equal completed scheduling work after counting AOSP's extra reposts. The isolated formatter comparison applies the chained formatter to sync4. The focused C2 run also includes the formatter on sync5 without a prefix filter.

The fixture uses 16 queued jobs. Same-profile records share an account and provider and all have user ID zero. Cross-profile records share the account and provider across up to four user IDs. Distinct-account records share the provider in one profile. One simultaneously bound adapter on a single profile/account/authority is the realistic no-periodic control. Four on that same target is a synthetic stress case because the normal dispatch conflict check prevents it. Distinct accounts in one profile can overlap only with parallel syncs allowed, while different profiles can legitimately overlap. The fixture injects active contexts directly and bypasses integration-time conflict checks.

The measurements include CPU and allocated bytes on OpenJDK with fixture JobInfo, bundles, and service state. They exclude ART, Binder, actual adapter work, modem, and battery cost. The controlled C2 run uses eight warm-up rounds and seven timed rounds with order reversed on alternating forks. The initial tiered run used four warm-up rounds and also included four periodic jobs in some cases.

## Results

With one bound adapter, no periodic jobs and a single profile/account/provider, Sync7 used 6.71 µs and 17,960 B in ordinary scheduling. AOSP used 6.61 µs/19,976 B and Sync6 used 7.69 µs/19,456 B. Reconnect and dispatch took 58.92 µs/172,368 B, versus AOSP 55.58 µs/172,736 B and Sync6 62.51 µs/185,832 B. Adding just the chained formatter to Sync5 was similar at 58.32 µs/172,368 B. Sync7 improved cross-profile dispatch against that control, at 42.18 vs 59.57 µs and 85,032 vs 172,296 B. For distinct accounts it used 37.08 vs 71.28 µs and 62,120 vs 172,008 B.

[Focused C2 results](focused-c2-results.txt) · [Initial tiered results](tiered-results.txt)

The isolated [builder capacity probe](BuilderProbe.java) found 192–272 fewer allocated bytes per key with initial capacity 128 across 91, 149, 228 and 331-character keys. This patch uses the default capacity. [Capacity results](builder.csv)
