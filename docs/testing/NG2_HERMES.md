# NG2 Hermes native Notes plugin

Hermes discovers a profile-local directory containing `plugin.yaml` and
`__init__.py`. The plugin implements the documented `register(ctx)` entry
point and calls `ctx.register_tool` with the function schema and a handler
that accepts the argument dictionary and returns a JSON string.

- [Hermes native plugin API](https://hermes-agent.nousresearch.com/docs/developer-guide/plugins)
- [Hermes profile configuration](https://hermes-agent.nousresearch.com/docs/user-guide/profiles)

The build environment had no Hermes executable or target profile. The
upstream API was checked against the official guide. Record the installed VM
version and run the discovery and execution checks below to establish runtime
compatibility.

## Execution and permissions

Hermes native tool → Cerebro plugin → managed Next launcher → JSON bridge
→ `NativeToolEngine` → application operation → Notes service/query.

The plugin registers exactly `cerebro_notes_create`, `cerebro_notes_get`,
`cerebro_notes_search` and `cerebro_notes_update`. At load it requests the
registry definitions by those four fixed names. It passes each definition's
function schema directly to Hermes. Each invocation uses one subprocess and
the `status`, `data` and `error` fields returned by Cerebro. The workspace
comes from the Next installation receipt. The plugin ignores Hermes context
metadata, and the existing operation schema rejects extra model arguments.

The Hermes plugin needs Python's standard library only. Its fixed subprocess
uses the managed Next launcher, which selects the active isolated Python
3.12+ virtual environment with `-I`. Cerebro and its hashed dependencies
belong to the offline Next install. The subprocess inherits neither Python
import paths nor provider credentials. Tool calls run without a shell command
from the model, model-provided code, MCP, or the legacy CLI.

The operator grants `read` and `write` independently in the profile-local
binding. Missing grants default to none. Restart the profile after editing
the binding. Explicit Notes setup is still required. A write grant authorizes
create and update for callers of this profile until changed. It is a profile
grant, not a per-call interactive approval.

The managed launcher follows candidate upgrades and rollbacks. Compatible
schemas keep working without path changes. If a tool definition changes, an
existing handler rejects the call before execution until Hermes reloads
the definitions. Rollback to a pre-NG2 candidate disables the bridge.
When the installation is unavailable during startup, the plugin logs a
sanitized diagnostic and registers zero tools. During a call, a missing
installation returns `cerebro_unavailable`. A process failure, invalid
response, or 15-second timeout during a permitted write can return
`commit_unknown`. Inspect the workspace before considering a retry. The
plugin never retries writes.

## Install on the dedicated VM profile

Use the [Next delivery commands](NEXT_DELIVERY.md) to transfer, verify and
install the selected bundle. Run the following as the profile owner on the VM.
The profile's Hermes home and its terminal working directory are separate.
Set `hermes_profile_home` to the path reported by `hermes -p cerebro_next profile`
if it differs from the standard default below.

```sh
hermes --version
hermes -p cerebro_next profile
root=/home/ilija/profiles/ilija/cerebro_next
bundle="$root/bundle_for_testing"
prefix="$root/testing/install"
hermes_profile_home="$HOME/.hermes/profiles/cerebro_next"
plugin="$hermes_profile_home/plugins/cerebro-notes"

test -f "$hermes_profile_home/config.yaml" &&
  test -d "$bundle/hermes/cerebro-notes" &&
  install -d -m 700 "$plugin" &&
  install -m 600 "$bundle/hermes/cerebro-notes/plugin.yaml" "$plugin/plugin.yaml" &&
  install -m 600 "$bundle/hermes/cerebro-notes/__init__.py" "$plugin/__init__.py"
```

After the commands above succeed, bind the existing profile to the Next
installation. The example grants reads only. Use `read write` in the
`python3` command when you explicitly authorize both effects.

```sh
python3 -I - "$plugin" "$prefix" read <<'PY'
import json
import os
from pathlib import Path
import sys
import tempfile

directory = Path(sys.argv[1])
fd, temporary = tempfile.mkstemp(dir=directory)
try:
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump({"install_prefix": sys.argv[2], "allowed_effects": sys.argv[3:]}, stream)
    os.replace(temporary, directory / "binding.json")
finally:
    Path(temporary).unlink(missing_ok=True)
PY
"$prefix/bin/cerebro-next" workspace
"$prefix/bin/cerebro-next" setup-notes --yes
hermes -p cerebro_next config set terminal.cwd "$root"
hermes -p cerebro_next plugins enable cerebro-notes
hermes -p cerebro_next plugins list
(cd "$root" && hermes -p cerebro_next chat)
```

Restart any existing process for this profile. Repeat the two file installs
to update the plugin itself while preserving its binding. For ordinary Next
candidate upgrades, rerun only the verified Next installation command.
To disable the integration, run
`hermes -p cerebro_next plugins disable cerebro-notes` and restart that profile.

## Independent Hermes acceptance

Run with a disposable test note and record the installed Hermes version,
candidate identity and digest, model, and PASS, FAIL or BLOCKED per step.

1. Before installation, record `command -v cerebro`, `cerebro --version`
   and the SHA-256 of the resolved legacy launcher. Compare after NG2.
2. If the installed version exposes Plugin Doctor, run
   `hermes -p cerebro_next plugins doctor "$plugin" --ci`.
   In a new Hermes session, use `/plugins` to confirm the plugin loaded
   and the tool listing to confirm exactly the four Notes names. Inspect
   the actual function schemas and compare to `as_function_tool()["function"]`
   for each name in the installed Next interpreter. Confirm the plugin is
   absent in a separate control profile using read-only inspection.
3. With read permission only, call create directly through Hermes. Verify
   `rejected / not_authorized`. With both grants and a fresh session, create
   a uniquely titled note, record its ID, then call get, search by title and
   update its content through Hermes. Read the ID in a new session and
   verify its updated content. Verify the calls in the native tool trace.
4. Submit an invalid UUID and confirm `invalid_uuid`. Direct a crafted tool
   call with an extra `workspace` field and confirm `invalid_arguments`.
   Compare the managed launcher’s workspace output with
   `$root/user_workspace`. The tool should use this path regardless of
   Hermes's working directory.
5. With the profile using the same binding, install the next compatible
   candidate and verify that the stored ID is still readable. Repeat with
   a disposable installation whose active release is unavailable. Verify
   that its tools are omitted on restart and Hermes still starts.
6. Record the four native tool calls from the Hermes session transcript.
   Confirm no legacy CLI invocation occurred. Repeat the legacy launcher
   checks from step 1.
