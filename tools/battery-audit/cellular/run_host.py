#!/usr/bin/env python3
"""Apply the experiment and compile selected real scheduler methods."""

import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
SERVICE = Path("apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java")
TIME = SERVICE.parent / "controllers/TimeController.java"


def member(source, signature, optional=False):
    match = re.search(rf"^    {signature} \{{.*?^    }}$", source, re.M | re.S)
    if match is None and not optional:
        raise ValueError(f"Missing AOSP body: {signature}")
    return "" if match is None else match[0]


def extract(service, name):
    start = service.index("                    case MSG_CHECK_INDIVIDUAL_JOB: {", service.index("class JobHandler"))
    end = service.index("                    case MSG_CHECK_CHANGED_JOB_LIST:", start)
    cases = service[start:end]
    bodies = [
        member(service, r"private void queueReadyJobsForExecutionLocked\(\)"),
        member(service, r"private void queueReadyJobsForExecutionLocked\(boolean mayDeferColdCellular\)",
               optional=True),
        member(service, r"private boolean canDeferColdCellularOnActiveCheckLocked\(\)", optional=True),
        member(service, r"private JobStatus findColdCellularJobToDeferLocked\(ArraySet<JobStatus> readyJobs\)",
               optional=True),
        member(service, r"final class ReadyJobQueueFunctor implements Consumer<JobStatus>"),
    ]
    return "\n".join([
        "import java.util.function.Consumer;",
        f"class {name} extends SchedulerFixture {{",
        "    static final long MAX_ACTIVE_CPU_CELLULAR_DEFERRAL_MS = 5_000;",
        "    private final ReadyJobQueueFunctor mReadyQueueFunctor = new ReadyJobQueueFunctor();",
        "    void handle(Message message) {",
        "        switch (message.what) {", cases, "            default: break;", "        }",
        "    }", *bodies, "}",
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path, help="Original AOSP JobSchedulerService.java")
    parser.add_argument("branch", type=Path, help="JobSchedulerService.java with the earlier threshold fix")
    parser.add_argument("time", type=Path, help="Original AOSP TimeController.java")
    args = parser.parse_args()
    java = shutil.which("java")
    if java is None:
        raise SystemExit("OpenJDK 21 is required.")
    javac = shutil.which("javac")
    compiler = [javac] if javac else [java, "-m", "jdk.compiler/com.sun.tools.javac.Main"]
    with tempfile.TemporaryDirectory(prefix="cold-cellular-host-") as directory:
        root = Path(directory)
        for rel, path in ((SERVICE, args.branch), (TIME, args.time)):
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        patch = str(HERE / "experimental-active-cpu-cellular-counterexample.patch")
        subprocess.run(["git", "apply", "--check", patch], cwd=root, check=True)
        subprocess.run(["git", "apply", patch], cwd=root, check=True)
        for name, path in (("Stock", args.stock), ("Branch", args.branch), ("Candidate", root / SERVICE)):
            (root / f"{name}.java").write_text(extract(path.read_text(encoding="utf-8"), name),
                                              encoding="utf-8")
        source = (root / TIME).read_text(encoding="utf-8")
        methods = (
            member(source, r"public boolean hasUpcomingDeadlineAlarmLocked\(long windowMs\)"),
            member(source, r"public boolean isNextDeadlineAlarmForJobLocked\(JobStatus job\)"),
        )
        (root / "TimeController.java").write_text(
            "\n".join(["final class TimeController extends TimeFixture {", *methods, "}"]), encoding="utf-8"
        )
        subprocess.run([*compiler, "-d", str(root), str(HERE / "CellularHost.java"),
                        "Stock.java", "Branch.java", "Candidate.java", "TimeController.java"],
                       cwd=root, check=True)
        subprocess.run([java, "-cp", str(root), "CellularHost"], check=True)


if __name__ == "__main__":
    main()
