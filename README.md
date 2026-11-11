# Cerebro

Cerebro is a local Linux CLI engine through which an AI agent, initially Hermes,
will access modules that read and write structured data in databases instead of
storing those records in Markdown files. The agent interprets the user's request;
Cerebro routes commands to the appropriate module, which validates operations and
manages its own database. Cerebro is not an AI assistant itself.

The first module is a minimal SQLite Contacts implementation with installation,
creation, and listing. See [WORKFLOW.md](WORKFLOW.md) for the first Hermes trial,
[PRODUCT.md](PRODUCT.md) for the product direction, and [ROADMAP.md](ROADMAP.md)
for delivery status.

The application package runs without a background service. The older service
management and cleanup commands are preserved for legacy installations; no daemon
or systemd unit is included. Profiles bind Contacts to an exact workspace root;
agent Skills and broader module lifecycle operations are not yet implemented.

## First Contacts trial

Use a disposable workspace within a trusted ancestor directory hierarchy, owned
by your ordinary Linux account, without group or other write permission. Run the installed CLI there, after authorizing that
specific installation target:

```bash
mkdir -m 700 /path/to/new-test-workspace
cd /path/to/new-test-workspace
cerebro register
cerebro install contacts
cerebro contacts create -n Marija -s Pavlovic --phone '+381601234567'
cerebro contacts list
```

Paths and the contact above are illustrative. Installation asks for confirmation;
`--yes` accepts it for an already authorized target. Operations return JSON;
operation errors return JSON on stderr and a nonzero exit code. Typer argument
errors retain its standard usage output and exit code 2. `create` requires
`--name`/`-n`, `--surname`/`-s`, and `--phone`; exact duplicate records are rejected.

`cerebro register` explicitly creates a private `.cerebro/profile.json` bound to
this workspace and Linux user, without installing modules. Repeating registration
preserves the existing profile. `cerebro install contacts` requires registration;
otherwise it exits with `profile_not_registered` and instructs the user to run
`cerebro register`, without creating files or prompting for installation.
Existing Contacts workspaces must also run `cerebro register` once; this adds
registration metadata without changing the existing Contacts database.

Data lives in `.cerebro/contacts.sqlite3` with private directory/file permissions.
Repeating installation validates the existing database and preserves records.
An interrupted first installation may leave an incomplete database; later calls
reject it rather than silently reset it. Automatic repair is not implemented.
Use the exact workspace root: subdirectories, copied or moved profiles, and
uninstalled workspaces are rejected. There is no global contact database.
An installed module's help remains globally visible, while its data operations
require a valid installation in the current workspace.

Root execution, unsafe permissions, symbolic links, and database hard links are
rejected. This checks routing and filesystem ownership; it does not isolate two
agents running as the same Linux user from direct access to each other's files.
Concurrent hostile changes by that same account are outside the initial security
guarantee. Passwords and encryption are not implemented. Contact deletion,
module removal, profile relocation, and automatic Skills are deferred.

The packaged CLI loads only bundled modules and ignores legacy dynamic Skill
discovery. The old direct-script service wrapper retains its legacy behavior.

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
- `cerebro/core/profiles.py`: workspace and managed database path validation.
- `cerebro/modules/contacts.py`: SQLite installation, contact creation, and listing.
- `cerebro/core/service_manager.py`: bounded systemctl operations and status.
- `cerebro/core/uninstall.py`: validated legacy removal plans and execution.
- `scripts/`: offline CLI bundle preparation and user installation.
- `install.sh`: legacy system service installer; not the CLI installation flow.
- `tests/`: lifecycle and CLI installation regression tests.

## Copy the current delivery to the VM

From the development computer, run the maintained transfer script:

```bash
bash /home/ilija/codex/projects/codex-cli/copy_to_vm.sh
```

