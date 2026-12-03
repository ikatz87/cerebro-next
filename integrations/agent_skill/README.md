# CT-02 profile-local Cerebro Agent Skill integration

Standalone integration tooling, outside Cerebro Engine and its sealed candidates.
Skill release **ct01-996a065** contains 22 unchanged CT-01 documentation files from
`996a065272396604915f9fe3375f23b7f5991cad`. [release.json](release.json) pins every
installed file. Maintainer validator scripts are not installed into agent profiles.
Repository-only links in maintainer references require the source checkout;
operational guidance and nested module references are included in the sidecar.
The main guide is identical for read/write and read-only connections: effective
permissions always come from Cerebro capabilities and server enforcement.

## Hermes findings and compatibility boundary

The inspected Hermes source is pinned in [hermes-contract.json](hermes-contract.json)
at `d923a5eb487a17c0a68801bba9ef0f56c81040a8`, the existing lab's 0.22.2 source.
The installer checks the exact hashes of twelve relevant source files before
calling the existing Hermes interpreter. A different source is unsupported until
reviewed; do not bypass the check or claim a broad version range. Source must be
a trusted owner-selected existing checkout, with its existing dependencies.
The fingerprint checks compatibility/integrity, not publisher authenticity.

Upstream sources inspected:

- [Profile paths](https://github.com/NousResearch/hermes-agent/blob/d923a5eb487a17c0a68801bba9ef0f56c81040a8/hermes_cli/profiles.py): default profile is the Hermes root; named profiles live under `ROOT/profiles/NAME`.
- [Skill discovery/view](https://github.com/NousResearch/hermes-agent/blob/d923a5eb487a17c0a68801bba9ef0f56c81040a8/tools/skills_tool.py): profile-local `HERMES_HOME/skills`; the catalog exposes metadata, `skill_view` loads content. No PluginManager registration is required for a local directory skill.
- [Index and context construction](https://github.com/NousResearch/hermes-agent/blob/d923a5eb487a17c0a68801bba9ef0f56c81040a8/agent/prompt_builder.py): the skill index describes available skills; it does not insert their operating instructions.
- [Auto-load lifecycle](https://github.com/NousResearch/hermes-agent/blob/d923a5eb487a17c0a68801bba9ef0f56c81040a8/agent/system_prompt.py): `skills.auto_load` enters the stable system prefix before inference, once per ordinary agent lifecycle.
- [Rendering](https://github.com/NousResearch/hermes-agent/blob/d923a5eb487a17c0a68801bba9ef0f56c81040a8/agent/skill_commands.py): full main content plus supporting file **paths**, not every reference's content. Missing/disabled skills are skipped. Rebuilding a prompt does not reliably reload the cached skill; start a fresh session after changes.
- [Support directories](https://github.com/NousResearch/hermes-agent/blob/d923a5eb487a17c0a68801bba9ef0f56c81040a8/agent/skill_utils.py): references are not indexed as separate skills. The first `linked_files` reference listing is shallow; nested module paths remain directly readable with `skill_view(name="cerebro-agent", file_path="references/modules/contacts.md")`.

**Discovery alone does not guarantee policy delivery.** Install adds only the
`cerebro-agent` entry to profile `skills.auto_load`; it preserves other entries.
This makes the essential main guide available before the first model tool call
in supported ordinary CLI sessions. It is not a guarantee of model compliance.
Hermes can skip auto-load with `HERMES_IGNORE_RULES`, missing skill tools, disabled
skills, `skip_context_files` children/internal workers, loading errors or a different
same-name project skill. This integration does not change those host policies.
The installer refuses recognized ignored-rules/backend/managed selectors and checks
ordinary CLI skill-tool selection plus the actual managed package resolver.

Run from a neutral non-project directory, without session/toolset overrides, and
start a fresh ordinary CLI session. Project-scoped, gateway, resumed, delegated,
cron and internal worker sessions are not certified by this integration. Validate
those surfaces separately before use. Application authorization remains the
security boundary in every mode. No rule grants write access based on profile name.

## Managed files and preservation

For `--hermes-root /ABS/ROOT --profile NAME`:

```text
ROOT/profiles/NAME/
  config.yaml                    only skills.auto_load is changed semantically
  skills/cerebro-agent/           one active, hash-checked skill directory
  .cerebro-agent-skill/
    receipt.json                 profile identity, active version, owned setting
    versions/VERSION/            immutable skill copies and ownership manifest
    retired/TRANSACTION/         former active copies, retained
    backups/TRANSACTION.yaml     private exact original configuration bytes
    pending.json                 only while a transaction is incomplete
```

For `--profile default`, these paths sit directly under ROOT. A profile and its
config must already exist; no profile/workspace/binding/module is created. Paths
must be canonical, owned and not writable by others. Symlink/hardlink managed
files are refused. Symlinked skill paths require manual discovery review. Trusted
source checkout files may retain normal Git checkout permissions; installed files
and state are private (0600 files, 0700 directories). Use the ordinary owner, no sudo.

Every Hermes API/loader probe runs against a private temporary snapshot, because
Hermes `load_config_readonly` can initialize files and write backups. Only our full
package and unrelated skill metadata are copied. Verification renders only our
skill; unrelated auto-loaded skills are not preprocessed or executed. A temporary
home is not an OS sandbox: the existing Hermes source/interpreter is trusted code.
Executable/template preprocessing markers in our main guide are refused.
Imports use `-I -B`; no dependencies or bytecode are installed into Hermes source.

Configuration edits use Hermes' real config setter/unsetter **inside that snapshot**.
Before publication, unrelated parsed configuration must match and original config
bytes must remain unchanged. The installer publishes only the resulting config
file atomically. Hermes serialization may normalize YAML comments/formatting;
the exact original bytes remain in a private backup. Model/provider/MCP values,
bindings, workspace data, other skills and other auto-load entries are preserved.
Do not print/share backups: an existing config can contain credentials.

Stop selected-profile sessions and editors during installation. Cooperating
installer calls lock the profile directory; unrelated editors/Hermes do not use
that lock. Byte checks reject observed concurrent config changes. No hostile
same-UID isolation, multi-file atomic transaction or power-loss guarantee is claimed.
Interrupted operations leave a journal and refuse further activation until recovery.

## Owner commands on the VM — execute only after approval

First transfer this reviewed sidecar/source snapshot through an approved channel;
do not rebuild, replace or select an application candidate. From a source checkout,
an owner can export just the integration and pinned skill, with an unused output:

```sh
git archive --format=tar --output=/ABS/NEW/ct02-skill-sidecar.tar \
  feature/ct-02-agent-skill-integration \
  integrations/agent_skill docs/skills/cerebro-agent
```

Extract to a **new** private directory on the VM, preserving the current application
installation. Set `ct02_dir` to that extracted root and `hermes_source` to the
existing trusted Hermes checkout, not its profile directory. The default interpreter
is `hermes_source/.venv/bin/python`; add `--hermes-python /ABS/EXISTING/PYTHON`
if that installation uses a different interpreter. These commands install no packages.

```sh
ct02_dir=/ABS/EXTRACTED/CT02
hermes_source=/ABS/EXISTING/hermes-agent
cd "$HOME"
hermes profile list

# Preview only: no --yes, no profile changes.
python3 "$ct02_dir/integrations/agent_skill/install.py" install \
  --hermes-root "$HOME/.hermes" --profile cerebro_next \
  --hermes-source "$hermes_source"
python3 "$ct02_dir/integrations/agent_skill/install.py" install \
  --hermes-root "$HOME/.hermes" --profile cerebro_mcp \
  --hermes-source "$hermes_source"
```

These names follow the requested personal/business mapping; confirm the existing
profile IDs with `hermes profile list` before applying. A Hermes profile ID is
independent of an MCP server key/binding ID. Do not rename an existing server or
binding to match an example. A custom Hermes root must be specified explicitly.

After approving each displayed target and stopping its sessions:

```sh
python3 "$ct02_dir/integrations/agent_skill/install.py" install \
  --hermes-root "$HOME/.hermes" --profile cerebro_next \
  --hermes-source "$hermes_source" --yes
python3 "$ct02_dir/integrations/agent_skill/install.py" install \
  --hermes-root "$HOME/.hermes" --profile cerebro_mcp \
  --hermes-source "$hermes_source" --yes

python3 "$ct02_dir/integrations/agent_skill/install.py" verify \
  --hermes-root "$HOME/.hermes" --profile cerebro_next \
  --hermes-source "$hermes_source"
python3 "$ct02_dir/integrations/agent_skill/install.py" verify \
  --hermes-root "$HOME/.hermes" --profile cerebro_mcp \
  --hermes-source "$hermes_source"
```

`verify` checks ownership/hashes, effective config selection, metadata discovery,
exact main resolution, full main auto-load and explicit readability of all twelve
nested module references. It confirms module contents are not preloaded. It does
not connect to an MCP server, infer binding permissions or call an LLM. A reported
`installed:false` is an uninstalled state, not readiness. No production installation
or live binding inspection has been performed during CT-02.

Start **new** ordinary sessions with `hermes -p cerebro_next` and
`hermes -p cerebro_mcp`. In each, request: “Use the Cerebro connection to inspect
its effective capabilities and report its access mode and authorized modules.
Do not change records.” Confirm actual returned personal access is read/write with
Timeline available, and business access is read-only. If either differs, stop
and let the owner inspect the binding; this installer never changes grants.
Inspect the host-visible prompt/loaded-skill evidence to confirm the main skill
was present before inference. To check progressive loading, ask the agent to use
`skill_view` for only `references/modules/contacts.md`; inspect the loaded documents.
Do not ask it to create a production record as a smoke test. Use the independent
[synthetic acceptance suite](evaluation/SCENARIOS.md) for write/refusal testing.

## Uninstall, interruption recovery and rollback

Preview by omitting `--yes`. Repeat these commands for either selected profile:

```sh
python3 "$ct02_dir/integrations/agent_skill/install.py" uninstall \
  --hermes-root "$HOME/.hermes" --profile cerebro_next \
  --hermes-source "$hermes_source" --yes
python3 "$ct02_dir/integrations/agent_skill/install.py" uninstall \
  --hermes-root "$HOME/.hermes" --profile cerebro_mcp \
  --hermes-source "$hermes_source" --yes
```

Uninstall removes only an auto-load entry introduced by this installer and moves
the matching active package outside discovery. If the owner already had that
entry, it is retained; the owner must review it rather than have us remove it.
Unrelated entries/edits survive. Versions, retired files and private backups stay
available; no source/workspace data is deleted. Changed/unknown managed files or
foreign skills block removal and are preserved. Repeated uninstall is unchanged.

On an interrupted transaction, `verify`/install/uninstall stop. Recover the prior
managed state with the original profile/source selection:

```sh
python3 "$ct02_dir/integrations/agent_skill/install.py" recover \
  --hermes-root "$HOME/.hermes" --profile cerebro_next \
  --hermes-source "$hermes_source" --yes
```

Recovery restores the prior auto-load leaf and active version, preserves other
configuration edits and keeps archives/backups. If auto-load itself changed since
the interruption, recovery refuses to overwrite it; the owner must inspect the
journal and private backup locally. Do not delete the journal to force a retry or
blindly restore an entire config over newer changes. Recovery is idempotent.

Future upgrades use a reviewed new `--package /ABS/NEW/SKILL --manifest /ABS/NEW/release.json`
with a new immutable version ID. Generate hashes from its reviewed committed source,
audit behavior/Hermes compatibility and run focused checks before publishing it.
Do not alter `release.json` merely to accept unexpected installed edits. Same version
with different content is refused. Repeating an identical installation changes no
managed files or receipt. Roll back an upgrade to a retained version:

```sh
python3 "$ct02_dir/integrations/agent_skill/install.py" rollback \
  --hermes-root "$HOME/.hermes" --profile cerebro_next \
  --hermes-source "$hermes_source" --version ct01-996a065 --yes
```

After rollback/reinstall, verify and start a fresh session. Rollback from the first
installation is uninstall. Do not restore bindings or databases as skill rollback.

## Local verification

From the Cerebro source checkout, with existing local test dependencies:

```sh
CT02_HERMES_SOURCE=/ABS/AUDITED/HERMES/SOURCE .venv/bin/python -m pytest -q \
  tests/test_agent_skill_install.py tests/test_agent_skill_hermes_contract.py \
  tests/test_agent_skill_acceptance.py
.venv/bin/python -m ruff check integrations/agent_skill tests/test_agent_skill_*.py
```

`CT02_HERMES_SOURCE` must match the pinned hashes. Tests extract and execute
unmodified selected upstream function bodies with explicit dependency seams;
they do not claim a complete installed-Hermes/model test. Missing upstream source
is reported as skipped, not passed. Lifecycle tests use only temporary synthetic
profiles; acceptance setup uses real Cerebro MCP handlers in disposable workspaces.
No model download, new runtime dependency, session recorder or Training Lab exists.
