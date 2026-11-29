from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from osint_core.db import audit, connect, create_case, initialize
from osint_core.graph import export_graph, write_html
from osint_core.importer import ImportErrorDetail, import_jsonl


ROOT = Path(__file__).resolve().parents[1]


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "core.sqlite3"
        initialize(self.db_path)
        with connect(self.db_path) as conn:
            self.case_id = create_case(conn, "Test")

    def tearDown(self):
        self.temp.cleanup()

    def test_demo_import_and_audit(self):
        with connect(self.db_path) as conn:
            count = import_jsonl(conn, self.case_id, ROOT / "examples" / "dossier.jsonl")
            report = audit(conn, self.case_id)
        self.assertEqual(count, 14)
        self.assertTrue(report["ok"])
        self.assertEqual(report["assertion_layers"], {"evidence": 4, "hypothesis": 1})

    def test_graph_keeps_layers_and_provenance(self):
        with connect(self.db_path) as conn:
            import_jsonl(conn, self.case_id, ROOT / "examples" / "dossier.jsonl")
            graph = export_graph(conn, self.case_id)
        evidence = next(edge for edge in graph["edges"] if edge["key"] == "a-registre-dirige")
        hypothesis = next(edge for edge in graph["edges"] if edge["key"] == "h-controle-possible")
        self.assertEqual(evidence["layer"], "evidence")
        self.assertEqual(evidence["provenance"]["key"], "registre-a")
        self.assertEqual(hypothesis["layer"], "hypothesis")
        self.assertEqual(hypothesis["inference"]["derived_from"], ["a-registre-dirige", "a-article-participation"])

    def test_invalid_import_is_rolled_back(self):
        bad = Path(self.temp.name) / "bad.jsonl"
        bad.write_text(
            json.dumps({"record": "entity", "key": "e1", "entity_type": "person", "label": "E"}) + "\n" +
            json.dumps({"record": "assertion", "key": "bad", "layer": "evidence",
                        "subject": {"kind": "entity", "key": "e1"}, "predicate": "KNOWS",
                        "object": {"kind": "entity", "key": "missing"}, "source": "missing"}) + "\n",
            encoding="utf-8",
        )
        with connect(self.db_path) as conn:
            with self.assertRaises(ImportErrorDetail):
                import_jsonl(conn, self.case_id, bad)
            self.assertEqual(conn.execute("SELECT count(*) FROM entities").fetchone()[0], 0)

    def test_database_rejects_unsourced_evidence(self):
        with connect(self.db_path) as conn:
            conn.execute("INSERT INTO entities(case_id,entity_key,entity_type,label,created_at) VALUES(?,?,?,?,?)",
                         (self.case_id, "e", "person", "E", "2026-01-01T00:00:00+00:00"))
            entity_id = conn.execute("SELECT id FROM entities WHERE entity_key='e'").fetchone()[0]
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    """INSERT INTO assertions(case_id,assertion_key,layer,subject_kind,subject_id,predicate,
                       object_kind,object_literal_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                    (self.case_id, "bad", "evidence", "entity", entity_id, "SAYS", "literal", '"x"',
                     "2026-01-01T00:00:00+00:00"),
                )

    def test_html_is_self_contained(self):
        out = Path(self.temp.name) / "graph.html"
        with connect(self.db_path) as conn:
            import_jsonl(conn, self.case_id, ROOT / "examples" / "dossier.jsonl")
            write_html(export_graph(conn, self.case_id), out)
        text = out.read_text(encoding="utf-8")
        self.assertIn("h-controle-possible", text)
        self.assertNotIn("<script src=", text)


if __name__ == "__main__":
    unittest.main()

