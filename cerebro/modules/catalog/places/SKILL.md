---
name: cerebro-places
description: Select, record and restore physical Places by workspace-local UUID.
---

# Places

Use `cerebro places create --name NAME` for a confirmed physical place. Address,
city, description and notes are optional. Supply both latitude and longitude or
omit both. Coordinates are user-provided. No network lookup takes place.

Search with `cerebro places search --query TEXT` or combine `--name`, `--address`
and `--city`. Page with `--limit` and `--offset` until `truncated` is false.
Select a returned UUID or reference. Shared names and addresses do not identify
the same place. Use `get UUID`, `update UUID`, `delete UUID` and `restore UUID`.
Trash retains the identity and its explicit relationships.

Use `cerebro places -d "$WORKSPACE" get "$PLACE_ID"` for an exact read.
`cerebro organizations branch-link COMPANY_ID PLACE_ID` creates a branch with
its own local label, hours and channels. The Place owns its address and city.
For independent links involving a person, discover Graph types and confirm
the direction and both specific endpoints with the user. An address or a text
company field supplies no evidence of residence, employment or ownership.
