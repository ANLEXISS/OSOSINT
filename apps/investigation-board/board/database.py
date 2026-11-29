"""SQLite transactions, migrations, search indexing and retry-safe writes."""
import contextlib
import hashlib
import json
from sqlcipher3 import dbapi2 as sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from fastapi import HTTPException
from .config import settings
from . import vault

JSON_COLUMNS = {'tags', 'properties', 'dates', 'checklists', 'provenance', 'sources', 'mentions', 'metadata', 'state', 'detail'}


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def connect(path=None):
    connection = sqlite3.connect(path or settings.database, timeout=30)
    connection.execute("PRAGMA key = \"x'%s'\"" % vault.key('database').hex())
    connection.execute('PRAGMA temp_store=MEMORY')
    connection.execute('PRAGMA cipher_memory_security=ON')
    connection.execute('PRAGMA secure_delete=ON')
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys=ON')
    connection.execute('PRAGMA busy_timeout=30000')
    return connection


@contextlib.contextmanager
def read():
    connection = connect()
    try:
        yield connection
    finally:
        connection.close()


@contextlib.contextmanager
def transaction():
    connection = connect()
    try:
        connection.execute('BEGIN IMMEDIATE')
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def migrate():
    settings.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (settings.data_dir / '.initialized').exists() and not settings.database.is_file():
        raise RuntimeError('Base de données absente d’un stockage déjà initialisé. Restaurer une sauvegarde.')
    settings.store.mkdir(mode=0o700, exist_ok=True)
    settings.documents.mkdir(mode=0o700, exist_ok=True)
    for name in ('staging', 'previews', 'backups', 'recovery'):
        (settings.data_dir / name).mkdir(mode=0o700, exist_ok=True)
    with read() as connection:
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute('PRAGMA synchronous=FULL')
        connection.execute('CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, sha256 TEXT NOT NULL, applied_at TEXT NOT NULL)')
        connection.commit()
        for path in sorted((Path(__file__).resolve().parent.parent / 'migrations').glob('*.sql')):
            script = path.read_text()
            checksum = hashlib.sha256(script.encode()).hexdigest()
            previous = connection.execute('SELECT sha256 FROM schema_migrations WHERE name=?', (path.name,)).fetchone()
            if previous:
                if previous['sha256'] != checksum:
                    raise RuntimeError('Migration déjà appliquée modifiée ' + path.name)
                continue
            # One transaction includes both schema changes and the migration record.
            connection.executescript('BEGIN IMMEDIATE;\n' + script)
            connection.execute('INSERT INTO schema_migrations VALUES (?,?,?)', (path.name, checksum, timestamp()))
            connection.commit()

    (settings.data_dir / '.initialized').touch(mode=0o600, exist_ok=True)


def decode(row):
    if row is None:
        return None
    result = dict(row)
    for key in JSON_COLUMNS.intersection(result):
        if result[key] is not None:
            result[key] = json.loads(result[key])
    for key in ('archived', 'directed'):
        if key in result:
            result[key] = bool(result[key])
    return result


def require_case(connection, case_id, include_deleted=False):
    row = connection.execute('SELECT * FROM investigations WHERE id=?', (str(case_id),)).fetchone()
    if row is None or (row['deleted_at'] and not include_deleted):
        raise HTTPException(404, 'Enquête introuvable')
    return decode(row)


def require_entity(connection, entity_id, include_deleted=False):
    row = connection.execute('SELECT * FROM entities WHERE id=?', (str(entity_id),)).fetchone()
    if row is None or (row['deleted_at'] and not include_deleted):
        raise HTTPException(404, 'Fiche introuvable')
    require_case(connection, row['investigation_id'])
    return decode(row)


