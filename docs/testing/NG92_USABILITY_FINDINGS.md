# NG9.2 non-blocking usability findings

These owner-reported findings are separate from the
[ACCEPTED / VERIFIED MCP checkpoint](NG92_ACCEPTANCE_CHECKPOINT.md). Both remain
open for future triage and do not block NG9.2 closure.

| Finding | Classification | Follow-up |
| --- | --- | --- |
| CLI discovery inconsistencies | Non-blocking usability finding | Capture the exact command/help output and expected discovery behavior before proposing a focused correction. |
| Onboarding inconsistencies | Non-blocking usability finding | Capture the exact entry point, instructions and observed onboarding sequence before proposing a focused correction. |

The closure report identifies these categories but provides no exact command
transcripts or reproduction steps. No specific root cause, severity beyond
non-blocking, or application fix is inferred here. No implementation phase or
dependency upgrade is authorized by recording these findings.

The initial cwd-based workspace isolation test is excluded from this findings
list: it used an incorrect assumption about managed workspace selection and
was not an application defect. The corrected two-installation isolation test
passed independent VM acceptance.
