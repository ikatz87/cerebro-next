#!/bin/sh
# Install one offline Cerebro Engine for the current Linux user.
set -eu
source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
if ! command -v python3 >/dev/null 2>&1; then
    printf '%s\n' 'Cerebro requires Python 3.12 or later with venv support.' >&2
    exit 1
fi
exec python3 -I "$source_dir/scripts/install_cli.py" --bundle "$source_dir" "$@"
