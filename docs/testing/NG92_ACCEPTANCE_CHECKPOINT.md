# NG9.2 independent MCP acceptance checkpoint

Status: **ACCEPTED / VERIFIED**.

The owner confirmed successful independent VM acceptance and instructed closure
of NG9.2. Hermes functional acceptance using `gemma4:26b` also passed. This
record preserves the owner-reported evidence; it does not claim a new local
VM execution, automated agent review, or archival of an unavailable raw report.

## Accepted artifact

| Identity | Value |
| --- | --- |
| Candidate | `ng-0b97ef2fa0f4cb574f062d78f4a91fc4ac643086` |
| Candidate source commit | `0b97ef2fa0f4cb574f062d78f4a91fc4ac643086` |
| MCP implementation commit | `ef65347bee789e653ffd465dbeacebd478abe214` |
| Distribution | `cerebro-next` 0.4.28, manifest format 2 |
| SHA256SUMS SHA-256 | `e29bd2f817245bf791ae40ac47378c35fe7ff5c8d42725f25d9231d0bed470cf` |
| Application wheel SHA-256 | `526a23ed250b9598a987a0fa6d322973471bfcc7f6ede176e3cd67ea52ca42f2` |
| Requirements SHA-256 | `4590430c3768a951a6ffe75a71c6f2949c52852d3a6fbddc8d6dd0941ad5c4ed` |

The sealed candidate and its selector remain unchanged. This later documentation
checkpoint is maintained outside that artifact. Its bundled pre-acceptance
tester context is historical and is superseded by this acceptance record;
do not refresh or rebuild the candidate to change that context.

## Independent results

| Final VM result | Owner-confirmed value |
| --- | --- |
| FINAL_ACCEPTANCE | PASS |
| PASS | 6 |
| FAIL | 0 |
| SKIP | 0 |
| Disposable cleanup | PASS |
| Hermes functional acceptance | PASS with `gemma4:26b` |

Verified within the reported scope:

- MCP stdio transport and tool discovery: 38 read-only and 84 read/write tools.
- Authorized create, search, get and update.
- Identity preservation and persistence.
- Managed workspace binding.
- Bidirectional workspace isolation through two separate managed installations
  and their private MCP launchers.
- Module filtering, including exact discovered tool names and counts.
- Direct unauthorized write protection in read-only mode.
- Workspace integrity and cleanup of disposable resources.

Tool counts identify this accepted candidate's observed inventory. They do not
introduce a fixed production Registry or adapter limit.

## Corrected isolation test assumption

The initial test expected changing cwd, or passing a different `--directory`,
to select another workspace through the same managed Next launcher. That was
an **incorrect test assumption, not an application defect**.

The supported architecture binds each managed installation to its workspace.
The VM testing installation uses
`/home/ilija/profiles/ilija/cerebro_next/user_workspace`; changing cwd does not
change it, and explicit selection of another workspace is rejected. The completed
two-installation test verifies bidirectional isolation under this contract.
No workspace-selection feature or application fix is required by this closure.

## Remaining work and limits

CLI discovery and onboarding inconsistencies are recorded separately as
[non-blocking usability findings](NG92_USABILITY_FINDINGS.md). They do not reopen
NG9.2 acceptance or authorize changes to the accepted payload.

The offline inventory remains limited to Linux x86_64, CPython 3.12 and the
included native wheels' platform requirements, including glibc 2.34+. Other
platforms are not certified. The existing AnyIO/pytest warning concerns the test
plugin's deprecated pytest import; the runtime does not load that plugin.

NG9.3 is **NOT STARTED** and requires a separately authorized scope. NG6.2.1
remains ACCEPTED / FEATURE FROZEN. The existing NG6.3 follow-up remains pending;
final branding and repository consolidation remain planned for NG11.

This closure changes documentation only. No application source, configuration,
sealed artifact, dependency, or selector is changed, and no regression suite,
candidate build, VM transfer, or new model run is performed.
