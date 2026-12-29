# MCP registry inventory

Maintainer reference for source review. The UX009 draft adds twelve Contacts
operations to the directory baseline. New relationship mutations require both
read and write access to Contacts. Live discovery depends on permissions and
availability. The table lists schema-required fields only. Check live descriptions
and domain validation for conditional requirements.

| Tool | Effect | Required fields |
| --- | --- | --- |
| `cerebro_assets_catalog` | read | — |
| `cerebro_assets_catalog_write` | write | `action`, `name` |
| `cerebro_assets_group_save` | write | `action` |
| `cerebro_assets_groups` | read | — |
| `cerebro_assets_lifecycle` | write | `kind`, `action`, `entity_id` |
| `cerebro_assets_query` | read | — |
| `cerebro_assets_save` | write | `action` |
| `cerebro_bills_create` | write | `name` |
| `cerebro_bills_get` | read | `kind`, `record_id` |
| `cerebro_bills_lifecycle` | write | `kind`, `record_id`, `action` |
| `cerebro_bills_metadata` | write | `kind`, `action` |
| `cerebro_bills_overview` | read | `detail` |
| `cerebro_bills_payment` | write | `bill_id`, `amount`, `payment_date` |
| `cerebro_bills_recurring` | write | `action` |
| `cerebro_bills_search` | read | — |
| `cerebro_bills_update` | write | `record_id` |
| `cerebro_calendar_create` | write | `title` |
| `cerebro_calendar_delete` | write | `event_id` |
| `cerebro_calendar_get` | read | `event_id` |
| `cerebro_calendar_now` | read | — |
| `cerebro_calendar_restore` | write | `event_id` |
| `cerebro_calendar_search` | read | — |
| `cerebro_calendar_update` | write | `event_id` |
| `cerebro_capabilities` | read | — |
| `cerebro_companies_branch_get` | read | `company_id`, `relationship_uid` |
| `cerebro_companies_branch_link` | write | `company_id`, `place_id` |
| `cerebro_companies_branch_update` | write | `company_id`, `relationship_uid` |
| `cerebro_companies_branches` | read | `company_id` |
| `cerebro_companies_central_channels` | read | `company_id` |
| `cerebro_companies_channel` | write | `company_id`, `purpose`, `kind`, `value` |
| `cerebro_companies_complaint_contact` | read | `company_id` |
| `cerebro_companies_confirm_legacy` | write | `company_id`, `relationship_uid`, `field`, `expected_value` |
| `cerebro_companies_create` | write | `name` |
| `cerebro_companies_employ` | write | `company_id`, `contact_ref` |
| `cerebro_companies_employments` | read | `company_id` |
| `cerebro_companies_get` | read | `company_id` |
| `cerebro_companies_lifecycle` | write | `company_id`, `action` |
| `cerebro_companies_link_get` | read | `company_id`, `relationship_uid`, `kind` |
| `cerebro_companies_link_lifecycle` | write | `company_id`, `relationship_uid`, `kind`, `action` |
| `cerebro_companies_relate` | write | `company_id`, `target`, `relation_type` |
| `cerebro_companies_relationships` | read | `company_id` |
| `cerebro_companies_search` | read | — |
| `cerebro_companies_update` | write | `company_id` |
| `cerebro_contacts_create` | write | `name` |
| `cerebro_contacts_exclusion_activate` | write | `proposal_id`, `revision` |
| `cerebro_contacts_exclusion_preview` | read | `proposal_id` |
| `cerebro_contacts_exclusion_propose` | write | `first_type`, `second_type` |
| `cerebro_contacts_get` | read | `contact_id` |
| `cerebro_contacts_group_update` | write | `name`, `action` |
| `cerebro_contacts_groups` | read | — |
| `cerebro_contacts_lifecycle` | write | `contact_id`, `action` |
| `cerebro_contacts_overview` | read | — |
| `cerebro_contacts_relation_add` | write | `contact_id`, `target_id`, `relation_type` |
| `cerebro_contacts_relation_alias` | write | `type_id`, `alias` |
| `cerebro_contacts_relation_end` | write | `contact_id`, `target_id`, `relation_type`, `expected_id` |
| `cerebro_contacts_relation_register` | write | `type_id`, `name` |
| `cerebro_contacts_relation_rename` | write | `type_id`, `name` |
| `cerebro_contacts_relation_replace` | write | `contact_id`, `target_id`, `old_type`, `new_type`, `expected_id` |
| `cerebro_contacts_relation_retire` | write | `type_id` |
| `cerebro_contacts_relation_types` | read | — |
| `cerebro_contacts_relations` | read | `contact_id` |
| `cerebro_contacts_relations_remove` | write | `contact_id`, `target_id` |
| `cerebro_contacts_relations_replace` | write | `contact_id`, `target_ids`, `relation_types` |
| `cerebro_contacts_search` | read | — |
| `cerebro_contacts_update` | write | `contact_id` |
| `cerebro_context_contacts` | write | `context_ref` |
| `cerebro_context_types` | read | — |
| `cerebro_entity_get` | read | `reference` |
| `cerebro_graph_context` | read | `node` |
| `cerebro_learning_area_create` | write | `name` |
| `cerebro_learning_area_get` | read | `area_id` |
| `cerebro_learning_area_list` | read | — |
| `cerebro_learning_area_move` | write | `area_id`, `parent_id` |
| `cerebro_learning_area_set_deleted` | write | `area_id`, `deleted` |
| `cerebro_learning_area_update` | write | `area_id` |
| `cerebro_learning_concept_context` | read | `concept_id` |
| `cerebro_learning_concept_create` | write | `name` |
| `cerebro_learning_concept_get` | read | `concept_id` |
| `cerebro_learning_concept_list` | read | — |
| `cerebro_learning_concept_search` | read | — |
| `cerebro_learning_concept_set_deleted` | write | `concept_id`, `deleted` |
| `cerebro_learning_concept_update` | write | `concept_id` |
| `cerebro_learning_concept_verify` | write | `concept_id`, `expected_revision`, `verifier` |
| `cerebro_learning_evidence_create` | write | `title`, `evidence_type`, `occurred_at` |
| `cerebro_learning_evidence_get` | read | `evidence_id` |
| `cerebro_learning_evidence_list` | read | — |
| `cerebro_learning_evidence_set_deleted` | write | `evidence_id`, `deleted` |
| `cerebro_learning_evidence_update` | write | `evidence_id` |
| `cerebro_learning_linked_concepts` | read | `related_type`, `related_id` |
| `cerebro_learning_progress_get` | read | `concept_id` |
| `cerebro_learning_progress_history` | read | `concept_id` |
| `cerebro_learning_progress_set` | write | `concept_id`, `status` |
| `cerebro_learning_session_create` | write | `title`, `activity_at` |
| `cerebro_learning_session_get` | read | `session_id` |
| `cerebro_learning_session_list` | read | — |
| `cerebro_learning_session_set_deleted` | write | `session_id`, `deleted` |
| `cerebro_learning_session_update` | write | `session_id` |
| `cerebro_learning_set_membership` | write | `concept_id`, `related_type`, `related_id`, `add` |
| `cerebro_learning_verification_history` | read | `concept_id` |
| `cerebro_links_lifecycle` | write | `action`, `link_id` |
| `cerebro_links_observation_lifecycle` | write | `action`, `observation_id` |
| `cerebro_links_observation_save` | write | `action` |
| `cerebro_links_observations` | read | — |
| `cerebro_links_query` | read | — |
| `cerebro_links_save` | write | `action` |
| `cerebro_notes_create` | write | `title`, `content` |
| `cerebro_notes_get` | read | `note_id` |
| `cerebro_notes_lifecycle` | write | `note_id`, `action` |
| `cerebro_notes_search` | read | — |
| `cerebro_notes_update` | write | `note_id` |
| `cerebro_places_create` | write | `name` |
| `cerebro_places_get` | read | `place_id` |
| `cerebro_places_lifecycle` | write | `place_id`, `action` |
| `cerebro_places_search` | read | — |
| `cerebro_places_update` | write | `place_id` |
| `cerebro_projects_context` | read | `project_id` |
| `cerebro_projects_create` | write | `name` |
| `cerebro_projects_get` | read | `project_id` |
| `cerebro_projects_lifecycle` | write | `project_id`, `action` |
| `cerebro_projects_overview` | read | `project_id` |
| `cerebro_projects_record_create` | write | `project_id`, `record_type`, `title`, `content` |
| `cerebro_projects_record_get` | read | `record_id` |
| `cerebro_projects_record_history` | read | `record_id` |
| `cerebro_projects_record_lifecycle` | write | `record_id`, `action` |
| `cerebro_projects_record_revision_get` | read | `revision_id` |
| `cerebro_projects_record_rollback` | write | `record_id`, `to_revision`, `expected_revision`, `change_reason`, `confirmed` |
| `cerebro_projects_record_rollback_preview` | read | `record_id`, `to_revision` |
| `cerebro_projects_record_search` | read | `project_id` |
| `cerebro_projects_record_update` | write | `record_id` |
| `cerebro_projects_search` | read | — |
| `cerebro_projects_update` | write | `project_id` |
| `cerebro_search` | read | `query` |
| `cerebro_shopping_buy` | write | `list_id`, `item_id` |
| `cerebro_shopping_create` | write | `kind`, `name` |
| `cerebro_shopping_get` | read | `kind`, `record_id` |
| `cerebro_shopping_lifecycle` | write | `kind`, `record_id`, `action` |
| `cerebro_shopping_search` | read | `kind` |
| `cerebro_shopping_update` | write | `kind`, `record_id` |
| `cerebro_tasks_create` | write | `title` |
| `cerebro_tasks_delete` | write | `task_id` |
| `cerebro_tasks_finish` | write | `task_id` |
| `cerebro_tasks_get` | read | `task_id` |
| `cerebro_tasks_reopen` | write | `task_id` |
| `cerebro_tasks_restore` | write | `task_id` |
| `cerebro_tasks_search` | read | — |
| `cerebro_tasks_start` | write | `task_id` |
| `cerebro_tasks_stats` | read | — |
| `cerebro_tasks_update` | write | `task_id` |
| `cerebro_timeline_context` | read | `entity_id` |
| `cerebro_timeline_create` | write | `kind`, `title` |
| `cerebro_timeline_events` | read | `entity_id` |
| `cerebro_timeline_get` | read | `entity_id` |
| `cerebro_timeline_lifecycle` | write | `entity_id`, `action` |
| `cerebro_timeline_overview` | read | `entity_id` |
| `cerebro_timeline_search` | read | — |
| `cerebro_timeline_structure` | read | `timeline_id` |
| `cerebro_timeline_update` | write | `entity_id` |
