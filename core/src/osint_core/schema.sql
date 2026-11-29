PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    closed_at TEXT
) STRICT;

CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    source_key TEXT NOT NULL,
    source_type TEXT NOT NULL,
    title TEXT NOT NULL,
    uri TEXT,
    collected_at TEXT NOT NULL,
    sha256 TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE(case_id, source_key),
    CHECK (sha256 IS NULL OR length(sha256) = 64),
    CHECK (json_valid(metadata_json))
) STRICT;

CREATE TABLE IF NOT EXISTS entities (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    entity_key TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    label TEXT NOT NULL,
    attributes_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE(case_id, entity_key),
    CHECK (json_valid(attributes_json))
) STRICT;

CREATE TABLE IF NOT EXISTS identifiers (
    id INTEGER PRIMARY KEY,
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    scheme TEXT NOT NULL,
    value TEXT NOT NULL,
    normalized_value TEXT NOT NULL,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE RESTRICT,
    locator TEXT,
    UNIQUE(entity_id, scheme, normalized_value, source_id)
) STRICT;

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    event_key TEXT NOT NULL,
    event_type TEXT NOT NULL,
    label TEXT NOT NULL,
    starts_at TEXT,
    ends_at TEXT,
    attributes_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE(case_id, event_key),
    CHECK (json_valid(attributes_json)),
    CHECK (ends_at IS NULL OR starts_at IS NULL OR ends_at >= starts_at)
) STRICT;

CREATE TABLE IF NOT EXISTS inference_runs (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    run_key TEXT NOT NULL,
    engine TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    parameters_json TEXT NOT NULL DEFAULT '{}',
    requested_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(case_id, run_key),
    CHECK (json_valid(parameters_json))
) STRICT;

CREATE TABLE IF NOT EXISTS assertions (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    assertion_key TEXT NOT NULL,
    layer TEXT NOT NULL CHECK (layer IN ('evidence', 'hypothesis')),
    subject_kind TEXT NOT NULL CHECK (subject_kind IN ('entity', 'event')),
    subject_id INTEGER NOT NULL,
    predicate TEXT NOT NULL,
    object_kind TEXT NOT NULL CHECK (object_kind IN ('entity', 'event', 'literal')),
    object_id INTEGER,
    object_literal_json TEXT,
    polarity INTEGER NOT NULL DEFAULT 1 CHECK (polarity IN (-1, 1)),
    source_id INTEGER REFERENCES sources(id) ON DELETE RESTRICT,
    source_locator TEXT,
    inference_run_id INTEGER REFERENCES inference_runs(id) ON DELETE RESTRICT,
    rationale TEXT,
    confidence REAL,
    review_status TEXT NOT NULL DEFAULT 'unreviewed'
        CHECK (review_status IN ('unreviewed', 'accepted', 'rejected', 'disputed')),
    valid_from TEXT,
    valid_to TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(case_id, assertion_key),
    CHECK (object_literal_json IS NULL OR json_valid(object_literal_json)),
    CHECK ((object_kind = 'literal' AND object_id IS NULL AND object_literal_json IS NOT NULL)
        OR (object_kind != 'literal' AND object_id IS NOT NULL AND object_literal_json IS NULL)),
    CHECK ((layer = 'evidence' AND source_id IS NOT NULL AND inference_run_id IS NULL)
        OR (layer = 'hypothesis' AND source_id IS NULL AND inference_run_id IS NOT NULL
            AND rationale IS NOT NULL AND length(trim(rationale)) > 0)),
    CHECK (confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)),
    CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from)
) STRICT;

CREATE TABLE IF NOT EXISTS derivations (
    hypothesis_assertion_id INTEGER NOT NULL REFERENCES assertions(id) ON DELETE CASCADE,
    parent_assertion_id INTEGER NOT NULL REFERENCES assertions(id) ON DELETE RESTRICT,
    PRIMARY KEY(hypothesis_assertion_id, parent_assertion_id),
    CHECK (hypothesis_assertion_id != parent_assertion_id)
) STRICT;

CREATE INDEX IF NOT EXISTS idx_sources_case ON sources(case_id);
CREATE INDEX IF NOT EXISTS idx_entities_case_type ON entities(case_id, entity_type);
CREATE INDEX IF NOT EXISTS idx_events_case_type ON events(case_id, event_type);
CREATE INDEX IF NOT EXISTS idx_assertions_case_layer ON assertions(case_id, layer);
CREATE INDEX IF NOT EXISTS idx_assertions_subject ON assertions(subject_kind, subject_id);
CREATE INDEX IF NOT EXISTS idx_assertions_object ON assertions(object_kind, object_id);

