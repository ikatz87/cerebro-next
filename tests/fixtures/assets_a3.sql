-- Frozen Assets A3 schema additions from source commit e641277, shipped in Engine 0.4.25.
CREATE TABLE graph_outbox (entity_uid TEXT PRIMARY KEY NOT NULL REFERENCES assets(id), revision TEXT NOT NULL);
CREATE TRIGGER assets_graph_insert AFTER INSERT ON assets BEGIN INSERT INTO graph_outbox VALUES (NEW.id, lower(hex(randomblob(16)))) ON CONFLICT(entity_uid) DO UPDATE SET revision=excluded.revision; END;
CREATE TRIGGER assets_graph_update AFTER UPDATE ON assets BEGIN INSERT INTO graph_outbox VALUES (NEW.id, lower(hex(randomblob(16)))) ON CONFLICT(entity_uid) DO UPDATE SET revision=excluded.revision; END;
UPDATE assets_metadata SET schema_version=3;
PRAGMA user_version=3;
