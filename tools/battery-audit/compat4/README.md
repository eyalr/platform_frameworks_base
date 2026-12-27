# Android release portability

These checks use exact AOSP source blobs. Git verifies the inputs before applying any patch. The host replays use the production Java methods with simulated Android objects.

| Release directory | frameworks/base commit | Launcher3 commit |
| --- | --- | --- |
| `android17-release` | `94b4c163b7dfe5ce3607f7bb8456f9573f7de57d` | `c612e6ece389f21c40f8cb9cd9a4b44239f00009` |
| `android16-qpr2-release` | `45034f0663f960d9ee5fb0a101a4732b71f6e2f4` | `bbd0e27be08cf2f957b62f5af95669b3203b92a0` |

## Stage and run

Use Git, Python 3, and a JDK 21 installation. Create the two release directories in a staging root, and place these paths from each pinned checkout directly in its release directory using the basename.

| Checkout | Source paths |
| --- | --- |
| frameworks/base | `core/java/android/widget/{Editor,EdgeEffect,ScrollView,HorizontalScrollView}.java` |
| frameworks/base | `core/java/android/view/{View,ViewConfiguration}.java` and `core/java/android/os/Handler.java` |
| frameworks/base | `core/res/res/values/{arrays,integers}.xml` |
| Launcher3 | `src/com/android/launcher3/views/RecyclerViewFastScroller.java` |

For example, stage Android 17's View file with `git -C /path/to/frameworks/base show 94b4c163b7dfe5ce3607f7bb8456f9573f7de57d:core/java/android/view/View.java > /path/to/releases/android17-release/View.java`.

Run from the directory containing the scripts. By default they look for shared patches and replay fixtures in sibling `cursor3`, `everydayframes`, and `stretch4` directories. Pass `--cursor`, `--fast-scroll`, or `--stretch` if they live elsewhere.

```sh
python3 verify_cursor_and_fast_scroll.py /path/to/releases
python3 verify_held_stretch_ports.py /path/to/releases --emit-patches /tmp/held-stretch-ports
```

The held-stretch adapter emits one standard full-index diff per release. It reuses the shared Android 17 QPR2 patch and adjusts only context and the older View Javadoc `@hide` marker. Run `git apply --check /tmp/held-stretch-ports/held-stretch-android17-release.patch` from the corresponding frameworks/base checkout before applying it. Both ports preserve the complete existing draw and touch handlers. Both release trees expose the required internal recording owner, child-visibility hook, and animator duration-scale listener.

The cursor check applies the production Editor hunk and runs the exact older support methods and resources. On Android 16 QPR2 the host fixture enables the accessibility blink-interval feature flag. The Android test file from the current patch is outside this applicability check. The fast-scroll check applies the production patch and runs 51,200 differential gesture steps per release.

Both held-stretch axes preserve rendered vectors and spring state in the replay. An isolated one-second hold drops from 60 to 2 recordings at 60 Hz and from 120 to 2 at 120 Hz. Continuous pulling, foreign canvases, target P, glow, child visibility, release and cancellation are covered. These are host checks. Full platform builds, device frame timing, and power were not measured on the older releases.

See `held-stretch-port-results.txt` and `cursor-and-fast-scroll-results.txt` for the exact blob hashes and results.
