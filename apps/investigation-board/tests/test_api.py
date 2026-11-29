"""Exercise the HTTP entry points with a private server and synthetic data."""
import base64
import concurrent.futures
import hashlib
import http.cookiejar
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from uuid import uuid4
import urllib.error
import urllib.request
import urllib.parse
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from board import vault

def plain_archive(data, purpose='case-archive'):
    path = vault.temporary_path()
    try:
        path.write_bytes(data)
        with vault.decrypted(path, purpose) as plain:
            return plain.read_bytes()
    finally:
        path.unlink(missing_ok=True)



class Client:
    def __init__(self, base):
        self.base = base
        self.csrf = ''
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def request(self, path, data=None, method='GET', binary=False, headers=None):
        fields = {'Origin': self.base}
        if method not in ('GET', 'HEAD'):
            fields['X-CSRF-Token'] = self.csrf
        if data is not None and not isinstance(data, bytes):
            fields['Content-Type'] = 'application/json'
            data = json.dumps(data).encode()
        fields.update(headers or {})
        request = urllib.request.Request(self.base + '/api/v1' + urllib.parse.quote(path, safe='/?=&%'), data, fields, method=method)
        with self.opener.open(request, timeout=30) as response:
            raw = response.read()
            return raw if binary else json.loads(raw)

    def login(self):
        self.csrf = self.request('/login', {'password': 'test-only-board-password'}, 'POST')['csrf']

    def post(self, path, data):
        return self.request(path, dict(data, mutation_id=str(uuid4())), 'POST')

    def upload(self, path, filename, data, fields=None):
        boundary = 'oib-' + str(uuid4())
        parts = []
        for key, value in (fields or {}).items():
            parts.append(('--' + boundary + '\r\nContent-Disposition: form-data; name="' + key + '"\r\n\r\n' + str(value) + '\r\n').encode())
        parts.append(('--' + boundary + '\r\nContent-Disposition: form-data; name="file"; filename="' + filename + '"\r\nContent-Type: application/octet-stream\r\n\r\n').encode())
        parts.extend([data, ('\r\n--' + boundary + '--\r\n').encode()])
        return self.request(path, b''.join(parts), 'POST', headers={'Content-Type': 'multipart/form-data; boundary=' + boundary})


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='oib-api-')
        cls.folder = Path(cls.directory.name)
        credential = cls.folder / 'auth.json'
        cls.credential, cls.master = vault.make_credential('test-only-board-password', previous={'display_name':'Validation'})
        vault.activate(cls.master, cls.credential)
        credential.write_text(json.dumps(cls.credential))
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            cls.port = probe.getsockname()[1]
        import_paths = [str(ROOT), *filter(None, os.environ.get('PYTHONPATH', '').split(os.pathsep))]
        cls.environment = dict(os.environ, OIB_DATA_DIR=str(cls.folder / 'data'), OIB_CONFIG_FILE=str(credential), OIB_PORT=str(cls.port), PYTHONPATH=os.pathsep.join(import_paths))
        cls.log = (cls.folder / 'server.log').open('w+')
        cls.start_server()
        cls.shared_client = Client('http://127.0.0.1:' + str(cls.port))
        cls.shared_client.login()

    @classmethod
    def start_server(cls):
        cls.process = subprocess.Popen([sys.executable, '-B', '-m', 'board.server'], env=cls.environment, cwd=ROOT, stdout=cls.log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if cls.process.poll() is not None:
                cls.log.flush()
                raise RuntimeError((cls.folder / 'server.log').read_text())
            try:
                with socket.create_connection(('127.0.0.1', cls.port), timeout=.5):
                    return
            except OSError:
                time.sleep(.1)
        raise RuntimeError('Serveur de test indisponible')

    @classmethod
    def tearDownClass(cls):
        cls.process.terminate()
        cls.process.wait(timeout=15)
        cls.log.close()
        cls.directory.cleanup()

    def setUp(self):
        self.client = self.shared_client
        self.case = self.client.post('/cases', {'title': 'Validation ' + str(uuid4())[:8]})

    def entity(self, title='Entité test'):
        return self.client.post('/cases/' + self.case['id'] + '/entities', {'title': title, 'type': 'person'})

    def test_shared_entity_boards_comments_and_search(self):
        entity = self.entity('Lina Démonstration')
        second = self.client.post('/cases/' + self.case['id'] + '/boards', {'title': 'Chronologie'})
        for board_id in (self.case['board_id'], second['id']):
            result = self.client.request('/boards/' + board_id, {
                'mutation_id': str(uuid4()), 'expected_version': 1,
                'state': {'placements': [{'entity_id': entity['id'], 'x': 120, 'y': 250}], 'groups': [], 'viewport': {'x': 0, 'y': 0, 'zoom': 1}},
            }, 'PUT')
            self.assertEqual(result['state']['placements'][0]['entity_id'], entity['id'])
        result = self.client.request('/entities/' + entity['id'], {
            'mutation_id': str(uuid4()), 'expected_version': 1,
            'changes': {'title': 'Lina modifiée', 'checklists': [{'title': 'Vérifications', 'items': [{'text': 'Recouper la source', 'done': True}]}]},
        }, 'PATCH')
        self.assertEqual(result['completed_tasks'], 1)
        self.client.post('/entities/' + entity['id'] + '/comments', {'body': 'Observation synthétique unique', 'kind': 'hypothesis'})
        found = self.client.request('/cases/' + self.case['id'] + '/search?q=synthétique')
        self.assertEqual(found[0]['entity_id'], entity['id'])
        self.assertEqual(len(self.client.request('/cases/' + self.case['id'] + '/entities')), 1)
        self.assertEqual(self.client.request('/entities/' + entity['id'])['comment_count'], 1)

    def test_retry_and_concurrent_changes(self):
        key = str(uuid4())
        content = {'mutation_id': key, 'type': 'person', 'title': 'Création rejouée', 'properties': [{'label': 'Alias', 'value': 'Fictif'}]}
        first = self.client.request('/cases/' + self.case['id'] + '/entities', content, 'POST')
        repeated = self.client.request('/cases/' + self.case['id'] + '/entities', content, 'POST')
        self.assertEqual(first, repeated)
        self.assertEqual(len(self.client.request('/cases/' + self.case['id'] + '/entities')), 1)
        def change(title):
            client = Client(self.client.base)
            client.jar = self.client.jar
            client.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(client.jar))
            client.csrf = self.client.csrf
            try:
                client.request('/entities/' + first['id'], {'mutation_id': str(uuid4()), 'expected_version': 1, 'changes': {'title': title}}, 'PATCH')
                return 200
            except urllib.error.HTTPError as error:
                return error.code
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(change, ['Version A', 'Version B']))
        self.assertEqual(sorted(statuses), [200, 409])
        self.assertEqual(self.client.request('/entities/' + first['id'])['version'], 2)

    def test_documents_archive_and_trash_recovery(self):
        entity = self.entity()
        original = b'preuve fictive\n'
        document = self.client.upload('/cases/' + self.case['id'] + '/documents/upload', '../../preuve.txt', original,
                                      {'entity_id': entity['id'], 'upload_key': str(uuid4())})
        self.assertEqual(document['filename'], 'preuve.txt')
        self.assertEqual(document['sha256'], hashlib.sha256(original).hexdigest())
        self.assertEqual(self.client.request('/documents/' + document['id'] + '/original', binary=True), original)
        self.assertEqual(self.client.request('/documents/' + document['id'] + '/preview')['text'], original.decode())
        self.client.post('/documents/' + document['id'] + '/comments', {'body': 'Note associée au fichier'})
        archive = self.client.request('/cases/' + self.case['id'] + '/export', binary=True)
        restored = self.client.upload('/imports/archive', 'enquete.zip', archive)
        self.assertNotEqual(restored['id'], self.case['id'])
        restored_entities = self.client.request('/cases/' + restored['id'] + '/entities')
        self.assertEqual(len(restored_entities), 1)
        restored_docs = self.client.request('/cases/' + restored['id'] + '/documents')
        self.assertEqual(restored_docs[0]['sha256'], document['sha256'])
        self.assertEqual(self.client.request('/documents/' + restored_docs[0]['id'] + '/original', binary=True), original)
        self.assertEqual(len(self.client.request('/documents/' + restored_docs[0]['id'] + '/comments')), 1)
        trashed = self.client.post('/entities/' + entity['id'] + '/trash', {'expected_version': 1})
        self.assertEqual(self.client.request('/cases/' + self.case['id'] + '/entities'), [])
        self.client.post('/entities/' + entity['id'] + '/restore', {'expected_version': trashed['version']})
        self.assertEqual(len(self.client.request('/cases/' + self.case['id'] + '/entities')), 1)
        self.assertEqual(self.client.request('/entities/' + entity['id'])['comment_count'], 1)

    def test_untrusted_archive_and_cross_case_relation(self):
        entity = self.entity()
        other = self.client.post('/cases', {'title': 'Autre dossier'})
        target = self.client.post('/cases/' + other['id'] + '/entities', {'type': 'person', 'title': 'Autre entité'})
        with self.assertRaises(urllib.error.HTTPError) as failure:
            self.client.post('/cases/' + self.case['id'] + '/relations', {'source_id': entity['id'], 'target_id': target['id'], 'type': 'Lien interdit'})
        self.assertEqual(failure.exception.code, 422)
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w') as output:
            output.writestr('../traversal.txt', 'interdit')
            output.writestr('manifest.json', '{}')
        with self.assertRaises(urllib.error.HTTPError) as failure:
            self.client.upload('/imports/archive', 'interdit.zip', archive.getvalue())
        self.assertEqual(failure.exception.code, 422)
        self.assertFalse((self.folder / 'traversal.txt').exists())


    def test_relationship_lifecycle_and_sources(self):
        source, target = self.entity('Source fictive'), self.entity('Cible fictive')
        relation = self.client.post('/cases/' + self.case['id'] + '/relations', {
            'source_id': source['id'], 'target_id': target['id'], 'type': 'Participation',
            'directed': False, 'confidence': 65, 'status': 'reported',
            'sources': [{'label': 'Référence fictive', 'url': 'https://example.org/source'}],
        })
        updated = self.client.request('/relations/' + relation['id'], {
            'mutation_id': str(uuid4()), 'expected_version': 1,
            'changes': {'description': 'Relation recoupée dans la démonstration', 'status': 'verified'},
        }, 'PATCH')
        self.assertFalse(updated['directed'])
        self.assertEqual(updated['status'], 'verified')
        self.assertEqual(len(self.client.request('/cases/' + self.case['id'] + '/relations')), 1)
        self.client.post('/relations/' + relation['id'] + '/trash', {'expected_version': 2})
        self.assertEqual(self.client.request('/cases/' + self.case['id'] + '/relations'), [])

    def test_full_backup_and_offline_restore(self):
        entity = self.entity('Avant sauvegarde')
        backup_id = str(uuid4())
        self.client.request('/backups', {'mutation_id': backup_id}, 'POST')
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            backups = self.client.request('/backups')
            selected = next((row for row in backups if row['id'] == backup_id), None)
            if selected and selected['status'] == 'ready':
                break
            time.sleep(.1)
        else:
            self.fail(str(backups))
        self.entity('Après sauvegarde')
        archive = next((self.folder / 'data' / 'backups').glob('*-' + backup_id + '.oib'))
        refused = subprocess.run([sys.executable, '-B', '-m', 'board.backup', 'restore', str(archive)], env=self.environment, cwd=ROOT, capture_output=True, text=True, input='test-only-board-password\n')
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn('Arrêter le service', refused.stderr)
        type(self).process.terminate()
        type(self).process.wait(timeout=15)
        restored = subprocess.run([sys.executable, '-B', '-m', 'board.backup', 'restore', str(archive)], env=self.environment, cwd=ROOT, capture_output=True, text=True, input='test-only-board-password\n')
        self.assertEqual(restored.returncode, 0, restored.stderr)
        type(self).start_server()
        self.client.login()
        rows = self.client.request('/cases/' + self.case['id'] + '/entities')
        self.assertEqual([row['id'] for row in rows], [entity['id']])

    def test_restart_persists_work(self):
        entity = self.entity('Fiche persistante')
        type(self).process.terminate()
        type(self).process.wait(timeout=15)
        type(self).start_server()
        self.client.login()
        self.assertEqual(self.client.request('/entities/' + entity['id'])['title'], 'Fiche persistante')


    def test_security_and_unpreviewable_originals(self):
        public = Client(self.client.base)
        with self.assertRaises(urllib.error.HTTPError) as denied:
            public.request('/cases')
        self.assertEqual(denied.exception.code, 401)
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.client.request('/cases', {'title': 'CSRF'}, 'POST', headers={'Origin': 'http://untrusted.example'})
        self.assertEqual(denied.exception.code, 403)
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.client.request('/cases', {'title': 'CSRF'}, 'POST', headers={'X-CSRF-Token': 'wrong'})
        self.assertEqual(denied.exception.code, 403)
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.client.request('/cases', headers={'Host': 'untrusted.example'})
        self.assertEqual(denied.exception.code, 400)
        entity = self.entity('<script>window.compromised=true</script>')
        bad_png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aY9sAAAAASUVORK5CYII=')
        for name, content in [('broken.png', bad_png), ('active.svg', b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>'), ('active.html', b'<script>alert(1)</script>')]:
            document = self.client.upload('/cases/' + self.case['id'] + '/documents/upload', name, content, {'entity_id': entity['id'], 'upload_key': str(uuid4())})
            self.assertEqual(document['metadata']['preview'], 'none')
            self.assertEqual(document['sha256'], hashlib.sha256(content).hexdigest())
            self.assertEqual(self.client.request('/documents/' + document['id'] + '/original', binary=True), content)
            with self.assertRaises(urllib.error.HTTPError) as denied:
                self.client.request('/documents/' + document['id'] + '/preview', binary=True)
            self.assertEqual(denied.exception.code, 415)
        for url in ('javascript:alert(1)', 'file:///etc/passwd', 'https://user:pass@example.org'):
            with self.assertRaises(urllib.error.HTTPError) as denied:
                self.client.post('/cases/' + self.case['id'] + '/documents/link', {'title': 'Unsafe', 'url': url})
            self.assertEqual(denied.exception.code, 422)
        request = urllib.request.Request(self.client.base + '/api/v1/entities/' + entity['id'])
        with self.client.opener.open(request) as response:
            self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
            self.assertIn("connect-src 'self'", response.headers['Content-Security-Policy'])


    def test_interrupted_restore_recovers_previous_store(self):
        entity = self.entity('Fiche récupérée après interruption')
        type(self).process.terminate()
        type(self).process.wait(timeout=15)
        data = self.folder / 'data'
        saved = 'before-restore-' + str(uuid4())
        os.replace(data / 'store', data / 'recovery' / saved)
        (data / 'restore.json').write_text(json.dumps({'saved_store': saved}))
        type(self).start_server()
        self.client.login()
        self.assertEqual(self.client.request('/entities/' + entity['id'])['title'], entity['title'])
        self.assertFalse((data / 'restore.json').exists())

    def test_tampered_archive_has_no_partial_import(self):
        entity = self.entity()
        self.client.upload('/cases/' + self.case['id'] + '/documents/upload', 'evidence.txt', b'original evidence', {'entity_id': entity['id'], 'upload_key': str(uuid4())})
        original = self.client.request('/cases/' + self.case['id'] + '/export', binary=True)
        changed = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(plain_archive(original))) as source, zipfile.ZipFile(changed, 'w') as destination:
            for member in source.infolist():
                value = source.read(member.filename)
                if member.filename.startswith('documents/'):
                    value = b'tampered evidence'
                destination.writestr(member.filename, value)
        before = {row['id'] for row in self.client.request('/cases?mode=all')}
        with self.assertRaises(urllib.error.HTTPError) as rejected:
            self.client.upload('/imports/archive', 'tampered.zip', changed.getvalue())
        self.assertEqual(rejected.exception.code, 422)
        self.assertEqual({row['id'] for row in self.client.request('/cases?mode=all')}, before)
        self.assertEqual(self.client.request('/entities/' + entity['id'])['title'], entity['title'])


    def test_encrypted_storage_and_foreign_archive(self):
        entity = self.entity('Secret fixture unavailable on disk 9102')
        content = b'private original unavailable on disk 9102'
        document = self.client.upload('/cases/' + self.case['id'] + '/documents/upload', 'secret.txt', content, {'entity_id': entity['id'], 'upload_key': str(uuid4())})
        database = self.folder / 'data/store/board.sqlite3'
        self.assertNotEqual(database.read_bytes()[:16], b'SQLite format 3\0')
        for file in (self.folder / 'data/store').rglob('*'):
            if file.is_file():
                self.assertNotIn(b'Secret fixture unavailable on disk 9102', file.read_bytes())
                self.assertNotIn(content, file.read_bytes())
        exported = self.client.request('/cases/' + self.case['id'] + '/export', binary=True)
        self.assertTrue(exported.startswith(vault.MAGIC))
        self.assertNotIn(content, exported)
        plain = vault.temporary_path()
        encrypted = vault.temporary_path()
        try:
            plain.write_bytes(plain_archive(exported))
            foreign, foreign_master = vault.make_credential('other-vault-password')
            vault.activate(foreign_master, foreign)
            vault.write_encrypted(plain, encrypted, 'case-archive', portable=True)
            archive_bytes = encrypted.read_bytes()
        finally:
            vault.activate(type(self).master, type(self).credential)
            plain.unlink(missing_ok=True)
            encrypted.unlink(missing_ok=True)
        with self.assertRaises(urllib.error.HTTPError) as rejected:
            self.client.upload('/imports/archive', 'foreign.oib', archive_bytes, {'password':'incorrect-password'})
        self.assertEqual(rejected.exception.code,422)
        imported = self.client.upload('/imports/archive', 'foreign.oib', archive_bytes, {'password':'other-vault-password'})
        documents = self.client.request('/cases/' + imported['id'] + '/documents')
        self.assertEqual(self.client.request('/documents/' + documents[0]['id'] + '/original', binary=True),content)


if __name__ == '__main__':
    unittest.main(verbosity=2)
