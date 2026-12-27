# AOSP layout XML cache traces

Five deterministic sessions expand literal includes from 59 pinned AOSP layout files. Every TSV has a UTF-8 `cookie<TAB>file` header and one chronological layout open per row. Each cookie is a stable synthetic resource APK namespace. Cookies 1, 2, and 3 identify framework-res, SystemUI, and Launcher3 Quickstep resources, respectively. File names are the exact APK-relative paths for the selected default layouts.

| Session | Accesses | Distinct keys | Selected root order |
| --- | ---: | ---: | --- |
| Framework mixed notifications | 63 | 18 | Collapsed regular, collapsed and expanded messaging, collapsed and expanded media, collapsed regular, expanded big text |
| Framework message burst | 44 | 15 | Collapsed conversation, regular heads-up, collapsed conversation, expanded conversation, collapsed conversation |
| SystemUI startup and shade | 30 | 22 | Status bar, notification shade, combined QS header |
| Launcher cold home | 7 | 7 | One expansion of the launcher XML and its literal includes |
| Launcher home and drawer recreation | 28 | 14 | Two launcher inflations with the associated All Apps content inflation each time |

Session root orders are synthetic. The notification sessions model mixed categories and repeated delivery. SystemUI selects independently modeled roots without inferring when any deferred stub runs. Launcher includes a cold XML-only control and a repeated setup session. The latter supplies `all_apps_content` as an explicit root because the All Apps container inflates it in code. Each repeat models a new inflation, such as activity recreation with resources retained in-process. The exact root lists are in `manifest.json`. [Notification.java](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/app/Notification.java) · [Launcher root setup](https://android.googlesource.com/platform/packages/apps/Launcher3/+/91b64952f67240db038e90bfeed2c7e297697d9c/src/com/android/launcher3/Launcher.java#1209) · [All Apps initialization](https://android.googlesource.com/platform/packages/apps/Launcher3/+/91b64952f67240db038e90bfeed2c7e297697d9c/src/com/android/launcher3/allapps/ActivityAllAppsContainerView.java#237)

The generator opens each selected root and recursively opens its literal `<include layout="@layout/...">` targets in document order. Repeated includes yield repeated opens. It selects default `res/layout` variants and resolves Launcher3's base and Quickstep sources into one namespace. The model omits lazy `ViewStub` targets, non-layout resources, and unlisted programmatic inflations. Compiled APKs can choose different resource variants and overlays. On-device inflation and cache behavior require runtime tracing.

## Reproduce

Use Python 3 and local Git repositories containing the pinned revisions. The manifest records every source repository, path, and expected Git blob ID. The generator reads exact revision objects even when the worktrees are at a different revision. [AOSP frameworks/base](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/) · [AOSP Launcher3](https://android.googlesource.com/platform/packages/apps/Launcher3/+/91b64952f67240db038e90bfeed2c7e297697d9c/)

```sh
python3 generate_traces.py --base /checkout/frameworks/base \
    --launcher /checkout/packages/apps/Launcher3 --check
```

Omit `--check` to regenerate the TSVs. For exported trees, use `--source-mode files` with the two source-tree roots. Each mode checks the Git blob ID, and the supplied TSVs were regenerated and compared byte-for-byte with the pinned blobs.
