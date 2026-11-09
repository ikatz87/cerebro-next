# Cerebro Product Direction

## Purpose

Cerebro is a Linux engine that agents and people use through one globally
available terminal command. It provides predefined, optional modules through
the same interface. The first module will be Contacts.

The immediate problem is making Cerebro a properly installable application:
install it once, then run `cerebro --help` from any working directory without
requiring the source checkout. A background service is not a prerequisite for
this first milestone.

`cerebro --help` is only the help command, not the whole application. The global
CLI accepts commands and arguments from users and agents; permission to run the
command does not imply permission to access another profile's documents.

## Application and module behavior

- Cerebro releases include the predefined module packages. Later releases can
  introduce more modules; no remote module registry is required.
- Bundling a module with Cerebro does not activate it for every workspace.
- The user chooses a directory, enters it, and runs `cerebro install contacts`.
  Contacts is installed or initialized for that directory with its own local
  persistent SQL database. Exact database layout and engine remain to be decided.
- For example, running the command in `/home/ilija/cerebro/` binds the module
  installation to the project/profile rooted there. This supersedes the earlier
  HERMES_HOME-only targeting proposal. Exact rules for recognizing the profile
  root when running commands in subdirectories remain to be defined.
- Module use follows the shared command interface, such as
  `cerebro contacts --help`, `cerebro contacts add`, and
  `cerebro contacts remove`. These are intended commands, not existing features.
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

## Profile ownership and isolation

- A profile represents the selected project's local workspace and its data.
  Module installation records this association; later operations must target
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
  lifecycle milestone. No such isolation is implemented or verified yet.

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
3. **Contacts.** Implement the first working module with persistent SQL storage,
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

The user resumed development on 2026-11-09. Work is authorized on milestone 1:
the installable CLI. Complete and verify that milestone before starting module
lifecycle, Contacts, or agent Skills.

This document records the agreed direction, not completed functionality.
The existing code is a legacy service-management and cleanup foundation.
The legacy service installer still depends on a missing systemd template.
The separate CLI packaging flow is implemented and locally verified; see
`ROADMAP.md` for checks and limitations. Module lifecycle,
Contacts, and the Skill workflow remain to be implemented.
