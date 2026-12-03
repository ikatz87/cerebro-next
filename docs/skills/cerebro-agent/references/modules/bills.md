# Bills

Own financial obligations and actual payments. A Task reminder does not change
payment totals. `cerebro_bills_search` lists existing bills without filters;
`kind` selects bill/category/provider/template/payment. Payment listing requires
`bill_id`. Use due bounds for obligations; determine remaining balance from
`cerebro_bills_overview` with `detail: "payments"`, `bill_id` when necessary.
Exact get uses `kind` and `record_id`.

Create requires `name`; amounts use exact decimal strings with known currency
and `amount_kind` (unknown/estimated/confirmed). Unknown is default. Never infer a
payment from an obligation or mark an estimate confirmed without evidence.
`cerebro_bills_payment` requires `bill_id`, string `amount`, `payment_date`;
retain a stable `idempotency_key` and original fields for supported recovery.

`cerebro_bills_overview` with `detail: "upcoming"` requires `through` and previews
recurring obligations; it creates nothing. `cerebro_bills_recurring` with
`action: "generate"` creates missing bills and is a write. Template creation
requires name/frequency/start_date; pause/resume require template/effective date.
Metadata and lifecycle operations have kind-specific fields: inspect schemas.
Bills records support source retrieval but no Graph nodes. Do not attempt to
link them by inventing Graph identities.

Read only this module's live MCP schemas as needed. For deeper domain semantics,
maintainers can consult the existing [packaged module skill](../../../../../cerebro/modules/catalog/bills/SKILL.md); its CLI commands do not grant MCP authorization.
