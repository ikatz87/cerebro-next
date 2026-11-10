# Cerebro Product Direction

## Purpose

Cerebro is a local Linux CLI engine that connects an AI agent, initially Hermes,
to predefined, optional modules through one globally available terminal command.
Its purpose is to let the agent read and write structured records in module-owned
databases instead of storing those records in Markdown files. The first module
will be Contacts; other data domains can be added through later modules.

The agent interprets the user's request and calls Cerebro commands. Cerebro routes
those commands to the selected module, which owns validation, domain logic, and
database operations. Cerebro is not an AI assistant or language model itself.
People can also invoke the same commands directly for inspection and manual use.
The first implemented slice provides profile-bound Contacts installation,
creation, and listing with SQLite. Broader module operations remain planned.

The immediate problem is making Cerebro a properly installable application:
install it once, then run `cerebro --help` from any working directory without
requiring the source checkout. A background service is not a prerequisite for
this first milestone.

`cerebro --help` is only the help command, not the whole application. The global
CLI accepts commands and arguments from users and agents; permission to run the
command does not imply permission to access another profile's documents.

## Application and module behavior

- A standalone test-delivery helper can pull the newest completed bundle from a
  trusted development computer over SSH/SCP, then offer installation with a
  default-no prompt. Declining keeps the bundle for manual installation.
  Test installations use separate paths and do not overwrite an existing app;
  this is not automatic in-place update or automatic module registration.
- User CLI removal is an explicit application operation: `cerebro uninstall`
  validates the installed bundle manifest and running virtual environment,
  previews targets with `--dry-run`, and otherwise asks for confirmation.
  It removes the application and launcher while preserving external workspace
  profiles, Contacts data, and shell settings. Module/data deletion and automatic
  upgrades are separate work; this operation has no purge option.
- Cerebro releases include the predefined module packages. Later releases can
  introduce more modules; no remote module registry is required.
- Bundling a module with Cerebro does not activate it for every workspace.
- The user chooses a directory, enters it, and runs `cerebro register` to create
  its Cerebro profile explicitly. Registration creates private workspace metadata
  without installing modules. Then `cerebro install contacts` initializes the
  local SQLite database. Installation requires registration and tells an
  unregistered user to run `cerebro register`; it never creates a profile.
  Existing Contacts databases are preserved when registering an older workspace.
- For example, running the command in
  `/home/ilija/cerebro_personal/workspace` binds the module installation to the
  project/profile rooted there. This supersedes the earlier
  HERMES_HOME-only targeting proposal. Exact rules for recognizing the profile
  root when running commands in subdirectories remain to be defined.
- Module use follows the shared command interface, such as
  `cerebro contacts --help` and `cerebro contacts create`. Contact deletion is
  also intended; its exact command and record selection remain to be designed.
  Installation, help, and creation are implemented; deletion remains planned.
- Each module owns its domain behavior. The Cerebro CLI, application services,
  and module lifecycle management have separate responsibilities.
- Every module, including Contacts, has its own code, domain logic, Skill,
  database schema, and local SQL database. The project defines these components.
  Each profile has a separate instance of the module's data; a global Cerebro
  installation must not merge databases or share private data between profiles.
- Managed module code and persistent user data remain separate. Removing module
  code must preserve user data; deleting data is a separate explicit operation.
- The Contacts example demonstrates Typer commands, Rich output, help, duplicate
  handling, search, and file error handling. Its hardcoded `/opt/cerebro/catalog`
  storage and JSON database are illustrative legacy details, not the new storage
  contract. Corrupt data must not silently become an empty database.
- Human-readable output should be consistent across modules; agent-facing
  results should be predictable and machine-readable. Exact output options
  will be settled when the relevant step is implemented.

## First Hermes test and command ideas — 2026-11-09

The user asks Hermes to save a contact, for example Marija Pavlovic, and supplies
a phone number. Hermes should directly invoke the installed Contacts module:

```bash
cerebro contacts create --name Marija --surname Pavlovic --phone '+381601234567'
cerebro contacts create -n Marija -s Pavlovic --phone '+381601234567'
```

The phone number above is a placeholder. `--name`/`-n`, `--surname`/`-s`, and
`--phone` are implemented in the first slice. Hermes should use the module rather
than write a Markdown record. `cerebro contacts list` provides JSON readback for
the first persistence test.
Deleting contacts is a later module operation, not engine-specific domain logic.

The first implementation should be a small Contacts module with `create` and
SQLite persistence, sufficient to exercise real module installation and profile
binding. This minimal module may be implemented as part of milestone 2's test
slice; broader Contacts functionality remains milestone 3. Verify persisted
records in disposable SQLite databases before the first Hermes trial.

