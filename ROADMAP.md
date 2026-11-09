# Cerebro Engine Development Roadmap

## Active Plan

The current product agreement is documented in [PRODUCT.md](PRODUCT.md).
It supersedes the former reminder-first proposal and the requirement to finish
a background service before delivering the CLI.

1. [x] Deliver and verify an installable Linux Cerebro CLI that works from any directory.
2. [ ] Bind optional bundled modules to the selected local profile; define ownership and verify prevention of cross-profile data access.
3. [ ] Implement Contacts with its own code, logic, schema, Skill definition, and local SQL database per profile.
4. [ ] Add the agent Skill, automatic Skill installation, and explicit approval workflow.

Work sequentially. Do not begin Contacts or Skill implementation before the
preceding milestones are complete. The following phases record previous work
and its verification limits; they are not the active delivery order.

Development resumed on 2026-11-09, starting with milestone 1.
The CLI accepts commands globally, while data operations must respect profile
ownership and Linux permissions. A working-directory check alone is not an
access-control boundary. The Skill definition belongs to each module; its
agent integration and automatic installation remain milestone 4.

## Milestone 1 verification — 2026-11-09

- Standard `cerebro-engine` wheel and `python -m cerebro` entry point, with
  `cerebro --version` and preserved service commands.
- Offline bundle includes all pinned runtime wheels and SHA256 requirements.
  A separate user installer creates a new private venv and isolated launcher;
  it needs neither the missing daemon nor a systemd template.
- Verified installation into disposable paths, execution outside the checkout,
  bundle relocation, quoted paths, import/Skill/pip configuration isolation,
  rejection of existing resources and symlink destinations, and rollback after
  a tampered wheel. Legacy service uninstall rejects the new layout.
- Full suite: **75 passed** on Python 3.12.3; Ruff and legacy shell syntax checks
  passed. Independent QA, Security, and DevOps reviews completed without
  unresolved blocking findings.
- Python and venv remain host prerequisites. No installation on a second Linux
  machine, real systemd lifecycle, online dependency vulnerability scan, or
  production deployment was performed. There is no usable Git repository here.
- The distributable is generated at `dist/cerebro-bundle/`; reproduce it with
  the commands in `README.md`. Automatic upgrades and user CLI removal are
  deferred. Module lifecycle, profile isolation, Contacts, and Skills remain
  future milestones.

## Purpose

Reduce cognitive load through simple, reliable, local assistance. Prefer fewer
features, quiet operation, and user control over personal data.

## Phase A: Core and Service Management

- [x] Reconstruct supplied Typer router and systemctl service-manager design.
- [ ] Independently verify the background engine and production runtime.

The source context reports Phase A complete in commit `5ffaadb`. Neither the
original repository nor that commit is present here; this is historical context,
not an independently verified completion claim.

## Phase B: Installation

- [x] Preserve the supplied shell installer baseline.
- [x] Refuse missing source/template inputs before privileged writes.
- [x] Require a specific Python 3.14 interpreter and isolate the CLI wrapper.
- [ ] Obtain the original service template and actual daemon entry point.
- [ ] Verify Python 3.14 execution, bundled dependencies, service isolation, and upgrades.
- [ ] Exercise installation in a disposable systemd VM.

The supplied context reports Phase B complete; production readiness remains
unverified in this workspace.

## Phase C: Lifecycle Cleanup

- [x] Validate cleanup plans before any mutation.
- [x] Preserve external personal data unless explicit purge is requested.
- [x] Reject unsafe paths and unverifiable user identities.
- [x] Verify idempotency, subprocess failures, and partial cleanup reporting in isolated tests.
- [x] Complete QA and security review of actual changes.
- [ ] Confirm real configuration, memory, and log locations with the owner.
- [ ] Verify the complete install → status → uninstall lifecycle in a VM.

Local verification uses Python 3.12 because Python 3.14 is unavailable here.
The earlier isolated cleanup test suite had 59 passing cases, and CLI uninstall dry-run and
installer shell syntax checks pass. This does not verify the production runtime,
real privilege dropping, or the systemd lifecycle. Recursive cleanup is not
transactional; a partial failure can require restoring CLI files from backup.

## Former Phase D: Superseded Proposal

The former reminder-first proposal is superseded by the installable CLI,
optional modules, Contacts, and Skill milestones above.
