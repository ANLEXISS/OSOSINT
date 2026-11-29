"""Consistent SQLite and immutable-document snapshots, with offline restoration."""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
from uuid import UUID, uuid4
import zipfile

from . import database as db, vault
from .archives import checked_members, copy_verified, fsync_directory
from .config import settings
from .documents import original_path

FORMAT = 'osint-investigation-board-backup'


def file_hash(path):
    digest = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


@contextlib.contextmanager
def archive_plain(path, password=None):
    with path.open('rb') as source:
        encrypted = source.read(len(vault.MAGIC)) == vault.MAGIC
    if encrypted:
        with vault.decrypted(path, 'backup', password=password) as plain:
            yield plain
    else:
        yield path


def backup_info(path):
    with archive_plain(path) as plain, zipfile.ZipFile(plain) as archive:
        info = archive.getinfo('manifest.json')
        if info.file_size > 64 * 1024 * 1024:
            raise ValueError('Manifeste de sauvegarde trop volumineux')
        manifest = json.loads(archive.read(info))
    if manifest.get('format') != FORMAT or manifest.get('version') != 1:
        raise ValueError('Sauvegarde non reconnue')
    return {'id': manifest['id'], 'created_at': manifest['created_at'], 'case_count': manifest['case_count'],
            'document_count': len(manifest['documents']), 'size': path.stat().st_size, 'status': 'ready'}


def list_backups():
    result = []
    for path in sorted((settings.data_dir / 'backups').glob('board-*.oib'), reverse=True):
        try:
            result.append(backup_info(path))
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            # Corrupt archives remain on disk for diagnosis and recovery.
            result.append({'id': path.stem, 'created_at': '', 'size': path.stat().st_size, 'status': 'unreadable'})
    return result


def find_backup(backup_id):
    canonical = str(UUID(str(backup_id)))
    matches = list((settings.data_dir / 'backups').glob('board-*-' + canonical + '.oib'))
    if len(matches) != 1 or matches[0].is_symlink():
        raise ValueError('Sauvegarde introuvable')
    return matches[0]


