# First module delivery workflow

## Goal and ownership

Hermes calls the global Cerebro CLI to store structured contacts in a workspace's
SQLite database instead of Markdown files. The CLI routes operations; Contacts
owns its schema, validation, and records. Other future modules will own separate
databases. This workflow implements the first slice of milestones 2 and 3, not
automatic Skill installation or strict isolation between same-user agents.

Implementation ownership: backend owns profile validation and Contacts storage;
the orchestrator owns CLI integration and documentation; QA owns module regression
tests and independent verification; Security reviews the actual profile boundary.
Existing contributor changes must be preserved. No system installation or real
personal contacts are used during development.

## User and agent flow

1. The user authorizes Contacts installation in a named workspace.
2. Hermes enters that workspace and invokes `cerebro register` to create the
   profile explicitly, without installing a module. Repeated registration
   preserves existing metadata and Contacts data. Then Hermes invokes
   `cerebro install contacts`. Without registration the CLI returns
   `profile_not_registered` and instructs the user to run `cerebro register`;
   it does not create files or prompt for installation. With registration,
   the CLI displays the resolved target and asks for confirmation. `--yes` is
   available for a previously authorized target and disposable automated tests;
   it does not replace the user's authorization.
3. Cerebro creates `.cerebro/contacts.sqlite3`, with private filesystem
   permissions and installation metadata bound to the canonical workspace path
   and Linux user. Reinstallation validates the existing database and preserves
   records. No global database or automatic parent-directory search is used.
4. The user supplies a name, surname, and phone number. Hermes calls:

   ```bash
   cerebro contacts create -n Marija -s Pavlovic --phone '+381601234567'
   ```

   The number is illustrative. Missing data must be requested, not invented.
5. Contacts validates the input, writes through parameterized SQL, and returns a
   JSON result with the persisted record ID. Exact duplicates are rejected.
6. Hermes can call `cerebro contacts list` to verify persistence. Another
   workspace has independent records if installed, or receives an error if not.

Only invocation from the installed workspace root is supported initially.
Standard command help is globally visible; data access requires installation in
the current workspace. Module removal, contact deletion, search, aliases `i` and
`--install`, `mini`, and agent Skill automation are deferred.

## Delivery and acceptance gates

1. Agree on the root binding and database contract before integration.
2. Implement private local storage, transactional initialization, schema checks,
   idempotent installation, input validation, create, and list.
3. Integrate static bundled commands and JSON operation results. New module
   commands must bypass legacy dynamic Skill discovery.
4. Run regression tests in disposable directories: persistence, separate
   profiles, absent installation, root mismatch after copying, nested directory
   denial, invalid input, duplicates, corruption, unsafe permissions, and links.
5. Build a fresh CLI bundle including the user `install.sh` and install it with
   `bash /path/to/bundle/install.sh` into disposable directories; run the new
   commands outside the checkout. Run full pytest, Ruff, and shell syntax checks.
6. Complete independent QA and Security review; resolve blocking findings and
   repeat relevant checks before reporting VERIFIED.
7. Update `REAL_TEST.txt` with the fresh bundle path, transfer, installation, and
   test commands for each manual test delivery. Give Hermes the command
   instructions for a user-authorized trial. Production
   deployment and installation into a real personal workspace are separate steps.

## Security limits and follow-up

Root binding prevents accidental cross-profile selection through Cerebro. Linux
ownership and private managed paths protect against other ordinary users; they
do not authenticate separate agents running under the same Linux account. Such
agents may access files directly or alter local metadata. Do not claim otherwise.

Before sensitive real data is stored, revisit OS-level agent isolation, access
credentials, encryption, and key handling. A password hash alone does not protect
database files. Concurrent malicious replacement of paths by the same account is
outside the first slice's isolation guarantee. Keep this item in the roadmap;
no automatic notification has been scheduled.
