"""HTTP coverage for Core actions using the Board's disposable encrypted server."""
import json
import tempfile
import secrets
from pathlib import Path
from contextlib import closing

from osint_core.db import connect, initialize, create_case
from osint_core.importer import import_jsonl
from osint_core.exchange import export_exchange, fingerprint
import unittest
from uuid import uuid4
from urllib.error import HTTPError

import test_api


class CoreApiTests(unittest.TestCase):
    setUpClass = classmethod(test_api.ApiTests.setUpClass.__func__)
    tearDownClass = classmethod(test_api.ApiTests.tearDownClass.__func__)
    start_server = classmethod(test_api.ApiTests.start_server.__func__)
    setUp = test_api.ApiTests.setUp
    entity = test_api.ApiTests.entity

    def test_targeted_results_decisions_dependencies_isolation_and_network_failure(self):
        base = '/cases/' + self.case['id']
        source = {'label': 'Pièce fictive A', 'source_type': 'test', 'url': 'https://example.invalid/source'}
        first = self.client.post(base + '/entities', {
            'title': 'Camille Exemple', 'type': 'person', 'notes': 'Annotation manuelle',
            'properties': [{'label': 'Domaine', 'value': 'EXAMPLE.INVALID'}], 'provenance': [source]})
        second = self.client.post(base + '/entities', {
            'title': 'Camille Exemple', 'type': 'person',
            'properties': [{'label': 'Domaine', 'value': 'example.invalid'}], 'provenance': [source]})
        target = self.entity('ASTER fictif')
        for predicate in ('PARTICIPATES', 'NON PARTICIPATES'):
            self.client.post(base + '/relations', {
                'source_id': first['id'], 'target_id': target['id'], 'type': predicate,
                'status': 'reported', 'sources': [source]})
        endpoint = base + '/core/entities/' + first['id'] + '/run'
        result = self.client.post(endpoint, {'action': 'analyze'})
        self.assertEqual(result['matches'], 2)
        self.assertEqual(self.client.post(endpoint, {'action': 'analyze'})['created'], 0)
        suggestions = self.client.request(base + '/core/suggestions')['suggestions']
        contradiction = next(item for item in suggestions if item['kind'] == 'contradiction')
        self.assertFalse(contradiction['payload']['distinct_source_records'])
        identity = next(item for item in suggestions if item['kind'] == 'identity')
        self.assertEqual(set(identity['payload']['entities']), {first['id'], second['id']})
        for item, status in ((identity, 'rejected'), (contradiction, 'accepted')):
            path = base + '/core/finding/' + item['id'] + '/decision'
            mutation = {'mutation_id': str(uuid4()), 'expected_version': item['version'], 'status': status, 'note': 'Test'}
            decided = self.client.request(path, mutation, 'POST')
            self.assertEqual(decided, self.client.request(path, mutation, 'POST'))
        self.assertEqual(len(self.client.request('/entities/' + first['id'] + '/comments')), 1)
        self.assertEqual(self.client.request('/entities/' + first['id'])['notes'], 'Annotation manuelle')
        archive = self.client.request('/cases/' + self.case['id'] + '/export', binary=True)
        restored = self.client.upload('/imports/archive', 'copie.oib', archive)
        restored_base = '/cases/' + restored['id'] + '/core'
        copied = self.client.request(restored_base + '/suggestions')['suggestions']
        self.assertEqual({item['status'] for item in copied}, {'accepted', 'rejected'})
        self.assertFalse({item['id'] for item in copied} & {item['id'] for item in suggestions})
        restored_entities = self.client.request('/cases/' + restored['id'] + '/entities')
        restored_ids = {entity['id'] for entity in restored_entities}
        copied_identity = next(item for item in copied if item['kind'] == 'identity')
        self.assertTrue(set(copied_identity['payload']['entities']) <= restored_ids)
        self.assertNotIn(first['id'], copied_identity['payload']['entities'])
        self.assertEqual(self.client.post(endpoint, {'action': 'search'})['matches'], 1)
        self.assertTrue(self.client.post(endpoint, {'action': 'collect'})['blocked'])
        self.assertIn('collection.blocked', [item['action'] for item in self.client.request(base + '/core/log')])
        other = self.client.post('/cases', {'title': 'Autre dossier'})
        with self.assertRaises(HTTPError) as failure:
            self.client.post('/cases/' + other['id'] + '/core/entities/' + first['id'] + '/run', {'action': 'analyze'})
        self.assertEqual(failure.exception.code, 422)
        self.assertEqual(self.client.request('/cases/' + other['id'] + '/core/suggestions')['suggestions'], [])

    def test_exchange_originals_literal_provenance_replay_and_partial_rejection(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            original = 'Pièce entièrement fictive'.encode()
            (folder / 'source.txt').write_bytes(original)
            source = {"record": "source", "key": "s", "source_type": "document", "title": "Pièce fictive",
                      "local_file": "source.txt", "collected_at": "2026-01-01"}
            entity = {"record": "entity", "key": "p", "entity_type": "person", "label": "Fiche fictive"}
            assertion = {"record": "assertion", "key": "a", "layer": "evidence", "source": "s",
                         "subject": {"kind": "entity", "key": "p"}, "predicate": "HAS_VALUE",
                         "object": {"kind": "literal", "value": "Valeur documentaire"}}
            path = folder / 'data.jsonl'
            path.write_text(''.join(json.dumps(record) + "\n" for record in (source, entity, assertion)))
            initialize(folder / 'core.db')
            with closing(connect(folder / 'core.db')) as conn, conn:
                case = create_case(conn, 'Fictif')
                import_jsonl(conn, case, path)
                exchange = export_exchange(conn, case, '05edb331-226c-4278-b5c8-2a990cedf0d4')
        base = '/cases/' + self.case['id'] + '/core'
        imported = self.client.post(base + '/exchanges', {'exchange': exchange})
        self.assertEqual(imported['created'], 3)
        self.assertTrue(self.client.post(base + '/exchanges', {'exchange': exchange})['replayed'])
        suggestions = self.client.request(base + '/suggestions')['suggestions']
        for item in sorted(suggestions, key=lambda item: item['kind'] == 'assertion'):
            self.client.post(base + '/exchange/' + item['id'] + '/decision',
                             {'status': 'accepted', 'expected_version': 1, 'note': 'Test documentaire'})
        documents = self.client.request('/cases/' + self.case['id'] + '/documents')
        self.assertEqual(len(documents), 1)
        self.assertEqual(self.client.request('/documents/' + documents[0]['id'] + '/original', binary=True), original)
        other = dict(exchange, nodes=[])
        other['revision'] = fingerprint({key: value for key, value in other.items() if key != 'revision'})
        with self.assertRaises(HTTPError) as failure:
            self.client.post(base + '/exchanges', {'exchange': other})
        self.assertEqual(failure.exception.code, 422)
        self.assertEqual(len(self.client.request(base + '/suggestions')['suggestions']), 3)
        self.assertIn('sync.error', [entry['action'] for entry in self.client.request(base + '/log')])
        archive = self.client.request('/cases/' + self.case['id'] + '/export', binary=True)
        restored = self.client.upload('/imports/archive', 'copie-core.oib', archive)
        restored_base = '/cases/' + restored['id'] + '/core'
        copied = self.client.request(restored_base + '/suggestions')['suggestions']
        self.assertEqual(len(copied), 3)
        self.assertTrue(all(item['status'] == 'accepted' for item in copied))
        self.assertTrue(self.client.post(restored_base + '/exchanges', {'exchange': exchange})['replayed'])
        restored_documents = self.client.request('/cases/' + restored['id'] + '/documents')
        self.assertEqual(self.client.request('/documents/' + restored_documents[0]['id'] + '/original', binary=True), original)

    def test_worker_queue_capability_lease_result_replay_and_failure(self):
        from tools.core_collect_worker import exchange as collected_exchange
        token = secrets.token_urlsafe(32)
        config = self.folder / 'core-worker.json'
        config.write_text(json.dumps({'enabled': True, 'token': token}))
        headers = {'Authorization': 'Bearer ' + token}
        entity = self.entity('Collecte fictive')
        base = '/cases/' + self.case['id'] + '/core'
        worker = '/core-worker'
        try:
            with self.assertRaises(HTTPError) as unauthorized:
                self.client.request(worker + '/claim', {'tor_ready': True}, 'POST')
            self.assertEqual(unauthorized.exception.code, 401)
            self.client.request(worker + '/claim', {'tor_ready': False}, 'POST', headers=headers)
            self.assertTrue(self.client.post(base + '/entities/' + entity['id'] + '/run',
                {'action': 'collect', 'url': 'https://example.invalid/test'})['blocked'])
            self.client.request(worker + '/claim', {'tor_ready': True}, 'POST', headers=headers)
            payload = {'action': 'collect', 'url': 'https://example.invalid/test'}
            queued = self.client.post(base + '/entities/' + entity['id'] + '/run', payload)
            self.assertTrue(queued['queued'])
            self.assertEqual(self.client.post(base + '/entities/' + entity['id'] + '/run', payload)['job_id'], queued['job_id'])
            job = self.client.request(worker + '/claim', {'tor_ready': True}, 'POST', headers=headers)['job']
            observed = {'content': b'document fictif', 'url': job['url'], 'status': 200, 'headers': []}
            batch = collected_exchange(job, observed)
            result = {'job_id': job['id'], 'lease_token': job['lease_token'], 'exchange': batch, 'error': ''}
            invalid = dict(result, lease_token='x' * 43)
            with self.assertRaises(HTTPError) as unleased:
                self.client.request(worker + '/result', invalid, 'POST', headers=headers)
            self.assertEqual(unleased.exception.code, 409)
            self.assertTrue(self.client.request(worker + '/result', result, 'POST', headers=headers)['completed'])
            self.assertTrue(self.client.request(worker + '/result', result, 'POST', headers=headers)['replayed'])
            self.assertEqual(len(self.client.request(base + '/suggestions')['suggestions']), 1)
            jobs = self.client.request(base + '/jobs')
            self.assertEqual(jobs[0]['status'], 'completed')
            proposal = self.client.request(base + '/suggestions')['suggestions'][0]
            self.client.post(base + '/exchange/' + proposal['id'] + '/decision',
                             {'status': 'accepted', 'expected_version': 1, 'note': 'Pièce consultée'})
            relation = self.client.request('/cases/' + self.case['id'] + '/relations')[0]
            self.assertEqual(relation['target_id'], entity['id'])
            self.assertEqual(relation['status'], 'reported')
            self.assertTrue(relation['sources'][0]['document_id'])
            failed = self.client.post(base + '/entities/' + entity['id'] + '/run',
                                     {'action': 'collect', 'url': 'https://example.invalid/error'})
            job = self.client.request(worker + '/claim', {'tor_ready': True}, 'POST', headers=headers)['job']
            error = {'job_id': job['id'], 'lease_token': job['lease_token'], 'error': 'Tor unavailable', 'exchange': None}
            self.assertFalse(self.client.request(worker + '/result', error, 'POST', headers=headers)['completed'])
            self.assertEqual(self.client.request(base + '/jobs')[0]['status'], 'failed')
            self.assertEqual(len(self.client.request(base + '/suggestions')['suggestions']), 1)
            self.client.post(base + '/entities/' + entity['id'] + '/run',
                             {'action': 'collect', 'url': 'https://example.invalid/pending'})
            archive = self.client.request('/cases/' + self.case['id'] + '/export', binary=True)
            restored = self.client.upload('/imports/archive', 'collectes.oib', archive)
            statuses = {row['status'] for row in self.client.request('/cases/' + restored['id'] + '/core/jobs')}
            self.assertEqual(statuses, {'completed', 'failed', 'cancelled'})
        finally:
            config.unlink(missing_ok=True)


if __name__ == '__main__':
    unittest.main()
