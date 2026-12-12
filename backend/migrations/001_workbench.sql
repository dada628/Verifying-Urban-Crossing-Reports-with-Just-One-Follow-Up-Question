BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY,
    occurred_at_utc TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    event TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_runs (
    run_id TEXT PRIMARY KEY,
    occurred_at_utc TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    note_id TEXT NOT NULL, cutoff_utc TEXT NOT NULL, source_tag TEXT NOT NULL,
    model_mode TEXT NOT NULL, text_model_id TEXT, vision_model_id TEXT,
    prompt_version TEXT NOT NULL, rule_version TEXT NOT NULL, data_snapshot TEXT NOT NULL,
    input_fingerprint TEXT NOT NULL, draft_fingerprint TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('DIRECT','WAIT','ASK'))
);
CREATE TABLE IF NOT EXISTS lock_receipts (
    lock_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
    note_id TEXT NOT NULL, cutoff_utc TEXT NOT NULL,
    input_fingerprint TEXT NOT NULL, draft_fingerprint TEXT NOT NULL,
    prompt_version TEXT NOT NULL, rule_version TEXT NOT NULL,
    UNIQUE(session_id, note_id, cutoff_utc)
);
COMMIT;
