#!/usr/bin/env bash
# Transfer the prepared Bills TEST 16 archive to a new private directory.
set -euo pipefail

if (( $# > 1 )) || [[ ${1-} != "" && ${1-} != --print ]]; then
    printf 'Usage: %s [--print]\n' "$0" >&2
    exit 2
fi

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
archive_name=bills-test16-operator.tar.gz
archive="$project_dir/.artifacts/bills-test16-preparation-BufakKlw/$archive_name"
expected_sha256=53e47f0e08a1bff2655f3b56fa363b26ff56911286e5a8b19dc12520203d60c9
vm_host=ilija@192.168.122.86
vm_parent=/home/ilija/profiles/ilija/cerebro_tester
vm_directory="$vm_parent/bills_test16_transfer"
vm_archive="$vm_directory/$archive_name"
vm_upload="$vm_directory/.$archive_name.part"

if [[ ! -f $archive || -L $archive ]]; then
    printf 'Archive missing or not a regular file: %s\n' "$archive" >&2
    exit 1
fi
local_checksum=$(sha256sum < "$archive")
if [[ ${local_checksum%% *} != "$expected_sha256" ]]; then
    printf 'Local SHA-256 mismatch: %s\n' "$archive" >&2
    exit 1
fi

ssh_options=(-o StrictHostKeyChecking=yes -o ConnectTimeout=8)
remote_prepare="cd -- '$vm_parent' && test \"\$(pwd -P)\" = '$vm_parent' && command -v sha256sum >/dev/null && command -v ln >/dev/null && umask 077 && mkdir -- '$vm_directory'"
remote_verify="cd -- '$vm_directory' && printf '%s  %s\\n' '$expected_sha256' '.$archive_name.part' | sha256sum -c - && ln -T -- '.$archive_name.part' '$archive_name' && rm -- '.$archive_name.part'"

if [[ ${1-} == --print ]]; then
    printf 'Source: %s\nDestination: %s:%s\nSHA-256: %s\n' "$archive" "$vm_host" "$vm_archive" "$expected_sha256"
    printf '%q ' ssh "${ssh_options[@]}" "$vm_host" "$remote_prepare"
    printf '\n'
    printf '%q ' scp "${ssh_options[@]}" -- "$archive" "$vm_host:$vm_upload"
    printf '\n'
    printf '%q ' ssh "${ssh_options[@]}" "$vm_host" "$remote_verify"
    printf '\n'
    exit 0
fi

if ! ssh "${ssh_options[@]}" "$vm_host" "$remote_prepare"; then
    printf 'VM destination could not be verified and reserved: %s:%s\n' "$vm_host" "$vm_directory" >&2
    exit 1
fi
scp "${ssh_options[@]}" -- "$archive" "$vm_host:$vm_upload"
ssh "${ssh_options[@]}" "$vm_host" "$remote_verify"
printf 'Verified transfer: %s:%s\nSHA-256: %s\n' "$vm_host" "$vm_archive" "$expected_sha256"
