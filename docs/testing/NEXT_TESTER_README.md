# UX007 source review and candidate handoff — 1.0.0a5

Start with `REAL_TEST.txt`. All UX007 results are pending independent Hermes
verification. The earlier installation instructions below are outside this
review. Do not install, replace or remove Cerebro or access an active profile.

Hermes runs source checks from the VM project directory with existing
dependencies. Keep the entire synthetic HOME, XDG paths, registry, temporary
files, Recovery and workspaces under `/home/ilija/.cerebro-ux007` (0700).
Use private fresh directories and a restrictive umask. Check the effective
paths and interpreter before running commands. Stop on conflicting state
or accidental selection of an existing workspace. Use only new databases
created through normal initialization. Never import personal data.

Review the test bodies before selecting cases. Start with
`tests/test_workspace_user.py`, the UX007 checks in
`tests/test_workspace_cli.py` and `tests/test_workspace_initialization.py`,
and the global and derived inventories in `tests/test_workspace_help.py`.
Keep legacy schema, installation, restore and unrelated scenarios out of
this trial. Check changed Python files with Ruff. For manual checks, use
the source entry point from the project directory with an explicit workspace
selector, for example

```sh
python -c 'import sys; from cerebro.next_cli import main; main(None, sys.argv[1:])' -d "$LAB_WORKSPACE" user --details --json
```

For `init`, use the exact empty synthetic directory as the working directory
with the reviewed source on PYTHONPATH and no selector. Repeat from a new
process. Follow `docs/user-guide/USER.sr.md` with synthetic
data. Use a real private terminal for setup. Verify that only the exact
personal `yes` commits a reviewed choice. Try Enter, EOF, a pipe, a stale
selection and a denied module. Confirm no automatic link, duplicate contact,
write on read, disclosure of hidden fields or change in the other workspace.
Check that a relationship grants nothing and the CLI starts no agent session.

Stop for Hermes source review before staging. Later, verify the reviewed Git
revision and transferred `ng-<full-commit>` candidate independently under
`review-tests/artifacts/` against the expected SHA-256, manifest, tester
context and selection from `scripts/next_candidate.py`. Record evidence
outside the sealed candidate. No installation is part of UX007.

## Earlier internal BTS clean-install candidate — 1.0.0a5

Start with `REAL_TEST.txt` at the repository or bundle root. It contains the
current checklist and pending verification status. In the repository, this
guide is `docs/testing/NEXT_TESTER_README.md`. The builder also places it at
the bundle root as `TESTER_README.md`.

A5.1 covers source only. No bundle or installed result is available from this
step. Ilija approves the full source commit, package preparation and VM trial
separately. Hermes performs all testing and handles the approved VM delivery.
The following steps are for later phases only.

## Prepare the candidate after build approval

Use the clean `feature/bts-schema-core` branch at the exact approved commit.
Replace `REVIEWED_FULL_COMMIT_SHA` with its full 40-character SHA. Supply the
existing local wheels and private runtime matching the x86_64 locks. Stop
on missing inputs or an existing output for this commit.

```sh
python3.12 -I scripts/multiarch_bundle.py build --internal-bts \
  --expected-source-commit REVIEWED_FULL_COMMIT_SHA \
  --wheel-source /path/to/locked-wheelhouse --runtime-source /path/to/locked-runtime
```

## Verify the delivered package

Use the unpacked `linux-x86_64` directory from the approved delivery on
Linux x86_64 with glibc 2.34 or newer. Obtain Ilija's expected SHA-256 of
`SHA256SUMS` through a trusted channel independent of the bundle. Substitute
those 64 lowercase hex digits for `OCEKIVANI_SHA256` in both commands below.
Use Python 3.12 and the verifier from the independently reviewed source to
authenticate the complete delivery, including `cerebro-install`, before
running any bundled code. A script cannot establish its own trust.

```sh
python3.12 -I /path/to/reviewed-source/scripts/multiarch_bundle.py verify --internal-bts \
  --bundle /putanja/do/linux-x86_64 --sha256 OCEKIVANI_SHA256
```

Compare the verified source commit to Ilija's approved full SHA. Require
format 4, `feature/bts-schema-core` in the verified `source.json`, Linux
x86_64 and exactly `1.0.0a5` in the manifest, installation pin and wheel
metadata. Stop on any missing approval, identity mismatch or failed check.

## Install once on a clean target

Confirm the target has no existing Cerebro installation. If one exists,
stop and preserve it and its data. No upgrade or parallel version is in
scope. With VM approval, replace the absolute path and digest in this
template and run once as the ordinary installing user from any directory.

```sh
/putanja/do/linux-x86_64/cerebro-install --sha256 OCEKIVANI_SHA256 --human
```

The script resolves its own directory and checks the digest of `SHA256SUMS`
before loading the private runtime or controller. It checks payload integrity
before installation. If the short commands are unavailable on PATH, system
launcher publication via `sudo` needs separate administrator approval. Stop
on missing approval, conflict or failure. Preserve diagnostics and any
private installation left by failed activation. Do not retry as root.

Expect `cerebro --version` to report `1.0.0a5` and
`cerebro-manage status --human` to report `Application installed.`
Record both results before any workspace operation.

## Initialize a separately approved workspace

Run `cerebro init` in the chosen private, disposable workspace. Check the
absolute path and confirm with `Y` only if its contents may enter Recovery.
Expect a workspace identity and built-in modules. User-module protection
requires a separate manual `cerebro definitions prepare-recovery` confirmation.
Keep automatic backup enabled for ordinary writes after enrollment. Grant
rights and confirm activation separately. Follow `REAL_TEST.txt` for the
coexistence example, restore limits and pending checks.

## Other delivery procedures

Git installation and legacy Next delivery are separate workflows. Neither
is a step or fallback for this trial.

Historical procedures and results remain in the original documents at commit
`0dfe1aa303690070611d88040b6982c922b6c738` (`REAL_TEST.txt` and
`docs/testing/NEXT_TESTER_README.md`).
