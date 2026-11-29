import json
from pathlib import Path
import tempfile
import unittest

from osint_core.desktop import Workspace

DEMO = Path(__file__).resolve().parents[1] / "examples" / "dossier.jsonl"


class DesktopWorkspaceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.path = self.directory / "core.sqlite3"
        self.workspace = Workspace(self.path, DEMO)

    def test_dossier_import_review_and_layer_export(self):
        handle = self.workspace.handle
        case = handle("create", {"title": "Dossier local"})
        self.assertEqual(handle("cases", {})[0]["id"], case)
        self.assertEqual(handle("import", {"case": case, "path": DEMO, "structured": True}), 14)
        handle("review", {"case": case, "key": "a-registre-dirige", "status": "accepted", "reviewer": "test"})
        result = handle("summary", {"case": case})
        self.assertTrue(result["audit"]["ok"])
        self.assertEqual(len(result["analysis"]["contradiction_candidates"]), 1)
        edge = next(item for item in result["graph"]["edges"] if item["key"] == "a-registre-dirige")
        self.assertEqual(edge["review_history"][0]["new_status"], "accepted")
        path = self.directory / "hypotheses.json"
        self.assertEqual(handle("export", {"case": case, "path": path, "format": "hypothesis"}), path.name)
        graph = json.loads(path.read_text())
        self.assertEqual(graph["layer"], "hypothesis")
        self.assertEqual(sum(len(store["assertions"]) for store in graph["edge_stores"]), 1)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_demo_is_separate_and_cannot_export_over_active_database(self):
        handle = self.workspace.handle
        empty = handle("create", {"title": "Dossier vide"})
        case = handle("demo", {})
        self.assertEqual(handle("summary", {"case": empty})["graph"]["edges"], [])
        self.assertEqual(len(handle("summary", {"case": case})["graph"]["edges"]), 5)
        with self.assertRaisesRegex(ValueError, "fichier distinct"):
            handle("export", {"case": case, "path": self.path, "format": "json"})