CREATE TRIGGER IF NOT EXISTS assertions_subject_entity_exists
BEFORE INSERT ON assertions
WHEN NEW.subject_kind = 'entity'
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM entities WHERE id = NEW.subject_id AND case_id = NEW.case_id
    ) THEN RAISE(ABORT, 'subject entity missing or belongs to another case') END;
END;

CREATE TRIGGER IF NOT EXISTS assertions_subject_event_exists
BEFORE INSERT ON assertions
WHEN NEW.subject_kind = 'event'
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM events WHERE id = NEW.subject_id AND case_id = NEW.case_id
    ) THEN RAISE(ABORT, 'subject event missing or belongs to another case') END;
END;

CREATE TRIGGER IF NOT EXISTS assertions_object_entity_exists
BEFORE INSERT ON assertions
WHEN NEW.object_kind = 'entity'
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM entities WHERE id = NEW.object_id AND case_id = NEW.case_id
    ) THEN RAISE(ABORT, 'object entity missing or belongs to another case') END;
END;

CREATE TRIGGER IF NOT EXISTS assertions_object_event_exists
BEFORE INSERT ON assertions
WHEN NEW.object_kind = 'event'
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM events WHERE id = NEW.object_id AND case_id = NEW.case_id
    ) THEN RAISE(ABORT, 'object event missing or belongs to another case') END;
END;

CREATE TRIGGER IF NOT EXISTS derivation_must_target_hypothesis
BEFORE INSERT ON derivations
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM assertions WHERE id = NEW.hypothesis_assertion_id AND layer = 'hypothesis'
    ) THEN RAISE(ABORT, 'derivation target must be a hypothesis') END;
END;


-- Originals and an import ledger, scoped to a case.
CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    mode TEXT NOT NULL CHECK (mode IN ('structured', 'normalized')),
    sha256 TEXT NOT NULL,
    filename TEXT NOT NULL,
    original BLOB NOT NULL,
    imported_at TEXT NOT NULL,
    UNIQUE (case_id, mode, sha256)
) STRICT;

CREATE TABLE IF NOT EXISTS source_documents (
    source_id INTEGER PRIMARY KEY REFERENCES sources(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    content BLOB NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS assertion_reviews (
    id INTEGER PRIMARY KEY,
    assertion_id INTEGER NOT NULL REFERENCES assertions(id) ON DELETE CASCADE,
    previous_status TEXT NOT NULL,
    new_status TEXT NOT NULL,
    reviewer TEXT NOT NULL CHECK (length(trim(reviewer)) > 0),
    note TEXT NOT NULL,
    reviewed_at TEXT NOT NULL
) STRICT;

CREATE VIEW IF NOT EXISTS evidence AS SELECT * FROM sources;
CREATE VIEW IF NOT EXISTS relations AS SELECT * FROM assertions WHERE object_kind != 'literal';
CREATE VIEW IF NOT EXISTS hypotheses AS SELECT * FROM assertions WHERE layer = 'hypothesis';

CREATE VIEW IF NOT EXISTS cross_case_links AS
SELECT 'identifier' AS kind, i.id AS id FROM identifiers i
JOIN entities e ON e.id=i.entity_id JOIN sources s ON s.id=i.source_id
WHERE e.case_id != s.case_id
UNION ALL
SELECT 'assertion', a.id FROM assertions a
WHERE (a.source_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM sources s WHERE s.id=a.source_id AND s.case_id=a.case_id))
OR (a.inference_run_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM inference_runs r WHERE r.id=a.inference_run_id AND r.case_id=a.case_id))
OR (a.subject_kind='entity' AND NOT EXISTS (
    SELECT 1 FROM entities e WHERE e.id=a.subject_id AND e.case_id=a.case_id))
OR (a.subject_kind='event' AND NOT EXISTS (
    SELECT 1 FROM events e WHERE e.id=a.subject_id AND e.case_id=a.case_id))
OR (a.object_kind='entity' AND NOT EXISTS (
    SELECT 1 FROM entities e WHERE e.id=a.object_id AND e.case_id=a.case_id))
OR (a.object_kind='event' AND NOT EXISTS (
    SELECT 1 FROM events e WHERE e.id=a.object_id AND e.case_id=a.case_id))
