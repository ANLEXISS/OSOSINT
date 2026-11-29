"""Migration, wrong-password, tampering and password-rotation regression checks."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from board import vault
from board.database import connect
from board.migrate_encryption import migrate

PASSWORD = 'test-only-encryption-password'
SECRET = b'confidential-fixture-7821'


class EncryptionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='oib-crypto-')
        self.root = Path(self.temp.name)
        self.auth = self.root / 'auth.json'
        self.data = self.root / 'data'
        for name in ('store/documents', 'staging', 'backups', 'recovery', 'previews'):
            (self.data / name).mkdir(parents=True, exist_ok=True)
        salt = bytes(range(16))
        self.auth.write_text(json.dumps({'salt': salt.hex(), 'digest': hashlib.scrypt(PASSWORD.encode(), salt=salt, n=16384, r=8, p=1).hex(), 'display_name': 'Validation'}))
        self.database = self.data / 'store/board.sqlite3'
        migration = ROOT / 'migrations/0001_initial.sql'
        connection = sqlite3.connect(self.database)
        connection.executescript(migration.read_text())
        connection.execute('CREATE TABLE schema_migrations(name TEXT PRIMARY KEY,sha256 TEXT,applied_at TEXT)')
        connection.execute('INSERT INTO schema_migrations VALUES (?,?,?)', (migration.name,hashlib.sha256(migration.read_bytes()).hexdigest(),'2026-11-17'))
        self.case_id, self.entity_id, self.document_id = (str(uuid4()) for _ in range(3))
        connection.execute('INSERT INTO investigations(id,title,created_at,updated_at) VALUES (?,?,?,?)', (self.case_id,'Confidential fixture','2026-11-17','2026-11-17'))
        connection.execute('INSERT INTO entities(id,investigation_id,type,title,created_at,updated_at) VALUES (?,?,?,?,?,?)', (self.entity_id,self.case_id,'person','Private fixture','2026-11-17','2026-11-17'))
        connection.execute('INSERT INTO entity_search(entity_id,investigation_id,title,body) VALUES (?,?,?,?)', (self.entity_id,self.case_id,'Private fixture','Private fixture'))
        connection.execute('INSERT INTO documents(id,investigation_id,entity_id,filename,size,sha256,created_at) VALUES (?,?,?,?,?,?,?)', (self.document_id,self.case_id,self.entity_id,'fixture.txt',len(SECRET),hashlib.sha256(SECRET).hexdigest(),'2026-11-17'))
        connection.commit();connection.close()
        self.original = self.data / 'store/documents' / self.case_id / self.document_id / 'original'
        self.original.parent.mkdir(parents=True);self.original.write_bytes(SECRET)
        with zipfile.ZipFile(self.data / 'backups/board-test.zip','w') as archive:
            archive.writestr('fixture.txt',SECRET)
        (self.data / 'staging/abandoned.txt').write_bytes(SECRET)
        (self.data / 'previews/old.txt').write_bytes(SECRET)

    def tearDown(self):
        self.temp.cleanup()

    def assert_converted(self):
        self.assertNotEqual(self.database.read_bytes()[:16],b'SQLite format 3\0')
        connection = connect(self.database)
        self.assertEqual(connection.execute('SELECT title FROM investigations').fetchone()[0],'Confidential fixture')
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM entity_search WHERE entity_search MATCH 'Private'").fetchone()[0],1)
        connection.close()
        with vault.decrypted(self.original,'document',expected_hash=hashlib.sha256(SECRET).hexdigest(),expected_size=len(SECRET)) as plain:
            self.assertEqual(plain.read_bytes(),SECRET)
        for path in self.data.rglob('*'):
            if path.is_file():
                self.assertNotIn(SECRET,path.read_bytes(),str(path))
        self.assertFalse((self.data / 'backups/board-test.zip').exists())
        self.assertTrue((self.data / 'backups/board-test.oib').exists())
        self.assertFalse((self.root / 'encryption-migration.json').exists())

    def test_migration_preserves_records_and_encrypts_all_owned_files(self):
        result=migrate(self.data,self.auth,PASSWORD)
        self.assertEqual(result['status'],'encrypted')
        self.assertEqual(result['converted_backups'],1)
        self.assert_converted()
        self.assertEqual(migrate(self.data,self.auth,PASSWORD)['status'],'already_encrypted')

    def test_interrupted_publication_can_resume(self):
        original_replace=os.replace
        def interrupted(source,target):
            if Path(source).name.startswith('encrypted-store-') and Path(target)==self.data/'store':
                raise OSError('Simulated interruption')
            return original_replace(source,target)
        with patch('os.replace',side_effect=interrupted):
            with self.assertRaises(OSError): migrate(self.data,self.auth,PASSWORD)
        self.assertTrue((self.root/'encryption-migration.json').exists())
        migrate(self.data,self.auth,PASSWORD)
        self.assert_converted()

    def test_wrong_password_does_not_publish_a_migration(self):
        with self.assertRaises(ValueError): migrate(self.data,self.auth,'wrong-password')
        self.assertEqual(self.database.read_bytes()[:16],b'SQLite format 3\0')
        self.assertEqual(self.original.read_bytes(),SECRET)
        self.assertFalse((self.root/'encryption-migration.json').exists())

    def test_tampering_and_key_rewrapping(self):
        migrate(self.data,self.auth,PASSWORD)
        old=json.loads(self.auth.read_text());master=vault.unwrap(PASSWORD,old)
        new, same_master=vault.make_credential('new-test-password',master,old)
        self.assertEqual(same_master,master)
        self.assertEqual(vault.unwrap('new-test-password',new),master)
        with self.assertRaises(ValueError): vault.unwrap(PASSWORD,new)
        vault.activate(master,new)
        archive=self.data/'backups/board-test.oib'
        vault.rewrap_archive(archive,new)
        with vault.decrypted(archive,'backup',password='new-test-password') as plain:
            self.assertTrue(zipfile.is_zipfile(plain))
        with self.assertRaises(ValueError):
            with vault.decrypted(archive,'backup',password=PASSWORD): pass
        with vault.decrypted(self.original,'document') as plain: self.assertEqual(plain.read_bytes(),SECRET)
        content=bytearray(self.original.read_bytes());content[-1]^=1;self.original.write_bytes(content)
        with self.assertRaises(ValueError):
            with vault.decrypted(self.original,'document'): pass


if __name__=='__main__':
    unittest.main(verbosity=2)
