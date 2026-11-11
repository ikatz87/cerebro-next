#!/bin/sh
# Copy the current delivery bundle from the development computer to the test VM.
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
bundle_dir="$project_dir/dist/cerebro-language-policy-bundle-20261111"
vm_destination='ilija@192.168.122.86:/home/ilija/profiles/ilija/cerebro_personal/'

case "${1-}" in
    ''|--print) ;;
    *) printf 'Usage: %s [--print]\n' "$0" >&2; exit 2 ;;
esac
if [ "$#" -gt 1 ]; then
    printf 'Usage: %s [--print]\n' "$0" >&2
    exit 2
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
    printf 'scp -r %s %s\n' "$bundle_dir" "$vm_destination"
    exit 0
fi
exec scp -r "$bundle_dir" "$vm_destination"
