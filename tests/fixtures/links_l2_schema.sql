-- Extracted from a workspace initialized by the released Links 1.1.0 candidate.
-- Source: 7cf4f4ebd587cb2e93849a0f9ce54b4000df1f6b.
CREATE TABLE links_metadata (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL, owner_uid INTEGER NOT NULL);
CREATE TABLE links (id TEXT PRIMARY KEY NOT NULL, url TEXT NOT NULL CHECK (url <> ''), title TEXT NOT NULL CHECK (title <> ''), description TEXT, category TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT);
CREATE INDEX links_url_idx ON links(url);
CREATE UNIQUE INDEX links_active_url_idx ON links(url) WHERE deleted_at IS NULL;
CREATE TABLE link_tags (link_id TEXT NOT NULL REFERENCES links(id), tag TEXT NOT NULL CHECK (tag <> ''), PRIMARY KEY (link_id, tag));
CREATE TABLE link_observations (id TEXT PRIMARY KEY NOT NULL, link_id TEXT NOT NULL REFERENCES links(id), content TEXT NOT NULL CHECK (content <> ''), observed_at TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT);
CREATE INDEX link_observations_link_idx ON link_observations(link_id);
PRAGMA user_version=2;
