CREATE TABLE investigations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    archived INTEGER NOT NULL DEFAULT 0,
    deleted_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE boards (
    id TEXT PRIMARY KEY,
    investigation_id TEXT NOT NULL REFERENCES investigations(id),
    title TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT '{"placements":[],"groups":[],"viewport":{"x":0,"y":0,"zoom":1}}',
    version INTEGER NOT NULL DEFAULT 1,
    deleted_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX boards_investigation ON boards(investigation_id);
CREATE TABLE entities (
    id TEXT PRIMARY KEY,
    investigation_id TEXT NOT NULL REFERENCES investigations(id),
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'À vérifier',
    priority TEXT NOT NULL DEFAULT 'normal',
    confidence INTEGER,
    tags TEXT NOT NULL DEFAULT '[]',
    properties TEXT NOT NULL DEFAULT '[]',
    dates TEXT NOT NULL DEFAULT '[]',
    checklists TEXT NOT NULL DEFAULT '[]',
    notes TEXT NOT NULL DEFAULT '',
    provenance TEXT NOT NULL DEFAULT '[]',
    deleted_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX entities_investigation ON entities(investigation_id,deleted_at);
CREATE UNIQUE INDEX entities_case_identity ON entities(investigation_id,id);
CREATE TABLE relations (
    id TEXT PRIMARY KEY,
    investigation_id TEXT NOT NULL REFERENCES investigations(id),
    source_id TEXT NOT NULL REFERENCES entities(id),
    target_id TEXT NOT NULL REFERENCES entities(id),
    type TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    confidence INTEGER,
    status TEXT NOT NULL DEFAULT 'hypothesis',
    directed INTEGER NOT NULL DEFAULT 1,
    sources TEXT NOT NULL DEFAULT '[]',
    valid_from TEXT,
    valid_to TEXT,
    deleted_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(investigation_id,source_id) REFERENCES entities(investigation_id,id),
    FOREIGN KEY(investigation_id,target_id) REFERENCES entities(investigation_id,id)
);
CREATE INDEX relations_case ON relations(investigation_id,deleted_at);
CREATE INDEX relations_source ON relations(source_id);
CREATE INDEX relations_target ON relations(target_id);
CREATE TABLE documents (
    id TEXT PRIMARY KEY,
    investigation_id TEXT NOT NULL REFERENCES investigations(id),
    entity_id TEXT REFERENCES entities(id),
    kind TEXT NOT NULL DEFAULT 'file',
    filename TEXT NOT NULL,
    media_type TEXT NOT NULL DEFAULT 'application/octet-stream',
    size INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT,
    url TEXT,
    caption TEXT NOT NULL DEFAULT '',
    metadata TEXT NOT NULL DEFAULT '{}',
    upload_key TEXT,
    deleted_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE(investigation_id,upload_key),
    FOREIGN KEY(investigation_id,entity_id) REFERENCES entities(investigation_id,id)
);
CREATE UNIQUE INDEX documents_case_identity ON documents(investigation_id,id);
CREATE INDEX documents_entity ON documents(entity_id,deleted_at);
CREATE TABLE comments (
    id TEXT PRIMARY KEY,
    investigation_id TEXT NOT NULL REFERENCES investigations(id),
    entity_id TEXT REFERENCES entities(id),
    document_id TEXT REFERENCES documents(id),
    author TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'observation',
    body TEXT NOT NULL,
    mentions TEXT NOT NULL DEFAULT '[]',
    deleted_at TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY(investigation_id,entity_id) REFERENCES entities(investigation_id,id),
    FOREIGN KEY(investigation_id,document_id) REFERENCES documents(investigation_id,id)
);
CREATE INDEX comments_entity ON comments(entity_id,created_at);
CREATE TABLE activity (
    id INTEGER PRIMARY KEY,
    investigation_id TEXT NOT NULL REFERENCES investigations(id),
    entity_id TEXT,
    target_id TEXT,
    action TEXT NOT NULL,
    author TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX activity_case ON activity(investigation_id,id);
CREATE INDEX activity_entity ON activity(entity_id,id);
CREATE TABLE mutations (
    id TEXT PRIMARY KEY,
    scope TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    response TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE external_refs (
    investigation_id TEXT NOT NULL REFERENCES investigations(id),
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    entity_id TEXT NOT NULL REFERENCES entities(id),
    PRIMARY KEY(investigation_id,source,external_id)
);
CREATE VIRTUAL TABLE entity_search USING fts5(
    entity_id UNINDEXED,
    investigation_id UNINDEXED,
    title,
    body,
    tokenize='unicode61 remove_diacritics 2'
);
