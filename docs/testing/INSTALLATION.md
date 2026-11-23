# Engine installation and recovery

## B5.2 baseline and failure window

Both shell entry points use the standard-library Python installer. A checkout
first builds an offline bundle. The bundle pins wheel hashes and installs into
a temporary venv next to the requested prefix. The installer rewrites script
shebangs, renames the old venv away, and then renames the temporary venv into
its place. A process killed between those renames leaves both the public
launcher and the venv's original absolute paths pointing at a missing prefix.
Caught exceptions can restore the old directory, but abrupt termination cannot
run that handler. Moving a venv also leaves paths outside rewritten scripts
unreliable. The B5.2 installer deletes verified old runtimes after success,
so they cannot be selected for rollback.

The public launcher sets CEREBRO_HOME, clears CEREBRO_SKILLS_DIR and runs
isolated Python. The bundle supplies cerebro-workspace as a venv console
script. The flat layout receipt records the version, artifact fingerprint,
inventory, launcher, prefix and owned PATH edits. Reinstall uses the version
and fingerprint. Uninstall checks the receipt, runtime inventory and launcher
before exact DELETE confirmation. Legacy system-service commands have a
separate compatibility path. Workspace resolution, module registration and
workspace-local skills are independent of the application prefix.

## Install or upgrade

Run the bundle as your regular Linux user with Python 3.12+, venv and pip.
The installer uses its local wheelhouse. Use the same destinations for later
updates. The default prefix is `~/.local/share/cerebro`. Both public commands
are installed in `~/.local/bin` by default.

```sh
bash /path/to/bundle/install.sh
cerebro --version
cerebro --help
cerebro-workspace --help
```

For a custom installation, pass `--prefix /absolute/engine` and
`--bin-dir /absolute/commands` to each installer operation. Adding the command
directory to PATH requires explicit consent. Existing installer-owned shell
blocks retain their recorded ownership on upgrade.

Each venv is created at its final path under `releases/`. Its name includes the
Engine version and a SHA-256 fingerprint of the application wheel and pinned
requirements. A retry uses a separate directory if an interrupted attempt still
occupies that path. The verified release receipt marks completion. The installer
checks the interpreter's prefix, package metadata, entry points, dependency
consistency, and command execution before activation. It does not initialize a
workspace or migrate a database during these checks.

The installer takes an exclusive local lock for a prefix. If another process
holds it, wait for that process to finish and retry. Linux releases the lock
when its holder exits. The lock file may remain on disk between runs.

The current pointer is replaced in one filesystem operation. Both public
launchers read it once for each invocation and resolve the chosen runtime at
its original path. The installation manifest records the result after the
public smoke checks. A failed final check restores the previous selection when
possible. A verified flat installation keeps its original venv, including
its interpreter and console script paths. The public launchers transition
while the legacy release is still selected. The recovery launcher uses the
selected interpreter, including on flat installations whose original script
shebangs were generated for an installation path containing spaces.

## Recovery after a process interruption

```sh
bash /path/to/bundle/install.sh --status
bash /path/to/bundle/install.sh --reconcile
```

If the existing public launchers work, the active release is usable. The
`current` pointer determines the executing release. After interruption it may
select a complete new release while `cerebro-install.json` still describes the
previous one. Reconciliation verifies the public commands and rebuilds the
receipt from the selection and recorded activation. If launcher setup was
interrupted, rerun the same bundle to finish setup. On a flat installation,
complete this retry before running `cerebro uninstall`. The old uninstall code
cannot validate the additional managed files left by an interrupted upgrade.
Reconciliation and retry leave workspace data unchanged.

`--status` lists incomplete release IDs. Once installation processes and
their dependency-install children have stopped, inspect the corresponding
directories under `releases/`. Move an incomplete directory out of the
installation prefix before uninstalling. Keep complete releases available
for rollback. An interrupted first-time setup can also leave a temporary
`.<prefix-name>-layout-*` directory next to the prefix. It is safe to move an
abandoned temporary directory out of the way after checking its contents.
Keep the prefix lock file in place. An interruption during first-time PATH
setup can leave an exact installer block in a startup file. Inspect it before
editing any shell configuration.

Process termination has been tested at the activation and manifest publication
boundaries. The installer does not promise recovery from power failure,
filesystem damage, or loss of already installed files.

## Roll back the application

```sh
bash /path/to/bundle/install.sh --status
bash /path/to/bundle/install.sh --rollback previous
# Or choose an ID listed by --status, including legacy where compatible.
bash /path/to/bundle/install.sh --rollback RELEASE_ID
```

Rollback checks the selected runtime and its console scripts, atomically
switches the public commands, and retains the formerly active release. Very old
flat runtimes that lack the workspace recovery executable can remain on disk
after upgrade but fail current rollback verification. Always use the B5.3 or
later installer to manage a versioned installation.

Application rollback leaves workspace databases at their current schema.
An older release can reject a database written by a newer release. Workspace
restoration is a separate, explicit operation using the
[workspace recovery procedure](WORKSPACE_RECOVERY.md).

## Uninstall

Run `cerebro uninstall --dry-run` to see the removal targets, then
`cerebro uninstall` and supply the exact `DELETE` confirmation. Removal
validates its managed inventory, removes both public launchers and verifies
which files it can remove. It offers separate removal of unchanged
installer-owned PATH blocks. Old flat runtimes without an inventory are
preserved in place. Workspaces, databases, and workspace-local skills remain
outside the removal targets.

For module removal, run `cerebro modules uninstall MODULE --dry-run`. The
`associated_skill` field identifies the skill path. A null `skill_identity`
means there is no managed skill file to remove. The editable
`.cerebro/MODULE/skills/skill.md` is preserved. Legacy managed skill files are
removed only when they match the verified receipt and preview.
