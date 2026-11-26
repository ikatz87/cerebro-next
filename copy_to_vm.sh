#!/bin/sh
# Deliver the authoritative candidate to the fixed tester bundle directory.
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
vm_host='ilija@192.168.122.86'
vm_directory='/home/ilija/profiles/ilija/cerebro_tester/bundle_for_testing'
vm_parent=${vm_directory%/*}
remote_helper="$project_dir/scripts/publish_vm_bundle.py"

if [ "$#" -gt 0 ] && { [ "$#" -ne 1 ] || [ "$1" != --print ]; }; then
    printf 'Usage: %s [--print]\n' "$0" >&2
    exit 2
fi

verify_candidate() {
    python3 -I "$project_dir/scripts/release_candidate.py" verify
}

candidate=$(verify_candidate)
IFS='|' read -r bundle_id engine_version source_commit wheel_digest requirements_digest checksum_digest modules <<EOF_RECORD
$candidate
EOF_RECORD
bundle_dir="$project_dir/dist/$bundle_id"

printf 'Engine %s\nModules %s\nBundle %s\nSource commit %s\nWheel SHA-256 %s\nRequirements SHA-256 %s\nBundle checksum manifest SHA-256 %s\n' \
    "$engine_version" "$modules" "$bundle_id" "$source_commit" "$wheel_digest" "$requirements_digest" "$checksum_digest"
printf 'Source %s\nVM destination %s:%s\n' "$bundle_dir" "$vm_host" "$vm_directory"

if [ "$#" -eq 1 ]; then
    exit 0
fi

if ! stage=$(ssh "$vm_host" "python3 -I - stage '$vm_directory'" < "$remote_helper"); then
    printf 'Cannot prepare VM staging. The active VM bundle was preserved.\n' >&2
    exit 1
fi
stage_name=${stage##*/}
stage_id=${stage_name#.cerebro-incoming-}
case "$stage_id" in
    ''|*[!0-9a-f]*) printf 'Invalid VM staging path.\n' >&2; exit 1 ;;
esac
if [ "${#stage_id}" -ne 32 ] || [ "$stage" != "$vm_parent/.cerebro-incoming-$stage_id" ]; then
    printf 'Invalid VM staging path.\n' >&2
    exit 1
fi
if ! scp -r "$bundle_dir/." "$vm_host:$stage/"; then
    printf 'VM copy failed. The active bundle was preserved. Staging path %s\n' "$stage" >&2
    exit 1
fi
if ! current=$(verify_candidate) || [ "$current" != "$candidate" ]; then
    printf 'The authoritative candidate changed during transfer. The active VM bundle was preserved.\n' >&2
    exit 1
fi
ssh "$vm_host" "python3 -I - publish '$vm_directory' '$stage' '$checksum_digest'" < "$remote_helper"
