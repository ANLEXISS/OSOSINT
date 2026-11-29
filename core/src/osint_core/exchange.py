"""Versioned, provenance-preserving exchange with Investigation Board.

The caller supplies a persistent producer UUID. Row identifiers alone do not
identify a database, so deriving a producer from a pathname is unsafe.
"""

import base64
import binascii
import hashlib
import json
from uuid import UUID, uuid5

from .graph import export_graph

SCHEMA = "osint-core.board-exchange/v1"


def stable_id(producer: str, case_key: str, kind: str, key: str) -> str:
    namespace = UUID(producer)
    return str(uuid5(namespace, json.dumps([case_key, kind, key], ensure_ascii=False)))


def fingerprint(payload: dict) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                         allow_nan=False, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def export_exchange(conn, case_id: int, producer: str) -> dict:
    graph = export_graph(conn, case_id)
    producer = str(UUID(producer))
    case_key = str(case_id)

    def identity(kind, key):
        return stable_id(producer, case_key, kind, str(key))

    nodes = []
    references = {}
    for node in graph["nodes"]:
        item = dict(node)
        item["origin_id"] = node["id"]
        item["id"] = identity(node["kind"], node.get("key", node["id"]))
        references[node["id"]] = item["id"]
        nodes.append(item)
    sources = []
    for row in conn.execute("SELECT * FROM sources WHERE case_id=? ORDER BY id", (case_id,)):
        item = dict(row)
        item["metadata"] = json.loads(item.pop("metadata_json"))
        item["origin_id"] = row["id"]
        item["id"] = identity("source", row["source_key"])
        original = conn.execute("SELECT filename,content FROM source_documents WHERE source_id=?", (row["id"],)).fetchone()
        if original:
            item["document"] = {"filename": original["filename"],
                                "content_base64": base64.b64encode(original["content"]).decode("ascii"),
                                "size": len(original["content"])}
        sources.append(item)
    assertions = []
    for edge in graph["edges"]:
        item = dict(edge)
        item["origin_id"] = edge["id"]
        item["id"] = identity("assertion", edge["key"])
        item["subject"] = references[item.pop("source")]
        item["object"] = references[item.pop("target")]
        if edge["layer"] == "evidence":
            item["source_id"] = identity("source", edge["provenance"]["key"])
        else:
            item["parent_ids"] = [identity("assertion", key) for key in edge["inference"]["derived_from"]]
        assertions.append(item)
    identifiers = [dict(row) for row in conn.execute(
        """SELECT i.*, e.entity_key FROM identifiers i JOIN entities e ON e.id=i.entity_id
           WHERE e.case_id=? ORDER BY i.id""", (case_id,))]
    for item in identifiers:
        item["origin_id"] = item["id"]
        item["id"] = identity("identifier", item["id"])
        item["entity_id"] = identity("entity", item.pop("entity_key"))
        item["source_id"] = next(source["id"] for source in sources if source["origin_id"] == item["source_id"])
    runs = [dict(row) for row in conn.execute("SELECT * FROM inference_runs WHERE case_id=? ORDER BY id", (case_id,))]
    for item in runs:
        item["origin_id"] = item["id"]
        item["id"] = identity("inference_run", item["run_key"])
        item["parameters"] = json.loads(item.pop("parameters_json"))
    result = {
        "schema": SCHEMA, "producer": producer,
        "case": {**graph["case"], "origin_id": case_id, "id": identity("case", case_key)},
        "nodes": nodes, "sources": sources, "assertions": assertions,
        "identifiers": identifiers, "inference_runs": runs,
    }
    result["revision"] = fingerprint(result)
    validate_exchange(result)
    return result


def _uuid(value):
    if not isinstance(value, str):
        raise ValueError("UUID must be text")
    UUID(value)