Use `--print` to inspect the selected SCP command without a network connection.
The script pins the current delivery bundle and copies it to
`ilija@192.168.122.86:/home/ilija/profiles/ilija/cerebro_personal/`.
Each new delivery updates this script, `kopiranje-vm.txt`, and `REAL_TEST.txt`.
Do not reuse an old version-specific SCP command or overwrite a bundle already
present on the VM. Transfer and installation are separate actions; follow
`REAL_TEST.txt` for the current installation and acceptance commands.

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
bash /path/to/cerebro-bundle/install.sh
export PATH="$HOME/.local/bin:$PATH"
cd /tmp
cerebro --help
cerebro --version
cerebro service --help
```

The installer creates missing destination directories and uses
`~/.local/share/cerebro` for the application and `~/.local/bin/cerebro` for the
command. Optional `--prefix` and `--bin-dir` flags select other destinations.
The bundle's `install.sh` locates its adjacent installer independently of the
current directory and forwards these flags. It uses the offline bundle and does
not download a script or application from a remote server. This is separate from
the repository root's legacy service `install.sh`. Direct invocation with
`python3 -I /path/to/cerebro-bundle/install_cli.py` also remains supported.

For each manual VM or Hermes test after application changes, build a fresh bundle
in a new output directory, verify installation through its shell entry point in
disposable directories, and update `REAL_TEST.txt` with its exact transfer and
test commands before delivery. See `AGENTS.md` for the delivery rule.

Choose installation parents and command directories owned by your account and
not writable by other users, within a trusted directory hierarchy. The installer
checks every existing ancestor before writing and rechecks each component while
creating directories. Ancestors must be owned by you or UID 0 and must not be
writable by other users, except UID-0-owned sticky directories such as `/tmp`.
User namespaces that expose system owners as an unmapped UID (for example 65534)
are rejected; installation in those environments is not currently supported. Existing
group-writable directories must have their permissions reviewed before use;
`mkdir -m` does not change an existing directory. The installer uses only the
bundled wheels, verifies
their hashes, and creates a private virtual environment. Its launcher runs Python with `-I`, clears legacy
Skill discovery, and works independently of the source checkout. It requires new
installation and launcher paths; existing files and symbolic-link destinations
are rejected. Automatic upgrades are not implemented.
Do not move the installed virtual environment; transfer the bundle and install
it again at a new destination instead. Add the command directory to your shell's
PATH yourself if it is not already there; the installer does not edit shell
configuration.

### Pull a test bundle from the VM

Each new bundle includes a standalone `pull_bundle.py` helper. Copy the helper
to the VM once, then run it from the desired download workspace:

```bash
# On the development computer; the destination must not contain an existing helper.
scp scripts/pull_bundle.py ilija@192.168.122.86:/home/ilija/profiles/ilija/cerebro_personal/pull_bundle.py

# On the VM.
cd /home/ilija/profiles/ilija/cerebro_personal
python3 -I pull_bundle.py
```

The development computer must accept SSH connections from the VM and have
Python 3 available. The VM needs Python 3.12+, OpenSSH `ssh` and `scp`, and
`venv` support for installation. Normal SSH authentication and host-key checks
apply; the helper does not configure SSH, credentials, services, or shell files.
The default source is `ilija@100.65.30.51` on SSH port `2222`, the development
computer; override it with `--source user@hostname` and `--port 2200` if needed.
The same port is used for both SSH discovery and SCP transfer. SSH failures
show the host, port, exit status, and diagnostic message without dumping the
internal discovery program. `192.168.122.86` is the destination
VM address, not the source address.

The helper selects the newest completed bundle by directory modification time
in `/home/ilija/codex/projects/codex-cli/dist`; use `--remote-dir` for another
absolute source directory. Build each candidate into a new output directory
before pulling: this downloads a built bundle, not unbuilt source or the Git
repository, and does not rebuild remotely. Obtain bundles only from your trusted
development host; wheel hashes detect corruption, not an untrusted publisher.

Downloads are kept in new directories under `./cerebro-bundles` (or
`--download-dir`). After a successful transfer the helper asks
`Do you want to install? [y/N]`. Answering `n`, pressing Enter, or EOF leaves the
bundle available and prints its exact manual installation command. Answering
`y` invokes that bundle's `install.sh` and reports success only if it succeeds.
Transfer failures never start installation.

Each installation uses a new test prefix under `~/.local/share/cerebro-tests`
and launcher directory under `~/.local/bin/cerebro-tests`. The helper prints the
absolute launcher path: use it for all tests to select that version explicitly.
Existing applications, workspace data, the global `cerebro` launcher, and PATH
are preserved. This is a test-delivery helper, not an in-place application update;
module registration/installation and acceptance tests remain explicit steps.

### Remove the user CLI

For bundle installations containing the uninstaller, run the installed command
as its ordinary Linux owner, without sudo:

```bash
cerebro uninstall --dry-run
cerebro uninstall
```

The preview validates and displays the installation and launcher paths without
writing. Removal requires confirmation (or `--yes` for an already authorized
automated invocation), and validates the targets again after confirmation.
The uninstaller uses the running virtual environment and its installation
manifest, not an arbitrary path supplied through `CEREBRO_HOME`. Source checkouts,
ordinary pip installations, unsafe paths, and unrecognized launchers are rejected.
It removes the entire application virtual environment and its launcher. Keep
workspaces and mounted data outside the application directory: external `.cerebro` profiles,
Contacts databases, unrelated commands, command directories, PATH, and shell
configuration are preserved. There is no data purge option.
Removal refuses recognized `.cerebro` data inside the application tree rather
than deleting it. The application directory is for installed code, not user files.

Older installed versions do not acquire this command automatically. Installing
a new bundle alongside an older version does not authorize the new command to
remove that older installation. Run each installation's own launcher; do not move
its virtual environment. An interrupted removal may require manual inspection;
failures are reported rather than treated as successful cleanup.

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
