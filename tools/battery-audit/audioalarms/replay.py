#!/usr/bin/env python3
"""Replay legacy audio alarm transitions from three framework source trees."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import tempfile

SOURCE = "services/core/java/com/android/server/audio"
BLOBS = {
    "AudioService": "f94ff44039c99e13e5203b7f0b4554e44f7dda89",
    "SoundDoseHelper": "5ead536a0a2885ad43cbf1b485e3127ce2113c84",
}
TOKEN = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[{}]', re.S)


def read_source(name, source_root, baseline):
    path = f"{SOURCE}/{name}.java"
    data = (source_root / path).read_bytes()
    blob = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
    if baseline and blob != BLOBS[name]:
        raise SystemExit(f"{path}: found {blob}, expected {BLOBS[name]}")
    print(f"{source_root} {name}.java {blob}", file=sys.stderr)
    return data.decode()


def block(source, header):
    matches = list(re.finditer(header, source, re.M))
    if len(matches) != 1:
        raise ValueError(f"Expected one source block for {header}, found {len(matches)}")
    start = source.index("{", matches[0].end() - 1)
    depth = 0
    for token in TOKEN.finditer(source, start):
        if token[0] == "{":
            depth += 1
        elif token[0] == "}":
            depth -= 1
            if depth == 0:
                return source[matches[0].start():token.end()]
    raise ValueError(f"Unclosed source block for {header}")


def methods(source, names):
    return "\n\n".join(
        block(source, rf"^ +(?:/\*package\*/|private|public) [\w]+ {name}\([^\n]*\) \{{")
        for name in names
    )


def constants(source, names):
    return "\n".join(
        re.search(rf"^ +(?:private|/\*package\*/) static final (?:String|int) {name} =[^;]+;", source, re.M)[0]
        for name in names
    )


def replay(label, source_root):
    baseline = label != "candidate"
    audio_service = read_source("AudioService", source_root, baseline)
    sound_dose = read_source("SoundDoseHelper", source_root, baseline)
    audio_fields = "\n".join(
        re.search(rf"^ +private final AtomicBoolean m{usage}PlaybackActive = [^;]+;",
                  audio_service, re.M)[0]
        for usage in ("Voice", "Media", "Assistant")
    )
    receiver_block = block(
        audio_service, r"^ +\} else if \(action.equals\(ACTION_CHECK_MUSIC_ACTIVE\)\) \{"
    )
    receiver_branch = receiver_block[receiver_block.index("if ("):]
    audio_api = audio_fields + "\n" + methods(
        audio_service, ["onPlaybackConfigChange", "checkMusicActive"]
    )
    helper_methods = [
        "scheduleMusicActiveCheck", "onCheckMusicActive", "safeDevicesContains",
        "safeMediaVolumeIndex", "cancelMusicActiveCheck", "saveMusicActiveMs",
        "setSafeMediaVolumeEnabled", "updateSafeMediaVolume_l", "restoreMusicActiveMs",
        "disableSafeMediaVolume",
    ]
    helper_fields = ""
    helper_constants = [
        "TAG", "ACTION_CHECK_MUSIC_ACTIVE", "SYSTEM_PROPERTY_SAFEMEDIA_FORCE",
        "SYSTEM_PROPERTY_SAFEMEDIA_BYPASS", "SAFE_MEDIA_VOLUME_NOT_CONFIGURED",
        "SAFE_MEDIA_VOLUME_DISABLED", "SAFE_MEDIA_VOLUME_INACTIVE", "SAFE_MEDIA_VOLUME_ACTIVE",
        "MSG_PERSIST_SAFE_VOLUME_STATE", "MSG_PERSIST_MUSIC_ACTIVE_MS",
        "UNSAFE_VOLUME_MUSIC_ACTIVE_MS_MAX", "MUSIC_ACTIVE_POLL_PERIOD_MS",
        "REQUEST_CODE_CHECK_MUSIC_ACTIVE", "SAFE_MEDIA_VOLUME_UNINITIALIZED",
    ]
    audio_constants = ""
    if not baseline:
        helper_methods += ["scheduleMusicActiveCheck_l", "musicActiveCheckIntent",
                           "updatePendingMusicActiveCheck_l"]
        helper_fields = "\n".join(re.findall(
            r"^ +private long mMusicActiveCheck(?:DeadlineMs|Generation);", sound_dose, re.M))
        helper_constants.append("EXTRA_MUSIC_ACTIVE_CHECK_GENERATION")
        audio_constants = ("static final String EXTRA_MUSIC_ACTIVE_CHECK_GENERATION = "
                           "SoundDoseHelper.EXTRA_MUSIC_ACTIVE_CHECK_GENERATION;")
    helper_api = (constants(sound_dose, helper_constants) + "\n\n" + helper_fields + "\n\n"
                  + methods(sound_dose, helper_methods))
    template = Path(__file__).with_name("Replay.java.in").read_text()
    generated = (
        template.replace("/* AUDIO_SERVICE_CONSTANTS */",
                         constants(audio_service, ["SAFE_MEDIA_VOLUME_MSG_START"])
                         + "\n" + audio_constants)
        .replace("/* AUDIO_SERVICE_METHODS */", audio_api)
        .replace("/* AUDIO_SERVICE_RECEIVER_BRANCH */", receiver_branch)
        .replace("/* SOUND_DOSE_METHODS */", helper_api)
    )
    with tempfile.TemporaryDirectory(prefix="framework-audio-replay-") as directory:
        java_source = Path(directory, "Replay.java")
        java_source.write_text(generated)
        return subprocess.check_output(["java", "-XX:-UsePerfData", str(java_source), label],
                                       text=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ("upstream", "baseline", "candidate"):
        parser.add_argument(f"--{label}", type=Path, required=True,
                            help=f"{label.capitalize()} framework source root")
    args = parser.parse_args()
    header = None
    for label in ("upstream", "baseline", "candidate"):
        lines = replay(label, getattr(args, label)).splitlines()
        if header is None:
            header = lines[0]
            print(f"source\t{header}")
        if lines[0] != header:
            raise SystemExit(f"Unexpected result columns for {label}: {lines[0]}")
        for line in lines[1:]:
            print(f"{label}\t{line}")


if __name__ == "__main__":
    main()
