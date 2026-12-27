# Choreographer callback insertion cursor

The callback queue is a due-time-ordered linked list. Stock insertion starts at the head, so posting a burst with equal or increasing due times takes a quadratic number of link traversals. The patch remembers a queued insertion position when an insertion goes beyond the first link. Subsequent insertions can resume there when the new due time is at least as late. This also helps immediate callbacks queue ahead of an already pending far-future callback. Empty queues and insertions at or immediately after the head use the original short path. Equal-time callbacks still run in posting order. [Pinned callback queue](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/view/Choreographer.java#L1924-L1992)

During dispatch, a due cursor lets extraction skip records it already knows are due. When it points to the last record, the whole batch detaches in constant time. Cancellation relocates the cursor to a surviving predecessor if it would otherwise point to a recycled record. Action and token matching still use identity and treat null as a wildcard. Handler scheduling, due-time calculation, queue locking, and callback pooling retain their existing paths. [Dispatch and pooling](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/view/Choreographer.java#L1413-L1450)

A related idea in [Benomar and Coester's 2024 priority queue work](https://arxiv.org/pdf/2406.04793) is to use a predicted insertion position. This experiment takes the last useful insertion as a hint, checks its deadline and falls back to an ordinary forward search. The original queue stays a singly linked list. It does not acquire the research algorithm's worst-case bounds. The [separate Android branch](https://github.com/eyalr/platform_frameworks_base/tree/experiment/android17-frame-callbacks) contains the final variant.

## Verify

Apply `0006-choreographer-resume-callback-insertion.patch` at the frameworks/base root. The verifier checks stock and patched blob IDs and runs `git apply --check`. It compiles the exact queue methods and callback pool from the pinned source alongside a stable-order list oracle. Directed and randomized tests cover duplicate and extreme timestamps, future callbacks, partial and whole-list extraction, cancellation and repost during a detached batch, cursor validity, and pool reuse.

```sh
python3 verify_choreographer.py /path/to/pinned/Choreographer.java
python3 verify_choreographer.py /path/to/pinned/Choreographer.java --benchmark --forks 2
```

The verifier requires Git, Python 3, and JDK 21. The source is pinned to frameworks/base commit `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`. To reproduce the eager-cursor pilot, pass `--patch experimental/eager-cursor-pilot.patch` alongside the benchmark options. Apply only one patch.

## Host measurements

Each timed burst posts callbacks, traverses the detached list as dispatch would, then recycles the records. Partial cases drain due work first and remaining callbacks afterward. The future-first case adds one far-future callback before the measured-size burst of immediate callbacks. The remove-miss case makes a cancellation attempt before posting each distinct action. This matches the remove-then-post pattern used by the animation starter for an attached `ViewPropertyAnimator`, with all removals missing in the fixture. Actual queues can contain repeated actions and may have cancellation hits. [ViewPropertyAnimator](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/view/ViewPropertyAnimator.java#L969-L982) · [Attached View callback routing](https://github.com/aosp-mirror/platform_frameworks_base/blob/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/view/View.java#L22147-L22213)

The harness reports current-thread CPU time and allocated bytes per burst from five alternating samples after warming both variants. Results use the midpoint of the medians of two independent OpenJDK 21 processes on x86-64. [Final measurements](benchmark.txt) · [Earlier eager-cursor measurements](eager-benchmark.txt)

| Callbacks | Equal times | Future first | Remove miss + post | Descending times |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 0.023 → 0.020 | 0.041 → 0.046 | 0.030 → 0.037 | 0.020 → 0.022 |
| 2 | 0.033 → 0.037 | 0.071 → 0.069 | 0.060 → 0.062 | 0.031 → 0.039 |
| 4 | 0.074 → 0.159 | 0.091 → 0.091 | 0.106 → 0.113 | 0.066 → 0.126 |
| 16 | 0.617 → 0.352 | 0.374 → 0.364 | 0.507 → 0.377 | 0.193 → 0.240 |
| 64 | 6.540 → 1.689 | 5.494 → 1.738 | 8.661 → 5.303 | 1.307 → 1.603 |
| 256 | 82.104 → 4.166 | 68.438 → 5.781 | 146.096 → 76.516 | 3.843 → 5.935 |
| 1024 | 1366.121 → 24.779 | 986.201 → 14.704 | 2194.998 → 1061.212 | 12.805 → 19.263 |

Values are CPU microseconds per burst, stock → patch. The patched midpoint was slower in 19 of 21 one- to four-callback cases. Descending input was slower at all seven sizes. CPU time fell 74% for 64 equal-time callbacks and 92% for a burst of 256 immediate callbacks posted after one far-future callback. A remove miss still scans the entire queue, so adding one before every post retains a quadratic worst case. The small-queue cost makes this an experimental patch pending measurements on ART.

The warmed pool showed no measurable allocation difference. Both versions measured 0.0 to 0.3 bytes per burst, consistent with fixed measurement overhead. The patch adds one reference per queue and no new object allocations on this path. Android runtime performance, synchronization contention, actual callback bodies, frame timing, and energy remain unmeasured.

### Repeat with CPU affinity

For a [second measurement](benchmark-affinity.txt), three JVMs ran sequentially with the same harness and Linux CPU affinity restricted to one logical CPU. Use `taskset -c 2` before the benchmark command and pass `--forks 3`, choosing an available logical CPU. At 64 callbacks the median of process medians fell from 3.926 to 0.695 µs with equal deadlines, and from 5.573 to 2.772 µs for removal misses followed by posts. The 256 callback future-first case fell from 56.594 to 2.702 µs. Only 11 of the 21 small cases were slower on this repeat. The large ordered benefits reproduced. The small differences varied with the environment, so these results cannot establish a net gain across real apps.
