CREATE TABLE IF NOT EXISTS workflow(
 id INTEGER PRIMARY KEY, entity TEXT NOT NULL, record_id INTEGER NOT NULL,
 owner_id INTEGER REFERENCES users(id), state TEXT NOT NULL DEFAULT 'draft'
 CHECK(state IN ('draft','submitted','returned','approved')), comment TEXT NOT NULL DEFAULT '',
 version INTEGER NOT NULL DEFAULT 1, UNIQUE(entity,record_id));
CREATE TABLE IF NOT EXISTS review_events(
 id INTEGER PRIMARY KEY, workflow_id INTEGER NOT NULL REFERENCES workflow(id) ON DELETE CASCADE,
 actor_id INTEGER NOT NULL REFERENCES users(id), action TEXT NOT NULL, comment TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')));
CREATE TABLE IF NOT EXISTS attachments(
 id INTEGER PRIMARY KEY, workflow_id INTEGER NOT NULL REFERENCES workflow(id) ON DELETE CASCADE,
 filename TEXT NOT NULL, mime TEXT NOT NULL, content BLOB NOT NULL, sha256 TEXT NOT NULL,
 uploaded_by INTEGER NOT NULL REFERENCES users(id),
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')));
CREATE TABLE IF NOT EXISTS snapshots(
 id INTEGER PRIMARY KEY, year INTEGER NOT NULL CHECK(year BETWEEN 1900 AND 2100), title TEXT NOT NULL,
 payload TEXT NOT NULL, sha256 TEXT NOT NULL, created_by INTEGER NOT NULL REFERENCES users(id),
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')));
CREATE TRIGGER IF NOT EXISTS snapshots_no_update BEFORE UPDATE ON snapshots BEGIN SELECT RAISE(ABORT,'Immutable report'); END;
CREATE TRIGGER IF NOT EXISTS snapshots_no_delete BEFORE DELETE ON snapshots BEGIN SELECT RAISE(ABORT,'Immutable report'); END;
CREATE TABLE IF NOT EXISTS import_batches(
 token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), entity TEXT NOT NULL,
 payload TEXT NOT NULL, expires REAL NOT NULL, committed INTEGER NOT NULL DEFAULT 0 CHECK(committed IN (0,1)));
CREATE INDEX IF NOT EXISTS ix_workflow_state ON workflow(state,owner_id);
