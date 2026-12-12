CREATE TABLE IF NOT EXISTS evidence_runs (
    run_id TEXT PRIMARY KEY REFERENCES t01_runs(run_id),
    proof_json TEXT NOT NULL,
    decision_json TEXT NOT NULL,
    draft_json TEXT NOT NULL
);
