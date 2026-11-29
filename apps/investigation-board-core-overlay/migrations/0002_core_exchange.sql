CREATE TABLE core_batches (
    investigation_id TEXT NOT NULL REFERENCES investigations(id),
    producer TEXT NOT NULL,
    core_case_id TEXT NOT NULL,
    revision TEXT NOT NULL,
    payload TEXT NOT NULL,
    received_at TEXT NOT NULL,
    PRIMARY KEY (investigation_id,producer,core_case_id,revision)
);
CREATE TABLE core_suggestions (
    id TEXT PRIMARY KEY,
    investigation_id TEXT NOT NULL REFERENCES investigations(id),
    producer TEXT NOT NULL,
    core_case_id TEXT NOT NULL,
    origin_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('node','assertion')),
    revision TEXT NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','accepted','rejected','revised')),
    board_id TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(investigation_id,producer,core_case_id,origin_id,revision)
);
CREATE INDEX core_suggestions_case ON core_suggestions(investigation_id,status);
CREATE TABLE core_mappings (
    investigation_id TEXT NOT NULL REFERENCES investigations(id),
    producer TEXT NOT NULL,
    core_case_id TEXT NOT NULL,
    origin_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    board_id TEXT NOT NULL,
    revision TEXT NOT NULL,
    PRIMARY KEY(investigation_id,producer,core_case_id,origin_id)
);
CREATE TABLE core_sync_log (
    id INTEGER PRIMARY KEY,
    investigation_id TEXT NOT NULL REFERENCES investigations(id),
    action TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL
);
