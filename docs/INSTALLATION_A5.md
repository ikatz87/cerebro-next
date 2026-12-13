# A5 — Shared application installation and private Release distribution

Status: **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
A5 is integrated into `develop` with owner authorization (source `24de832`).
Independent VM/Hermes/ARM64 hardware acceptance remains deferred until
consolidated pre-Alpha acceptance. A6 is not implemented.

## Ordinary Linux installation

For a release built with BTS-DEV-001, the [public distribution guide](PUBLIC_DISTRIBUTION.md)
gives a single command for either online or signed offline installation.
Both support Linux x86_64 or ARM64 with 64-bit glibc 2.34+. If you received
an already verified unpacked DIST-1 bundle from the owner, its offline entry
point also accepts the independently trusted SHA-256 of its checksum manifest.

```sh
/path/to/verified-bundle/cerebro-install --sha256 TRUSTED_BUNDLE_SHA256 --human
```

The trusted entry point checks the manifest and payload before dispatch. A
new installation keeps the application and runtime in `~/.cerebro/app`. It
creates no workspace, binding, or Recovery history. Existing supported
prefixes retain their receipts and workspace data. Release rollback and
offline reinstall remain available through the private manager.

The installer can publish `cerebro` and `cerebro-manage` in the supported
user directory `~/.local/bin`. The Linux x86_64 offline entry point checks
which executable the current PATH finds first for both names. If user
activation is unavailable, it can request sudo to create two root-owned
launchers in an existing trusted system directory on PATH, such as
`/usr/bin` when PATH is `/usr/bin:/bin`. Each launcher runs the private
command only with the installing user's unprivileged identity. Keep running
the installer as your regular user. System launchers reserve both command
names for that installation and remain in place after an application
uninstall.

An existing conflicting command, an unsuitable PATH, or denied sudo makes
activation fail with a nonzero exit status. Existing commands, PATH, shell
startup files, sudo policy, and workspace data are preserved. The private
installation remains available after an activation failure. For a fresh
default installation:

```sh
"$HOME/.cerebro/app/bin/cerebro" --version
"$HOME/.cerebro/app/bin/cerebro-manage" status --human
```

Use `--fix-launcher-permissions` only to authorize a permission change
on verified launcher directories.
Use [local workspace initialization](WORKSPACE_INIT.md) to prepare the
working directory. MCP grants are a separate owner operation.

## Upgrade, rollback, recovery and uninstall

Retrieve and verify the next bundle separately, then use the same installer
command in that bundle. Existing supported DIST-1 prefixes reuse their identity,
workspaces and launcher destinations. Alternatively, once A5 management is present:

```sh
cerebro-manage upgrade --bundle /path/to/verified-bundle --sha256 TRUSTED_BUNDLE_SHA256 --human
cerebro-manage rollback --human
cerebro-manage status --human
cerebro-manage recover --human
cerebro-manage uninstall --human
# Retained private controller supports reinstall without system Python:
cerebro-manage install --bundle /path/to/verified-bundle --sha256 TRUSTED_BUNDLE_SHA256 --human
```

Rollback selects the previous retained application recorded in activation history;
users need no internal candidate IDs. Advanced `rollback --candidate ID`, existing
`remove-release`, `gc`, `verify-runtimes`, `--prefix` and JSON results remain.
`--human` is additive; existing machine-facing default JSON/error contracts stay.
Legacy Next lifecycle mutation commands reject a DIST-1 prefix and direct users
to its private manager; they cannot bypass runtime leases/ownership verification.
Existing non-DIST-1 command contracts remain available.
Old pre-A5 management does not know the new options: perform its first upgrade
using the **new verified bundle's** `cerebro-install` entry point.

If an initial interruption leaves no runnable manager, use the same trusted bundle:

```sh
./cerebro-install recover --sha256 TRUSTED_BUNDLE_SHA256 --human
./cerebro-install --sha256 TRUSTED_BUNDLE_SHA256 --human
```

Pass the same `--prefix` to both commands if installation uses a custom destination.
The verified offline entry also supports `status`, `upgrade`, `rollback` and
`uninstall`; its expected digest is required before executing bundled code.

Application rollback is separate from database recovery. No installation operation
opens or migrates module databases, changes schema versions or restores user data.
An incompatible workspace schema continues to fail closed in the domain layer;
application activation is not a claim that every workspace's database is compatible.
Use existing verified offline workspace backup/restore for explicit data recovery.

Upgrade keeps the installation receipt inode/bytes, preserving A3 installation
identity and grants. It retains initial DIST-1 controller scripts and publishes
immutable versioned controller snapshots, then switches only the known management
launcher. The manager remains available after uninstall. Application rollback does
not downgrade management code. All controller snapshots are retained; automatic
controller storage cleanup is deliberately excluded. A failed activation leaves
complete retained resources available for retry; activation intent precedes the
single authoritative `current` selection, so history alone is not proof of success.
There is no multi-resource atomic transaction across public links, controller,
runtime and application selection. Inspect status and retry the same verified
command after partial publication; `recover` handles existing marked DIST-1 staging.

Active application/runtime leases continue to block destructive removal. A5
inventories newly installed application resources before activation. Unknown,
modified or foreign-owned content blocks removal before deactivation. Older
supported releases without that inventory remain retained (including possible
legacy workspace data inside their release directories); uninstall reports
`legacy_releases_retained`. Their runtime references remain protected. Root-level
unknown files, all workspace data, backups, customized skills, registry/active
selection, bindings/grants, Hermes configuration and Native Tools are untouched.
Uninstall removes verified managed public launchers and retains the private
recovery controller for explicit reinstallation.