Keep `cerebro install contacts` as the working installation syntax. Alternatives
`cerebro --install contacts` and `cerebro i contacts`, plus a possible `mini`
installation option, are ideas only. Their syntax and meaning are undecided;
they must not be documented as available options.

The global CLI must not grant every workspace access to every module. After
installation in `/home/ilija/cerebro_personal/workspace`, Contacts commands
operate on that profile's database only. A separate workspace such as
`/home/ilija/cerebro_personal2` sees only its own database if Contacts is installed
there; otherwise its Contacts commands must fail without accessing the first
profile. Calling from outside an installed profile must not fall back to a
global or another profile's database. Subdirectory behavior remains undecided;
the initial target is invocation from the bound workspace root.

## Profile ownership and isolation

- A profile represents the selected project's local workspace and its data.
  Explicit registration records this association; later operations must target
  that profile's module instance and the data it owns.
- Through Cerebro, a profile may modify only its own managed documents and
  records. Requests that would access or modify another profile's private data,
  including through unsafe paths or links, must be rejected.
- A directory path identifies a workspace; it does not authenticate a user or
  agent. Implement profile authorization together with Linux filesystem
  ownership and permissions, not merely a current-directory check.
- Two agents running as the same Linux user normally share that user's file
  permissions. Strict protection against direct file access between such agents
  needs an additional isolation mechanism. Its design remains open; do not claim
  that directory-based profiles alone provide this protection.
- Verify profile boundaries with disposable profiles before accepting the module
  lifecycle milestone. The first slice implements path binding and filesystem
  checks; it does not provide strict isolation between agents sharing a UID.
- Future design reminder: revisit password-based access, credentials or hashes,
  and possible database encryption before claiming protection against direct
  file access. A hash alone does not protect database files; filesystem isolation
  and key management need separate design. These are possible future measures,
  not selected or implemented security features. Revisit this item when designing
  profile security and before storing sensitive real data; no automatic reminder
  has been scheduled.

## Agreed workflow

Complete one milestone before starting the next:

1. **Installable Cerebro application.** Build a self-contained local Linux
   package and installation flow. Verify `cerebro --help` from outside the
   checkout and exercise installation in disposable locations. Installation on
   another Linux machine must be reproducible. Do not require the missing daemon
   or systemd template just to use the CLI.
2. **Optional module lifecycle.** Establish how bundled modules are discovered,
   installed, and bound to a profile in a user-selected directory. Define profile
   ownership and access enforcement. Verify workspace isolation, denial of cross-
   profile operations, and preservation of user data using disposable directories.
   Include a minimal Contacts `create` operation backed by SQLite to test actual
   installation, profile binding, and persistence end to end.
3. **Contacts.** Expand the minimal module with persistent SQLite storage,
   help, and contact operations. Agree on the user's contact-management needs
   before adding functionality beyond the supplied example.
4. **Agent Skill and installation confirmation workflow.** After Contacts works,
   create the usage Skill and its automatic installation behavior, and finalize
   how an agent requests and passes the user's approval. The intended result is
   that an agent receives instructions for the installed module automatically.

Installation and repair still require explicit approval for the named module
and target directory. Deferring the confirmation interface does not authorize
an agent to invent consent or pass confirmation flags without approval.

## Working agreements

- Ask about the user's problem and desired experience in plain language.
  Resolve routine technical choices within the agreed scope.
- Build this implementation afresh; do not make progress depend on finding or
  reusing the previous module or the former Module Manager checkout.
- Do not introduce a web service, remote registry, generic plugin framework, or
  additional domain modules as part of the first milestones.
- Use disposable workspaces and databases for tests. Never use personal data.
- Verify actual behavior before marking milestones complete. Linux checks do
  not establish macOS or Windows support.
- Changes to system locations require the applicable user authorization.

## Current state

The user resumed development on 2026-11-09. Milestone 1, the installable CLI,
is locally verified. The user then authorized the first implementation slice:
profile-bound module installation with minimal SQLite Contacts for a Hermes test.
Installation, creation, and listing are implemented; see WORKFLOW.md for the flow
and ROADMAP.md for verification. No real personal profile has been installed as
part of development.

This document records the agreed direction, not completed functionality.
The existing code is a legacy service-management and cleanup foundation.
The legacy service installer still depends on a missing systemd template.
The separate CLI packaging flow is implemented and locally verified; see
`ROADMAP.md` for checks and limitations. Broader module lifecycle operations,
Contacts deletion/search, strict agent isolation, and the Skill workflow remain
to be implemented.