UNION ALL
SELECT 'derivation', h.id FROM derivations d
JOIN assertions h ON h.id=d.hypothesis_assertion_id
JOIN assertions p ON p.id=d.parent_assertion_id
WHERE h.case_id != p.case_id OR h.layer != 'hypothesis';

CREATE TRIGGER IF NOT EXISTS identifiers_scope AFTER INSERT ON identifiers
WHEN EXISTS (SELECT 1 FROM cross_case_links WHERE kind='identifier' AND id=NEW.id)
BEGIN
    SELECT RAISE(ABORT, 'identifier source belongs to another case');
END;

CREATE TRIGGER IF NOT EXISTS assertions_scope AFTER INSERT ON assertions
WHEN EXISTS (SELECT 1 FROM cross_case_links WHERE kind='assertion' AND id=NEW.id)
BEGIN
    SELECT RAISE(ABORT, 'assertion reference missing or belongs to another case');
END;

CREATE TRIGGER IF NOT EXISTS derivations_scope BEFORE INSERT ON derivations
WHEN NOT EXISTS (
    SELECT 1 FROM assertions h JOIN assertions p ON h.case_id=p.case_id
    WHERE h.id=NEW.hypothesis_assertion_id AND p.id=NEW.parent_assertion_id)
BEGIN
    SELECT RAISE(ABORT, 'derivation belongs to another case');
END;

CREATE TRIGGER IF NOT EXISTS derivations_acyclic BEFORE INSERT ON derivations
WHEN EXISTS (
    WITH RECURSIVE ancestors(id) AS (
        SELECT NEW.parent_assertion_id
        UNION
        SELECT d.parent_assertion_id FROM derivations d JOIN ancestors a
        ON d.hypothesis_assertion_id=a.id
    )
    SELECT 1 FROM ancestors WHERE id=NEW.hypothesis_assertion_id)
BEGIN
    SELECT RAISE(ABORT, 'cyclic derivation');
END;

CREATE TRIGGER IF NOT EXISTS review_apply AFTER INSERT ON assertion_reviews
BEGIN
    UPDATE assertions SET review_status=NEW.new_status WHERE id=NEW.assertion_id;
END;

CREATE TRIGGER IF NOT EXISTS review_check BEFORE INSERT ON assertion_reviews
WHEN NEW.previous_status != (SELECT review_status FROM assertions WHERE id=NEW.assertion_id)
  OR NEW.previous_status = NEW.new_status
BEGIN
    SELECT RAISE(ABORT, 'review must change the current status');
END;

CREATE TRIGGER IF NOT EXISTS review_guard BEFORE UPDATE OF review_status ON assertions
WHEN NEW.review_status != OLD.review_status AND NOT EXISTS (
    SELECT 1 FROM assertion_reviews WHERE assertion_id=OLD.id
    AND previous_status=OLD.review_status AND new_status=NEW.review_status
    AND id=(SELECT max(id) FROM assertion_reviews WHERE assertion_id=OLD.id))
BEGIN
    SELECT RAISE(ABORT, 'review requires a history entry');
END;

CREATE INDEX IF NOT EXISTS idx_review_assertion ON assertion_reviews(assertion_id, id);
CREATE INDEX IF NOT EXISTS idx_identifier_match ON identifiers(scheme, normalized_value, entity_id);
CREATE INDEX IF NOT EXISTS idx_derivation_parent ON derivations(parent_assertion_id);

-- Core records are append-oriented. Reviews use the dedicated history.

CREATE TRIGGER IF NOT EXISTS sources_immutable BEFORE UPDATE ON sources
BEGIN
    SELECT RAISE(ABORT, 'record is immutable');
END;

CREATE TRIGGER IF NOT EXISTS entities_immutable BEFORE UPDATE ON entities
BEGIN
    SELECT RAISE(ABORT, 'record is immutable');
END;

CREATE TRIGGER IF NOT EXISTS events_immutable BEFORE UPDATE ON events
BEGIN
    SELECT RAISE(ABORT, 'record is immutable');
END;

CREATE TRIGGER IF NOT EXISTS inference_runs_immutable BEFORE UPDATE ON inference_runs
BEGIN
    SELECT RAISE(ABORT, 'record is immutable');
END;

