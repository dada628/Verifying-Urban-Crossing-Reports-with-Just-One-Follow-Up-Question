CREATE TABLE IF NOT EXISTS t01_runs (
    run_id TEXT PRIMARY KEY,
    result TEXT NOT NULL CHECK(result IN ('ACCEPTED','REJECTED')),
    audit_json TEXT NOT NULL
);