Run `cerebro-manage verify-runtimes --human` to verify the installed runtime
inventory and probe each retained interpreter. For interrupted installation,
run `recover` and retry the same verified package. If the installed manager
cannot run, invoke `recover` from a verified offline bundle. Rollback is useful
when the target release references a healthy runtime. An inventory or receipt
mismatch in a referenced runtime requires investigation. Preserve the prefix,
the diagnostic log and the sealed package for comparison. `recover` does not
replace a damaged referenced runtime. The original VM `runtime_corrupt` cause
is still open in [the acceptance record](../REAL_TEST.txt).

## Non-destructive migration boundaries

A valid previous DIST-1 installation upgrades **in place**, retaining prefix,
workspace paths/UUIDs and receipt identity. Use the new bundle installer for the
first branding upgrade to publish the new launchers:

```sh
./cerebro-install upgrade --prefix /EXISTING/PREFIX --sha256 TRUSTED_BUNDLE_SHA256
```

A legacy Next/system-Python installation is **not** silently converted in place. Install DIST-1 into a separate new private
prefix, retaining the old installation, data and absolute integration destinations.
Existing known managed public symlinks can be explicitly switched with:

```sh
./cerebro-install --sha256 TRUSTED_BUNDLE_SHA256 \
  --replace-public-launcher --yes --human
```

Only the legacy public links can be switched by that option, and only if they
are owned symlinks targeting validated managed launchers. A conflicting
`cerebro` or `cerebro-manage` path is preserved.
Original public-link targets are recorded in a unique private
`public-links-before-UUID.json`. The old launchers/installations stay usable at
their original absolute paths. Public-link migration is not MCP reauthorization:
bindings to the old installation remain there. Reconfiguring them requires the
existing explicit A3/A4 authorization workflow; no IDs or grants are transferred.
Unknown/incompatible installations, regular public files and edited management
launchers are preserved and rejected for automatic migration. No database is moved
or consolidated. Application, workspace and integration resources stay separate.

## Private GitHub Release distribution and trust

The repository configured in the release tool is `ikatz87/cerebro-next`. Release publication and
repository visibility changes require separate owner authorization; A5 does neither.
Prepare artifacts locally from a clean committed task branch with the existing
reviewed offline wheelhouse and runtime archives:

```sh
.venv/bin/python -I scripts/multiarch_bundle.py build \
  --source-branch feature/a5-dist1-installation \
  --wheel-source .artifacts/port4/wheels --runtime-source .artifacts/dist1/runtimes
python3 -I scripts/release_assets.py prepare \
  --release-directory .artifacts/dist1/candidates/ng-SOURCE_COMMIT --output /NEW/PRIVATE/assets
```

The builder verifies develop ancestry and clean source, builds one application
wheel shared by both architectures, and never overwrites candidates or changes
Next selection. `prepare` verifies each sealed DIST-1 bundle and produces stable
sorted `cerebro-<commit>-linux-<architecture>.tar.gz` assets (fixed metadata/timestamps), `release-assets.json`, archive
checksums and standalone `cerebro-download.py` with its digest. Repeating
preparation into another new destination produces byte-identical archives. The
source commit, per-platform runtime/dependency locks, archive digests and **bundle**
digests are distinct and recorded. No credentials enter artifacts or logs.

After an owner separately authorizes publishing a Release, its assets may be
uploaded through normal GitHub tooling. The owner must communicate the expected
archive digest and trusted helper digest through an independently trusted channel
(or an equivalent reviewed signature/attestation policy). Hashes here establish
integrity relative to that trusted value; they do not themselves authenticate a
publisher. A GitHub checksum fetched from the same compromised Release is insufficient.

For retrieval, install GitHub CLI separately, use `gh auth login --hostname github.com`
with read access to the private repository, and obtain/verify the owner-provided
standalone download helper. Then:

```sh
python3 -I cerebro-download.py fetch --tag OWNER_APPROVED_TAG \
  --commit FULL_SOURCE_COMMIT --architecture x86_64 \
  --sha256 TRUSTED_ARCHIVE_SHA256 --output /NEW/PRIVATE/download
```

Use `--architecture aarch64` for ARM64. The helper uses authenticated
[`gh release download`](https://cli.github.com/manual/gh_release_download),
requires an exact tag/commit/asset/digest, suppresses raw credential/tool diagnostics,
verifies the archive **before** safe extraction, and never installs/executes it.
Its JSON result supplies `bundle` and the SHA-256 of `SHA256SUMS` for the installation
command above; this digest is trusted transitively through the verified archive.
Credentials stay in the user's [GitHub CLI authentication](https://cli.github.com/manual/gh_auth_login)
configuration/environment, never command arguments or bundle files. No live private
Release retrieval is claimed before a Release exists; tests simulate authenticated
GitHub CLI transport, access denial and integrity failures without network credentials.

## Evidence and limits

See [local verification](testing/A5_IMPLEMENTATION_REPORT.md),
[DIST-1 lifecycle](testing/DIST1_RUNTIME_LIFECYCLE.md) and bundled `REAL_TEST.txt`.
Local x86_64 runtime execution, modeled interruption/platform checks and aarch64
artifact preparation are distinct. Aarch64 hardware execution, VM/Hermes runtime
acceptance and A6 remain pending; no independent acceptance follows from local tests.
Graph Protocol 1.0.0, Native Tools, domain designs and Timeline remain unchanged.
