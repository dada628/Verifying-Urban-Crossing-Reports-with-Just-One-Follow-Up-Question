-- Legacy lock_receipts admits only one receipt per session/cutoff.
-- Retain it intact. Runtime receipts bind immutable, independently versioned drafts.
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS assessment_versions(
 session_id TEXT NOT NULL, note TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
 run_id TEXT NOT NULL, document TEXT NOT NULL, digest TEXT NOT NULL,
 PRIMARY KEY(session_id,note,revision)
);
CREATE TABLE IF NOT EXISTS assessment_locks(
 lock_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, note TEXT NOT NULL, revision INTEGER NOT NULL,
 receipt TEXT NOT NULL, digest TEXT NOT NULL, UNIQUE(session_id,note,revision),
 FOREIGN KEY(session_id,note,revision) REFERENCES assessment_versions
);
CREATE TABLE IF NOT EXISTS disclosures(
 lock_id TEXT PRIMARY KEY REFERENCES assessment_locks, document TEXT NOT NULL,digest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS disclosure_audit(
 id INTEGER PRIMARY KEY, created_utc TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 event_id TEXT NOT NULL,session_id TEXT NOT NULL,note TEXT NOT NULL,operation TEXT NOT NULL,
 request_hash TEXT NOT NULL,outcome TEXT NOT NULL,revision INTEGER, result_hash TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS accepted_disclosure_event ON disclosure_audit(event_id) WHERE outcome='OK';
COMMIT;
