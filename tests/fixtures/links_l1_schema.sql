-- Extracted from a workspace initialized by the released Links 1.0.0 candidate.
-- Source: 4f3e194ba0833aa4b02123058459aafd0e66fbee.
CREATE TABLE links_metadata (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL, owner_uid INTEGER NOT NULL);
CREATE TABLE links (id TEXT PRIMARY KEY NOT NULL, url TEXT NOT NULL CHECK (url <> ''), title TEXT NOT NULL CHECK (title <> ''), description TEXT, category TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT);
CREATE INDEX links_url_idx ON links(url);
CREATE UNIQUE INDEX links_active_url_idx ON links(url) WHERE deleted_at IS NULL;
CREATE TABLE link_tags (link_id TEXT NOT NULL REFERENCES links(id), tag TEXT NOT NULL CHECK (tag <> ''), PRIMARY KEY (link_id, tag));
PRAGMA user_version=1;
