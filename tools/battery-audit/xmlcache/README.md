# AOSP four-entry XML cache experiment

An exact four-slot SIEVE eviction policy for `ResourcesImpl` at frameworks/base commit `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`. It opened **158 XML blocks vs FIFO's 159** over 172 source-derived layout requests. Keep FIFO as the platform default pending representative runtime measurements. SIEVE reduced opens from 334 to 202 on a synthetic hot-pair-and-scan workload but increased them from 2,404 to 3,804 on an adverse cycle.

SIEVE tracks slots that have returned a successful hit. On a full-cache miss, the hand starts where the prior eviction left off, clears visited bits while scanning toward the newest entry, and removes the first unvisited entry. The replacement is always newest. CLOCK gives a second chance to visited entries by effectively reinserting them, while SIEVE retains their positions. [SIEVE, NSDI 2024](https://www.usenix.org/conference/nsdi24/presentation/zhang-yazhuo)

The patch retains four slots, cookie and file-value equality, and the existing cache monitor. It passes each resource ID to the parser and forwards `usesFeatureFlags` on opens. The stock key assumes consistent feature flag metadata for a given compiled file. Conflicting flags supplied directly for the same cookie/file can observe the changed eviction policy. The hit policy allocates no object. The added state is one four-element `int[]` and three scalar fields replacing a cursor. Failed opens leave the cache intact. Parser null/exception behavior and block ownership match stock. Eviction closes the victim and flush closes cached entries and resets the policy. [Pinned ResourcesImpl](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/content/res/ResourcesImpl.java#L1494)

## Apply and verify

From the root of the matching frameworks/base checkout:

```sh
git apply --check /path/to/xmlcache/resources-xml-sieve.patch
git apply /path/to/xmlcache/resources-xml-sieve.patch
```

Use Python 3, Git and OpenJDK 21+. Point the runner at the **unmodified** pinned source. It verifies the source hash and applies the patch in a temporary directory. It compiles real fields and method bodies from each version against Java stubs, checks FIFO and SIEVE against separate models on every access, and tests cookie/file identity, IDs and flags, null/throw handling, eviction/flush, close counts, and concurrent reads and flushing.

```bash
traces=()
for file in ../xmltraces/traces/*.tsv; do traces+=(--trace "$file"); done
python3 run_host.py /path/to/frameworks/base/core/java/android/content/res/ResourcesImpl.java "${traces[@]}"
```

Omit the trace arguments to run synthetic workloads only. A trace is TSV with header `cookie<TAB>file`, one successful parser request per row. A `# flush` line resets the cache. Other comments start with `#`. Each file is a separate session. The sibling trace project uses real AOSP layout paths and statically resolved literal includes arranged in synthetic sessions. Runtime requests, qualifier resolution, dynamic includes, cache sharing and OEM resources are outside the replay.

## Results

| Source-derived workload | Requests | FIFO | SIEVE | MRU | Two-touch SIEVE | Random second chance | Bélády |
|---|---:|---:|---:|---:|---:|---:|---:|
| Notification message burst | 44 | 43 | 43 | 37 | 31 | 41 [36–44] | 32 |
| Mixed notifications | 63 | 57 | 56 | 50 | 43 | 51 [47–55] | 39 |
| Launcher cold home | 7 | 7 | 7 | 7 | 7 | 7 [7–7] | 7 |
| Launcher home/drawer recreation | 28 | 28 | 28 | 24 | 24 | 28 [26–28] | 24 |
| SystemUI startup and shade | 30 | 24 | 24 | 29 | 27 | 25 [23–28] | 22 |

Stock and patched counts come from the extracted Java. Other counts, including LRU and CLOCK in results.txt, are policy simulations. MRU helps cyclic scans but regresses on the SystemUI and synthetic hot-pair workload. Two-touch SIEVE adds four ghost keys and can bypass admission. This explains one result below the mandatory-admission Bélády reference. The randomized model samples slots uniformly with replacement, clearing a visited bit and retrying. Its median and full range are over seeds 0–127. The one-bit model is inspired by Wang et al. and does not evaluate the multibit design. [Randomized CLOCK/SIEVE, SIGMETRICS 2026](https://doi.org/10.1145/3801489.3806848)

The warmed four-key CPU test uses OpenJDK on x86-64 with a reusable parser stub, eight warmup batches, and eleven alternating batches of two million hits per cache. It excludes ART, JNI, live parser allocations, native XML open/close and inflation. The results measure control flow and host cache overhead. No Android build, end-to-end runtime, or battery savings were measured.
