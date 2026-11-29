"""Offline integration tests using separate temporary encrypted and Core databases."""
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from contextlib import closing

from board import database as db, records, vault
from board.core_adapter import stage, decide
from osint_core.db import initialize, connect, create_case
from osint_core.exchange import export_exchange, fingerprint
from osint_core.importer import import_jsonl

ROOT = Path(__file__).resolve().parents[1]
CORE = Path(os.environ['OSOSINT_CORE_SOURCE'])


class AdapterTests(unittest.TestCase):
    def test_staging_decisions_replay_isolation_and_manual_state(self):
        credential, master = vault.make_credential('temporary-test-password')
        vault.activate(master, credential)
        with tempfile.TemporaryDirectory() as directory:
            core_path = Path(directory) / 'core.db'
            initialize(core_path)
            with closing(connect(core_path)) as core, core:
                case = create_case(core, 'Test')
                import_jsonl(core, case, CORE / 'examples/dossier.jsonl')
                batch = export_exchange(core, case, '05edb331-226c-4278-b5c8-2a990cedf0d4')
            with closing(db.connect(Path(directory) / 'board.db')) as board, board:
                for migration in sorted((ROOT / 'migrations').glob('*.sql')):
                    board.executescript(migration.read_text())
                target = records.create_case(board, {'title': 'Test'}, 'Test')
                other = records.create_case(board, {'title': 'Autre'}, 'Test')
                previous_board = dict(board.execute('SELECT * FROM boards WHERE id=?', (target['board_id'],)).fetchone())
                self.assertEqual(stage(board, target['id'], batch, 'Test')['created'], 12)
                self.assertTrue(stage(board, target['id'], batch, 'Test')['replayed'])
                stage(board, other['id'], batch, 'Test')
                suggestions = board.execute('SELECT * FROM core_suggestions WHERE investigation_id=?', (target['id'],)).fetchall()
                for suggestion in suggestions:
                    item = json.loads(suggestion['payload'])
                    if suggestion['kind'] == 'node':
                        result = decide(board, target['id'], suggestion['id'], 'accepted', 1, '', 'Test')
                        self.assertIsNotNone(result['board_id'])
                alpha_origin = next(node['id'] for node in batch['nodes'] if node.get('key') == 'societe-alpha')
                alpha_id = board.execute('SELECT board_id FROM core_mappings WHERE investigation_id=? AND origin_id=?',
                                         (target['id'], alpha_origin)).fetchone()[0]
                alpha = db.full_entity(board, alpha_id)
                self.assertEqual(alpha['properties'][0]['value'], 'FR-DEMO-001')
                self.assertEqual(alpha['provenance'][0]['label'], 'Extrait fictif du registre A')
                self.assertEqual(json.loads(alpha['description'])['identifiers'][0]['normalized_value'], 'fr-demo-001')
                assertion = next(row for row in suggestions if row['kind'] == 'assertion')
                result = decide(board, target['id'], assertion['id'], 'accepted', 1, '', 'Test')
                relation = records.require_relation(board, result['board_id'])
                self.assertEqual(relation['status'], 'reported')
                self.assertTrue(relation['sources'])
                self.assertEqual(dict(board.execute('SELECT * FROM boards WHERE id=?', (target['board_id'],)).fetchone()), previous_board)
                self.assertEqual(board.execute('SELECT count(*) FROM entities WHERE investigation_id=?', (other['id'],)).fetchone()[0], 0)
                self.assertTrue(stage(board, target['id'], batch, 'Test')['replayed'])
                hypothesis = next(row for row in suggestions if json.loads(row['payload']).get('layer') == 'hypothesis')
                accepted_hypothesis = decide(board, target['id'], hypothesis['id'], 'accepted', 1, '', 'Test')
                self.assertEqual(records.require_relation(board, accepted_hypothesis['board_id'])['status'], 'hypothesis')
                revised = copy.deepcopy(batch)
                revised['nodes'][0]['label'] = 'Libellé révisé du Core'
                revised['revision'] = fingerprint({key: value for key, value in revised.items() if key != 'revision'})
                self.assertEqual(stage(board, target['id'], revised, 'Test')['created'], 1)
                proposal = board.execute('SELECT * FROM core_suggestions WHERE investigation_id=? AND revision=?',
                                         (target['id'], revised['revision'])).fetchone()
                mapping = board.execute('SELECT board_id FROM core_mappings WHERE investigation_id=? AND origin_id=?',
                                        (target['id'], proposal['origin_id'])).fetchone()
                before = db.full_entity(board, mapping['board_id'])
                decide(board, target['id'], proposal['id'], 'accepted', 1, 'Conserver les annotations', 'Test')
                after = db.full_entity(board, mapping['board_id'])
                self.assertEqual(before['title'], after['title'])
                self.assertEqual(before['notes'], after['notes'])
                self.assertEqual(before['comment_count'] + 1, after['comment_count'])
                self.assertEqual(stage(board, target['id'], revised, 'Test')['created'], 0)

