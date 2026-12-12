CREATE TABLE IF NOT EXISTS t05_runs (
    run_id TEXT PRIMARY KEY REFERENCES t01_runs(run_id),
    status TEXT NOT NULL CHECK(status IN ('verified','unavailable','absent')),
    reason TEXT NOT NULL,
    audit_json TEXT NOT NULL
);
