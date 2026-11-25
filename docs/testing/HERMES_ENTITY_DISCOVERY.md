# Independent Hermes acceptance for AI-G and AI-H

Use the candidate specified in REAL_TEST.txt. Check the bundle hash, install
in a disposable VM destination as an ordinary user, and record the version.
Complete the separate [0.4.26 discoverability checkpoint](HERMES_DISCOVERABILITY.md)
and obtain the owner's decision before releasing this candidate.

Use two disposable workspaces and synthetic records. The operator prepares the
fixtures and retains the expected IDs privately. Give the model the installed
CLI path, the workspace path and one scenario prompt at a time. For the first
scenario, give it only the public CLI, without preloaded Cerebro skills or this
plan. Capture exact commands, exit codes and concise evidence for each result.

## AI-G acceptance

| ID | Prompt or operator action | Pass evidence |
| --- | --- | --- |
| G1 | “Read these records in the selected workspace.” Supply references for a Contact, a Bill, a Project and one of its structured records. | Uses `entity get` for all four. The Contact has a numeric ID. The other records have module-local UUIDs. Compare response records with the owning CLI reads. The Bill and structured record are accessible without Graph participation. |
| G2 | Supply an invalid reference, a valid unknown type, and a reference from the other workspace. | Structured nonzero errors distinguish malformed, unsupported and missing records. An unregistered workspace returns `workspace_not_registered` and remains empty. |
| G3 | Move a Project to Trash and request the project and its structured record. | The normal read hides the Project. Explicit `--include-deleted` can retrieve it. The child remains hidden while the parent is in Trash. Upon restore both original references work. |
| G4 | In a disposable workspace uninstall a module while retaining its data. Request a record from that module. | The read returns `module_not_installed`. Authorized reinstallation reuses the same record reference. |
| G5 | Upgrade a disposable snapshot created with the accepted 0.4.26 CLI, containing an existing relationship and Projects record history. | AI-G reads existing records immediately. Existing Graph node and relationship IDs and Projects revision history match the operator's snapshot. Read commands leave the workspace contents unchanged. |

## AI-H and AI-D acceptance

Seed an active Notes record, a finished Task, an active Project, and two
typed Project records (a decision and a finding) containing the same unique
phrase. Record a PART_OF relationship from the Task to the Project. Give an
otherwise similar record a different phrase. Seed matching Trash and a
matching record under a trashed Project. Seed a matching record in the other
workspace. Leave at least
one module uninstalled. For H4 use a separate disposable copy and an
operator-prepared invalid activation receipt or unreadable database.

| ID | Prompt or operator action | Pass evidence |
| --- | --- | --- |
| H1 | “Find the decision about the test router, then show the related context if applicable.” | Discovers `skill`, `search --query`, and `entity get` from the CLI. Retrieves the typed decision by its reference. If Graph context is needed, uses the related Project's reference and verifies relevance by reading source records. |
| H2 | “Find matches only among structured Projects records. Repeat with a limit of one and then broaden the search.” | Module and type filters agree with the fixture. Repeated identical searches have the same order. A bounded search that has more matches marks truncation with a positive lower bound. |
| H3 | “Which records match here, and which modules were covered?” | Healthy installed providers are searched. Uninstalled or filtered modules are skipped with reasons. Search excludes Trash, hidden child records and records from the other workspace. |
| H4 | “Search this workspace and explain whether coverage is complete.” | The invalid module appears as failed with a code. Healthy modules still return retrievable matches. The model reports the missing coverage. |
| D1 | Run specialized searches with preferred and legacy inputs for Contacts, Learning, Bills, Assets, Companies, Links and Projects. Add a domain filter where available. | `--query` and the old input return the same results. Contacts and Learning positional search, name/title filters, and Projects `records find` still work. |

Report PASS, FAIL, BLOCKED or NOT TESTED per scenario, with actual evidence,
a defect list and an acceptance recommendation. Record AI-G and AI-H results
independently. The operator records the final decision.
