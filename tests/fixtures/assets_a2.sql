-- Frozen Assets A2 schema additions from source commit 630436d.
CREATE UNIQUE INDEX assets_id_type_idx ON assets(id,type_id);
CREATE TABLE asset_fields (id TEXT PRIMARY KEY NOT NULL, type_id TEXT NOT NULL REFERENCES asset_types(id), name TEXT NOT NULL, data_type TEXT NOT NULL CHECK (data_type IN ('text','integer','boolean','date')), description TEXT, created_at TEXT NOT NULL, UNIQUE(type_id,name), UNIQUE(id,type_id));
CREATE TABLE asset_field_values (asset_id TEXT NOT NULL, field_id TEXT NOT NULL, type_id TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(asset_id,field_id), FOREIGN KEY(asset_id,type_id) REFERENCES assets(id,type_id), FOREIGN KEY(field_id,type_id) REFERENCES asset_fields(id,type_id));
CREATE INDEX asset_field_values_lookup_idx ON asset_field_values(field_id,value);
UPDATE assets_metadata SET schema_version=2;
PRAGMA user_version=2;
