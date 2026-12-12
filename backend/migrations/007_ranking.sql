CREATE TABLE IF NOT EXISTS ranking_runs (
    run_id TEXT PRIMARY KEY REFERENCES action_runs(run_id),
    rule_version TEXT NOT NULL,
    config_sha256 TEXT NOT NULL,
    candidate_hash TEXT NOT NULL,
    winner TEXT,
    reason TEXT NOT NULL,
    ranking_json TEXT NOT NULL
);
