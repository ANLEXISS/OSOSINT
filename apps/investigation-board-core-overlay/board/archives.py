"""Portable case archives. Validate data and hashes before publishing an import."""
import hashlib
import json
import os
import re
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
from uuid import UUID, uuid4
import zipfile

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import ValidationError

from . import database as db, records, vault, core_archives
from .archive_schema import CaseArchive
from .auth import authenticated
from .config import settings
from .documents import original_path, safe_filename
from .schemas import BoardState, CaseContent, CommentCreate, EntityContent, RelationContent, Source

router = APIRouter(prefix='/api/v1')
FORMAT = 'osint-investigation-board-case'
TABLES = ('boards', 'entities', 'relations', 'documents', 'comments', 'activity', 'external_refs')


def fsync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def checked_members(archive, expanded_limit):
    members = archive.infolist()
    if len(members) > 30000 or len({member.filename for member in members}) != len(members):
        raise ValueError('Archive trop grande ou entrées dupliquées')
    expanded = 0
    for member in members:
        path = PurePosixPath(member.filename)
        if path.is_absolute() or '..' in path.parts or '\\' in member.filename or not path.parts:
            raise ValueError('Chemin interdit dans l’archive')
        file_type = stat.S_IFMT(member.external_attr >> 16)
        if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise ValueError('Liens et fichiers spéciaux interdits dans l’archive')
        if member.flag_bits & 1:
            raise ValueError('Archive chiffrée non prise en charge')
        expanded += member.file_size
        if expanded > expanded_limit:
            raise ValueError('Contenu décompressé trop volumineux')
    return {member.filename: member for member in members}


def copy_verified(source, destination, expected_hash, expected_size, limit):
    digest, size = hashlib.sha256(), 0
    with destination.open('xb') as output:
        while True:
            chunk = source.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > limit or size > expected_size:
                raise ValueError('Document plus grand que sa taille déclarée')
            digest.update(chunk)
            output.write(chunk)
        output.flush()
        os.fsync(output.fileno())
    if size != expected_size or digest.hexdigest() != expected_hash:
        raise ValueError('Empreinte ou taille d’un original incorrecte')


def case_snapshot(case_id):
    with db.read() as connection:
        connection.execute('BEGIN')
        case = db.require_case(connection, case_id, include_deleted=True)
        snapshot = {'format': FORMAT, 'version': 1, 'exported_at': db.timestamp(), 'investigation': case}
        for table in TABLES:
            snapshot[table] = [db.decode(row) for row in connection.execute('SELECT * FROM ' + table + ' WHERE investigation_id=?', (str(case_id),))]
        snapshot['core'] = core_archives.snapshot(connection, case_id)
        connection.commit()
    return snapshot


def export_case(case_id):
    snapshot = case_snapshot(case_id)
    manifest = json.dumps(snapshot, ensure_ascii=False, indent=2).encode()
    files = [document for document in snapshot['documents'] if document['kind'] == 'file']
    if len(manifest) > 16 * 1024 * 1024 or len(files) >= 30000 or sum(document['size'] for document in files) + len(manifest) > settings.archive_expanded_limit:
        raise ValueError('Ce dossier dépasse les limites d’import configurées. Utiliser une sauvegarde complète ou adapter les limites.')
    descriptor, name = tempfile.mkstemp(prefix='case-export-', suffix='.zip', dir=settings.work_dir)
    os.close(descriptor)
    output = Path(name)
    try:
        with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=3, allowZip64=True) as archive:
            archive.writestr('manifest.json', manifest)
            for document in snapshot['documents']:
                if document['kind'] != 'file':
                    continue
                source = original_path(case_id, document['id'])
                if not source.is_file() or source.is_symlink():
                    raise ValueError('Original manquant ' + document['filename'])
                digest = hashlib.sha256()
                with vault.decrypted(source, 'document', expected_hash=document['sha256'], expected_size=document['size']) as plain, plain.open('rb') as original, archive.open('documents/' + document['id'] + '/original', 'w', force_zip64=True) as target:
                    while True:
                        chunk = original.read(1024 * 1024)
                        if not chunk:
                            break
                        digest.update(chunk)
                        target.write(chunk)
                if digest.hexdigest() != document['sha256']:
                    raise ValueError('Original modifié ' + document['filename'])
        if output.stat().st_size > settings.archive_limit - 8256:
            raise ValueError('L’export dépasse la limite d’import configurée. Utiliser une sauvegarde complète ou adapter les limites.')
        encrypted = vault.temporary_path(prefix='case-export-', suffix='.oib')
        try:
            vault.write_encrypted(output, encrypted, 'case-archive', portable=True)
        except BaseException:
            encrypted.unlink(missing_ok=True)
            raise
        output.unlink()
        return encrypted
    except BaseException:
        output.unlink(missing_ok=True)
        raise