def entity_summary(connection, entity_id):
    row = connection.execute('''SELECT id,investigation_id,type,title,summary,status,priority,confidence,tags,deleted_at,version,created_at,updated_at
        FROM entities WHERE id=?''', (str(entity_id),)).fetchone()
    if not row:
        return None
    result = decode(row)
    result['document_count'] = connection.execute('SELECT COUNT(*) FROM documents WHERE entity_id=? AND deleted_at IS NULL', (str(entity_id),)).fetchone()[0]
    result['comment_count'] = connection.execute('SELECT COUNT(*) FROM comments WHERE deleted_at IS NULL AND (entity_id=? OR document_id IN (SELECT id FROM documents WHERE entity_id=? AND deleted_at IS NULL))', (str(entity_id), str(entity_id))).fetchone()[0]
    lists = json.loads(connection.execute('SELECT checklists FROM entities WHERE id=?', (str(entity_id),)).fetchone()[0])
    items = [item for checklist in lists for item in checklist.get('items', [])]
    result['task_count'] = len(items)
    result['completed_tasks'] = sum(bool(item.get('done')) for item in items)
    return result


def full_entity(connection, entity_id, include_deleted=False):
    entity = require_entity(connection, entity_id, include_deleted)
    entity.update({key: value for key, value in entity_summary(connection, entity_id).items() if key.endswith('_count') or key == 'completed_tasks'})
    return entity


def record_activity(connection, case_id, action, target_id=None, entity_id=None, detail=None, author='Analyste'):
    now = timestamp()
    connection.execute('UPDATE investigations SET updated_at=? WHERE id=?', (now, str(case_id)))
    connection.execute('INSERT INTO activity (investigation_id,entity_id,target_id,action,author,detail,created_at) VALUES (?,?,?,?,?,?,?)',
                       (str(case_id), str(entity_id) if entity_id else None, str(target_id) if target_id else None,
                        action, author, json.dumps(detail or {}, ensure_ascii=False), now))


def update_search(connection, entity_id):
    connection.execute('DELETE FROM entity_search WHERE entity_id=?', (str(entity_id),))
    row = connection.execute('SELECT * FROM entities WHERE id=?', (str(entity_id),)).fetchone()
    if row is None or row['deleted_at']:
        return
    comments = connection.execute('SELECT body FROM comments WHERE deleted_at IS NULL AND (entity_id=? OR document_id IN (SELECT id FROM documents WHERE entity_id=? AND deleted_at IS NULL))', (str(entity_id), str(entity_id))).fetchall()
    documents = connection.execute('SELECT filename,caption FROM documents WHERE entity_id=? AND deleted_at IS NULL', (str(entity_id),)).fetchall()
    body = '\n'.join([row['summary'], row['description'], row['notes'], row['properties'], row['tags'], row['checklists'],
                       *[comment['body'] for comment in comments],
                       *[document['filename'] + ' ' + document['caption'] for document in documents]])
    connection.execute('INSERT INTO entity_search (entity_id,investigation_id,title,body) VALUES (?,?,?,?)',
                       (row['id'], row['investigation_id'], row['title'], body))


def check_version(current, expected):
    if current['version'] != expected:
        raise HTTPException(409, {'message': 'Cet élément a changé dans une autre fenêtre.', 'current': current})


def mutate(scope: str, payload: dict, operation: Callable):
    key = str(payload['mutation_id'])
    serialized = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    request_hash = hashlib.sha256(serialized.encode()).hexdigest()
    with transaction() as connection:
        cached = connection.execute('SELECT * FROM mutations WHERE id=?', (key,)).fetchone()
        if cached:
            if cached['scope'] != scope or cached['request_hash'] != request_hash:
                raise HTTPException(409, 'Identifiant de modification déjà utilisé avec un autre contenu')
            return json.loads(cached['response'])
        result = operation(connection)
        connection.execute('INSERT INTO mutations VALUES (?,?,?,?,?)',
                           (key, scope, request_hash, json.dumps(result, ensure_ascii=False), time.time()))
        connection.execute('DELETE FROM mutations WHERE created_at < ?', (time.time() - 7 * 86400,))
        return result
