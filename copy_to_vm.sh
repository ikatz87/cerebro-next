#!/bin/sh
# Deliver the authoritative Next development candidate.
set -eu

if [ "$#" -gt 0 ] && { [ "$#" -ne 1 ] || [ "$1" != --print ]; }; then
    printf 'Usage: %s [--print]\n' "$0" >&2
    exit 2
fi

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
exec python3 -I "$project_dir/scripts/next_candidate.py" transfer --host ilija@192.168.122.86 "$@"
