# Tester model: start here

This bundle includes the application wheels, offline installer and the project
context needed for independent VM acceptance. Read the bundled files; developer
machine paths in reports are provenance, not paths to inspect on the VM.

## Reading order

1. `REAL_TEST.txt`: exact candidate/version/hash, current acceptance commands,
   actual local results, known failures and remaining VM checks. This is the
   primary test plan; a successful local test is not a VM PASS.
2. `README.md`: installation, CLI commands, options and supported workflows.
3. `PRODUCT.md` and `ROADMAP.md`: requirements, implemented scope and deferred work.
4. Relevant files under `docs/`: current architecture and module protocols.
   For B5.3 installation and supported rollback, see
   `docs/testing/INSTALLATION.md`. Installer fault injection and migration
   verification are developer responsibilities.
   For module integration, start with `docs/graph/PROTOCOL_V1.md` and
   `docs/modules/MODULE_AUTHORING.md` for frozen Graph Protocol 1.0.0.
   For Graph maintenance, start with `docs/graph/INTEGRITY.md` and
   `docs/graph/RECOVERY.md`; purge remains proposed only in `PURGE_DESIGN.md`.
   For context, read `docs/graph/TRAVERSAL.md`, then `docs/graph/RELATIONSHIPS.md` and
   `docs/graph/ENTITY_PROTOCOL.md`. `FOUNDATION.md` is historical context.
   Learning design documents describe future work as well as implemented scope.
   For B5.2, read `docs/bills/B5.2.md` and `docs/testing/WORKSPACE_RECOVERY.md`.
   For earlier Bills behavior, read `docs/bills/B4C.md` for comparisons,
   `docs/bills/B4B.md` for underlying statistics, and consult `docs/bills/B4A.md` for providers and payment metadata. Use
   `docs/bills/B3.md`, `docs/bills/B2.md` and `docs/bills/B1.md` for prior behavior.
5. `WORKFLOW.md`: verification/reporting rules and the distinction between
   modeled installation, installed-wheel checks and actual VM acceptance.

## Run the bundled example module

After installing the wheel, run the test with the Python in the engine prefix:

```sh
PREFIX=/path/to/engine-prefix
ACTIVE=$(readlink -- "$PREFIX/current")
"$PREFIX/$ACTIVE/bin/python" -I /path/to/bundle/protocol-example/run_vm_example.py
```

The script uses private temporary data and registers `example_inventory` inside
the test process. It prints PASS after verifying the shared installer, opaque
IDs, relationships, soft delete/restore and backed-up repair. It needs no source
checkout or pytest. Normal `cerebro modules list` excludes this fixture.

## Testing and reporting

- Follow the current `REAL_TEST.txt`, verify `cerebro --version` and the application
  wheel SHA-256 before testing. Install using the bundled `install.sh` according to
  its help and the current plan, not a developer checkout or an older VM bundle.
- Use a private disposable workspace for application acceptance. Use the
  public `cerebro` and `cerebro-workspace` commands to exercise the installed
  features. The owner controls transfer and installation. The transfer refuses
  an existing VM destination.
- Check actual CLI help/JSON before deciding that a command contract is broken.
  Graph `nodes get` accepts a Graph node UID; `nodes resolve` accepts a module-local
  reference. Contacts and Graph relationship soft-delete use y/yes confirmation;
  module uninstall uses DELETE. Different identifiers/confirmations are intentional.
- Distinguish installation/environment blockers, pre-existing failures, genuine
  regressions and unsupported future features. Do not invent Learning entities or
  require a deferred feature solely because an architecture document mentions it.
- Report the exact candidate/version, commands, exit codes, expected versus actual
  behavior and concise evidence. Separate PASS, FAIL, BLOCKED and untested cases.
  Do not claim independent/Hermes or VM acceptance without actually performing it.

Every build contains this context. On the development computer `copy_to_vm.sh`
refreshes these documents from the checkout before actual SSH/SCP; `--print` only
shows the planned transfer. Wheels and installers are not changed by that refresh.
