#!/usr/bin/env bash
set -euo pipefail

if [[ $# == 2 || $# == 3 ]]; then
    upstream_source=$(realpath -- "$1")
    baseline_source=$(realpath -- "$2")
    if [[ $# == 3 ]]; then
        candidate_source=$(realpath -- "$3")
    fi
elif [[ $# != 0 ]]; then
    printf 'Usage: run.sh [upstream-source baseline-source [candidate-source]]\n' >&2
    exit 1
fi

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
upstream=008444ab4b0b846a884dcbe6de97d8d5cd4e7451
baseline=f8b030bf3e7a7be00897169fecee3bc3605e2255
source=services/core/java/com/android/server/notification/TimeToLiveHelper.java
expected_blob=ee15b11bd0c99ecc66848e6e0e5ada122024b6e7
work_dir=$(mktemp -d)
trap 'rm -rf -- "$work_dir"' EXIT
python3 harness/write_stubs.py "$work_dir/stubs"

mkdir -p "$work_dir"/{upstream,baseline,candidate}
if [[ $# != 3 ]]; then
    candidate_repo=$(git rev-parse --show-toplevel)
    candidate_source="$candidate_repo/$source"
fi
if [[ $# == 0 ]]; then
    export GIT_NO_LAZY_FETCH=1
    git -C "$candidate_repo" show "$upstream:$source" > "$work_dir/upstream/TimeToLiveHelper.java"
    git -C "$candidate_repo" show "$baseline:$source" > "$work_dir/baseline/TimeToLiveHelper.java"
else
    cp "$upstream_source" "$work_dir/upstream/TimeToLiveHelper.java"
    cp "$baseline_source" "$work_dir/baseline/TimeToLiveHelper.java"
fi
cp "$candidate_source" "$work_dir/candidate/TimeToLiveHelper.java"
for variant in upstream baseline; do
    blob=$(git hash-object "$work_dir/$variant/TimeToLiveHelper.java")
    if [[ "$blob" != "$expected_blob" ]]; then
        printf '%s source blob mismatch: %s\n' "$variant" "$blob" >&2
        exit 1
    fi
done

for variant in upstream baseline candidate; do
    variant_dir="$work_dir/$variant"
    printf '%s (%s)\n' "$variant" "$(git hash-object "$variant_dir/TimeToLiveHelper.java")"
    find "$work_dir/stubs" -type f -name '*.java' -print0 |
        xargs -0 javac -d "$variant_dir/classes" "$variant_dir/TimeToLiveHelper.java" \
            harness/TtlProbe.java
    java -cp "$variant_dir/classes" com.android.server.notification.TtlProbe "$variant"
done
