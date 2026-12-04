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

## CT-02.1 delivery — owner approval required for transfer

The root dispatcher delivers the selected application and latest skill sidecar by default. These commands
only inspect local files; neither SSH nor SCP is invoked:

```sh
./copy_to_vm.sh --print
./copy_to_vm.sh --skill-only --print
./copy_to_vm.sh --skill-only --dry-run
./copy_to_vm.sh --with-skill --dry-run
```

After owner approval, transfer only this sidecar (no candidate lookup/rebuild),
or transfer both independent packages with the default command:

```sh
./copy_to_vm.sh --skill-only
# Only when application delivery is also approved (equivalent to --with-skill):
./copy_to_vm.sh
```

`--legacy-next` still selects the legacy application path and may be combined with
`--with-skill`; combining it with `--skill-only` is an error. Both previews verify
all selected packages before network access. Combined publication is sequential,
application first; if the sidecar transfer fails the application may already have
been delivered. Each package retains its own predecessors. No cross-package
transaction, activation, profile edit or dependency installation occurs.

The predictable sidecar destination on `ilija@192.168.122.86` is:

```text
/home/ilija/profiles/ilija/cerebro_next/
  bundle_for_testing/                    existing application, untouched by --skill-only
  agent_skill_for_testing/               CT-02 tooling and pinned CT-01 docs
  agent_skill_for_testing_history/       previous sidecars retained for rollback
```

The sidecar includes the installer, Hermes bridge/runtime resolver, pinned source
contract, release manifest, all 22 pinned skill documents, this guide, integrity
verifier, and evaluation scenarios/fixtures/blank results. It excludes Engine code,
profiles and caches. The maintainer validator and repository pytest harness require
a source checkout and its existing development environment; they are not VM
installation prerequisites. Evaluation files support the manual independent run.

Delivery snapshots an explicit allowlist in a private local temporary directory.
`SHA256SUMS` covers every payload file. Its digest travels separately over SSH;
the VM validates file types, links, exact inventory and every hash before atomic
publication. Corrupt/incomplete copies leave the previous sidecar active and retain
the failed staging directory for diagnosis. The transfer receipt records the digest.
Take `skill.sha256` from the **approved local preview**, independently of the VM
copy, for subsequent verification; hashes establish integrity, not authenticity.

## Exact VM commands — no automatic activation

Run these as the ordinary owner after approved transfer. Set the source to the
existing trusted Hermes checkout and the profile to an **existing disposable test
profile**; do not select a production profile. Confirm available IDs with
`hermes profile list`. The profile and its config must already exist. Custom roots
must be selected explicitly. Stop sessions/editors for the selected test profile.

```sh
ct02_dir=/home/ilija/profiles/ilija/cerebro_next/agent_skill_for_testing
sidecar_sha256='<skill.sha256 from the approved local preview>'
hermes_source=/ABS/EXISTING/hermes-agent
hermes_launcher="$(command -v hermes)"
hermes_root="$HOME/.hermes"
test_profile=ct02_eval
cd "$HOME"

# Verify the delivered package before running its installer.
python3 -I -B "$ct02_dir/integrations/agent_skill/verify_sidecar.py" \
  --sha256 "$sidecar_sha256"

# Preview: no --yes, no profile changes.
python3 -B "$ct02_dir/integrations/agent_skill/install.py" install \
  --hermes-root "$hermes_root" --profile "$test_profile" \
  --hermes-source "$hermes_source" --hermes-launcher "$hermes_launcher"

# Install only after reviewing the preview and approving this test profile.
python3 -B "$ct02_dir/integrations/agent_skill/install.py" install \
  --hermes-root "$hermes_root" --profile "$test_profile" \
  --hermes-source "$hermes_source" --hermes-launcher "$hermes_launcher" --yes

python3 -B "$ct02_dir/integrations/agent_skill/install.py" verify \
  --hermes-root "$hermes_root" --profile "$test_profile" \
  --hermes-source "$hermes_source" --hermes-launcher "$hermes_launcher"
```

Interpreter discovery defaults to the `hermes` executable on PATH; the commands
above pin that launcher explicitly. Symlinks, Python shebangs (including
`/usr/bin/env python`) and simple shell wrappers with literal/variable assignments
and a unique absolute Python `exec` are supported. The resolver never executes the
Hermes launcher, sources shell code, searches arbitrary Python installations, or
assumes `venv`/`.venv`. It probes the selected existing executable with `-I -B`,
checks its reported identity and requires `hermes_cli` to resolve to the selected
source checkout through that interpreter's installed environment. It preserves
the executable's venv path rather than resolving its symlink to a system Python.
The existing bridge then validates required runtime imports and supported APIs in
an isolated profile snapshot before any profile change.

Missing, foreign, ambiguous or unsupported launchers fail closed. Dynamic shell
wrappers, aliases, functions, `uv run` and source trees not importable in the existing
interpreter's isolated environment are not automatically supported. For a reviewed
installation using such a launcher, supply `--hermes-python /ABS/EXISTING/PYTHON`
instead of `--hermes-launcher`; it must pass the same source/identity probe. Do not
install dependencies or guess a fallback interpreter to bypass a refusal.

`verify` checks ownership/hashes, effective config selection, metadata discovery,
exact main resolution, full main auto-load and explicit readability of all twelve
nested module references. It confirms module contents are not preloaded. It does
not connect to an MCP server, infer binding permissions or call an LLM. A reported
`installed:false` is an uninstalled state, not readiness. No production installation
or live binding inspection has been performed during CT-02.

Start a **new** ordinary session for the selected disposable profile. Request a
read-only capabilities inspection first, then follow the independent
[synthetic acceptance suite](evaluation/SCENARIOS.md). Confirm the main guide was
loaded before inference and use `skill_view` to inspect a nested module reference.
Do not infer access from a profile name or change production bindings for testing.

## Uninstall, interruption recovery and rollback

Preview by omitting `--yes`. Use the same selected test profile:

```sh
python3 -B "$ct02_dir/integrations/agent_skill/install.py" uninstall \
  --hermes-root "$hermes_root" --profile "$test_profile" \
  --hermes-source "$hermes_source" --hermes-launcher "$hermes_launcher"
python3 -B "$ct02_dir/integrations/agent_skill/install.py" uninstall \
  --hermes-root "$hermes_root" --profile "$test_profile" \
  --hermes-source "$hermes_source" --hermes-launcher "$hermes_launcher" --yes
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
  --hermes-root "$hermes_root" --profile "$test_profile" \
  --hermes-source "$hermes_source" --hermes-launcher "$hermes_launcher" --yes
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
  --hermes-root "$hermes_root" --profile "$test_profile" \
  --hermes-source "$hermes_source" --hermes-launcher "$hermes_launcher" --version ct01-996a065 --yes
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
