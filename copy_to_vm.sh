#!/bin/sh
# Copy the current delivery bundle from the development computer to the test VM.
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
vm_host='ilija@192.168.122.86'
vm_directory='/home/ilija/profiles/ilija/cerebro_tester/bundle_for_testing'
vm_destination="$vm_host:$vm_directory/"
remote_prepare="umask 077 && mkdir -p -- '${vm_directory%/*}' && mkdir -- '$vm_directory'"

usage() {
    printf 'Usage: %s [--print] [--expect-bundle NAME]\n' "$0" >&2
    exit 2
}

print_only=false
expected_bundle=''
while [ "$#" -gt 0 ]; do
    case "$1" in
        --print)
            [ "$print_only" = false ] || usage
            print_only=true
            shift
            ;;
        --expect-bundle)
            [ -z "$expected_bundle" ] && [ "$#" -ge 2 ] && [ -n "$2" ] || usage
            expected_bundle="$2"
            shift 2
            ;;
        *) usage ;;
    esac
done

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

if [ -n "$expected_bundle" ] && [ "${bundle_dir##*/}" != "$expected_bundle" ]; then
    printf 'Expected bundle %s, but %s is selected in %s/dist.\n' \
        "$expected_bundle" "${bundle_dir##*/}" "$project_dir" >&2
    exit 1
fi

for file in install.sh install_cli.py requirements.txt REAL_TEST.txt TESTER_README.md README.md PRODUCT.md ROADMAP.md WORKFLOW.md; do
    if [ ! -f "$bundle_dir/$file" ]; then
        printf 'Current delivery bundle is incomplete or missing: %s\n' "$bundle_dir" >&2
        exit 1
    fi
done
if [ ! -d "$bundle_dir/docs" ]; then
    printf 'Current delivery bundle has no tester documentation: %s\n' "$bundle_dir" >&2
    exit 1
fi
if [ ! -d "$bundle_dir/wheels" ]; then
    printf 'Current delivery bundle has no wheel directory: %s\n' "$bundle_dir" >&2
    exit 1
fi

if [ "$print_only" = true ]; then
    printf 'ssh %s "%s"\n' "$vm_host" "$remote_prepare"
    printf 'scp -r %s %s\n' "$bundle_dir/." "$vm_destination"
    exit 0
fi
# The final acceptance report is updated after wheel verification. Include its
# latest revision and module documentation on every real transfer, before SSH.
python3 -I "$project_dir/scripts/build_bundle.py" --output "$bundle_dir" --refresh-test-docs
if ! ssh "$vm_host" "$remote_prepare"; then
    printf 'Cannot create VM bundle directory: %s. Check SSH access and parent permissions; an existing destination will not be overwritten.\n' "$vm_directory" >&2
    exit 1
fi
exec scp -r "$bundle_dir/." "$vm_destination"
