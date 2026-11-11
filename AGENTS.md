# Repository Guidelines

## Project Structure & Module Organization

Cerebro is a Python Linux CLI. `cerebro/core/` contains the router and legacy service lifecycle; `scripts/` contains CLI packaging and installation tools; `tests/` contains isolated regression and installation tests. `pyproject.toml` defines the application package. Git is available; inspect the actual repository state before making changes. Follow `PRODUCT.md` and `ROADMAP.md` for delivery order; complete CLI packaging before module lifecycle, Contacts, or Skills.

For initial development, group source code by feature or module. Keep tests alongside the relevant code or in a dedicated `tests/` directory, following the chosen framework. Place shared static assets in `assets/` only when needed. Document entry points and directory responsibilities in `README.md`.

## Build, Test, and Development Commands

Use Python 3.12 or later and a project-local virtual environment. Install `requirements-dev.txt` and the runtime requirements documented in `README.md`. Run `.venv/bin/python -m pytest -q`, `.venv/bin/python -m ruff check`, and `bash -n install.sh`. See `README.md` for bundle creation and disposable CLI installation commands. Never run real service installation or cleanup as a test.

## Coding Style & Naming Conventions

Use English for code, comments, and documentation. Follow the selected language’s standard conventions and configure its formatter and linter before adding substantial code. Keep indentation consistent within each file. Prefer descriptive names, small modules, explicit interfaces, and minimal dependencies.

## Testing Guidelines

Use pytest for behavior and regression tests. Installation tests must use disposable directories, offline wheelhouses, and mocked service operations; never personal data or system destinations. Verify the installed CLI outside the source checkout. No coverage threshold is defined. Report unavailable checks separately from passing checks.

## Manual Test Bundle Delivery

For every user-requested manual, VM, or Hermes acceptance test after application
changes, build a fresh transferable bundle from the current source using
`scripts/build_bundle.py`. Every bundle must include the user CLI `install.sh`,
`install_cli.py`, application and runtime wheels, and hash-checked requirements.
The standard user installation command is `bash /path/to/bundle/install.sh`.
Never use the repository root's legacy service `install.sh` for this workflow.

Use a new output directory for each delivery; preserve existing bundles and
installed applications. Verify the shell entry point in disposable directories,
including CLI execution and relevant module operations outside the checkout.
Run the relevant automated checks before handing over the bundle. Update
`REAL_TEST.txt` with the exact new bundle path, transfer command, installation
command, and manual test steps. Report the delivered path and distinguish local
verification from tests actually executed on the target VM. Do not automatically
install into personal profiles, modify shell configuration, or overwrite an
existing installation. This delivery rule applies to manual acceptance tests;
ordinary unit-test runs do not require a separately published bundle.

## Current VM Transfer Script

Keep the repository-root `copy_to_vm.sh` as the single user entry point for
transferring the current delivery bundle to the test VM. After each application
change, distribution rebuild, or new version delivered for testing, build and
verify a fresh bundle and update the script's explicit bundle path. Keep
`REAL_TEST.txt` and `kopiranje-vm.txt` synchronized with that same delivery.
Never leave an older bundle selected or choose an arbitrary directory by mtime.
Validate the shell script and verify its SCP arguments with a local stub; do not
perform an SSH/SCP transfer unless the user explicitly requests execution.
The script must retain this destination unless the user changes it:
`ilija@192.168.122.86:/home/ilija/profiles/ilija/cerebro_personal/`.
Run it from the development computer. Preserve earlier bundles and applications;
if the same bundle already exists on the VM, stop rather than recopying over it.

## Commit & Pull Request Guidelines

Use Git throughout development, not only for large changes. Inspect
`git status`, the current branch, and relevant diffs before editing. Preserve
all pre-existing changes and staged files; never assume a clean working tree.

Create or reuse a task-specific branch before implementation. Never commit
directly to `main` or `master`. Use a new branch for an independent feature,
bug fix, refactor, packaging change, or documentation task. Related follow-up
work may stay on the same task branch.

Create local commits autonomously when a coherent task or independently
reviewable milestone is complete and its required checks and reviews pass.
Do not wait for a change to become large: small completed fixes also deserve
focused commits. For substantial work, use separate logical commits rather
than one mixed commit at the end. Before a risky refactor, preserve a verified
baseline in a commit if all included changes belong to the authorized task.
Never label an unverified checkpoint as verified.

Before every commit, review the full diff and staged diff, run applicable
checks, and stage only the intended task changes using explicit paths or
hunks. Never automatically use `git add .` or `git add -A`. If pre-existing
changes cannot be reliably separated from the task, leave them intact and
report that the commit was deferred rather than committing unrelated work.
Use concise, imperative English subjects, such as
`Add bundle shell installer` or `Fix contact validation`.

Local task branches and commits do not require repeated permission. Pushing,
merging into `main` or `master`, publishing releases, production deployment,
and destructive history operations require explicit user approval. Never
force-push, discard work, or rewrite shared history without that approval.
Do not commit secrets, virtual environments, generated bundles, databases,
or personal profile data. Report the branch and any commits created, or
explain why no commit was made.

Pull requests should describe the problem, implementation, verification results, and remaining limitations. Link relevant issues and include screenshots for visible interface changes. Preserve unrelated contributor changes.

## Main Branch Integration

Treat `main` (or `master` if that is the repository's main branch) as the
accepted project version. Integrate completed, tested, and reviewed features
at logical delivery milestones, not after every commit. Keep incomplete work
and changes with unresolved blocking defects on their task branches.

For application changes, follow this acceptance sequence:

1. Develop on a task branch and pass applicable automated checks and reviews.
2. Build and locally verify a fresh bundle, then provide the user with the
   updated `REAL_TEST.txt` instructions for a real Hermes/VM acceptance test.
3. Wait for the user's actual test results. Fix reported defects and repeat
   affected checks and the acceptance test as needed; never infer a pass.
4. After a successful acceptance test, request explicit approval to merge the
   identified task branch into the main branch. Agreement to this workflow
   does not authorize any particular merge.
5. After approval, integrate only the reviewed, committed task changes,
   resolve conflicts while preserving intended behavior, and rerun relevant
   checks on the integrated version. Report the outcome and any failures.

Documentation-only changes require content and diff checks rather than a
runtime bundle or VM test; approval is still required before merging them.
Merge, push, release publication, and deployment are separate actions.
Permission for one does not imply permission for the others. A local merge
does not update the VM installation or publish a release.

## Security & Configuration

Never commit credentials, tokens, or private keys. Document configuration using placeholder values. Validate external inputs and request explicit approval before destructive operations or production deployment.

## Project Autonomy & Permission Boundaries

You have full autonomy to work within the current project.

Rules:
- Do not ask for permission to create, modify, rename, or delete files within the project.
- Freely install project dependencies, Python packages in virtual environments, npm packages, and other project-local tools.
- Run commands, tests, builds, and development servers without asking.
- Fix errors independently and continue working without unnecessary interruptions.
- You may refactor or replace existing project code when necessary.
- Never modify, delete, or overwrite system files, OS configurations, system services, or files outside the project without my explicit approval.
- Never use sudo, install system-wide packages, or modify global configurations without asking first.
- Ask before destructive operations that could affect data outside the project.
- Prefer project-local installations whenever possible.
- Do not bypass sandbox restrictions or approval mechanisms.

Your default behavior should be: act independently within the project, ask permission only when crossing project or system boundaries.
