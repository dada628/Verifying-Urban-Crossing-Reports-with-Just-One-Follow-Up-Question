CREATE TABLE IF NOT EXISTS reply_locks (
    lock_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES review_runs(run_id),
    lock_hash TEXT NOT NULL,
    lock_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reply_inputs (
    reply_id TEXT PRIMARY KEY,
    lock_id TEXT NOT NULL REFERENCES reply_locks(lock_id),
    input_hash TEXT NOT NULL,
    source TEXT NOT NULL CHECK(source IN ('REAL_THREAD_REPLY','INTERACTIVE_DRILL_REPLY')),
    input_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS t03_runs (
    reply_id TEXT PRIMARY KEY REFERENCES reply_inputs(reply_id),
    kind TEXT NOT NULL,
    included INTEGER NOT NULL CHECK(included IN (0,1)),
    fixture_calls INTEGER NOT NULL,
    network_calls INTEGER NOT NULL,
    result_json TEXT NOT NULL,
    digest TEXT NOT NULL
);
