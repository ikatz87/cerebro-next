# Hermes Integration Lab scripts

See `docs/testing/HERMES_INTEGRATION_LAB.md` in the canonical repository
(or the delivered candidate) for the complete workflow and security boundary.

Stage from the canonical checkout:

```sh
python3 integrations/hermes/lab/stage.py
```

Reviewed scripts live in `/home/ilija/codex/integration-lab/hermes/`.
`lab.py build`, `run --candidate PATH --mode MODE`, `reset` and `remove`
are separate, reviewable operations. Only build has network access.
Never mount host home/source, forward credentials or run inference.
