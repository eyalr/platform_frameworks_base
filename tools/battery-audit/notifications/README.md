# Android notification-path patches

| Patch | Project | Effect |
| --- | --- | --- |
| `0001-launcher-skip-unused-ranking-work.patch` | Launcher3 | Removes private group bookkeeping and Launcher’s ranking callback. Its ranking-only worker task requested the active notifications represented in the ranking map via Binder and updated group state that dot rendering never read. The framework still applies the new ranking map for future posts and refreshes. |
| `0002-framework-decode-ranking-from-shared-buffer.patch` | frameworks/base | Deserializes rankings directly from the read-only shared-memory buffer. This removes one Java byte array and one full payload copy per successful read. JNI still copies into the native Parcel. |
| `0003-systemui-look-up-ranking-key-directly.patch` | frameworks/base | Uses RankingMap’s backing lookup for membership tests on post and removal. This avoids copying the ordered key array and running a stream over it. |

Apply the first patch to the Launcher3 root and the other two to the frameworks/base root. The pinned sources are [Launcher3 at 91b64952](https://github.com/aosp-mirror-neo/platform_packages_apps_Launcher3/commit/91b64952f67240db038e90bfeed2c7e297697d9c) and [frameworks/base at 008444ab](https://github.com/aosp-mirror/platform_frameworks_base/commit/008444ab4b0b846a884dcbe6de97d8d5cd4e7451).

## Verification

With two unmodified source snapshots and Git, Python 3, and JDK 21 available:

```sh
python3 verify_notifications.py /path/to/Launcher3 /path/to/frameworks/base
```

All three patches passed `git apply --check`. The verifier compares the original and patched Git blob IDs. The Launcher test runs both listener class bodies with the original `NotificationGroup` class and in-process substitutes for Android services, the worker queue, and dot dependencies. A deterministic sequence covered connect, full refresh, post, group summary, regroup, ranking and badge changes, removal, disconnect, and reconnect. Both runs published seven identical dot updates and requested two full notification fetches. The fake service counted three keyed fetches in the original run and zero in the patched run.

The framework and SystemUI checks are source-level checks. On-device Parcel behavior, Android builds, Binder traffic, allocations, and Pixel power draw remain unmeasured. The Android test target for ranking parcel round trips and smart actions is `atest NotificationRankingUpdateTest`.
