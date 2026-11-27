# NG1 functional acceptance checkpoint

NG1 is **functionally accepted within the independently tested VM scope**.
The project owner reported 11 PASS, 0 FAIL, 0 BLOCKED, 0 confirmed application
defects, and an ACCEPT recommendation.

| Evidence | Verified identity |
| --- | --- |
| Accepted installation | `ng-960d86c564d7ad74a72c2a079df0eb33231d0df6` |
| Source commit | `960d86c564d7ad74a72c2a079df0eb33231d0df6` |
| Candidate manifest | format 2, `cerebro-next-development`, `cerebro-next` 0.4.28 |
| Application wheel SHA-256 | `2b3a9de65edcde276ca58f137529566f5435d91dc3f767837f2160babb8350ce` |
| SHA256SUMS SHA-256 | `5c77910e72e7150013da6dc68f274b5fe3e64f2f0966a290256ffd07674809d6` |

The checksummed local Git bundle restores the exact source commit. The local
candidate inventory, application wheel and pinned requirements were verified
against the selected candidate's recorded SHA-256 and manifest. The independent
report is stored on the VM at
`/home/ilija/profiles/ilija/cerebro_next/testing/NG1_ACCEPTANCE.md`. This
checkpoint records the owner-provided results. The report file itself was
unavailable in the development environment.

The [native tool guide](../NATIVE_TOOLS_NG1.md) records the installed launcher,
explicit Notes setup, interpreter discovery and existing tag normalization.
Hermes native plugin acceptance is a separate NG2 activity.
