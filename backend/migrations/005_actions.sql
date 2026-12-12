CREATE TABLE IF NOT EXISTS action_runs (
    run_id TEXT PRIMARY KEY REFERENCES evidence_runs(run_id),
    rule_version TEXT NOT NULL,
    config_sha256 TEXT NOT NULL,
    total_cost INTEGER NOT NULL CHECK (total_cost >= 0),
    plan_json TEXT NOT NULL
);
