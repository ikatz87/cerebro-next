# Cerebro candidate testing

Start with the bundled `REAL_TEST.txt` for the exact artifact,
versions, SHA-256, local results and open acceptance checks. `README.md`
provides command discovery and short workflow examples.

## Operator

Transfer and installation require owner authorization. Verify the wheel hash,
then follow the disposable VM procedure in REAL_TEST.txt. The
installation guide in `docs/testing/INSTALLATION.md` covers upgrade, status,
reconciliation and rollback. Follow the
workspace recovery procedure in `docs/testing/WORKSPACE_RECOVERY.md` for backup
and restore. Use test destinations and workspaces separate from any shared
installation or persistent Hermes workspace.

## Hermes USER AI

After the operator makes the candidate available, run the USER AI checklist in
REAL_TEST.txt through the public CLI in the designated disposable workspace.
Start by running `cerebro skill` in an unregistered disposable workspace.
The bundle also carries the same Application Skill and the Graph Skill under
`docs/skills/`. Follow the independent plan named in REAL_TEST.txt.
The plans for 0.4.26 discoverability and AI-G/AI-H are
`docs/testing/HERMES_DISCOVERABILITY.md` and
`docs/testing/HERMES_ENTITY_DISCOVERY.md`. Use
command help and the examples in README.md. Report the version, commands,
exit codes, and PASS, FAIL or BLOCKED with concise evidence. The operator owns
application installation, engine upgrades and engine rollback. Use root help
for the selected workspace's available commands, `cerebro modules list` for
supported modules and installation status, and module-specific help for syntax.
Run the assigned checks as individual public CLI invocations.

The project context is bundled in README.md, PRODUCT.md, ROADMAP.md,
WORKFLOW.md and docs/. On the development computer, copy_to_vm.sh refreshes
these files before actual transfer. Its --print option shows the planned
transfer.
