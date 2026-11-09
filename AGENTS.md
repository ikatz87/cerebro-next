# Repository Guidelines

## Project Structure & Module Organization

Cerebro is a Python Linux CLI. `cerebro/core/` contains the router and legacy service lifecycle; `scripts/` contains CLI packaging and installation tools; `tests/` contains isolated regression and installation tests. `pyproject.toml` defines the application package. Git metadata is unavailable in this workspace. Follow `PRODUCT.md` and `ROADMAP.md` for delivery order; complete CLI packaging before module lifecycle, Contacts, or Skills.

For initial development, group source code by feature or module. Keep tests alongside the relevant code or in a dedicated `tests/` directory, following the chosen framework. Place shared static assets in `assets/` only when needed. Document entry points and directory responsibilities in `README.md`.

## Build, Test, and Development Commands

Use Python 3.12 or later and a project-local virtual environment. Install `requirements-dev.txt` and the runtime requirements documented in `README.md`. Run `.venv/bin/python -m pytest -q`, `.venv/bin/python -m ruff check`, and `bash -n install.sh`. See `README.md` for bundle creation and disposable CLI installation commands. Never run real service installation or cleanup as a test.

## Coding Style & Naming Conventions

Use English for code, comments, and documentation. Follow the selected language’s standard conventions and configure its formatter and linter before adding substantial code. Keep indentation consistent within each file. Prefer descriptive names, small modules, explicit interfaces, and minimal dependencies.

## Testing Guidelines

Use pytest for behavior and regression tests. Installation tests must use disposable directories, offline wheelhouses, and mocked service operations; never personal data or system destinations. Verify the installed CLI outside the source checkout. No coverage threshold is defined. Report unavailable checks separately from passing checks.

## Commit & Pull Request Guidelines

No Git history is available to establish existing commit conventions. Once Git is initialized, use task-specific branches and concise, imperative commit subjects, such as `Add configuration validation`. Keep commits focused.

Pull requests should describe the problem, implementation, verification results, and remaining limitations. Link relevant issues and include screenshots for visible interface changes. Preserve unrelated contributor changes.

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
