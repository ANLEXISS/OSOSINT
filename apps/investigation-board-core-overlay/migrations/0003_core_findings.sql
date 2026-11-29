CREATE TABLE core_findings (
    id TEXT PRIMARY KEY,
    investigation_id TEXT NOT NULL REFERENCES investigations(id),
    entity_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('identity','corroboration','contradiction','search')),
    fingerprint TEXT NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','accepted','rejected','revised')),
    version INTEGER NOT NULL DEFAULT 1,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(investigation_id,entity_id) REFERENCES entities(investigation_id,id),
    UNIQUE(investigation_id,entity_id,kind,fingerprint)
);
