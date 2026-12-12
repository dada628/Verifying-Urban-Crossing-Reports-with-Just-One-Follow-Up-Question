CREATE TABLE IF NOT EXISTS workflow_states (
    workflow_id TEXT PRIMARY KEY REFERENCES reply_locks(lock_id),
    version INTEGER NOT NULL CHECK(version>0),
    state_json TEXT NOT NULL,
    state_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workflow_events (
    event_id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL REFERENCES workflow_states(workflow_id),
    version INTEGER NOT NULL,
    request_hash TEXT NOT NULL,
    event_json TEXT NOT NULL,
    reply_id TEXT UNIQUE REFERENCES t03_runs(reply_id),
    result_hash TEXT NOT NULL,
    UNIQUE(workflow_id,version)
);
CREATE TABLE IF NOT EXISTS workflow_drafts (
    event_id TEXT PRIMARY KEY REFERENCES workflow_events(event_id),
    draft_json TEXT NOT NULL,
    draft_hash TEXT NOT NULL,
    changes_json TEXT NOT NULL
);
