CREATE TABLE IF NOT EXISTS transfer_versions(
 session_id TEXT NOT NULL, origin TEXT NOT NULL, revision INTEGER NOT NULL,
 confirmed INTEGER NOT NULL, wording TEXT NOT NULL, source_hash TEXT NOT NULL,
 rewrite_hash TEXT NOT NULL, digest TEXT NOT NULL, document TEXT NOT NULL,
 created_utc TEXT NOT NULL DEFAULT(strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 PRIMARY KEY(session_id,origin,revision,confirmed)
);
CREATE TABLE IF NOT EXISTS transfer_exports(
 session_id TEXT NOT NULL, origin TEXT NOT NULL, revision INTEGER NOT NULL, confirmed INTEGER NOT NULL CHECK(confirmed=1),
 zh_json TEXT NOT NULL,en_json TEXT NOT NULL,zh_md TEXT NOT NULL,en_md TEXT NOT NULL,
 PRIMARY KEY(session_id,origin,revision),
 FOREIGN KEY(session_id,origin,revision,confirmed) REFERENCES transfer_versions
);
