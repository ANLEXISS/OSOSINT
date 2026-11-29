CREATE TABLE core_worker_status (
    id INTEGER PRIMARY KEY CHECK(id=1),
    last_seen REAL NOT NULL,
    tor_ready INTEGER NOT NULL CHECK(tor_ready IN (0,1)),
    detail TEXT NOT NULL
);
CREATE TABLE core_jobs (
    id TEXT PRIMARY KEY,
    investigation_id TEXT NOT NULL REFERENCES investigations(id),
    entity_id TEXT NOT NULL,
    url TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending','running','completed','failed','cancelled')),
    attempt INTEGER NOT NULL DEFAULT 0,
    lease_token TEXT,
    lease_until REAL,
    error TEXT NOT NULL DEFAULT '',
    revision TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(investigation_id,entity_id) REFERENCES entities(investigation_id,id)
);
CREATE INDEX core_jobs_queue ON core_jobs(status,created_at);
