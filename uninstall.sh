#!/bin/sh
# Delegate to the installed CLI; never infer ownership from the checkout.
set -eu
launcher="${HOME:?HOME must be set}/.local/bin/cerebro"
if [ ! -x "$launcher" ]; then
    printf '%s\n' "Cerebro launcher not found: $launcher. Run your custom launcher with uninstall." >&2
    exit 1
fi
exec "$launcher" uninstall "$@"