def validate_manifest(manifest):
    if not isinstance(manifest, dict) or manifest.get('format') != FORMAT or manifest.get('version') != 1:
        raise ValueError('Format d’enquête non reconnu')
    manifest = json.loads(CaseArchive(**manifest).json())
    case = manifest['investigation']
    case_id = str(UUID(case['id']))
    CaseContent(**{key: case[key] for key in CaseContent.__fields__ if key in case})
    seen = {case_id}
    for table in TABLES:
        if not isinstance(manifest.get(table), list) or len(manifest[table]) > 1000000:
            raise ValueError('Liste d’objets absente ou trop longue')
        for row in manifest[table]:
            if row.get('investigation_id') != case_id:
                raise ValueError('Objet appartenant à un autre dossier')
            if table not in ('activity', 'external_refs'):
                identifier = str(UUID(row['id']))
                if identifier in seen:
                    raise ValueError('Identifiant dupliqué dans l’archive')
                seen.add(identifier)
    entities = {row['id'] for row in manifest['entities']}
    documents = {row['id'] for row in manifest['documents']}
    for row in manifest['entities']:
        EntityContent(**{key: row[key] for key in EntityContent.__fields__ if key in row})
        for source in row.get('provenance', []):
            if source.get('document_id') and source['document_id'] not in documents:
                raise ValueError('Pièce justificative absente')
    for row in manifest['boards']:
        state = BoardState(**row['state'])
        if any(str(placement.entity_id) not in entities for placement in state.placements):
            raise ValueError('Fiche de tableau absente')
    for row in manifest['relations']:
        RelationContent(**{key: row[key] for key in RelationContent.__fields__ if key in row})
        if row['source_id'] not in entities or row['target_id'] not in entities:
            raise ValueError('Extrémité de relation absente')
        if any(source.get('document_id') and source['document_id'] not in documents for source in row.get('sources', [])):
            raise ValueError('Source de relation absente')
    for row in manifest['comments']:
        CommentCreate(body=row['body'], kind=row['kind'], document_id=row.get('document_id'), mentions=row.get('mentions', []))
        if row.get('entity_id') and row['entity_id'] not in entities:
            raise ValueError('Fiche de commentaire absente')
        if row.get('document_id') and row['document_id'] not in documents:
            raise ValueError('Document de commentaire absent')
        if any(mention not in entities for mention in row.get('mentions', [])):
            raise ValueError('Mention absente de l’enquête')
    for row in manifest['documents']:
        if row.get('entity_id') and row['entity_id'] not in entities:
            raise ValueError('Fiche documentaire absente')
        if row['kind'] not in ('file', 'link') or not isinstance(row['filename'], str) or len(row['filename']) > 240:
            raise ValueError('Métadonnées documentaires invalides')
        if row['kind'] == 'file':
            if not isinstance(row['size'], int) or row['size'] < 0:
                raise ValueError('Taille documentaire invalide')
            if not isinstance(row['sha256'], str) or not re.fullmatch('[a-f0-9]{64}', row['sha256']):
                raise ValueError('Empreinte documentaire invalide')
        else:
            Source(url=row['url'])
    for row in manifest['external_refs']:
        if row['entity_id'] not in entities:
            raise ValueError('Référence externe absente')
    core_archives.validate(manifest.get('core'), case_id, entities,
                           {row['id'] for row in manifest['relations']},
                           {row['id'] for row in manifest['comments']})
    return manifest


def remap_sources(sources, document_ids):
    result = []
    for item in sources:
        source = dict(item)
        if source.get('document_id'):
            source['document_id'] = document_ids[source['document_id']]
        result.append(source)
    return result


