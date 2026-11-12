#!/bin/sh
# Copy the current delivery bundle from the development computer to the test VM.
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
vm_destination='ilija@192.168.122.86:/home/ilija/profiles/ilija/cerebro_tester/bundle_for_testing/'

case "${1-}" in
    ''|--print) ;;
    *) printf 'Usage: %s [--print]\n' "$0" >&2; exit 2 ;;
esac
if [ "$#" -gt 1 ]; then
    printf 'Usage: %s [--print]\n' "$0" >&2
    exit 2
fi

bundle_dir=''
for candidate in "$project_dir"/dist/*; do
    [ "$candidate" != "$project_dir/dist/history" ] || continue
    if [ ! -e "$candidate" ] && [ ! -L "$candidate" ]; then
        continue
    fi
    if [ -L "$candidate" ] || [ ! -d "$candidate" ]; then
        printf 'Unexpected entry in dist (expected one bundle and history): %s\n' "$candidate" >&2
        exit 1
    fi
    if [ -n "$bundle_dir" ]; then
        printf 'Multiple bundles in dist; move older bundles to dist/history first.\n' >&2
        exit 1
    fi
    bundle_dir="$candidate"
done
if [ -z "$bundle_dir" ]; then
    printf 'No current delivery bundle in dist.\n' >&2
    exit 1
fi

for file in install.sh install_cli.py requirements.txt; do
    if [ ! -f "$bundle_dir/$file" ]; then
        printf 'Current delivery bundle is incomplete or missing: %s\n' "$bundle_dir" >&2
        exit 1
    fi
done
if [ ! -d "$bundle_dir/wheels" ]; then
    printf 'Current delivery bundle has no wheel directory: %s\n' "$bundle_dir" >&2
    exit 1
fi

if [ "${1-}" = '--print' ]; then
    printf 'scp -r %s %s\n' "$bundle_dir/." "$vm_destination"
    exit 0
fi
exec scp -r "$bundle_dir/." "$vm_destination"