def create_backup(backup_id=None):
    if not settings.database.is_file():
        raise RuntimeError('Base de données absente. Initialiser ou restaurer le stockage avant de sauvegarder.')
    backup_id = str(UUID(str(backup_id))) if backup_id else str(uuid4())
    backup_dir = settings.data_dir / 'backups'
    backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    previous = list(backup_dir.glob('board-*-' + backup_id + '.oib'))
    if previous:
        return backup_info(previous[0])
    with (settings.data_dir / 'backup.lock').open('a+') as backup_lock, (settings.data_dir / 'server.lock').open('a+') as server_lock:
        fcntl.flock(backup_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(server_lock, fcntl.LOCK_SH)
        workspace = Path(tempfile.mkdtemp(prefix='full-backup-', dir=settings.work_dir))
        temporary = backup_dir / ('.pending-' + backup_id + '.oib')
        try:
            snapshot = workspace / 'board.sqlite3'
            with db.read() as source:
                vault.plain_snapshot(source, snapshot)
            with contextlib.closing(sqlite3.connect(snapshot)) as connection:
                connection.row_factory = sqlite3.Row
                documents = [dict(row) for row in connection.execute("SELECT id,investigation_id,sha256,size FROM documents WHERE kind='file'")]
                case_count = connection.execute('SELECT COUNT(*) FROM investigations').fetchone()[0]
            manifest = {'format': FORMAT, 'version': 1, 'id': backup_id, 'created_at': db.timestamp(), 'case_count': case_count,
                        'database_sha256': file_hash(snapshot), 'database_size': snapshot.stat().st_size, 'documents': documents}
            manifest_bytes = json.dumps(manifest, ensure_ascii=False).encode()
            if len(documents) + 2 > 30000 or len(manifest_bytes) > 64 * 1024 * 1024:
                raise ValueError('La sauvegarde dépasse les limites de restauration de cette version')
            plain_archive = workspace / 'backup.zip'
            with zipfile.ZipFile(plain_archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=3, allowZip64=True) as archive:
                archive.write(snapshot, 'board.sqlite3')
                for document in documents:
                    source = original_path(document['investigation_id'], document['id'])
                    if not source.is_file() or source.is_symlink():
                        raise ValueError('Original absent ou empreinte invalide ' + document['id'])
                    with vault.decrypted(source, 'document', expected_hash=document['sha256'], expected_size=document['size']) as plain:
                        archive.write(plain, 'documents/' + document['investigation_id'] + '/' + document['id'] + '/original')
                archive.writestr('manifest.json', manifest_bytes)
            vault.write_encrypted(plain_archive, temporary, 'backup', portable=True)
            with temporary.open('rb') as output:
                os.fsync(output.fileno())
            stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
            destination = backup_dir / ('board-' + stamp + '-' + backup_id + '.oib')
            os.replace(temporary, destination)
            os.chmod(destination, 0o600)
            fsync_directory(backup_dir)
            valid = []
            for candidate in sorted(backup_dir.glob('board-*.oib'), reverse=True):
                try:
                    backup_info(candidate)
                    valid.append(candidate)
                except (OSError, ValueError, KeyError, zipfile.BadZipFile):
                    continue
            for obsolete in valid[settings.backup_retention:]:
                obsolete.unlink()
            return backup_info(destination)
        finally:
            temporary.unlink(missing_ok=True)
            shutil.rmtree(workspace, ignore_errors=True)


def recover_interrupted_restore():
    journal = settings.data_dir / 'restore.json'
    if not journal.exists():
        return
    record = json.loads(journal.read_text())
    name = record.get('saved_store', '')
    if not name.startswith('before-restore-'):
        raise RuntimeError('Journal de restauration invalide')
    UUID(name.removeprefix('before-restore-'))
    saved = settings.data_dir / 'recovery' / name
    if not settings.database.exists():
        if not (saved / 'board.sqlite3').is_file():
            raise RuntimeError('Restauration interrompue. Copie précédente à vérifier.')
        if settings.store.exists():
            abandoned = settings.data_dir / 'recovery' / ('interrupted-' + str(uuid4()))
            os.replace(settings.store, abandoned)
        os.replace(saved, settings.store)
        fsync_directory(settings.data_dir)
    journal.unlink()


def restore_backup(path, password=None):
    settings.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name in ('staging', 'recovery'):
        (settings.data_dir / name).mkdir(mode=0o700, exist_ok=True)
    with (settings.data_dir / 'server.lock').open('a+') as server_lock:
        try:
            fcntl.flock(server_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Arrêter le service et son socket avant de restaurer la sauvegarde')
        workspace = Path(tempfile.mkdtemp(prefix='full-restore-', dir=settings.work_dir))
        restored = Path(tempfile.mkdtemp(prefix='restored-cipher-', dir=settings.data_dir / 'staging'))
        plain_database = workspace / 'board.sqlite3'
        try:
            with archive_plain(path, password) as plain_archive, zipfile.ZipFile(plain_archive) as archive:
                free = shutil.disk_usage(settings.data_dir).free
                members = checked_members(archive, max(0, free - 100 * 1024 * 1024))
                if 'manifest.json' not in members or members['manifest.json'].file_size > 64 * 1024 * 1024:
                    raise ValueError('Manifeste de sauvegarde invalide')
                manifest = json.loads(archive.read('manifest.json'))
                if manifest.get('format') != FORMAT or manifest.get('version') != 1:
                    raise ValueError('Format de sauvegarde non reconnu')
                with archive.open('board.sqlite3') as source:
                    copy_verified(source, plain_database, manifest['database_sha256'], manifest['database_size'], free)
                connection = sqlite3.connect('file:' + str(plain_database) + '?mode=ro', uri=True)
                connection.row_factory = sqlite3.Row
                deadline = time.monotonic() + 30
                connection.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
                try:
                    connection.execute('PRAGMA temp_store=MEMORY')
                    connection.execute('PRAGMA trusted_schema=OFF')
                    if connection.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or connection.execute('PRAGMA foreign_key_check').fetchall():
                        raise ValueError('Base de données incohérente')
                    documents = [dict(row) for row in connection.execute("SELECT id,investigation_id,sha256,size FROM documents WHERE kind='file'")]
                    known = {migration.name: file_hash(migration) for migration in (Path(__file__).resolve().parent.parent / 'migrations').glob('*.sql')}
                    for row in connection.execute('SELECT name,sha256 FROM schema_migrations'):
                        if known.get(row['name']) != row['sha256']:
                            raise ValueError('Version ou migration de sauvegarde incompatible')
                finally:
                    connection.close()
                vault.encrypt_database(plain_database, restored / 'board.sqlite3')
                for document in documents:
                    case_id, document_id = str(UUID(document['investigation_id'])), str(UUID(document['id']))
                    entry = 'documents/' + case_id + '/' + document_id + '/original'
                    destination = restored / entry
                    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    with archive.open(entry) as source:
                        plain_document = workspace / 'document'
                        try:
                            copy_verified(source, plain_document, document['sha256'], document['size'], free)
                            vault.write_encrypted(plain_document, destination, 'document')
                        finally:
                            plain_document.unlink(missing_ok=True)
                    fsync_directory(destination.parent)
                    fsync_directory(destination.parent.parent)
            (restored / 'documents').mkdir(mode=0o700, exist_ok=True)
            fsync_directory(restored / 'documents')
            fsync_directory(restored)
            saved_name = 'before-restore-' + str(uuid4())
            journal = settings.data_dir / 'restore.json'
            temporary_journal = settings.data_dir / 'staging' / ('restore-' + str(uuid4()) + '.json')
            temporary_journal.write_text(json.dumps({'saved_store': saved_name, 'created_at': db.timestamp()}))
            with temporary_journal.open('rb') as source:
                os.fsync(source.fileno())
            os.replace(temporary_journal, journal)
            fsync_directory(settings.data_dir)
            if settings.store.exists():
                os.replace(settings.store, settings.data_dir / 'recovery' / saved_name)
                fsync_directory(settings.data_dir / 'recovery')
            os.replace(restored, settings.store)
            fsync_directory(settings.data_dir)
            journal.unlink()
            return {'status': 'restored', 'previous_store': saved_name}
        finally:
            shutil.rmtree(workspace, ignore_errors=True)
            shutil.rmtree(restored, ignore_errors=True)


def main():
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description='Sauvegarde locale OSINT Investigation Board')
    parser.add_argument('operation', choices=('create', 'restore', 'list'))
    parser.add_argument('archive', nargs='?')
    arguments = parser.parse_args()
    os.umask(0o077)
    vault.prepare_memory()
    import getpass
    vault.unlock(getpass.getpass('Mot de passe du coffre : '), settings.authentication())
    if arguments.operation == 'create':
        result = create_backup()
    elif arguments.operation == 'list':
        result = list_backups()
    else:
        if not arguments.archive:
            parser.error('Chemin de l’archive requis pour la restauration')
        path = Path(arguments.archive)
        with path.open('rb') as source:
            header = vault.read_header(source)
        archive_password = None
        if header['vault_id'] != settings.authentication()['vault']['id']:
            archive_password = getpass.getpass('Mot de passe de la sauvegarde : ')
        result = restore_backup(path, archive_password)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