CREATE TRIGGER IF NOT EXISTS assertions_immutable BEFORE UPDATE OF id, case_id, assertion_key, layer, subject_kind, subject_id, predicate, object_kind, object_id, object_literal_json, polarity, source_id, source_locator, inference_run_id, rationale, confidence, valid_from, valid_to, created_at ON assertions
BEGIN
    SELECT RAISE(ABORT, 'record is immutable');
END;

CREATE TRIGGER IF NOT EXISTS identifiers_immutable BEFORE UPDATE ON identifiers
BEGIN
    SELECT RAISE(ABORT, 'record is immutable');
END;

CREATE TRIGGER IF NOT EXISTS derivations_immutable BEFORE UPDATE ON derivations
BEGIN
    SELECT RAISE(ABORT, 'record is immutable');
END;

CREATE TRIGGER IF NOT EXISTS imports_immutable BEFORE UPDATE ON imports
BEGIN
    SELECT RAISE(ABORT, 'record is immutable');
END;

CREATE TRIGGER IF NOT EXISTS source_documents_immutable BEFORE UPDATE ON source_documents
BEGIN
    SELECT RAISE(ABORT, 'record is immutable');
END;

CREATE TRIGGER IF NOT EXISTS assertion_reviews_immutable BEFORE UPDATE ON assertion_reviews
BEGIN
    SELECT RAISE(ABORT, 'record is immutable');
END;

CREATE TRIGGER IF NOT EXISTS sources_delete_guard BEFORE DELETE ON sources
WHEN EXISTS (SELECT 1 FROM cases WHERE id=OLD.case_id)
BEGIN
    SELECT RAISE(ABORT, 'record is retained with its case');
END;

CREATE TRIGGER IF NOT EXISTS entities_delete_guard BEFORE DELETE ON entities
WHEN EXISTS (SELECT 1 FROM cases WHERE id=OLD.case_id)
BEGIN
    SELECT RAISE(ABORT, 'record is retained with its case');
END;

CREATE TRIGGER IF NOT EXISTS events_delete_guard BEFORE DELETE ON events
WHEN EXISTS (SELECT 1 FROM cases WHERE id=OLD.case_id)
BEGIN
    SELECT RAISE(ABORT, 'record is retained with its case');
END;

CREATE TRIGGER IF NOT EXISTS inference_runs_delete_guard BEFORE DELETE ON inference_runs
WHEN EXISTS (SELECT 1 FROM cases WHERE id=OLD.case_id)
BEGIN
    SELECT RAISE(ABORT, 'record is retained with its case');
END;

CREATE TRIGGER IF NOT EXISTS assertions_delete_guard BEFORE DELETE ON assertions
WHEN EXISTS (SELECT 1 FROM cases WHERE id=OLD.case_id)
BEGIN
    SELECT RAISE(ABORT, 'record is retained with its case');
END;

CREATE TRIGGER IF NOT EXISTS imports_delete_guard BEFORE DELETE ON imports
WHEN EXISTS (SELECT 1 FROM cases WHERE id=OLD.case_id)
BEGIN
    SELECT RAISE(ABORT, 'record is retained with its case');
END;

CREATE TRIGGER IF NOT EXISTS identifiers_delete_guard BEFORE DELETE ON identifiers
WHEN EXISTS (SELECT 1 FROM cases WHERE id=(SELECT case_id FROM entities WHERE id=OLD.entity_id))
BEGIN
    SELECT RAISE(ABORT, 'record is retained with its case');
END;

CREATE TRIGGER IF NOT EXISTS derivations_delete_guard BEFORE DELETE ON derivations
WHEN EXISTS (SELECT 1 FROM cases WHERE id=(SELECT case_id FROM assertions WHERE id=OLD.hypothesis_assertion_id))
BEGIN
    SELECT RAISE(ABORT, 'record is retained with its case');
END;

CREATE TRIGGER IF NOT EXISTS source_documents_delete_guard BEFORE DELETE ON source_documents
WHEN EXISTS (SELECT 1 FROM cases WHERE id=(SELECT case_id FROM sources WHERE id=OLD.source_id))
BEGIN
    SELECT RAISE(ABORT, 'record is retained with its case');
END;

CREATE TRIGGER IF NOT EXISTS assertion_reviews_delete_guard BEFORE DELETE ON assertion_reviews
WHEN EXISTS (SELECT 1 FROM cases WHERE id=(SELECT case_id FROM assertions WHERE id=OLD.assertion_id))
BEGIN
    SELECT RAISE(ABORT, 'record is retained with its case');
END;
