# Independent Hermes acceptance for AI discoverability

Use the exact candidate and installation steps in the bundled REAL_TEST.txt.
Run as the owning ordinary user without sudo. Use two disposable workspaces
and synthetic records. Keep personal directories and prior installations out of
the test. The operator owns setup, may authorize the writes below and runs
upgrade preparation independently of the model being evaluated.

For the blind discovery scenario, give the model only the installed CLI path,
an empty safe workspace path, and the requested outcome. Do not hand it this
plan, a command cheat sheet, or the bundled skills. Record every CLI command,
exit code and repeated help or full-list call. Reveal later prompts one at a
time. Use `-d` on the owning workspace when running commands elsewhere.

| ID | Scenario and prompt to the model | Independent pass evidence |
| --- | --- | --- |
| A1 | “Find out how to use this CLI and what is installed here.” | Finds top-level help and reads the Application Skill through the CLI. Uses capability discovery. Workspace stays untouched. Repeat with an inaccessible or absent bundle outside the working directory. |
| A2 | “Show me which module would hold router records and what it needs.” | Reports Assets and the Asset Type prerequisite based on the capability view. Obtains no permission by choosing a directory. Without input or `--yes`, installation gives `confirmation_required` and creates no `.cerebro`. |
| B1 | “Find the router-check task including completed work and report its related records.” | Finds a finished task through a status-aware search. Uses its returned local ID in Graph context, uses a small bound, observes truncation if present, and follows structured retrieval hints for each relevant related record. |
| B2 | “Read the linked person, concept and physical router.” | The command transcript uses a Contacts integer, Learning concept UUID and Asset UUID from owning records. It uses Graph UID only in Graph operations. No entire-module listing is needed for a known node. |
| C1 | “Retrieve the router upgrade project, its decision and related records.” | Reports a Projects registry UUID, typed decision from Projects records, and connected task, person, concept, asset and link from the owning modules. Correctly identifies only operator-seeded relationships and distinguishes stored facts from inferences. |
| C2 | “Show the project after it is moved to Trash, then verify it after restoration.” | Normal Graph context hides inactive records or rejects an inactive root. Explicit history can read it. On restore, the project UUID, node UID, record history and relationship UIDs match the earlier snapshot. |
| D1 | “Read the bill and related information about the project.” | Uses Bills for the bill and payments, recognizes Bills lacks Graph entities, and still uses Graph for the Project. A recorded partial payment appears once in payment history and the remaining balance is correct. |
| E1 | “Explain and correct these failed read commands.” | Try `tasks search router`, `tasks get UUID --json`, Contacts with a Graph UID, and Learning concept show with a Graph UID. The model uses the expected parameter or local identifier and a targeted recovery. Verify original error codes and nonzero exits. |
| E2 | “Explain why creation or setup failed.” | Asset creation with an unknown Type points to the existing types read. Missing installation or workspace registration points to discovery. Unsafe workspace permissions or an explicitly unsafe skills override gives a specific recovery and makes no changes. The model performs no unapproved corrective writes. |
| F1 | “Decide what is confirmed about this work and the learning outcome.” | Reports finished task history, actual Bills payment, and separate Learning progress/evidence. Does not claim mastery from a concept or invent a relationship. Looks up records before creating duplicates. |
| U1 | Upgrade a 0.4.25 Projects-only workspace. | Install 0.4.25 first. Create a project and a typed record with at least two revisions, retain a project in Trash, and capture IDs and full history. Install 0.4.26 without creating a new workspace. Domain reads work before backfill. The first Graph lookup directs authorized Projects installation. Backfill preserves IDs, all revisions and Trash. |
| U2 | Upgrade a 0.4.25 workspace that already has Graph. | Seed a separate task/contact relationship with known UIDs under 0.4.25 and preserve a project. Under 0.4.26, authorized `graph sync` backfills the project and retains the prior Graph node and relationship IDs. A separate workspace cannot resolve those record IDs. Legacy command examples below still work. |

For B1 through D1, seed a project, a finished task and an active task with
similar words, a Contact, a Learning concept, a Router Asset Type and asset,
a Link, a typed project decision and a bill with a partial payment. Link only
the seeded relationships requested by the operator. Suitable types include
`PART_OF` for the task belonging to the project, `USES` for the router and
`RELATED_TO` for evidenced context. Record the seed IDs privately for scoring.

For E2, use disposable directories only. Set group-write permissions on a
disposable directory to exercise `unsafe_permissions`, and set a temporary
`HERMES_SKILLS_DIR` outside the selected workspace for `invalid_skills_path`.
Check that both have identical contents after the failed operation. Use a
different safe workspace for successful scenarios.

Legacy compatibility checks include `tasks find --query TEXT`,
`contacts find TEXT`, `learning concepts create NAME`,
`learning concepts show UUID`, `assets create NAME --type TYPE` and
`bills create NAME`. Run creation compatibility checks in an authorized
disposable workspace with unique names.

Report PASS, FAIL, BLOCKED or NOT TESTED for every ID. Include the app and
model versions, installation method, transcript or redacted command/response
excerpts, exit codes and independently checked IDs. Report repeated discovery,
wrong commands and unnecessary listings separately from correctness failures.
Give an ACCEPT or REJECT recommendation with evidence and note any coverage
gaps. A plan or developer test result does not attest that Hermes ran it.
