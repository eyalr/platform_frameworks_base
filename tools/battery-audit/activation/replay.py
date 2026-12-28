#!/usr/bin/env python3
"""Compile three controller revisions in a deterministic host scheduler model."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SERVICE = Path("apex/jobscheduler/service/java/com/android/server/job")
CONTROLLER = SERVICE / "controllers/ConnectivityController.java"
TIME = SERVICE / "controllers/TimeController.java"


def member(source, signature):
    start = source.index("    " + signature)
    end = source.index("\n    }", start)
    semicolon = ";" if source[end + 6:end + 7] == ";" else ""
    return source[start:end + 6] + semicolon


def connectivity(name, source):
    signatures = [
        "public void onNetworkActive()",
        "boolean isNetworkInStateForJobRunLocked(@NonNull Network network)",
        "private final NetworkCallback mDefaultNetworkCallback = new NetworkCallback()",
    ]
    optional = [
        "private boolean isNetworkInStateForJobRunLocked(@NonNull Network network,",
        "private boolean isFreshNetworkActivationLocked(",
        "private static boolean isWaitingForElapsedTimingDelay(",
        "private static boolean isRecurringPeriodicJobInOpenWindow(",
        "private boolean canDispatchJobOnActiveNetwork(",
        "private void maybeReevaluateElapsedNetworkJobsLocked(",
    ]
    signatures.extend(signature for signature in optional if signature in source)
    start = source.index("                    case MSG_PROCESS_ACTIVE_NETWORK:")
    end = source.index("\n                }", start)
    fields = "\n".join(
        declaration for declaration in re.findall(r"    private (?:long|CachedNetworkMetadata) "
                                                  r"m(?:PendingActiveNetwork\w*|"
                                                  r"DefaultNetworkGeneration);", source)
    )
    limits = re.findall(r"    private static final long MAX_NETWORK_ACTIVITY_JOB_CHECK_DELAY_MS "
                        r"= SECOND_IN_MILLIS;", source)
    fields = "\n".join([fields, *limits])
    methods = "\n".join(member(source, signature) for signature in signatures)
    return f"""    static final class {name} extends Controller {{
{fields}
{methods}
        void setDefault(Network network) {{
            if (network == null) mDefaultNetworkCallback.onLost(mSystemDefaultNetwork);
            else mDefaultNetworkCallback.onAvailable(network);
        }}
        void handleWindow() {{
            synchronized (mLock) {{
                switch (MSG_PROCESS_ACTIVE_NETWORK) {{
{source[start:end]}
                }}
            }}
        }}
    }}"""


def build_fixture(upstream, prior, updated, service, time, template=None):
    if template is None:
        template = (HERE / "ActivationReplay.java.in").read_text()
    if not re.search(r"updateAlarmWithListenerLocked\(DELAY_TAG,\s*"
                     r"AlarmManager\.ELAPSED_REALTIME,", time):
        raise ValueError("Unexpected job.delay alarm type")
    controllers = "\n".join(connectivity(name, source) for name, source in
                            [("Upstream", upstream), ("Prior", prior), ("Updated", updated)])
    service_methods = "\n".join(member(service, signature) for signature in [
        "public void onNetworkActiveJob(",
        "private void queueJobForExecutionLocked(",
        "boolean isReadyToBeExecutedLocked(JobStatus job, boolean rejectActive)",
    ])
    time_signatures = [
        "public void evaluateStateLocked(JobStatus job)",
        "private boolean isDelayAlarmDelayed()",
        "private boolean isDeadlineAlarmDelayed()",
        "private boolean evaluateDeadlineConstraint(",
        "private boolean evaluateTimingDelayConstraint(",
        "private boolean canStopTrackingJobLocked(",
    ]
    for signature in ["private boolean removeTrackedJobLocked(",
                      "private void onTrackedJobRemovedLocked("]:
        if signature in time:
            time_signatures.append(signature)
    time_methods = "\n".join(member(time, signature) for signature in time_signatures)
    return (template.replace("/* CONTROLLERS */", controllers)
            .replace("/* SERVICE METHODS */", service_methods)
            .replace("/* TIME METHODS */", time_methods))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path, help="pinned upstream frameworks/base tree")
    parser.add_argument("prior", type=Path, help="prior battery branch frameworks/base tree")
    parser.add_argument("updated", type=Path, help="updated battery branch frameworks/base tree")
    parser.add_argument("--cpu", action="store_true", help="also run thread CPU samples")
    inputs = parser.parse_args()
    for tree in (inputs.upstream, inputs.prior, inputs.updated):
        if not re.search(r"updateAlarmWithListenerLocked\(DELAY_TAG,\s*"
                         r"AlarmManager\.ELAPSED_REALTIME,", (tree / TIME).read_text()):
            raise ValueError(f"Unexpected job.delay alarm type in {tree / TIME}")
    fixture = build_fixture(
        *((tree / CONTROLLER).read_text() for tree in
          (inputs.upstream, inputs.prior, inputs.updated)),
        (inputs.updated / SERVICE / "JobSchedulerService.java").read_text(),
        (inputs.updated / TIME).read_text(),
    )
    with tempfile.TemporaryDirectory(prefix="network-activation-") as tmp:
        out = Path(tmp)
        source_file = out / "ActivationReplay.java"
        source_file.write_text(fixture)
        subprocess.run(["javac", "-d", tmp, str(source_file)], check=True)
        subprocess.run(["java", "-Xbatch", "-XX:-TieredCompilation", "-cp", tmp,
                        "ActivationReplay"] + (["cpu"] if inputs.cpu else []), check=True)


if __name__ == "__main__":
    main()
