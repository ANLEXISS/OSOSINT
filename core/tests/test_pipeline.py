import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from osint_core.analysis import analyze, temporal_overlap
from osint_core.db import audit, connect, create_case, initialize, review
from osint_core.graph import export_graph
from osint_core.importer import ImportErrorDetail, import_jsonl
from osint_core.learning import _timestamp, exchange
from osint_core.normalize import instant

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "dossier.jsonl"


class PipelineTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.path = self.directory / "core.sqlite3"
        initialize(self.path)
        self.conn = self.enterContext(closing(connect(self.path)))
        with self.conn:
            self.case = create_case(self.conn, "Test")
            self.other_case = create_case(self.conn, "Other")

    def write_records(self, name, records):
        path = self.directory / name
        path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
        return path

    def test_structured_documents_dates_and_replay(self):
        document = self.directory / "sample.bin"
        original_document = b"\x00\xff\x00"
        document.write_bytes(original_document)
        path = self.write_records("input.jsonl", [
            {"record": "source", "key": "s", "source_type": "document", "title": "S",
             "local_file": document.name, "collected_at": "2025-06-09T23:00:00-02:00",
             "sha256": hashlib.sha256(original_document).hexdigest().upper()},
            {"record": "entity", "key": "e", "category": " Organisation ", "label": "E"},
            {"record": "identifier", "entity": "e", "source": "s", "scheme": " EMAIL ", "value": "A@EXAMPLE.INVALID "},
            {"record": "event", "key": "v", "category": " Réunion ", "label": "V", "starts_at": "2025-06-10"},
        ])
        self.assertEqual(import_jsonl(self.conn, self.case, path, structured=True), 4)
        self.assertEqual(import_jsonl(self.conn, self.case, path, structured=True), 0)
        self.assertEqual(import_jsonl(self.conn, self.other_case, path, structured=True), 4)
        self.assertEqual(self.conn.execute("SELECT original FROM imports").fetchone()[0], path.read_bytes())
        self.assertEqual(self.conn.execute("SELECT content FROM source_documents").fetchone()[0], original_document)
        self.assertEqual(self.conn.execute("SELECT collected_at FROM sources").fetchone()[0], "2025-06-10T01:00:00.000000+00:00")
        self.assertEqual(tuple(self.conn.execute("SELECT value, normalized_value FROM identifiers").fetchone()),
                         ("A@EXAMPLE.INVALID ", "A@example.invalid"))
        self.assertEqual([node["type"] for node in export_graph(self.conn, self.case)["nodes"]], ["organization", "meeting"])
        self.assertTrue(audit(self.conn, self.case)["ok"])

    def test_bad_local_document_rolls_back_ledger(self):
        path = self.write_records("bad.jsonl", [
            {"record": "source", "key": "s", "source_type": "document", "title": "S",
             "local_file": "../missing", "collected_at": "2025-06-10"},
        ])
        with self.assertRaisesRegex(ImportErrorDetail, r"bad.jsonl:1:"):
            import_jsonl(self.conn, self.case, path, structured=True)
        self.assertFalse(self.conn.execute("SELECT 1 FROM imports").fetchone())

    def test_bad_input_preserves_caller_transaction(self):
        path = self.write_records("bad.jsonl", [{"record": "event", "starts_at": "2025-02-30"}])
        self.conn.execute("BEGIN")
        create_case(self.conn, "Caller transaction")
        with self.assertRaises(ImportErrorDetail):
            import_jsonl(self.conn, self.case, path)
        self.assertTrue(self.conn.in_transaction)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM cases").fetchone()[0], 3)
        self.conn.rollback()
        self.assertEqual(self.conn.execute("SELECT count(*) FROM cases").fetchone()[0], 2)

    def test_analysis_and_review_do_not_change_layers(self):
        import_jsonl(self.conn, self.case, DEMO, structured=True)
        with self.conn:
            review(self.conn, self.case, "a-registre-dirige", "accepted", "tester")
            review(self.conn, self.case, "h-controle-possible", "disputed", "tester", "test note")
        graph = export_graph(self.conn, self.case)
        hypothesis = next(edge for edge in graph["edges"] if edge["layer"] == "hypothesis")
        self.assertEqual(hypothesis["review_history"][0]["note"], "test note")
        self.assertEqual(hypothesis["layer"], "hypothesis")
        results = analyze(self.conn, self.case)
        self.assertEqual(results["contradiction_candidates"][0]["assertions"],
                         ["a-article-participation", "a-article-negation"])
        self.assertEqual(analyze(self.conn, self.other_case)["contradiction_candidates"], [])

    def test_identity_and_corroboration_candidates(self):
        import_jsonl(self.conn, self.case, DEMO)
        records = [
            {"record": "identifier", "entity": "societe-beta", "scheme": "registration_number",
             "value": " fr-demo-001 ", "source": "article-b"},
            {"record": "assertion", "layer": "evidence", "key": "test-same-claim",
             "subject": {"kind": "entity", "key": "personne-alice"}, "predicate": "DIRECTS",
             "object": {"kind": "entity", "key": "societe-alpha"}, "source": "article-b"},
        ]
        import_jsonl(self.conn, self.case, self.write_records("comparison.jsonl", records))
        results = analyze(self.conn, self.case)
        self.assertEqual(set(results["identity_candidates"][0]["entities"]), {"societe-alpha", "societe-beta"})
        self.assertEqual(results["corroboration_candidates"][0]["assertions"], ["a-registre-dirige", "test-same-claim"])
        self.assertEqual(self.conn.execute("SELECT count(*) FROM entities").fetchone()[0], 4)

    def test_sql_case_isolation(self):
        import_jsonl(self.conn, self.case, DEMO)
        import_jsonl(self.conn, self.other_case, DEMO)
        source = self.conn.execute("SELECT id FROM sources WHERE case_id=?", (self.other_case,)).fetchone()[0]
        entity = self.conn.execute("SELECT id FROM entities WHERE case_id=?", (self.case,)).fetchone()[0]
        statements = [
            ("INSERT INTO identifiers(entity_id,scheme,value,normalized_value,source_id) VALUES (?,'x','x','x',?)",
             (entity, source)),
            ("""INSERT INTO assertions(case_id,assertion_key,layer,subject_kind,subject_id,predicate,object_kind,
                object_literal_json,source_id,created_at) VALUES (?,'bad','evidence','entity',?,'P','literal','null',?,'now')""",
             (self.case, entity, source)),
            ("""INSERT INTO derivations SELECT h.id,p.id FROM assertions h JOIN assertions p
                WHERE h.case_id=? AND p.case_id=? AND h.layer='hypothesis' AND p.layer='evidence' LIMIT 1""",
             (self.case, self.other_case)),
            ("UPDATE entities SET case_id=? WHERE id=?", (self.other_case, entity)),
            ("DELETE FROM entities WHERE id=?", (entity,)),
            ("UPDATE assertions SET review_status='rejected' WHERE case_id=?", (self.case,)),
        ]
        for statement, args in statements:
            with self.subTest(statement=statement):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.conn.execute(statement, args)

    def test_graph_exchange_type_indices_selection_and_time(self):
        import_jsonl(self.conn, self.case, DEMO)
        graph = export_graph(self.conn, self.case)
        event = next(node for node in graph["nodes"] if node["kind"] == "event")
        data = exchange(graph, seeds=[event["id"]])
        self.assertEqual(sum(len(store["assertions"]) for store in data["edge_stores"]), 3)
        for store in data["edge_stores"]:
            source_type, _, target_type = store["type"]
            for source, target, edge in zip(*store["edge_index"], store["assertions"], strict=True):
                self.assertEqual(data["node_stores"][source_type][source]["id"], edge["source"])
                self.assertEqual(data["node_stores"][target_type][target]["id"], edge["target"])
                self.assertEqual(edge["layer"], "evidence")
        hypothesis_data = exchange(graph, "hypothesis")
        self.assertEqual(sum(len(group["assertions"]) for group in hypothesis_data["edge_stores"]), 1)
        self.assertNotIn(event["id"], {node["id"] for rows in hypothesis_data["node_stores"].values()
                                      for node in rows})
        self.assertEqual(_timestamp("1970-01-01"), (0, 1))
        self.assertEqual(_timestamp(None), (0, 0))
        self.assertEqual(instant("1970-01-01T01:00:00.123456+01:00"), "1970-01-01T00:00:00.123456+00:00")
        self.assertFalse(temporal_overlap({"valid_to": "2025-01-01"}, {"valid_from": "2025-01-02"}))

    def test_v1_migration_keeps_ids_and_rejects_invalid_links(self):
        from osint_core import db
        schema = Path(db.__file__).with_name("schema.sql").read_text().split("-- Originals and an import ledger", 1)[0]
        legacy = self.directory / "legacy.sqlite3"
        with closing(connect(legacy)) as old, old:
            old.executescript(schema)
            old.execute("INSERT INTO meta VALUES ('schema_version', '1')")
            case_id = create_case(old, "Legacy")
            other_id = create_case(old, "Other")
            old.execute("INSERT INTO entities(id,case_id,entity_key,entity_type,label,created_at) VALUES (7,?,'e','person','E','unknown')", (case_id,))
            old.execute("INSERT INTO sources(id,case_id,source_key,source_type,title,collected_at) VALUES (8,?,'s','test','S','unknown')", (other_id,))
            old.execute("INSERT INTO identifiers(entity_id,scheme,value,normalized_value,source_id) VALUES (7,'k','v','v',8)")
        with self.assertRaisesRegex(ValueError, "invalid case references"):
            initialize(legacy)
        with closing(connect(legacy)) as old, old:
            self.assertEqual(old.execute("SELECT value FROM meta").fetchone()[0], "1")
            self.assertFalse(old.execute("SELECT 1 FROM sqlite_master WHERE name='imports'").fetchone())
            old.execute("DELETE FROM identifiers")
        initialize(legacy)
        initialize(legacy)
        with closing(connect(legacy)) as upgraded:
            self.assertEqual(upgraded.execute("SELECT id FROM entities").fetchone()[0], 7)
            self.assertTrue(audit(upgraded, case_id)["ok"])
