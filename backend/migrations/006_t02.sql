CREATE TABLE IF NOT EXISTS t02_runs (
    run_id TEXT PRIMARY KEY,
    reason TEXT NOT NULL,
    asked_count INTEGER NOT NULL CHECK (asked_count IN (0,1)),
    fixture_calls INTEGER NOT NULL,
    network_calls INTEGER NOT NULL,
    receipt_json TEXT NOT NULL
);
