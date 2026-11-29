"""Strict normalized JSONL importer.

The importer is intentionally transactional: one invalid record rolls back the file.
References use stable keys within a case rather than database row identifiers.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from .db import dumps, now_utc
from .normalize import normalize_record


class ImportErrorDetail(ValueError):
    pass


def _required(record: dict[str, Any], *names: str) -> None:
    missing = [name for name in names if name not in record or record[name] in (None, "")]
    if missing:
        raise ImportErrorDetail(f"missing required field(s): {', '.join(missing)}")


def _id_for(conn: sqlite3.Connection, table: str, case_id: int, key_name: str, key: str) -> int:
    row = conn.execute(
        f"SELECT id FROM {table} WHERE case_id=? AND {key_name}=?", (case_id, key)
    ).fetchone()
    if row is None:
        raise ImportErrorDetail(f"unknown {key_name}: {key!r}")
    return int(row[0])


def _endpoint(conn: sqlite3.Connection, case_id: int, endpoint: dict[str, Any]) -> tuple[str, int | None, str | None]:
    if not isinstance(endpoint, dict):
        raise ImportErrorDetail("endpoint must be a JSON object")
    _required(endpoint, "kind")
    kind = endpoint["kind"]
    if kind == "entity":
        _required(endpoint, "key")
        return kind, _id_for(conn, "entities", case_id, "entity_key", endpoint["key"]), None
    if kind == "event":
        _required(endpoint, "key")
        return kind, _id_for(conn, "events", case_id, "event_key", endpoint["key"]), None
    if kind == "literal":
        if "value" not in endpoint:
            raise ImportErrorDetail("literal endpoint requires value")
        return kind, None, dumps(endpoint["value"])
    raise ImportErrorDetail(f"invalid endpoint kind: {kind!r}")


def _insert(conn: sqlite3.Connection, case_id: int, record: dict[str, Any], directory: Path) -> None:
    kind = record.get("record")
    if "key" in record and (not isinstance(record["key"], str) or not record["key"].strip()):
        raise ImportErrorDetail("key must be non-empty text")
    if kind == "source":
        _required(record, "key", "source_type", "title", "collected_at")
        sha256 = record.get("sha256")
        local_file = record.get("local_file")
        content = None
        if local_file:
            document = (directory / local_file).resolve()
            if not document.is_relative_to(directory) or not document.is_file():
                raise ImportErrorDetail("local_file must be a regular file inside the import directory")
            content = document.read_bytes()
            calculated = hashlib.sha256(content).hexdigest()
            if sha256 and (not isinstance(sha256, str) or sha256.lower() != calculated):
                raise ImportErrorDetail(f"sha256 mismatch for source {record['key']!r}")
            sha256 = calculated
        if sha256 is not None:
            if not isinstance(sha256, str) or len(sha256) != 64 or any(c not in "0123456789abcdefABCDEF" for c in sha256):
                raise ImportErrorDetail("invalid SHA-256")
            sha256 = sha256.lower()
        cursor = conn.execute(
            """INSERT INTO sources(case_id, source_key, source_type, title, uri, collected_at, sha256, metadata_json)
               VALUES(?,?,?,?,?,?,?,?)""",
            (case_id, record["key"], record["source_type"], record["title"], record.get("uri"),
             record["collected_at"], sha256, dumps(record.get("metadata", {}))),
        )
        if content is not None:
            conn.execute(
                "INSERT INTO source_documents(source_id, filename, content) VALUES(?,?,?)",
                (cursor.lastrowid, local_file, content),
            )
        return

    if kind == "entity":
        _required(record, "key", "entity_type", "label")
        conn.execute(
            "INSERT INTO entities(case_id,entity_key,entity_type,label,attributes_json,created_at) VALUES(?,?,?,?,?,?)",
            (case_id, record["key"], record["entity_type"], record["label"],
             dumps(record.get("attributes", {})), now_utc()),
        )
        return

    if kind == "identifier":
        _required(record, "entity", "scheme", "value", "source")
        entity_id = _id_for(conn, "entities", case_id, "entity_key", record["entity"])
        source_id = _id_for(conn, "sources", case_id, "source_key", record["source"])
        normalized = record.get("normalized_value", str(record["value"]).strip().casefold())
        conn.execute(
            "INSERT INTO identifiers(entity_id,scheme,value,normalized_value,source_id,locator) VALUES(?,?,?,?,?,?)",
            (entity_id, record["scheme"], str(record["value"]), normalized, source_id, record.get("locator")),
        )
        return

    if kind == "event":
        _required(record, "key", "event_type", "label")
        conn.execute(
            """INSERT INTO events(case_id,event_key,event_type,label,starts_at,ends_at,attributes_json,created_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (case_id, record["key"], record["event_type"], record["label"], record.get("starts_at"),
             record.get("ends_at"), dumps(record.get("attributes", {})), now_utc()),
        )
        return


    if kind == "inference_run":
        _required(record, "key", "engine", "engine_version", "requested_by")
        conn.execute(
            """INSERT INTO inference_runs(case_id,run_key,engine,engine_version,parameters_json,requested_by,created_at)
               VALUES(?,?,?,?,?,?,?)""",
            (case_id, record["key"], record["engine"], record["engine_version"],
             dumps(record.get("parameters", {})), record["requested_by"], now_utc()),
        )
        return


    if kind == "assertion":
        _required(record, "key", "layer", "subject", "predicate", "object")
        subject_kind, subject_id, _ = _endpoint(conn, case_id, record["subject"])
        if subject_kind == "literal":
            raise ImportErrorDetail("assertion subject cannot be a literal")
        object_kind, object_id, object_literal = _endpoint(conn, case_id, record["object"])
        layer = record["layer"]
        source_id = None
        run_id = None
        if layer == "evidence":
            _required(record, "source")
            source_id = _id_for(conn, "sources", case_id, "source_key", record["source"])
        elif layer == "hypothesis":
            _required(record, "inference_run", "rationale")
            run_id = _id_for(conn, "inference_runs", case_id, "run_key", record["inference_run"])
        else:
            raise ImportErrorDetail("layer must be 'evidence' or 'hypothesis'")
        cursor = conn.execute(
            """INSERT INTO assertions(
                case_id,assertion_key,layer,subject_kind,subject_id,predicate,object_kind,object_id,
                object_literal_json,polarity,source_id,source_locator,inference_run_id,rationale,
                confidence,review_status,valid_from,valid_to,created_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (case_id, record["key"], layer, subject_kind, subject_id, record["predicate"], object_kind,
             object_id, object_literal, int(record.get("polarity", 1)), source_id, record.get("locator"),
             run_id, record.get("rationale"), record.get("confidence"), record.get("review_status", "unreviewed"),
             record.get("valid_from"), record.get("valid_to"), now_utc()),
        )
        assertion_id = int(cursor.lastrowid)
        parents = record.get("derived_from", [])
        if not isinstance(parents, list) or not all(isinstance(key, str) for key in parents):
            raise ImportErrorDetail("derived_from must be a list of assertion keys")
        for parent_key in parents:
            parent_id = _id_for(conn, "assertions", case_id, "assertion_key", parent_key)
            conn.execute(
                "INSERT INTO derivations(hypothesis_assertion_id,parent_assertion_id) VALUES(?,?)",
                (assertion_id, parent_id),
            )
        return

    raise ImportErrorDetail(f"unknown record type: {kind!r}")


def _invalid_constant(value: str) -> None:
    raise ImportErrorDetail(f"invalid JSON constant: {value}")


def import_jsonl(conn: sqlite3.Connection, case_id: int, path: Path | str,
                 *, structured: bool = False) -> int:
    path = Path(path)
    original = path.read_bytes()
    sha256 = hashlib.sha256(original).hexdigest()
    mode = "structured" if structured else "normalized"
    count = 0
    # A top-level savepoint commits on release. With a caller transaction it
    # rolls back only this file on error.
    conn.execute("SAVEPOINT import_jsonl")
    try:
        if conn.execute("SELECT 1 FROM cases WHERE id=?", (case_id,)).fetchone() is None:
            raise ImportErrorDetail(f"case {case_id} does not exist")
        inserted = conn.execute(
            """INSERT INTO imports(case_id,mode,sha256,filename,original,imported_at)
               VALUES(?,?,?,?,?,?) ON CONFLICT(case_id,mode,sha256) DO NOTHING""",
            (case_id, mode, sha256, path.name, original, now_utc()),
        )
        if inserted.rowcount:
            directory = path.absolute().parent.resolve()
            for line_no, line in enumerate(original.decode("utf-8-sig").split("\n"), 1):
                if not line.strip() or line.lstrip().startswith("#"):
                    continue
                try:
                    record = json.loads(line, parse_constant=_invalid_constant)
                    if not isinstance(record, dict):
                        raise ImportErrorDetail("record must be a JSON object")
                    _insert(conn, case_id, normalize_record(record, structured=structured), directory)
                    count += 1
                except (sqlite3.Error, OSError, TypeError, ValueError, OverflowError) as exc:
                    raise ImportErrorDetail(f"{path}:{line_no}: {exc}") from exc
    except BaseException:
        conn.execute("ROLLBACK TO import_jsonl")
        conn.execute("RELEASE import_jsonl")
        raise
    conn.execute("RELEASE import_jsonl")
    return count
