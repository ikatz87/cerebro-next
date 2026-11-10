#!/bin/sh
# Install the adjacent offline Cerebro bundle as the current user.
set -eu

bundle_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)

if ! command -v python3 >/dev/null 2>&1; then
    printf '%s\n' 'Cerebro requires Python 3.12 or later with venv support. Install Python before retrying.' >&2
    exit 1
fi

exec python3 -I "$bundle_dir/install_cli.py" "$@"
