# DIST-1 — Private Python runtime lifecycle

DIST-1 uses one implementation for Linux x86_64 and aarch64. Application source
and the shared py3-none-any wheel remain architecture independent. Each offline
format-4 bundle includes its architecture's standalone CPython archive, a reviewed
runtime descriptor, locked dependency wheels and the existing verified installer.
Accepted PORT-4/PORT-5 bundles and the accepted Next selector are unchanged.

A5 extends this implementation with the [public installation workflow](../INSTALLATION_A5.md),
explicit public-link migration and authenticated digest-pinned Release retrieval.
The low-level examples below retain JSON/no-public-link compatibility. A5's
`cerebro-next-install` delegates here with public command/PATH publication enabled.
Legacy releases without A5 removal inventories are retained on uninstall; new
inventoried releases reject unknown/changed content. Initial format-1 controller
scripts remain immutable; A5 retains additional versioned controller snapshots
and updates only the recognized management launcher. Application rollback does
not downgrade management code.

## Runtime trust and supported hosts

The initial runtime is CPython 3.12.16, python-build-standalone 20261124, cp312,
on Linux/glibc >= 2.34. Exact hashes and publisher release URLs are committed in
`scripts/locks/runtime-linux-{x86_64,aarch64}.json`. The aarch64 archive is the
exact independently accepted PORT-3 archive. The x86_64 archive's publisher
attestation was verified against `astral-sh/python-build-standalone`, its release
workflow and source commit `48d61fcd7d85d7013b95576f62f779008c316a63`;
evidence is `.artifacts/dist1/x86_64-provenance.{json,log}`. Hash-pinned offline
installation trusts the externally supplied bundle SHA256SUMS digest and the
reviewed Git runtime lock. No online bootstrap is implemented.

The initial offline command requires an available Python 3.11+ standard-library
interpreter to verify/extract the bundle. Debian 12's Python 3.11 is sufficient;
it does not run Cerebro or receive packages. After installation both application
and management commands execute private CPython 3.12. They do not resolve Python
from PATH or depend on the system Python version. No sudo or system packages,
public launchers, shell configuration or services are changed.

## Offline build and artifacts

From clean committed `develop`, with the existing offline dependency wheelhouse
and both exact runtime archives already downloaded:

```sh
.venv/bin/python -I -B scripts/multiarch_bundle.py build \
  --wheel-source .artifacts/port4/wheels \
  --runtime-source .artifacts/dist1/runtimes
```

New artifacts live under
`.artifacts/dist1/candidates/ng-<full-source-commit>/linux-{x86_64,aarch64}/`.
The builder never overwrites an existing candidate and never changes the Next
selector. Both targets share one built application wheel. Format 4 binds runtime
and platform metadata, the runtime archive, dependency wheels, installer scripts
and all committed tester documentation to sorted SHA256SUMS. Wrong architecture,
libc, runtime hash, unsafe archive paths or symlinks are rejected. The old installer
entry point refuses format 4; it cannot silently create a system-Python venv.

## Installation and operation

Set `DIST1_BUNDLE` to the absolute matching architecture bundle directory and
`DIST1_SHA` to its independently recorded SHA256SUMS digest. Use a new user-owned
private prefix, separate from accepted installations and all source bundles:

```sh
python3 -I -B "$DIST1_BUNDLE/dist_install.py" install \
  --bundle "$DIST1_BUNDLE" --sha256 "$DIST1_SHA" --prefix "$DIST1_PREFIX"
"$DIST1_PREFIX/bin/cerebro-next" --version
"$DIST1_PREFIX/bin/cerebro-next-manage" status
"$DIST1_PREFIX/bin/cerebro-next-manage" verify-runtimes
```

The default prefix is `~/.local/share/cerebro-next-private`. Explicit command
examples assume `DIST1_PREFIX` is absolute. Existing unrelated prefixes, unsafe
ancestors, nested installations and noncanonical symlink paths are rejected.
An existing valid DIST-1 prefix and its workspace are reused on upgrade.

Runtime identity includes Python version, upstream build, architecture and full
archive SHA-256. A runtime is extracted/probed privately, given an integrity
inventory of its files, modes and contained links, synced and atomically published
before use. Venvs reference its final stable path. The pinned runtime's own pip
bootstraps pip into the target venv offline; all application dependencies remain
hash locked. Runtime inventory is rechecked after release preparation.

Prefix initialization is atomically published. Release preparation uses final
stable venv paths; only complete, probed releases are activated. The single
`current` symlink is replaced atomically and synced. A failed upgrade leaves the
previous application selection and workspace intact. Controller selection is a
separate atomic symlink; interruption may leave either verified controller
runtime selected, while both release/runtime references remain protected.

A persistent, integrity-inventoried controller lives under `control/`. Its
runtime follows successful installs and rollbacks. It remains usable after
application uninstall for status, recovery and offline reinstall. Controller
scripts belong to installation format 1 and are not overwritten in place.

