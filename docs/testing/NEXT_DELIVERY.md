# Cerebro Next development delivery

The canonical Cerebro Next repository on `develop` is the authoritative
development location. Build, select and run
`./copy_to_vm.sh` here; preserve the parent checkout and its pending changes.
Follow [the Git workflow](../../WORKFLOW.md#private-github-remote-and-foreground-pushes)
for verified development pushes and authorized integration. A push does not
replace local candidate verification or owner-confirmed independent acceptance.

NG5.1 provides the installed [tool integration manager](../TOOL_MANAGER_NG51.md).
The package contains all Hermes integration assets.

The current builder uses a clean `develop` checkout containing
both reviewed NG1 commits. The builder reads the Git snapshot, applies the
`cerebro-next` development distribution name in a temporary build tree and
removes the legacy console entry points from that wheel. The Python namespace
stays `cerebro` so the native API remains compatible. The Next launcher uses an
isolated interpreter to keep it separate from the legacy installation.

## Integrate NG1 from the portable bundle

The commands below also work with the nine byte-identical NG1 files already
present in the worktree. Inspect staged changes before running them and use a
clean checkout if there is unrelated work. The staged comparison must succeed
before fast-forwarding.

```sh
cd /home/ilija/codex/projects/cerebro-next
git status --short --branch
bundle="$PWD/.artifacts/cerebro-ng1-6f5a8b3.gitbundle"
git bundle verify "$bundle" &&
git fetch "$bundle" refs/heads/feature/ai-interface &&
git merge-base --is-ancestor HEAD FETCH_HEAD &&
git merge-base --is-ancestor 6f5a8b3f0896 FETCH_HEAD &&
git merge-base --is-ancestor a5c10e11d33e FETCH_HEAD &&
git diff --name-only -z HEAD FETCH_HEAD | xargs -0 -r git add -- &&
git diff --cached --quiet FETCH_HEAD -- &&
git diff --quiet &&
git merge --ff-only FETCH_HEAD
git log -2 --oneline
git status --short --branch
```

To integrate the entire NG1.1 delivery in one fast-forward, use
`.artifacts/cerebro-ng11-delivery.gitbundle` as `bundle` in the same commands.
That bundle retains both original NG1 commits and the NG1.1 changes. A checkout
with additional untracked changes still reports those files in `git status`.

## Build and select a candidate

Use Python 3.12+ with pip and the pinned setuptools build dependency installed.
Populate a local wheelhouse with the runtime files listed in
`scripts/requirements-runtime.txt`. A preexisting cache may seed it. Build
and install use pip's hash verification and require no package index.

```sh
python3 -I scripts/next_candidate.py build --wheel-source "$PWD/.artifacts/next-wheels"
python3 -I scripts/next_candidate.py select "$candidate" --sha256 "$checksum_manifest_sha256"
python3 -I scripts/next_candidate.py verify
```

Set `candidate` and `checksum_manifest_sha256` from the build JSON fields
`candidate` and `sha256`. Each bundle is stored in
`.artifacts/next/candidates/ng-<full-source-commit>/`. `candidate.json` identifies
its source and wheel. `SHA256SUMS` covers the package and tester context. The
channel has a private `current.json` selector in `.artifacts/next`, independent
of the legacy selector. Older candidate directories remain available for
explicit selection. Build and selection need no legacy release checkout.

When the owner explicitly requests a candidate before integration, add
`--source-branch feature/a1-multi-workspace` to `build` on that clean committed
branch. It must descend from develop; this does not merge or advance develop.
The same candidate identity, SHA-256, verification and selection rules apply.

## Transfer to a VM

From the Next checkout, preview and transfer the legacy Next testing candidate
explicitly (`copy_to_vm.sh` defaults to the matching DIST-1 installation bundle;
see [README](../../README.md#cerebro-next-vm-delivery)). SSH must
have a trusted host key and working non-interactive authentication for
`ilija@192.168.122.86`.

```sh
./copy_to_vm.sh --legacy-next --print
./copy_to_vm.sh --legacy-next
```

The preview verifies the local candidate and displays its identity, SHA-256 and
destination without connecting. The transfer copies the complete offline bundle
into private staging. Over SSH, the VM publisher receives the expected digest,
verifies the manifest and every file, writes a private `.next-transfer-sha256`
receipt, and atomically activates the bundle. Previous published bundles are
retained in `bundle_for_testing_history/`. The current workflow requires a
candidate built with the transfer receipt support (manifest format 2). Earlier
bundles remain verifiable and can use their original explicit installer.
The Next root and its ancestors must be owned by the profile owner or root and
protected against writes by other users. Keep these permissions after transfer
so the receipt and installer remain trusted.

## Install and use the candidate

Connect with `ssh ilija@192.168.122.86`. On the VM, run this command as the
profile owner. The bundled command verifies the transfer receipt and every
bundled file before running the installer. Rerun it for the next candidate.

```sh
(cd /home/ilija/profiles/ilija/cerebro_next/bundle_for_testing &&
  ./cerebro-next-install)
cerebro-next --version
```

If the transferred bundle directory is already on PATH, the command is
available as `cerebro-next-install`. Bundles from before NG3 use the original
`sha256sum --check --strict --quiet`
checks for `.next-transfer-sha256` and `SHA256SUMS`, followed by
`python3 -I next_install.py install-testing`.

The dedicated root is `/home/ilija/profiles/ilija/cerebro_next`:

| Path under the root | Purpose |
| --- | --- |
| `bundle_for_testing/` | Active transferred offline bundle |
| `user_workspace/` | Persistent Next workspace, created on first install |
| `testing/install/` | Isolated launcher, release environments and activation record |

If you create `user_workspace/` before the first install, keep it private and
empty. The installer checks permissions along the entire path and checks for
conflicting Cerebro installations or workspaces inside the dedicated Next
root. Legacy Cerebro markers in the enclosing home directory can coexist with
this layout. Each release gets a dedicated virtual environment and installs
from the verified wheelhouse with no package index. A retry archives an interrupted
release before rebuilding it and preserves the active release and workspace.
The legacy installation uses its own checkout, launcher and workspace.

`install-testing` and rollback of the VM prefix publish `~/.local/bin/cerebro-next`
as a stable link to the managed Next launcher. Explicit offline installs at other
prefixes use their own private launchers. When `~/.local/bin` is missing from the
current PATH, the installer reports it and adds the directory to safe startup files for Bash,
Zsh, sh or Dash. Open a new shell to use the updated PATH. If automatic setup
cannot update a startup file, the installer names the file and the full
launcher path remains usable. The status fields `user_bin_on_path` and
`launcher_on_path` show whether the current invocation environment can find the
directory and resolve the managed command.

```sh
cd /home/ilija/profiles/ilija/cerebro_next
prefix="$PWD/testing/install"
bundle="$PWD/bundle_for_testing"
python3 -I "$bundle/next_install.py" status --prefix "$prefix"
cerebro --version
cerebro-next --version
cerebro-next workspace
cerebro-next setup-notes --yes
cerebro-next modules list
cerebro-next notes list
```

Use the absolute `python` from status with `-I` to run the example in the
[native API guide](../NATIVE_TOOLS_NG1.md). To roll back to an installed candidate,
select its ID from `installed` in the status JSON. This changes the executable
release and uses the same Next workspace. A rollback requires compatible
workspace data. Retain backups before upgrades that may change data formats.

```sh
python3 -I "$bundle/next_install.py" rollback --prefix "$prefix" --candidate "$previous_candidate"
```

To uninstall, remove installed Next releases and their public link while
retaining the workspace and shared user-bin PATH configuration. The same
installation command can then reinstall Next for that workspace.

```sh
python3 -I "$bundle/next_install.py" uninstall --prefix "$prefix"
```

## Backup and recovery

Back up the committed Next branch from a clean checkout. Use a private,
separately retained destination and preserve both the Git bundle and its
SHA-256 sidecar. This workflow performs a test clone and checks the object
store, branch and NG1 ancestry. Restore writes to a new directory.

```sh
python3 -I scripts/next_backup.py create --destination "$source_backup"
python3 -I scripts/next_backup.py verify --bundle "$source_backup"
python3 -I scripts/next_backup.py restore --bundle "$source_backup" --destination "$restore_checkout"
```

Back up workspace data separately through the Next launcher. Stop all
processes accessing that workspace before
confirming `--offline`. Use a new output directory in private backup storage.
Restore validates the backup and uses the original canonical workspace path.
For an existing registered workspace from the same profile, `--replace`
explicitly authorizes replacement and preserves the previous workspace for
recovery. Verify the restored records before further writes.

```sh
cerebro-next workspace backup --offline --output "$workspace_backup"
cerebro-next workspace restore --offline --backup "$workspace_backup" --replace
```

For a fresh installation at the same original prefix, leave Notes setup
pending. Remove only the empty workspace directory with `rmdir -- "$workspace"`
and run the restore command without `--replace`. The restore recreates the
workspace with the backed-up profile identity.

Retain the selected candidate and its independently recorded SHA-256 if binary
recovery without rebuilding is needed. Keep backups in a separate location
from the branch, installed workspace and build artifacts. The source bundle
contains committed history. It excludes workspace data, wheel caches and
ignored build artifacts.

## CT-02.1 Agent Skill sidecar

Agent Skill integration has a separate delivery destination alongside the application
bundle, never inside a sealed candidate. `./copy_to_vm.sh` includes the latest
skill sidecar alongside the selected application by default.
Use `./copy_to_vm.sh --skill-only --print` (or `--dry-run`) for local verification
without SSH/SCP. After explicit owner approval, `./copy_to_vm.sh --skill-only`
transfers just the sidecar to
`/home/ilija/profiles/ilija/cerebro_next/agent_skill_for_testing`.
`--with-skill` explicitly selects application plus separate sidecar; each has its
own integrity checks and retained predecessors. A combined transfer is sequential,
not atomic across both packages. No A6-R2 rebuild, selector update or profile
activation is needed or performed for sidecar-only delivery.

See the [CT-02 integration guide](../../integrations/agent_skill/README.md#exact-vm-commands--no-automatic-activation)
for package verification and exact installer preview/install/verify/uninstall
commands against an existing disposable Hermes test profile. The installer resolves
the existing interpreter from the actual launcher and checks its installation;
unsupported or mismatched runtimes block installation without dependency changes.
