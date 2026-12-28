#!/usr/bin/env python3
"""Compile the DTIM logic extracted from the two reference trees and the candidate."""
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
IP_CLIENT = "src/android/net/ip/IpClient.java"
REFERENCES = {
    "Upstream": "b2fffe3cde016198e3220a3bf503897535e85f2d2fffab57998a1fac3b67981a",
    "Previous": "4bad0afe9f5a8ada7cbe0d9b867e73c84ec54c2e035772cc14d7f62357ae3ae9",
}


def block(source, start):
    """Read a source block through its closing brace at the same indentation."""
    offset = source.index(start)
    indent = start[:len(start) - len(start.lstrip())]
    end = source.index("\n" + indent + "}\n", offset)
    return source[offset:end + len(indent) + 2]


def implementation(name, source):
    started = block(source, "    class StartedState extends State {")
    running = block(source, "    class RunningState extends State {")
    stopping = block(source, "    class StoppingState extends State {")
    ipv4_success = block(source, "    private void handleIPv4Success(")
    ipv4_dispatch = ipv4_success[ipv4_success.index("        dispatchCallback(delta, newLp);"):]
    grace_branch = (
        "            if (mConfiguration.mIPv6ProvisioningMode == PROV_IPV6_SLAAC) {"
    )
    methods = [
        "private void updateMaxDtimMultiplier()",
        "private static boolean hasIpv6Address(",
        "private int deriveDtimMultiplier(",
    ]
    running_enter = ""
    running_exit = ""
    started_exit = ""
    if name == "Candidate":
        methods += [
            "private void maybeScheduleDtimGracePeriodAlarm()",
            "private void cancelDtimGracePeriodAlarm()",
        ]
        running_enter = block(running, grace_branch)
        running_exit = "\n".join(
            line for line in running.splitlines()
            if "removeMessages(CMD_SET_DTIM_MULTIPLIER_AFTER_DELAY)" in line
            or "cancelDtimGracePeriodAlarm();" in line
        )
        started_exit = next(
            line for line in started.splitlines() if "mIpv6DtimGracePeriodEndMs = 0" in line
        )

    fallback = re.search(
        r"                case CMD_SET_DTIM_MULTIPLIER_AFTER_DELAY:\n"
        r".*?                default:",
        running, flags=re.S,
    ).group(0).split("                    break;", 1)[0]
    fields = re.findall(
        r"^    (?:@Nullable )?private (?:long|int|AlarmManager.OnAlarmListener) "
        r"m\w*(?:DtimGracePeriod\w*|MaxDtimMultiplier)(?: = [^;]+)?;$",
        source, flags=re.M,
    )
    config = re.findall(
        r"^    (?:private )?static final (?:String|int) "
        r"(?:CONFIG|DEFAULT)_\w*DTIM_\w* =\s*[^;]*;",
        source, flags=re.M,
    )
    callback = block(source, "        public void setMaxDtimMultiplier(int multiplier)")
    # The wrapper's binder logging/error handling is outside the cap policy. Extract its SDK guard.
    sdk_guard = block(callback, "                if (!SdkLevel.isAtLeastU()) {")
    return "\n".join([
        f"    static final class {name} extends Client {{",
        *fields,
        *config,
        "        void start() {",
        "            mStartTimeMillis = SystemClock.elapsedRealtime();",
        block(started, grace_branch),
        "        }",
        f"        void enterRunning() {{\n{running_enter}\n        }}",
        f"        void exitRunning() {{\n{running_exit}\n        }}",
        f"        void exitStarted() {{\n{started_exit}\n        }}",
        "        void resetCap() {",
        block(stopping, "            if (mMaxDtimMultiplier != DTIM_MULTIPLIER_RESET) {"),
        "        }",
        "        void apply() { updateMaxDtimMultiplier(); }",
        "        void ipv4SuccessCallback(LinkProperties newLp) {",
        "            final int delta = 0;",
        ipv4_dispatch,
        "        void dispatch(int what) { switch (what) {",
        fallback, "                    break;",
        "            default: throw new AssertionError(what);",
        "        } }",
        "        void setMaxDtimMultiplier(int multiplier) {",
        sdk_guard, "            sentCaps.add(multiplier);", "        }",
        *(block(source, "    " + signature) for signature in methods),
        "    }",
    ])


def replay(radio):
    definitions = []
    for name, directory in [("Upstream", "upstream"), ("Previous", "previous"),
                            ("Candidate", "net")]:
        path = radio / directory / IP_CLIENT
        data = path.read_bytes()
        if name in REFERENCES and hashlib.sha256(data).hexdigest() != REFERENCES[name]:
            raise SystemExit(f"Reference source differs from pin: {path}")
        definitions.append(implementation(name, data.decode()))
    template = (HERE / "DtimReplay.java.in").read_text()
    with tempfile.TemporaryDirectory(prefix="dtim-replay-") as temp:
        java = Path(temp) / "DtimReplay.java"
        java.write_text(template.replace("/* PRODUCTION */", "\n".join(definitions)))
        subprocess.run(["java", str(java)], check=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(f"Usage: {sys.argv[0]} /path/to/radio")
    replay(Path(sys.argv[1]))
