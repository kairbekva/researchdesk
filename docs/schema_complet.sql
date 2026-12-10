PRAGMA foreign_keys=ON;
CREATE TABLE attachments(
 id INTEGER PRIMARY KEY, workflow_id INTEGER NOT NULL REFERENCES workflow(id) ON DELETE CASCADE,
 filename TEXT NOT NULL, mime TEXT NOT NULL, content BLOB NOT NULL, sha256 TEXT NOT NULL,
 uploaded_by INTEGER NOT NULL REFERENCES users(id),
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')));
CREATE TABLE audit(id INTEGER PRIMARY KEY, time TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')), username TEXT NOT NULL, action TEXT NOT NULL, entity TEXT NOT NULL, record_id INTEGER, details TEXT NOT NULL);
CREATE TABLE conference_participants(conference_id INTEGER NOT NULL REFERENCES conferences(id) ON DELETE CASCADE, employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE RESTRICT, PRIMARY KEY(conference_id,employee_id));
CREATE TABLE conferences(id INTEGER PRIMARY KEY, title TEXT NOT NULL, date TEXT NOT NULL, location TEXT NOT NULL, level TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '');
CREATE TABLE employees(id INTEGER PRIMARY KEY, name TEXT NOT NULL, position TEXT NOT NULL, degree TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '', department TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)));
CREATE TABLE grants(id INTEGER PRIMARY KEY, title TEXT NOT NULL, number TEXT NOT NULL UNIQUE, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE RESTRICT, funder TEXT NOT NULL, amount_minor INTEGER NOT NULL CHECK(amount_minor>=0), currency TEXT NOT NULL, year INTEGER NOT NULL CHECK(year BETWEEN 1900 AND 2100), status TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '');
CREATE TABLE import_batches(
 token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), entity TEXT NOT NULL,
 payload TEXT NOT NULL, expires REAL NOT NULL, committed INTEGER NOT NULL DEFAULT 0 CHECK(committed IN (0,1)));
CREATE TABLE patent_authors(patent_id INTEGER NOT NULL REFERENCES patents(id) ON DELETE CASCADE, employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE RESTRICT, PRIMARY KEY(patent_id,employee_id));
CREATE TABLE patents(id INTEGER PRIMARY KEY, title TEXT NOT NULL, number TEXT NOT NULL UNIQUE, date TEXT NOT NULL, holder TEXT NOT NULL, status TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '');
CREATE TABLE project_members(project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE, employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE RESTRICT, PRIMARY KEY(project_id,employee_id));
CREATE TABLE projects(id INTEGER PRIMARY KEY, title TEXT NOT NULL, code TEXT NOT NULL UNIQUE, leader_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE RESTRICT, start_date TEXT NOT NULL, end_date TEXT NOT NULL, status TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '', CHECK(end_date>=start_date));
CREATE TABLE publication_authors(publication_id INTEGER NOT NULL REFERENCES publications(id) ON DELETE CASCADE, employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE RESTRICT, PRIMARY KEY(publication_id,employee_id));
CREATE TABLE publications(id INTEGER PRIMARY KEY, title TEXT NOT NULL, kind TEXT NOT NULL, year INTEGER NOT NULL CHECK(year BETWEEN 1900 AND 2100), venue TEXT NOT NULL, doi TEXT COLLATE NOCASE UNIQUE, indexing TEXT NOT NULL, status TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '');
CREATE TABLE review_events(
 id INTEGER PRIMARY KEY, workflow_id INTEGER NOT NULL REFERENCES workflow(id) ON DELETE CASCADE,
 actor_id INTEGER NOT NULL REFERENCES users(id), action TEXT NOT NULL, comment TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')));
CREATE TABLE sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, csrf TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE snapshots(
 id INTEGER PRIMARY KEY, year INTEGER NOT NULL CHECK(year BETWEEN 1900 AND 2100), title TEXT NOT NULL,
 payload TEXT NOT NULL, sha256 TEXT NOT NULL, created_by INTEGER NOT NULL REFERENCES users(id),
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')));
CREATE TABLE supervision(id INTEGER PRIMARY KEY, title TEXT NOT NULL, student TEXT NOT NULL, level TEXT NOT NULL, supervisor_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE RESTRICT, year INTEGER NOT NULL CHECK(year BETWEEN 1900 AND 2100), status TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '');
CREATE TABLE "users"(id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','editor','viewer','teacher')), active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)), employee_id INTEGER REFERENCES employees(id) ON DELETE RESTRICT);
CREATE TABLE workflow(
 id INTEGER PRIMARY KEY, entity TEXT NOT NULL, record_id INTEGER NOT NULL,
 owner_id INTEGER REFERENCES users(id), state TEXT NOT NULL DEFAULT 'draft'
 CHECK(state IN ('draft','submitted','returned','approved')), comment TEXT NOT NULL DEFAULT '',
 version INTEGER NOT NULL DEFAULT 1, UNIQUE(entity,record_id));
CREATE INDEX ix_conference_employee ON conference_participants(employee_id);
CREATE INDEX ix_grants_year ON grants(year,status);
CREATE INDEX ix_patent_employee ON patent_authors(employee_id);
CREATE INDEX ix_project_employee ON project_members(employee_id);
CREATE INDEX ix_pub_employee ON publication_authors(employee_id);
CREATE INDEX ix_publications_year ON publications(year,status);
CREATE INDEX ix_supervision_year ON supervision(year);
CREATE INDEX ix_workflow_state ON workflow(state,owner_id);
CREATE TRIGGER cleanup_conferences AFTER DELETE ON conferences BEGIN DELETE FROM workflow WHERE entity='conferences' AND record_id=OLD.id; END;
CREATE TRIGGER cleanup_grants AFTER DELETE ON grants BEGIN DELETE FROM workflow WHERE entity='grants' AND record_id=OLD.id; END;
CREATE TRIGGER cleanup_patents AFTER DELETE ON patents BEGIN DELETE FROM workflow WHERE entity='patents' AND record_id=OLD.id; END;
CREATE TRIGGER cleanup_projects AFTER DELETE ON projects BEGIN DELETE FROM workflow WHERE entity='projects' AND record_id=OLD.id; END;
CREATE TRIGGER cleanup_publications AFTER DELETE ON publications BEGIN DELETE FROM workflow WHERE entity='publications' AND record_id=OLD.id; END;
CREATE TRIGGER cleanup_supervision AFTER DELETE ON supervision BEGIN DELETE FROM workflow WHERE entity='supervision' AND record_id=OLD.id; END;
CREATE TRIGGER snapshots_no_delete BEFORE DELETE ON snapshots BEGIN SELECT RAISE(ABORT,'Immutable report'); END;
CREATE TRIGGER snapshots_no_update BEFORE UPDATE ON snapshots BEGIN SELECT RAISE(ABORT,'Immutable report'); END;