def validate_exchange(payload: dict) -> None:
    """Reject incomplete references and silent alteration before staging a batch."""
    if not isinstance(payload, dict):
        raise ValueError("Exchange must be an object")
    if payload.get("schema") != SCHEMA:
        raise ValueError("Unsupported exchange schema")
    _uuid(payload["producer"])
    if any(not isinstance(payload.get(group), list) or len(payload[group]) > 100000
           for group in ("nodes", "sources", "assertions")):
        raise ValueError("Exchange lists missing or too large")
    revision = payload.get("revision")
    if revision != fingerprint({key: value for key, value in payload.items() if key != "revision"}):
        raise ValueError("Exchange revision does not match content")
    if not isinstance(payload.get("case"), dict):
        raise ValueError("Case object missing")
    _uuid(payload["case"]["id"])
    for group in ("identifiers", "inference_runs"):
        if group in payload and (not isinstance(payload[group], list) or len(payload[group]) > 100000):
            raise ValueError("Invalid exchange list")
    ids = set()
    for group in ("nodes", "sources", "assertions", "identifiers", "inference_runs"):
        for item in payload.get(group, []):
            if not isinstance(item, dict):
                raise ValueError("Exchange record must be an object")
            _uuid(item["id"])
            if item["id"] in ids:
                raise ValueError("Duplicate exchange identity")
            ids.add(item["id"])
    nodes_by_id = {item["id"]: item for item in payload["nodes"]}
    for item in payload["nodes"]:
        if item.get("kind") not in ("entity", "event", "literal"):
            raise ValueError("Unsupported node kind")
        if not isinstance(item.get("label"), str) or not isinstance(item.get("type"), str):
            raise ValueError("Node label and type required")
    for source in payload["sources"]:
        if not all(isinstance(source.get(field), str) for field in ("source_key", "title", "source_type", "collected_at")):
            raise ValueError("Source metadata missing")
        if source.get("document") is not None:
            document = source["document"]
            if not isinstance(document, dict):
                raise ValueError("Invalid source document")
            try:
                content = base64.b64decode(document["content_base64"], validate=True)
            except (ValueError, binascii.Error, KeyError, TypeError) as error:
                raise ValueError("Invalid source document encoding") from error
            if len(content) != document["size"] or hashlib.sha256(content).hexdigest() != source.get("sha256"):
                raise ValueError("Source document hash or size mismatch")
            if not isinstance(document["filename"], str) or not document["filename"]:
                raise ValueError("Source document filename missing")
    nodes = set(nodes_by_id)
    sources = {item["id"] for item in payload["sources"]}
    assertions = {item["id"] for item in payload["assertions"]}
    for item in payload.get("identifiers", []):
        if not all(isinstance(item.get(field), str) for field in ("scheme", "value", "normalized_value")):
            raise ValueError("Identifier text fields missing")
        if item["entity_id"] not in nodes or item["source_id"] not in sources:
            raise ValueError("Identifier reference missing")
        if nodes_by_id[item["entity_id"]]["kind"] != "entity":
            raise ValueError("Identifier must reference an entity")
    for run in payload.get("inference_runs", []):
        if not all(isinstance(run.get(field), str) for field in ("run_key", "engine", "engine_version", "requested_by")):
            raise ValueError("Inference run metadata missing")
    for item in payload["assertions"]:
        if type(item.get("polarity")) is not int or item["polarity"] not in (-1, 1):
            raise ValueError("Invalid assertion polarity")
        if not isinstance(item.get("predicate"), str) or not item["predicate"].strip():
            raise ValueError("Assertion predicate missing")
        if item["subject"] not in nodes or item["object"] not in nodes:
            raise ValueError("Assertion endpoint missing from exchange")
        if nodes_by_id[item["subject"]]["kind"] == "literal":
            raise ValueError("Assertion subject cannot be literal")
        if item["layer"] == "evidence":
            if item.get("source_id") not in sources or item.get("inference"):
                raise ValueError("Invalid documentary assertion provenance")
        elif item["layer"] == "hypothesis":
            if item.get("source_id") or not item.get("inference", {}).get("rationale"):
                raise ValueError("Invalid hypothesis provenance")
            if not set(item.get("parent_ids", [])) <= assertions:
                raise ValueError("Hypothesis parent missing from exchange")
        else:
            raise ValueError("Unsupported assertion layer")
