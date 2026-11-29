"""Resumable, offline conversion with verified encrypted copies before deletion."""
import contextlib
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
from uuid import uuid4

from . import vault
from .archives import fsync_directory
from .database import connect

TABLES = ('schema_migrations', 'investigations', 'boards', 'entities', 'relations',
          'documents', 'comments', 'activity', 'mutations', 'external_refs')


def fingerprint(connection):
    result = {name: connection.execute('SELECT * FROM ' + name + ' ORDER BY rowid').fetchall() for name in TABLES}
    return hashlib.sha256(json.dumps(result, sort_keys=True, default=list).encode()).hexdigest()


def file_hash(path):
    digest = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path, payload, uid, gid, mode=0o600):
    temporary = path.with_name('.' + path.name + '-' + str(uuid4()))
    try:
        with temporary.open('x') as stream:
            os.fchmod(stream.fileno(), mode)
            os.fchown(stream.fileno(), uid, gid)
            json.dump(payload, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        fsync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def permissions(path, uid, gid):
    for folder, directories, files in os.walk(path):
        os.chown(folder, uid, gid)
        os.chmod(folder, 0o700)
        for name in files:
            file = Path(folder) / name
            if file.is_symlink():
                raise ValueError('Lien symbolique interdit dans le stockage')
            os.chown(file, uid, gid)
            file.chmod(0o600)


def convert_store(source, destination, uid, gid):
    destination.mkdir(mode=0o700)
    plain = vault.temporary_path()
    try:
        with contextlib.closing(sqlite3.connect(source / 'board.sqlite3')) as database:
            before = fingerprint(database)
            with contextlib.closing(sqlite3.connect(plain)) as snapshot:
                database.backup(snapshot)
        vault.encrypt_database(plain, destination / 'board.sqlite3')
        with contextlib.closing(connect(destination / 'board.sqlite3')) as encrypted:
            if encrypted.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or encrypted.execute('PRAGMA foreign_key_check').fetchall():
                raise ValueError('Contrôle de la base chiffrée en échec')
            after = fingerprint(encrypted)
        if before != after:
            raise ValueError('Les enregistrements diffèrent après chiffrement')
    finally:
        plain.unlink(missing_ok=True)
    documents = 0
    for file in (source / 'documents').rglob('*'):
        if file.is_symlink():
            raise ValueError('Lien symbolique dans les originaux')
        if not file.is_file():
            continue
        target = destination / file.relative_to(source)
        vault.write_encrypted(file, target, 'document')
        with vault.decrypted(target, 'document', expected_hash=file_hash(file), expected_size=file.stat().st_size):
            pass
        documents += 1
    (destination / 'documents').mkdir(mode=0o700, exist_ok=True)
    permissions(destination, uid, gid)
    fsync_directory(destination)
    return {'logical_sha256': before, 'documents': documents}


def migrate(data_dir, auth_path, password):
    data_dir, auth_path = Path(data_dir), Path(auth_path)
    vault.prepare_memory()
    credential = json.loads(auth_path.read_text())
    auth_stat = auth_path.stat()
    journal_path = auth_path.parent / 'encryption-migration.json'
    if 'vault' in credential and not journal_path.exists():
        vault.unlock(password, credential)
        return {'status': 'already_encrypted'}
    if journal_path.exists():
        journal = json.loads(journal_path.read_text())
        new_credential = journal['credential']
        master = vault.unwrap(password, new_credential)
    else:
        digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(credential['salt']), n=16384, r=8, p=1).hex()
        if not hmac.compare_digest(digest, credential['digest']):
            raise ValueError('Mot de passe actuel incorrect')
        new_credential, master = vault.make_credential(password, previous=credential)
        journal = {'phase': 'preparing', 'credential': new_credential, 'stores': [], 'archives': []}
        write_json(journal_path, journal, auth_stat.st_uid, auth_stat.st_gid)
    vault.activate(master, new_credential)
    owner = (data_dir / 'store').stat() if (data_dir / 'store').exists() else data_dir.stat()
    uid, gid = owner.st_uid, owner.st_gid
    with (data_dir / 'server.lock').open('a+') as server_lock:
        fcntl.flock(server_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if journal['phase'] == 'preparing':
            # A failed preparation retains the originals. Its ciphertext can be rebuilt.
            for item in journal['stores']:
                shutil.rmtree(item['prepared'], ignore_errors=True)
            for item in journal['archives']:
                Path(item['prepared']).unlink(missing_ok=True)
            journal['stores'], journal['archives'] = [], []
            stores = [data_dir / 'store'] + [path.parent for path in (data_dir / 'recovery').glob('*/board.sqlite3')]
            for source in stores:
                prepared = data_dir / 'staging' / ('encrypted-store-' + str(uuid4()))
                old = source.with_name('.plaintext-migration-' + source.name + '-' + str(uuid4()))
                item = {'source': str(source), 'prepared': str(prepared), 'old': str(old)}
                journal['stores'].append(item)
                write_json(journal_path, journal, auth_stat.st_uid, auth_stat.st_gid)
                item['validation'] = convert_store(source, prepared, uid, gid)
            candidates = list((data_dir / 'backups').glob('*.zip'))
            for source in candidates:
                if source.is_symlink():
                    raise ValueError('Lien symbolique dans les sauvegardes')
                target = source.with_suffix('.oib')
                if target.exists():
                    raise ValueError('Archive cible déjà présente ' + target.name)
                prepared = source.with_name('.encrypted-' + str(uuid4()) + '.oib')
                item = {'source': str(source), 'prepared': str(prepared), 'target': str(target), 'sha256': file_hash(source)}
                journal['archives'].append(item)
                write_json(journal_path, journal, auth_stat.st_uid, auth_stat.st_gid)
                vault.write_encrypted(source, prepared, 'backup', portable=True)
                with vault.decrypted(prepared, 'backup') as plain:
                    if file_hash(plain) != item['sha256']:
                        raise ValueError('Archive convertie différente')
                os.chown(prepared, uid, gid)
            # Preserve abandoned upload/export files as encrypted recovery containers.
            known = {Path(item['prepared']) for item in journal['stores']}
            leftovers = [path for path in (data_dir / 'staging').iterdir() if path not in known]
            for source in leftovers:
                if source.is_symlink():
                    raise ValueError('Lien symbolique dans les fichiers temporaires')
                for file in ([source] if source.is_file() else source.rglob('*')):
                    if file.is_symlink():
                        raise ValueError('Lien symbolique dans la récupération')
                    if not file.is_file():
                        continue
                    target_dir = data_dir / 'recovery' / 'legacy-encrypted'
                    target_dir.mkdir(mode=0o700, exist_ok=True)
                    target = target_dir / (str(uuid4()) + '.oib')
                    vault.write_encrypted(file, target, 'legacy-recovery', portable=True)
                    with vault.decrypted(target, 'legacy-recovery') as plain:
                        if file_hash(plain) != file_hash(file):
                            raise ValueError('Fichier de récupération différent')
                    os.chown(target, uid, gid)
                if source.is_dir():
                    shutil.rmtree(source)
                else:
                    source.unlink()
            journal['phase'] = 'prepared'
            write_json(journal_path, journal, auth_stat.st_uid, auth_stat.st_gid)
        if journal['phase'] == 'prepared':
            for item in journal['stores']:
                source, prepared, old = (Path(item[key]) for key in ('source', 'prepared', 'old'))
                if prepared.exists():
                    if source.exists() and not old.exists():
                        os.replace(source, old)
                    os.replace(prepared, source)
                    fsync_directory(source.parent)
            write_json(auth_path, new_credential, auth_stat.st_uid, auth_stat.st_gid, 0o640)
            journal['phase'] = 'published'
            write_json(journal_path, journal, auth_stat.st_uid, auth_stat.st_gid)
        for item in journal['stores']:
            with contextlib.closing(connect(Path(item['source']) / 'board.sqlite3')) as connection:
                if fingerprint(connection) != item['validation']['logical_sha256']:
                    raise ValueError('Validation finale du stockage en échec')
        for item in journal['archives']:
            prepared, target = Path(item['prepared']), Path(item['target'])
            if prepared.exists():
                os.replace(prepared, target)
            with vault.decrypted(target, 'backup') as plain:
                if file_hash(plain) != item['sha256']:
                    raise ValueError('Validation finale d’une sauvegarde en échec')
            Path(item['source']).unlink(missing_ok=True)
        for item in journal['stores']:
            if Path(item['old']).exists():
                shutil.rmtree(item['old'])
        for path in (data_dir / 'previews').iterdir():
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        permissions(data_dir, uid, gid)
        report = {'status': 'encrypted', 'stores': [item['validation'] for item in journal['stores']],
                  'converted_backups': len(journal['archives']), 'vault_id': new_credential['vault']['id']}
        journal_path.unlink()
        fsync_directory(auth_path.parent)
        return report
