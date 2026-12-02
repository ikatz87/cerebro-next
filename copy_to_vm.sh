#!/bin/sh
# Deliver the selected DIST-1 installation bundle (or explicit legacy Next bundle).
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
exec python3 -I "$project_dir/scripts/vm_delivery.py" --host ilija@192.168.122.86 "$@"
