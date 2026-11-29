"""SQLite persistence and integrity checks."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = "2"


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path | str) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA recursive_triggers = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def initialize(path: Path | str) -> None:
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    with closing(connect(path)) as conn, conn:
        # executescript commits any existing transaction, so open it in the script.
        conn.executescript("BEGIN IMMEDIATE;\n" + schema)
        existing = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        if existing and existing[0] not in ("1", SCHEMA_VERSION):
            raise ValueError(f"Unsupported schema version: {existing[0]}")
        if conn.execute("SELECT 1 FROM cross_case_links LIMIT 1").fetchone():
            raise ValueError("Migration refused: invalid case references in existing data")
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Migration refused: broken foreign keys in existing data")
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (SCHEMA_VERSION,),
        )


def review(conn: sqlite3.Connection, case_id: int, key: str, status: str,
           reviewer: str, note: str = "") -> None:
    cursor = conn.execute(
        """INSERT INTO assertion_reviews(assertion_id, previous_status, new_status, reviewer, note, reviewed_at)
           SELECT id, review_status, ?, ?, ?, ? FROM assertions WHERE case_id=? AND assertion_key=?""",
        (status, reviewer, note, now_utc(), case_id, key),
    )
    if not cursor.rowcount:
        raise ValueError(f"Unknown assertion in case {case_id}: {key}")


def create_case(conn: sqlite3.Connection, title: str, description: str = "") -> int:
    cursor = conn.execute(
        "INSERT INTO cases(title, description, created_at) VALUES (?, ?, ?)",
        (title, description, now_utc()),
    )
    return int(cursor.lastrowid)


def audit(conn: sqlite3.Connection, case_id: int | None = None) -> dict:
    where = " WHERE case_id = ?" if case_id is not None else ""
    params = (case_id,) if case_id is not None else ()
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    foreign_keys = [dict(row) for row in conn.execute("PRAGMA foreign_key_check")]
    counts = {}
    for table in ("cases", "sources", "entities", "events", "inference_runs", "assertions"):
        table_where = where if table != "cases" else (" WHERE id = ?" if case_id is not None else "")
        counts[table] = conn.execute(f"SELECT count(*) FROM {table}{table_where}", params).fetchone()[0]
    if case_id is None:
        counts["identifiers"] = conn.execute("SELECT count(*) FROM identifiers").fetchone()[0]
    else:
        counts["identifiers"] = conn.execute(
            "SELECT count(*) FROM identifiers i JOIN entities e ON e.id=i.entity_id WHERE e.case_id=?",
            (case_id,),
        ).fetchone()[0]

    assertions = conn.execute(
        "SELECT layer, count(*) AS n FROM assertions" + where + " GROUP BY layer", params
    ).fetchall()
    layers = {row["layer"]: row["n"] for row in assertions}

    invalid_derivations = conn.execute(
        """
        SELECT count(*) FROM derivations d
        JOIN assertions h ON h.id=d.hypothesis_assertion_id
        JOIN assertions p ON p.id=d.parent_assertion_id
        WHERE h.layer!='hypothesis' OR h.case_id!=p.case_id
        """
    ).fetchone()[0]
    schema_version_row = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    scoped_check = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='cross_case_links'"
    ).fetchone()
    violations = [dict(row) for row in conn.execute("SELECT * FROM cross_case_links")] if scoped_check else []
    digest_errors = []
    if scoped_check:
        for row in conn.execute("SELECT id, original, sha256 FROM imports" + where, params):
            if hashlib.sha256(row["original"]).hexdigest() != row["sha256"]:
                digest_errors.append({"kind": "import", "id": row["id"]})
        documents = """SELECT s.id, s.sha256, d.content FROM source_documents d
                       JOIN sources s ON s.id=d.source_id"""
        for row in conn.execute(documents + where, params):
            if hashlib.sha256(row["content"]).hexdigest() != row["sha256"]:
                digest_errors.append({"kind": "document", "id": row["id"]})
    if case_id is not None and not counts["cases"]:
        raise ValueError(f"case {case_id} does not exist")
    report = {
        "ok": integrity == "ok" and not foreign_keys and invalid_derivations == 0 and not violations and not digest_errors
        and bool(schema_version_row and schema_version_row[0] == SCHEMA_VERSION),
        "integrity_check": integrity,
        "schema_version": schema_version_row[0] if schema_version_row else None,
        "foreign_key_violations": foreign_keys,
        "invalid_case_links": violations,
        "digest_errors": digest_errors,
        "invalid_derivations": invalid_derivations,
        "counts": counts,
        "assertion_layers": {"evidence": layers.get("evidence", 0), "hypothesis": layers.get("hypothesis", 0)},
    }
    return report


def dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
