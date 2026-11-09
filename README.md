# Cerebro

Cerebro is a Linux CLI for agents and people, with planned optional modules.
The first module will be Contacts. See [PRODUCT.md](PRODUCT.md) and
[ROADMAP.md](ROADMAP.md) for the delivery order.

The application package runs without a background service. The older service
management and cleanup commands are preserved for legacy installations; no daemon
or systemd unit is included. Profiles, Contacts, and agent Skills are not yet
implemented.

## Requirements and development

Use Linux with Python 3.12 or later, `venv`, and pip. Python is a host prerequisite,
not bundled in the release. The legacy service installer still requires Python
3.14; it is separate from the new CLI installation.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pip install --require-hashes -r scripts/requirements-runtime.txt
.venv/bin/python -m pip download --only-binary=:all: --require-hashes \
  --dest .artifacts/wheels -r scripts/requirements-runtime.txt
.venv/bin/python -m cerebro --help
.venv/bin/python -m pytest -q
.venv/bin/python -m ruff check
bash -n install.sh
```

Dependencies must be available from a package index or a trusted local wheelhouse.
For offline development, append `--no-index --find-links /path/to/wheels` to the
pip command. `.venv/`, `.artifacts/`, and `dist/` are disposable local artifacts.
The integration suite requires runtime wheels in `.artifacts/wheels/`, prepared
by the download command above, or in the directory selected by
`CEREBRO_TEST_WHEEL_SOURCE`. Missing wheels fail the check rather than silently
skipping installation verification. Tests use disposable directories and mocked
systemctl operations. Never exercise
legacy installation or uninstallation on a personal workstation as a test.

## Layout

- `pyproject.toml`: Python package, entry point, and lint/test configuration.
- `cerebro/__main__.py`: `python -m cerebro` entry point.
- `cerebro/core/main_router.py`: CLI and legacy Skill discovery.
- `cerebro/core/service_manager.py`: bounded systemctl operations and status.
- `cerebro/core/uninstall.py`: validated legacy removal plans and execution.
- `scripts/`: offline CLI bundle preparation and user installation.
- `install.sh`: legacy system service installer; not the CLI installation flow.
- `tests/`: lifecycle and CLI installation regression tests.

## Build and install the CLI

Build a transferable bundle containing the application wheel, pinned runtime
wheels, their SHA256 requirements, and the installer:

```bash
mkdir -p dist
.venv/bin/python scripts/build_bundle.py --output dist/cerebro-bundle
```

To build without network access, supply `--wheel-source /path/to/wheels`. That
wheel source must contain every runtime requirement listed in
`scripts/requirements-runtime.txt`. Build tools from `requirements-dev.txt` must
already be installed in the build environment. Each output directory must be
new. The bundle is self-contained for application dependencies; it does not
include Python or the host's `venv` support. Hashes detect unexpected wheel
changes; obtain the whole bundle from a trusted source.

Copy the bundle to another Linux machine with Python 3.12+ and `venv` available,
then run as an ordinary user, without sudo:

```bash
mkdir -p -m 700 "$HOME/.local/share" "$HOME/.local/bin"
python3 -I /path/to/cerebro-bundle/install_cli.py \
  --prefix "$HOME/.local/share/cerebro" --bin-dir "$HOME/.local/bin"
export PATH="$HOME/.local/bin:$PATH"
cd /tmp
cerebro --help
cerebro --version
cerebro service --help
```

Choose installation parents and command directories owned by your account and
not writable by other users, within a trusted directory hierarchy. Existing
group-writable directories must have their permissions reviewed before use;
`mkdir -m` does not change an existing directory. The installer uses only the
bundled wheels, verifies
their hashes, and creates a private virtual environment. Its launcher runs Python with `-I`, clears legacy
Skill discovery, and works independently of the source checkout. It requires new
installation and launcher paths; existing files and symbolic-link destinations
are rejected. Automatic upgrades and a user CLI uninstaller are not implemented.
Do not move the installed virtual environment; transfer the bundle and install
it again at a new destination instead. Add the command directory to your shell's
PATH yourself if it is not already there; the installer does not edit shell
configuration.

`service uninstall` is a legacy system cleanup command. The user CLI sets its own
installation location and rejects that command's unsupported custom layout
before removing anything. It does not remove the user CLI or its data.

## Legacy service cleanup contract

When invoked through the legacy service installation, the following command
targets the old `/opt/cerebro` service installation and
`/usr/local/bin/cerebro` wrapper. It does not uninstall the new user CLI.
Review its removal plan before changing the system:

```bash
cerebro service uninstall --dry-run
```

Ordinary uninstall removes the entire `/opt/cerebro` tree, including Skills and
any data stored inside it. It preserves personal data outside that tree. Review
and back up an older installation before removal: its actual storage locations
have not been supplied. Deep cleanup of additional data is explicit and accepts
only validated Cerebro directories within the verified invoking user's home:

```bash
cerebro service uninstall --dry-run --purge --data-dir "$HOME/.config/cerebro"
```

This example is a proposed path, not evidence of the existing application's
storage location. Supply each actual data directory explicitly. `--purge`
without `--data-dir` is rejected. System journal storage is shared and is never
vacuumed or deleted by Cerebro. Root execution must not load dynamic Skills.
Custom installation removal is currently rejected because legacy installers
provide no trusted installation manifest. Direct root purge is rejected; run
through sudo from the account whose explicitly selected data should be removed.

Safe recursive removal support is checked before any system changes. Cleanup
stops at the first failure and removes the wrapper only after the installation
tree. Removal is not transactional: an interrupted or failed recursive deletion
may leave CLI files missing even when the wrapper remains. Earlier service and
data removals are not rolled back; restore from a backup if recovery is needed.

## Legacy service deployment limitations

Do not treat the supplied installer's “production-grade” label as verification.
It lacks the required `cerebro/templates/cerebro.service.template`; the installer
now exits before writing system files when that template is absent. No daemon
entry point was supplied, so a working service cannot yet be reconstructed.

The installer now requires `/usr/bin/python3.14`, uses that interpreter's pip,
and explicitly bundles Typer and Rich. The generated wrapper uses `-I -S` and
adds only its installed `core/` and `lib/` to Python's isolated import path;
it does not inherit Python paths from the caller. Shell values are quoted.

The baseline still needs reproducible bundled dependencies, safe installation
destination handling, transactional upgrade behavior, and a reviewed service
security configuration before production use. Legacy wrappers must be replaced
before privileged CLI use; changing the router alone cannot fix their inherited
Python import paths. Its use of the
current working directory as the source root is retained. Actual systemd
installation/start/restart/uninstall must be verified later in a disposable VM.
