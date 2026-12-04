# Cerebro Agent Skill: separate distribution (CT-02R)

Cerebro is an independent application. An agent host, including Hermes, is a
usage/testing environment. Skill transfer does not install, upgrade, authorize,
start or configure Cerebro or the host. Use the existing authorized MCP connection.

## Payload and destination

The official source is `docs/skills/cerebro-agent/` at CT-01 commit
`996a065272396604915f9fe3375f23b7f5991cad`. Transfer these unchanged resources:

- `SKILL.md`: compact operating instructions, including permission checks.
- `references/`: load only the relevant domain, retrieval or recovery guidance.
- `examples/`: workflows and synthetic example traces, not a default prompt.

The VM destination for user `ilija` is:
`/home/ilija/cerebro-agent-skills/ct01-996a065/cerebro-agent/`.
It is separate from application bundles, installations, workspaces and host profiles.
The source's `scripts/validate.py` is a repository-only maintainer helper and is
not transferred. No executable helper or new dependency is needed by the agent.

## Explicit transfer

Run this block from `/home/ilija/codex/projects/cerebro-next` on the development
machine, only when the owner chooses to transfer. It does not activate the skill.
The fresh version-directory creation refuses an existing destination. If transfer
fails partway, leave that directory for inspection and choose a new staging name;
do not rerun the copy against an existing version or overwrite a previous copy.

```sh
sh -eu <<'SH'
ssh ilija@192.168.122.86 'mkdir -p /home/ilija/cerebro-agent-skills && mkdir /home/ilija/cerebro-agent-skills/ct01-996a065 && mkdir /home/ilija/cerebro-agent-skills/ct01-996a065/cerebro-agent'
scp -r docs/skills/cerebro-agent/SKILL.md \
  docs/skills/cerebro-agent/references \
  docs/skills/cerebro-agent/examples \
  ilija@192.168.122.86:/home/ilija/cerebro-agent-skills/ct01-996a065/cerebro-agent/
SH
```

After successful transfer, compare the file list and SHA-256 digests on both
machines before using the copy. From the repository on the development machine:

```sh
(cd docs/skills/cerebro-agent && find SKILL.md references examples -type f -exec sha256sum {} + | LC_ALL=C sort) > /tmp/cerebro-agent-source.sha256
ssh ilija@192.168.122.86 'cd /home/ilija/cerebro-agent-skills/ct01-996a065/cerebro-agent && find SKILL.md references examples -type f -exec sha256sum {} + | LC_ALL=C sort' > /tmp/cerebro-agent-vm.sha256
diff -u /tmp/cerebro-agent-source.sha256 /tmp/cerebro-agent-vm.sha256
```

These manual checks compare transferred bytes; they add no application identity,
source-fingerprint enforcement or skill lifecycle mechanism. Keep the prior copy
for manual rollback. Do not run `copy_to_vm.sh` for skill transfer: it retains the
CT-01 application delivery behavior and selected sealed application candidate.
No new application candidate is required or authorized for CT-02R.

## Make instructions available before Cerebro use

Discovery metadata is insufficient. In every fresh agent session that will use
Cerebro, load the **entire SKILL.md body before the first Cerebro operation**.
Use the host's explicit file-reading/skill-loading facility, or paste the complete
SKILL.md into session instructions. Give the agent the absolute skill root so it
can read linked references; if it cannot read files, provide the relevant reference
contents explicitly as needed. Do not paste every reference into initial context.

A minimal session instruction is:

> Before using Cerebro, read the complete file
> /home/ilija/cerebro-agent-skills/ct01-996a065/cerebro-agent/SKILL.md.
> Use that directory as the root for its relative reference/example links.
> Confirm the main instructions have loaded; read supporting files only as needed.
> If loading fails, stop before using Cerebro and ask me to supply the contents.

Verify loading from the host's visible loaded-document/context evidence where
available; an agent acknowledgment alone is not proof. With no such evidence,
explicitly supply the full main text. Do not proceed on discovery metadata alone.
The main text requires capabilities before mutations, stopping on denied access,
real schemas/IDs and evidence of outcomes. Skill guidance grants no authorization;
the application enforces permissions. Loading instructions cannot ensure obedience.

Operating links within the payload stay relative and portable. Existing links to
repository source, packaged module skills and protocol/testing docs are explicitly
maintainer references; they require the source checkout and are not needed for
ordinary MCP operation. Do not treat those links or `scripts/validate.py` as runtime
requirements or as permission to bypass MCP restrictions.

## Optional Hermes example (manual, no profile changes)

In a fresh ordinary Hermes session with the owner's existing authorized Cerebro
MCP connection, provide the session instruction above. Use its available file-read
facility to load the main file, or paste the full main text if no reader exists.
Keep references accessible at the staged path. Then try a read-only request such
as “Find Mira Example in Testville and tell me her city” **only in a disposable
workspace seeded with the synthetic evaluation fixtures**.

If the host supports manual skill registration, the owner may point its documented
skill location at this directory in a separately authorized test profile. Registration
still needs the explicit loading check above. CT-02R requires no Hermes config key,
bootstrap, Python discovery, bridge, automatic profile editing or runtime integration.
It does not modify production profiles. Host-specific loader behavior and actual
model performance remain to be checked by the owner.

The preserved [ten evaluation scenarios](../testing/ct02r/SCENARIOS.md) include
synthetic fixtures, refusal criteria and a blank manual results table. They are a
plan, not a claim of independent model acceptance or a session recording system.