## Upgrade, rollback and cleanup

```sh
"$DIST1_PREFIX/bin/cerebro-next-manage" install \
  --bundle "$DIST1_UPGRADE_BUNDLE" --sha256 "$DIST1_UPGRADE_SHA"
"$DIST1_PREFIX/bin/cerebro-next-manage" rollback --candidate ng-FULL_PREVIOUS_COMMIT
"$DIST1_PREFIX/bin/cerebro-next-manage" gc
```

Every retained complete release is a rollback release, not just the immediate
predecessor. References from active, rollback and interrupted releases and the
selected controller protect their runtimes. Cleanup defaults to a preview.
To release storage deliberately:

```sh
"$DIST1_PREFIX/bin/cerebro-next-manage" remove-release --candidate ng-INACTIVE_COMMIT
"$DIST1_PREFIX/bin/cerebro-next-manage" gc --apply
```

Active releases cannot be removed. Running application commands hold shared
application/runtime leases; running managers hold runtime leases. Removal/GC
refuses busy resources. The installation lock serializes management and the
selection-to-exec transition. Deletion is journaled and atomically detaches only
managed resources before recursive cleanup. Unknown ownership, metadata or paths
fail closed. No cleanup follows a symlink into user data or a source bundle.

```sh
"$DIST1_PREFIX/bin/cerebro-next-manage" uninstall
```

Uninstall removes application releases, deactivates the app and collects unused
runtimes. It **preserves the workspace and the currently referenced controller
runtime**. This is intentional: management and offline reinstall keep working
without system Python. Old controller runtimes become collectible after runtime
rotation when no release or process references them. DIST-1 never recursively
removes the prefix or workspace. Removal of a retained controller/workspace is
outside automatic cleanup.

## Structured errors and recovery

Success is JSON `{"ok": true, "result": ...}`. Expected lifecycle/argument errors
are JSON on stderr with `ok: false`, `error.code`, `message`, `recovery`, exit 1.
Examples include `bundle_integrity_failed`, `platform_incompatible`,
`runtime_integrity_failed`, `runtime_corrupt`, `runtime_busy`,
`recovery_required`, `release_conflict`, `release_in_use`, `state_invalid`,
`controller_corrupt`, `invalid_arguments` and `not_installed`.

For interrupted extraction, offline snapshots, release preparation, controller
link creation or deletion:

```sh
"$DIST1_PREFIX/bin/cerebro-next-manage" status
"$DIST1_PREFIX/bin/cerebro-next-manage" recover
"$DIST1_PREFIX/bin/cerebro-next-manage" gc --apply
# Retry the original install with the same trusted bundle digest.
```

If the first install did not produce a runnable controller, use the same offline
bundle's `dist_install.py recover --prefix "$DIST1_PREFIX"` through Python 3.11+,
then retry installation. A complete release interrupted before activation can be
activated by retrying its install, without overwriting its immutable identity.
A candidate with a different digest under the same ID is refused.

`recover` removes only marked incomplete operations and journaled detached
resources; it repairs an interrupted first controller link. It does not delete
unknown/unmarked directories, repair a corrupted active runtime in place, or
change the active selection. Unmarked init staging left beside a prefix after
an abrupt host crash is left untouched for operator inspection. Unknown or
corrupt state must be inspected/restored from verified backups; preserve the
workspace. If a different known-good runtime is retained, use offline-bundle
rollback when the installed controller is damaged. Otherwise keep the original
prefix and workspace intact and use a separate private recovery installation.
Never remove a referenced runtime to make GC pass.

## Independent acceptance

Transfer two new DIST-1 source candidates for the same architecture, with their
trusted digests. Both already include the required runtime; the PORT-3 extracted
interpreter need not exist. From the new candidate's matching architecture folder:

```sh
/usr/bin/python3 -I -B dist_acceptance.py \
  --bundle "$DIST1_BASELINE_BUNDLE" --sha256 "$DIST1_BASELINE_SHA" \
  --upgrade-bundle "$DIST1_FINAL_BUNDLE" --upgrade-sha256 "$DIST1_FINAL_SHA"
```

The same command works on Pi/aarch64 and x86_64 with matching bundles. It uses a
unique disposable prefix, installs offline, verifies private Python and native
dependencies, removes Python from PATH for all installed operations, checks
rejected upgrades, upgrades and rolls back, recovers a marked interrupted install,
protects rollback runtimes during GC, removes an inactive release, uninstalls with
workspace preservation, and reinstalls through the retained private controller.
Only its own temporary root is removed at the end. Expected: exit 0 and final
JSON `"status": "OVERALL PASS"`, `"scope": "DIST-1"`, `"cleanup": "PASS"`.
Capture stdout, stderr and exit status separately. The retained baseline and its
executed checks are recorded in [DIST1_BASELINE.md](DIST1_BASELINE.md). Exact final
paths/digests and local execution evidence are recorded after sealing the final
candidate.
