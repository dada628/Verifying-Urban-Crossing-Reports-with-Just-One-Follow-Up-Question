CREATE TABLE IF NOT EXISTS assessment_streams (
  run_id TEXT PRIMARY KEY REFERENCES review_runs(run_id),
  case_id TEXT NOT NULL,
  events_json TEXT NOT NULL,
  view_json TEXT NOT NULL,
  digest TEXT NOT NULL
);