def import_case_plain(path, author='Analyste'):
    workspace = Path(tempfile.mkdtemp(prefix='case-import-', dir=settings.work_dir))
    case_id = str(uuid4())
    staged_documents = Path(tempfile.mkdtemp(prefix='import-documents-', dir=settings.data_dir / 'staging'))
    try:
        with zipfile.ZipFile(path) as archive:
            members = checked_members(archive, settings.archive_expanded_limit)
            if 'manifest.json' not in members or members['manifest.json'].file_size > 16 * 1024 * 1024:
                raise ValueError('Manifeste absent ou trop volumineux')
            manifest = validate_manifest(json.loads(archive.read('manifest.json')))
            mappings = {table: {row['id']: str(uuid4()) for row in manifest[table]} for table in ('boards', 'entities', 'relations', 'documents', 'comments')}
            document_ids = mappings['documents']
            for document in manifest['documents']:
                if document['kind'] != 'file':
                    continue
                entry = 'documents/' + document['id'] + '/original'
                if entry not in members:
                    raise ValueError('Original absent de l’archive')
                destination = staged_documents / document_ids[document['id']] / 'original'
                destination.parent.mkdir(mode=0o700)
                with archive.open(entry) as original:
                    plain = vault.temporary_path()
                    plain.unlink()
                    try:
                        copy_verified(original, plain, document['sha256'], document['size'], settings.archive_expanded_limit)
                        vault.write_encrypted(plain, destination, 'document')
                    finally:
                        plain.unlink(missing_ok=True)
                fsync_directory(destination.parent)
            fsync_directory(staged_documents)
        with db.transaction() as connection:
            case = manifest['investigation']
            content = records.json_data(CaseContent(**{key: case[key] for key in CaseContent.__fields__ if key in case}))
            now = db.timestamp()
            connection.execute('INSERT INTO investigations (id,title,description,category,tags,archived,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)',
                               (case_id, content['title'], content['description'], content['category'], json.dumps(content['tags'], ensure_ascii=False), content['archived'], now, now))
            for row in manifest['entities']:
                content = {key: row[key] for key in EntityContent.__fields__ if key in row}
                content['provenance'] = remap_sources(content.get('provenance', []), document_ids)
                content = records.json_data(EntityContent(**content))
                fields = list(EntityContent.__fields__)
                values = [json.dumps(content[field], ensure_ascii=False) if field in db.JSON_COLUMNS else content[field] for field in fields]
                connection.execute('INSERT INTO entities (id,investigation_id,' + ','.join(fields) + ',deleted_at,version,created_at,updated_at) VALUES (?,?,' + ','.join('?' for field in fields) + ',?,?,?,?)',
                                   [mappings['entities'][row['id']], case_id, *values, row.get('deleted_at'), row.get('version', 1), row['created_at'], row['updated_at']])
            for row in manifest['documents']:
                connection.execute('''INSERT INTO documents (id,investigation_id,entity_id,kind,filename,media_type,size,sha256,url,caption,metadata,deleted_at,version,created_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                    (document_ids[row['id']], case_id, mappings['entities'].get(row.get('entity_id')), row['kind'], safe_filename(row['filename']), row.get('media_type', 'application/octet-stream'),
                     row['size'], row.get('sha256'), row.get('url'), row.get('caption', ''), json.dumps(row.get('metadata', {}), ensure_ascii=False), row.get('deleted_at'), row.get('version', 1), row['created_at']))
            for row in manifest['boards']:
                state = json.loads(json.dumps(row['state']))
                group_ids = {group['id']: str(uuid4()) for group in state['groups']}
                for group in state['groups']:
                    group['id'] = group_ids[group['id']]
                for placement in state['placements']:
                    placement['entity_id'] = mappings['entities'][placement['entity_id']]
                    placement['group_id'] = group_ids.get(placement.get('group_id'))
                connection.execute('INSERT INTO boards (id,investigation_id,title,state,deleted_at,version,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)',
                                   (mappings['boards'][row['id']], case_id, row['title'], json.dumps(state), row.get('deleted_at'), row.get('version', 1), row['created_at'], row['updated_at']))
            for row in manifest['relations']:
                content = {key: row[key] for key in RelationContent.__fields__ if key in row}
                content.update(source_id=mappings['entities'][row['source_id']], target_id=mappings['entities'][row['target_id']], sources=remap_sources(row.get('sources', []), document_ids))
                content = records.json_data(RelationContent(**content))
                fields = list(RelationContent.__fields__)
                values = [json.dumps(content[field], ensure_ascii=False) if field in db.JSON_COLUMNS else content[field] for field in fields]
                connection.execute('INSERT INTO relations (id,investigation_id,' + ','.join(fields) + ',deleted_at,version,created_at,updated_at) VALUES (?,?,' + ','.join('?' for field in fields) + ',?,?,?,?)',
                                   [mappings['relations'][row['id']], case_id, *values, row.get('deleted_at'), row.get('version', 1), row['created_at'], row['updated_at']])
            for row in manifest['comments']:
                connection.execute('INSERT INTO comments (id,investigation_id,entity_id,document_id,author,kind,body,mentions,deleted_at,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)',
                                   (mappings['comments'][row['id']], case_id, mappings['entities'].get(row.get('entity_id')), document_ids.get(row.get('document_id')),
                                    row['author'], row['kind'], row['body'], json.dumps([mappings['entities'][mention] for mention in row.get('mentions', [])]), row.get('deleted_at'), row['created_at']))
            for row in manifest['external_refs']:
                connection.execute('INSERT INTO external_refs VALUES (?,?,?,?)', (case_id, row['source'], row['external_id'], mappings['entities'][row['entity_id']]))
            all_ids = {manifest['investigation']['id']: case_id}
            for mapping in mappings.values():
                all_ids.update(mapping)
            all_ids = core_archives.restore(connection, manifest.get('core'), case_id, all_ids)
            for row in manifest['activity']:
                connection.execute('INSERT INTO activity (investigation_id,entity_id,target_id,action,author,detail,created_at) VALUES (?,?,?,?,?,?,?)',
                                   (case_id, mappings['entities'].get(row.get('entity_id')), all_ids.get(row.get('target_id')), row['action'], row['author'], json.dumps(row.get('detail', {}), ensure_ascii=False), row['created_at']))
            for entity_id in mappings['entities'].values():
                db.update_search(connection, entity_id)
            db.record_activity(connection, case_id, 'case.imported', case_id, detail={'source_title': case['title'], 'source_case_id': case['id']}, author=author)
            destination = settings.documents / case_id
            os.replace(staged_documents, destination)
            fsync_directory(settings.documents)
            result = db.require_case(connection, case_id)
        return result
    finally:
        # Only this import's private staging directory is removed. Published
        # originals remain recoverable if a DB commit fails unexpectedly.
        shutil.rmtree(workspace, ignore_errors=True)
        shutil.rmtree(staged_documents, ignore_errors=True)


def import_case(path, author='Analyste', password=None):
    with path.open('rb') as source:
        encrypted = source.read(len(vault.MAGIC)) == vault.MAGIC
    if encrypted:
        with vault.decrypted(path, 'case-archive', password=password or None) as plain:
            return import_case_plain(plain, author)
    return import_case_plain(path, author)


@router.get('/cases/{case_id}/export')
def download_case(case_id: UUID, session=Depends(authenticated)):
    try:
        path = export_case(case_id)
    except (OSError, ValueError) as error:
        raise HTTPException(409, str(error))
    return FileResponse(path, media_type='application/octet-stream', filename='enquete-' + str(case_id) + '.oib', background=BackgroundTask(path.unlink, missing_ok=True))


@router.post('/imports/archive')
async def upload_case(file: UploadFile = File(...), password: str = Form(None, max_length=512), session=Depends(authenticated)):
    descriptor, name = tempfile.mkstemp(prefix='case-archive-', suffix='.zip', dir=settings.work_dir)
    temporary = Path(name)
    size = 0
    try:
        with os.fdopen(descriptor, 'wb') as output:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > settings.archive_limit:
                    raise HTTPException(413, 'Archive trop volumineuse')
                output.write(chunk)
        from starlette.concurrency import run_in_threadpool
        try:
            return await run_in_threadpool(import_case, temporary, session['name'], password)
        except (OSError, ValueError, KeyError, TypeError, ValidationError, zipfile.BadZipFile, RecursionError) as error:
            raise HTTPException(422, 'Archive d’enquête invalide ou incomplète')
    finally:
        temporary.unlink(missing_ok=True)
        await file.close()
