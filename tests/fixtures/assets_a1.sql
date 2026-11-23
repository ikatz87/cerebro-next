-- Frozen Assets A1 schema from source commit 1b11392.
CREATE TABLE assets_metadata (schema_version INTEGER NOT NULL, database_id TEXT NOT NULL, profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL, owner_uid INTEGER NOT NULL);
CREATE TABLE asset_types (id TEXT PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE, description TEXT, created_at TEXT NOT NULL);
CREATE TABLE assets (id TEXT PRIMARY KEY, name TEXT NOT NULL, type_id TEXT NOT NULL REFERENCES asset_types(id), manufacturer TEXT, model TEXT, serial_number TEXT, location TEXT, description TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT);
CREATE INDEX assets_name_idx ON assets(name COLLATE NOCASE);
CREATE INDEX assets_type_idx ON assets(type_id);
CREATE TRIGGER assets_id_immutable BEFORE UPDATE OF id ON assets WHEN NEW.id IS NOT OLD.id BEGIN SELECT RAISE(ABORT, 'Asset identity is immutable'); END;
CREATE TRIGGER asset_types_id_immutable BEFORE UPDATE OF id ON asset_types WHEN NEW.id IS NOT OLD.id BEGIN SELECT RAISE(ABORT, 'Asset Type identity is immutable'); END;
PRAGMA user_version=1;
