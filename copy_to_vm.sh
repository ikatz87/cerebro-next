#!/bin/sh
# Deliver the selected application and latest CT-02 sidecar by default.
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
for argument do
    case "$argument" in
        --skill-only|--with-skill|--legacy-next|-h|--help)
            exec python3 -I "$project_dir/scripts/vm_delivery.py" --host ilija@192.168.122.86 "$@"
            ;;
    esac
done
exec python3 -I "$project_dir/scripts/vm_delivery.py" --host ilija@192.168.122.86 --with-skill "$@"
