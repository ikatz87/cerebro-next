# A6.1-R1 — VM default workspace creation investigation

Status: **IMPLEMENTED — environment remediation applied with owner approval**.
Application defect classification: **not reproduced**. The reported failure is
reproduced and traced to an unsafe registry ancestor. Local and installed checks
are engineering evidence, not independent acceptance of the application.

## Actual VM evidence (2026-12-02)

SSH investigation preceded all repository edits. Installed DIST-1 management
status identifies `ng-86e406b22edcba16a551df4130c72ccaf033c21c` as the only active
installed candidate. Both `workspace create personal --yes` and
`workspace create business --yes` fail with `unsafe_permissions`.
The noninteractive SSH PATH omits the public launcher directory, so probes use
`/home/ilija/.local/bin/cerebro-next` explicitly.

| Path | Owner UID | Mode before remediation | Finding |
| --- | --- | --- | --- |
| `/home/ilija` | 1000 | 0750 | Passes workspace directory validation |
| `/home/ilija/.local` | 1000 | 0755 | No group/other write |
| `/home/ilija/.local/share` | 1000 | 0755 | No group/other write |
| `/home/ilija/.local/state` | 1000 | 0775 | Group write causes rejection |

XDG state/data overrides are absent. The actual registry destination is
`/home/ilija/.local/state/cerebro/workspaces.json`; default workspace destinations
are `/home/ilija/.local/share/cerebro/workspaces/{personal,business}`.
`/home/ilija/Cerebro` is not a default destination and does not exist.

The exact failure chain is `workspace_cli._register` → `workspaces.register` →
`_registry(write=True)` → `_mkdir(registry_path().parent)` → recursive
`_mkdir(/home/ilija/.local/state)` → `profiles._check_directory(private=False)`.
That check rejects a non-directory, a different owner, or `st_mode & 0o022`.
Here `0775 & 0022 == 0020`. An installed-interpreter diagnostic printed UID 1000,
mode 0775, `private=False`, and forbidden mask 0022 at the rejection, while
`profiles.resolve_workspace()` separately accepted `/home/ilija`.
No registry directory or default workspace was created by these failed attempts.

Creation uses its explicit/default destination, not CWD selection. Named list and
activation also do not require an unrelated CWD to be a valid workspace.
There is no confirmed CWD-validation defect to patch. Accepting this writable
ancestor would weaken the existing permission safeguard.

## Remediation and scope

The owner explicitly approved `chmod g-w /home/ilija/.local/state` in this
conversation. It changed only that directory from 0775 to 0755. Subsequent
installed-interpreter checks accept the real state/data ancestors. HOME remains
0750, the actual registry remains empty, and the installed candidate is unchanged.
No real personal/business workspace was created, no directory was manually
created as a workaround, and no application was reinstalled.

No application, installer, CLI, identity, MCP, or security-validation code changed.
The feature freeze is preserved. New regression cases cover the actual HOME/XDG
permission combination and administration from an unrelated invalid CWD.
There are no subagents or external/independent review claims.

## Verification

The installed candidate was exercised on the actual VM using its private Python
with `-I -B` and the public DIST-1 launcher. A temporary HOME with mode 0750 and
state ancestor 0775 reproduced both creation failures without registry/workspace
writes. With mode 0755 in that disposable fixture, both commands initialized the
default production modules successfully. Creation, listing both workspaces, and
named activation succeeded from an unrelated mode-0777 CWD. The temporary fixture
was removed. The real HOME and installed application were isolated from this test.

The first local/installed fixture mistakenly let the process umask make its
`.local` ancestor group-writable too. The fixture now sets `.local` to the VM's
observed 0755 explicitly; no production code was changed to address that test
setup failure. The final workspace regression passed: 270 tests across
`test_workspace_registry.py`, `test_workspace_initialization.py`,
`test_workspace_isolation.py`, `test_workspace_help.py`, and
`test_workspace_cli.py`. Together with the CLI/MCP checks below, 323 tests passed.
Pytest reported an existing AnyIO plugin deprecation warning; no final failures
or skips occurred. The full application suite was not run for this test/document
change with no application code modification.

The installed manager's `verify-runtimes` passed after remediation. Local
`tests/test_next_cli.py` and `tests/test_mcp_bindings.py` passed (53 tests).
`ruff check tests/test_workspace_registry.py` and `git diff --check` passed.
`./copy_to_vm.sh --print` verified the existing selected format-4 x86_64 bundle,
SHA256SUMS digest
`a0c8676c7e4809b93a6165394eaba6a38d4ea80f3e802de61e5a60495b53b7d7`,
without transfer or selection changes.

An actual create in the real user registry remains an owner-run acceptance step.
No new candidate or transfer is required: the task's rebuild/transfer condition
requires a confirmed and corrected application defect. The selected Next and
installed DIST-1 identity remains `ng-86e406b22edcba16a551df4130c72ccaf033c21c`.
The sealed candidate and its tester context were not changed.
