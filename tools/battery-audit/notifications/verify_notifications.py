#!/usr/bin/env python3
"""Verify the notification patches without changing either supplied source tree."""

import argparse
from pathlib import Path
import re
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
APP_PATH = "src/com/android/launcher3/notification"
FRAMEWORK_PATH = "core/java/android/service/notification"
SYSTEMUI = "packages/SystemUI/src/com/android/systemui/statusbar/NotificationListener.java"


def read_and_patch(source_root, source_path, patch_name):
    patch = HERE / patch_name
    match = re.search(r"^index ([0-9a-f]{40})\.\.([0-9a-f]{40}) ", patch.read_text(), re.M)
    assert match, f"Missing complete blob IDs in {patch_name}"
    original = (source_root / source_path).read_bytes()
    with tempfile.TemporaryDirectory() as directory:
        target = Path(directory) / source_path
        target.parent.mkdir(parents=True)
        target.write_bytes(original)

        def blob():
            return subprocess.check_output(
                ["git", "hash-object", source_path], cwd=directory, text=True
            ).strip()

        assert blob() == match[1], f"Unexpected source blob for {source_path}"
        subprocess.run(["git", "apply", "--check", patch], cwd=directory, check=True)
        subprocess.run(["git", "apply", patch], cwd=directory, check=True)
        assert blob() == match[2], f"Unexpected patched blob for {source_path}"
        print(f"PASS exact blobs and git apply --check: {patch_name}", flush=True)
        return original.decode(), target.read_text()


def nested_class(source):
    """Reuse the production class body inside the Java fixture's fake dependencies."""
    return re.sub(r"^(package|import) .+;\n", "", source, flags=re.M).replace(
        "public class ", "public static class ", 1
    )


def launcher_checks(before, after, app_root, framework_root):
    service = (framework_root / FRAMEWORK_PATH / "NotificationListenerService.java").read_text()
    assert re.search(
        r"public void onNotificationRankingUpdate\(RankingMap rankingMap\) \{\s+// optional\s+\}",
        service,
    )
    binder_callback = service.split(
        "public void onNotificationRankingUpdate(NotificationRankingUpdate update,", 1
    )[1].split("        @Override", 1)[0]
    assert binder_callback.index("applyUpdateLocked(update);") < binder_callback.index(
        "mHandler.obtainMessage(MyHandler.MSG_ON_NOTIFICATION_RANKING_UPDATE"
    )

    original_group = app_root / APP_PATH / "NotificationGroup.java"
    assert subprocess.check_output(
        ["git", "hash-object", original_group], text=True
    ).strip() == "bce211754d8bcf68362462f7aa36f4ea03200250"
    fixture = (HERE / "LauncherWorkload.java.in").read_text()
    fixture = fixture.replace("// NOTIFICATION_GROUP_CLASS", nested_class(original_group.read_text()))
    results = []
    with tempfile.TemporaryDirectory() as directory:
        java_file = Path(directory) / "LauncherWorkload.java"
        for source in (before, after):
            java_file.write_text(
                fixture.replace("// NOTIFICATION_LISTENER_CLASS", nested_class(source))
            )
            output = subprocess.check_output(["java", java_file], text=True).splitlines()
            results.append(output)

    baseline, patched = results
    assert baseline[:-2] == patched[:-2] == [
        "{mail=[email]} changed=[mail]",
        "{chat=[chat], mail=[email]} changed=[chat]",
        "{mail=[email]} changed=[chat]",
        "{chat=[chat], mail=[email]} changed=[chat]",
        "{mail=[email]} changed=[chat]",
        "{} changed=[mail]",
        "{mail=[email]} changed=[mail]",
    ], results
    assert baseline[-2:] == ["full=2", "keyed=3"], baseline
    assert patched[-2:] == ["full=2", "keyed=0"], patched
    print("PASS Launcher host workload: 7 identical dot updates, 2 full fetches on each version, "
          "3 -> 0 keyed fetches", flush=True)


def framework_checks(before, after):
    old = (
        "            byte[] payload = new byte[buffer.remaining()];\n"
        "            buffer.get(payload);\n"
        "            mapParcel.unmarshall(payload, 0, payload.length);"
    )
    assert before.count(old) == 1
    assert before.replace(old, "            mapParcel.unmarshall(buffer);") == after
    print("PASS ranking decoder diff changes only the unmarshalling input path", flush=True)


def systemui_checks(before, after, framework_root):
    original = (
        "        return Arrays.stream(rankingMap.getOrderedKeys()).filter(s -> Objects.equals(s, key))\n"
        "                .count() > 0;"
    )
    replacement = "        return rankingMap.getRawRankingObject(key) != null;"
    assert before.count(original) == 1
    assert before.replace(original, replacement).replace("import java.util.Arrays;\n", "").replace(
        "import java.util.Objects;\n", ""
    ) == after
    service = (framework_root / FRAMEWORK_PATH / "NotificationListenerService.java").read_text()
    assert re.search(
        r"public Ranking getRawRankingObject\(String key\) \{\s+return mRankings.get\(key\);",
        service,
    )
    assert "mRankings.put(key, rankings[i]);" in service
    assert "mRankings.put(key, r);" in service
    print("PASS SystemUI diff uses RankingMap's backing key lookup for membership", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("launcher3", type=Path)
    parser.add_argument("frameworks_base", type=Path)
    args = parser.parse_args()

    launcher_checks(*read_and_patch(
        args.launcher3, f"{APP_PATH}/NotificationListener.java",
        "0001-launcher-skip-unused-ranking-work.patch"
    ), args.launcher3, args.frameworks_base)
    framework_checks(*read_and_patch(
        args.frameworks_base, f"{FRAMEWORK_PATH}/NotificationRankingUpdate.java",
        "0002-framework-decode-ranking-from-shared-buffer.patch"
    ))
    systemui_checks(*read_and_patch(
        args.frameworks_base, SYSTEMUI, "0003-systemui-look-up-ranking-key-directly.patch"
    ), args.frameworks_base)
