import copy
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from osint_core.db import connect, initialize, create_case
from osint_core.importer import import_jsonl
from osint_core.exchange import export_exchange, fingerprint, validate_exchange

PRODUCER = '05edb331-226c-4278-b5c8-2a990cedf0d4'


class ExchangeTests(unittest.TestCase):
    def test_stable_scoped_identities_and_partial_batch_rejection(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'core.sqlite3'
            initialize(database)
            with closing(connect(database)) as conn, conn:
                first = create_case(conn, 'Premier')
                second = create_case(conn, 'Deuxième')
                demo = Path(__file__).resolve().parents[1] / 'examples/dossier.jsonl'
                import_jsonl(conn, first, demo)
                import_jsonl(conn, second, demo)
                batch = export_exchange(conn, first, PRODUCER)
                self.assertEqual(batch, export_exchange(conn, first, PRODUCER))
                other = export_exchange(conn, second, PRODUCER)
                self.assertFalse({n['id'] for n in batch['nodes']} & {n['id'] for n in other['nodes']})
                self.assertEqual(len(batch['assertions']), 5)
                hypothesis = next(a for a in batch['assertions'] if a['layer'] == 'hypothesis')
                self.assertEqual(len(hypothesis['parent_ids']), 2)
                changed = copy.deepcopy(batch)
                changed['nodes'].pop(0)
                with self.assertRaisesRegex(ValueError, 'revision'):
                    validate_exchange(changed)
                changed['revision'] = fingerprint({k: v for k, v in changed.items() if k != 'revision'})
                with self.assertRaisesRegex(ValueError, 'endpoint'):
                    validate_exchange(changed)
