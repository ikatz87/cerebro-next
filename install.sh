#!/bin/bash

# Cerebro System Installer (provided project baseline).
# See README.md for known deployment limitations before running.
set -e

INSTALL_DIR="${CEREBRO_INSTALL_DIR:-/opt/cerebro}"
SOURCE_DIR="$(pwd)"
BIN_DIR="$INSTALL_DIR/bin"
CORE_DIR="$INSTALL_DIR/core"
CATALOG_DIR="$INSTALL_DIR/catalog"
SKILLS_DIR="$INSTALL_DIR/skills"
PLUGINS_DIR="$INSTALL_DIR/plugins"
CRON_DIR="$INSTALL_DIR/cron"
LIB_DIR="$INSTALL_DIR/lib"
SYSTEM_BIN_DIR="/usr/local/bin"
SYSTEMD_DIR="/etc/systemd/system"
PYTHON_BIN="/usr/bin/python3.14"

# Refuse an incomplete source bundle before performing privileged writes.
if [ ! -d "$SOURCE_DIR/cerebro/core" ] || [ ! -f "$SOURCE_DIR/cerebro/templates/cerebro.service.template" ]; then
    echo "Error: core sources and cerebro/templates/cerebro.service.template are required." >&2
    exit 1
fi
if [ ! -x "$PYTHON_BIN" ]; then
    echo "Error: Python 3.14 is required at $PYTHON_BIN." >&2
    exit 1
fi

echo "Starting Cerebro installation into $INSTALL_DIR..."
if [ "$EUID" -ne 0 ]; then
    SUDO="sudo"
else
    SUDO=""
fi

$SUDO mkdir -p "$BIN_DIR" "$CORE_DIR" "$CATALOG_DIR" "$SKILLS_DIR" "$PLUGINS_DIR" "$CRON_DIR" "$LIB_DIR"
$SUDO cp -r "$SOURCE_DIR/cerebro/core/." "$CORE_DIR/"
$SUDO "$PYTHON_BIN" -I -m pip install --target="$LIB_DIR" typer rich --quiet

{
    printf '#!/bin/bash\n# Cerebro managed wrapper v1\n'
    printf 'export CEREBRO_SKILLS_DIR=%q\n' "$SKILLS_DIR"
    printf 'export CEREBRO_HOME=%q\n' "$INSTALL_DIR"
    printf 'exec %q -I -S -c ' "$PYTHON_BIN"
    cat <<'EOF'
'
import os
import runpy
import sys
from pathlib import Path

root = Path(os.environ["CEREBRO_HOME"])
sys.path[:0] = [str(root / "core"), str(root / "lib")]
runpy.run_path(str(root / "core" / "main_router.py"), run_name="__main__")
' "$@"
EOF
} | $SUDO tee "$SYSTEM_BIN_DIR/cerebro" > /dev/null

$SUDO chmod +x "$SYSTEM_BIN_DIR/cerebro"
$SUDO cp "$SOURCE_DIR/cerebro/templates/cerebro.service.template" "$SYSTEMD_DIR/cerebro.service"
$SUDO touch "$CORE_DIR/__init__.py"
$SUDO systemctl daemon-reload
$SUDO systemctl enable cerebro
echo "Installation complete. Start with: sudo systemctl start cerebro"
