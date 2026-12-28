#!/usr/bin/env python3
"""Compile real candidate TTL and NMS cancellation code with host stand-ins."""
import argparse
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


NMS_DIR = Path("services/core/java/com/android/server/notification")


def extract(source, declaration):
    match = re.search(r"^( +)" + declaration, source, re.MULTILINE)
    if match is None:
        raise ValueError(f"Missing production declaration: {declaration}")
    end = source.index("\n" + match.group(1) + "}", match.end())
    return source[match.start():end + len(match.group(1)) + 2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Frameworks/base source checkout or export")
    args = parser.parse_args()
    root = args.root.resolve()
    nms = (root / NMS_DIR / "NotificationManagerService.java").read_text()
    fixture = Path(__file__).with_name("NmsCheck.java")
    replacements = {
        "@TIMEOUT@": r"public void timeoutNotification\(",
        "@WORKER@": r"protected class CancelNotificationRunnable implements Runnable \{",
        "@SCHEDULE@": r"protected void scheduleCancelNotification\(",
        "@CHECKER@": r"private interface FlagChecker \{",
        "@GROUP_CHECKER@": r"private interface GroupChildChecker \{",
        "@LOOKUP@": r"private NotificationRecord findNotificationByKeyLocked\(",
        "@LOOKUP_LIST@": r"private static NotificationRecord findNotificationByListLocked\(",
        "@REMOVE@": r"boolean removeFromNotificationListsLocked\(",
    }
    java = fixture.read_text().replace("NmsCheck", "NotificationManagerService")
    for marker, pattern in replacements.items():
        java = java.replace(marker, extract(nms, pattern))
    with tempfile.TemporaryDirectory(prefix="nms-check-") as directory:
        work = Path(directory)
        stubs = work / "stubs"
        subprocess.run(["python3", str(root / "tools/battery-audit/notificationttl/harness/"
                                           "write_stubs.py"), str(stubs)], check=True)
        package = stubs / "com/android/server/notification"
        # More complete host stand-ins for calls made by the NMS cancellation worker.
        (package / "NotificationRecord.java").unlink()
        for file in ("TimeToLiveHelper.java", "NotificationManagerPrivate.java"):
            shutil.copyfile(root / NMS_DIR / file, package / file)
        for annotation in ("Nullable", "UserIdInt"):
            (stubs / "android/annotation" / f"{annotation}.java").write_text(
                f"package android.annotation; public @interface {annotation} {{}}")
        (stubs / "android/app/Notification.java").write_text("""
            package android.app;
            public class Notification {
                public int flags;
                private final long timeoutAfter;
                public Notification(long ttl, int flags) { timeoutAfter = ttl; this.flags = flags; }
                public long getTimeoutAfter() { return timeoutAfter; }
                public boolean isBubbleNotification() { return false; }
                public boolean isGroupSummary() { return false; }
                public BubbleMetadata getBubbleMetadata() { return null; }
                public static class BubbleMetadata {
                    public int getFlags() { return 0; }
                }
            }
            """)
        (package / "NotificationManagerService.java").write_text(java)
        output = work / "classes"
        subprocess.run(["javac", "-d", str(output),
                        *map(str, sorted(stubs.rglob("*.java")))], check=True)
        subprocess.run(["java", "-cp", str(output), "com.android.server.notification.NotificationManagerService"],
                       check=True)


if __name__ == "__main__":
    main()
