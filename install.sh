#!/bin/sh
# Install one offline Cerebro Engine for the current Linux user.
set -eu
source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
if ! command -v python3 >/dev/null 2>&1; then
    printf '%s\n' 'Cerebro requires Python 3.12 or later with venv support.' >&2
    exit 1
fi
if [ "${1:-}" = "--from-git" ]; then
    shift
    umask 077
    temporary=$(mktemp -d)
    trap 'rm -rf -- "$temporary"' EXIT
    trap 'exit 1' HUP INT TERM
    prepared=$(python3 -I "$source_dir/scripts/bootstrap_dependencies.py" "$temporary/artifacts")
    bundle_dir=$(printf '%s\n' "$prepared" | sed -n '1p')
    digest=$(printf '%s\n' "$prepared" | sed -n '2p')
    "$bundle_dir/cerebro-install" --sha256 "$digest" "$@"
    exit
fi
exec python3 -I "$source_dir/scripts/install_cli.py" --bundle "$source_dir" "$@"
