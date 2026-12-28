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
        "public boolean isNetworkInStateForJobRunLocked(@NonNull JobStatus jobStatus)",
        "private boolean isNetworkInStateForJobRunLocked(@NonNull Network network,",
        "private boolean usesActiveNetworkLocked(",
        "private boolean canDispatchReadyJobOnActiveNetworkLocked(",
        "private boolean isFreshNetworkActivationLocked(",
        "private static boolean isWaitingForElapsedTimingDelay(",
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path, help="pinned upstream frameworks/base tree")
    parser.add_argument("prior", type=Path, help="prior battery branch frameworks/base tree")
    parser.add_argument("updated", type=Path, help="updated battery branch frameworks/base tree")
    parser.add_argument("--cpu", action="store_true", help="also run thread CPU samples")
    parser.add_argument("--ready-handoff", action="store_true",
                        help="run the ready-job dispatch handoff replay")
    inputs = parser.parse_args()
    template = (HERE / "ActivationReplay.java.in").read_text()
    if inputs.ready_handoff:
        scenarios = HERE.parent / "jobcoalesce" / "ReadyDispatch.java.in"
        template = template.replace("public static void main(", "public static void elapsedMain(")
        template = template.rstrip()[:-1] + scenarios.read_text() + "\n}\n"
        source = (inputs.updated / SERVICE / "JobSchedulerService.java").read_text()
        start = source.index("                final boolean shouldForceBatchJob;")
        end = source.index("                // If connectivity job batching isn't enabled", start)
        template = template.replace("/* FORCE BATCH DECISION */", source[start:end])
    for tree in (inputs.upstream, inputs.prior, inputs.updated):
        if not re.search(r"updateAlarmWithListenerLocked\(DELAY_TAG,\s*"
                         r"AlarmManager\.ELAPSED_REALTIME,", (tree / TIME).read_text()):
            raise ValueError(f"Unexpected job.delay alarm type in {tree / TIME}")
    controllers = "\n".join(connectivity(name, (tree / CONTROLLER).read_text()) for name, tree
                            in [("Upstream", inputs.upstream), ("Prior", inputs.prior),
                                ("Updated", inputs.updated)])
    service = (inputs.updated / SERVICE / "JobSchedulerService.java").read_text()
    service_signatures = [
        "public void onNetworkActiveJob(",
        "private void queueJobForExecutionLocked(",
        "boolean isReadyToBeExecutedLocked(JobStatus job, boolean rejectActive)",
    ]
    if "public void onNetworkActiveReadyJob(" in service:
        service_signatures.append("public void onNetworkActiveReadyJob(")
        service_signatures.append("private boolean canBatchStaleNetworkOfferLocked(")
    def extract_individual_case(tree):
        source = (tree / SERVICE / "JobSchedulerService.java").read_text()
        return re.search(r"(?ms)^ +case MSG_CHECK_INDIVIDUAL_JOB:.*?^ +\} break;",
                         source).group()

    individual_release = "public void onRunJobNow(JobStatus jobStatus)"
    service_signatures.append(individual_release)
    service_methods = "\n".join(member(service, signature) for signature in service_signatures)
    for tree in (inputs.upstream, inputs.prior):
        baseline = (tree / SERVICE / "JobSchedulerService.java").read_text()
        assert member(baseline, individual_release) == member(service, individual_release)
    time = (inputs.updated / TIME).read_text()
    time_signatures = [
        "public void evaluateStateLocked(JobStatus job)",
        "private boolean isDelayAlarmDelayed()",
        "private boolean isDeadlineAlarmDelayed()",
        "private boolean evaluateDeadlineConstraint(",
        "private boolean evaluateTimingDelayConstraint(",
        "private boolean canStopTrackingJobLocked(",
    ]
    for signature in ["private boolean removeTrackedJobLocked(",
                      "private void onTrackedJobRemovedLocked(",
                      "public boolean hasPendingDeadlineAlarmLocked("]:
        if signature in time:
            time_signatures.append(signature)
    time_methods = "\n".join(member(time, signature) for signature in time_signatures)
    with tempfile.TemporaryDirectory(prefix="network-activation-") as tmp:
        out = Path(tmp)
        source_file = out / "ActivationReplay.java"
        source_file.write_text(template.replace("/* CONTROLLERS */", controllers)
                               .replace("/* SERVICE METHODS */", service_methods)
                               .replace("/* UPSTREAM INDIVIDUAL JOB CASE */",
                                        extract_individual_case(inputs.upstream))
                               .replace("/* PRIOR INDIVIDUAL JOB CASE */",
                                        extract_individual_case(inputs.prior))
                               .replace("/* UPDATED INDIVIDUAL JOB CASE */",
                                        extract_individual_case(inputs.updated))
                               .replace("/* TIME METHODS */", time_methods))
        subprocess.run(["javac", "-d", tmp, str(source_file)], check=True)
        subprocess.run(["java", "-Xbatch", "-XX:-TieredCompilation", "-cp", tmp,
                        "ActivationReplay"] + (["cpu"] if inputs.cpu else []), check=True)


if __name__ == "__main__":
    main()
