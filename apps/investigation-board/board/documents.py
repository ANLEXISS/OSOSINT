"""Immutable originals, bounded uploads and explicit safe previews."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unicodedata
from uuid import UUID, uuid4
import warnings

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image
from starlette.background import BackgroundTask
from . import database as db, records, vault
from .auth import authenticated
from .config import settings
from .routes import mutation_payload, payload_dict
from .schemas import CommentCreate, Patch, Versioned, WebDocument

router = APIRouter(prefix='/api/v1')
Image.MAX_IMAGE_PIXELS = 20_000_000
RASTER_FORMATS = ('PNG', 'JPEG', 'GIF', 'WEBP', 'BMP', 'TIFF')


def safe_filename(name):
    name = unicodedata.normalize('NFC', name or 'document').replace('\\', '/').split('/')[-1]
    name = ''.join(char for char in name if ord(char) >= 32 and ord(char) != 127).strip()
    return name[:240] or 'document'


def original_path(case_id, document_id):
    # Both path components are parsed UUIDs. User filenames never become paths.
    return settings.documents / str(UUID(str(case_id))) / str(UUID(str(document_id))) / 'original'


def require_document(connection, document_id, include_deleted=False):
    row = connection.execute('SELECT * FROM documents WHERE id=?', (str(document_id),)).fetchone()
    if not row or (row['deleted_at'] and not include_deleted):
        raise HTTPException(404, 'Document introuvable')
    db.require_case(connection, row['investigation_id'])
    return db.decode(row)


def metadata_for(path, filename, submitted_type):
    with path.open('rb') as original:
        prefix = original.read(4096)
    metadata = {'submitted_media_type': (submitted_type or '')[:200], 'preview': 'none'}
    media_type = 'application/octet-stream'
    raster = prefix.startswith((b'\x89PNG\r\n\x1a\n', b'\xff\xd8\xff', b'GIF87a', b'GIF89a', b'BM', b'II*\x00', b'MM\x00*')) or (prefix.startswith(b'RIFF') and prefix[8:12] == b'WEBP')
    if raster:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                with Image.open(path, formats=RASTER_FORMATS) as image:
                    metadata.update(width=image.width, height=image.height, format=image.format)
                    image.verify()
                    metadata['preview'] = 'image'
                    media_type = Image.MIME.get(metadata['format'], 'application/octet-stream')
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            metadata['preview_reason'] = 'Image illisible ou trop grande pour la prévisualisation'
    elif b'%PDF-' in prefix[:1024]:
        media_type = 'application/pdf'
        metadata['preview'] = 'pdf'
    elif Path(filename).suffix.lower() in ('.txt', '.csv', '.log', '.md', '.json', '.yaml', '.yml', '.tsv'):
        try:
            prefix.decode('utf-8-sig')
            if b'\0' not in prefix:
                media_type = 'text/plain'
                metadata['preview'] = 'text'
        except UnicodeDecodeError:
            pass
    return media_type, metadata


@router.get('/cases/{case_id}/documents')
def list_documents(case_id: UUID, deleted: bool = False, session=Depends(authenticated)):
    with db.read() as connection:
        db.require_case(connection, case_id)
        predicate = 'IS NOT NULL' if deleted else 'IS NULL'
        return [db.decode(row) for row in connection.execute('SELECT * FROM documents WHERE investigation_id=? AND deleted_at ' + predicate + ' ORDER BY created_at DESC', (str(case_id),))]


@router.post('/cases/{case_id}/documents/upload')
async def upload(case_id: UUID, file: UploadFile = File(...), entity_id: UUID = Form(None), upload_key: UUID = Form(...), session=Depends(authenticated)):
    with db.read() as connection:
        db.require_case(connection, case_id)
        if entity_id and db.require_entity(connection, entity_id)['investigation_id'] != str(case_id):
            raise HTTPException(422, 'Fiche absente de cette enquête')
    filename = safe_filename(file.filename)
    descriptor, temporary_name = tempfile.mkstemp(prefix='upload-', dir=settings.work_dir)
    temporary = Path(temporary_name)
    size, digest = 0, hashlib.sha256()
    try:
        with os.fdopen(descriptor, 'wb') as output:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > settings.upload_limit:
                    raise HTTPException(413, 'Le fichier dépasse la limite autorisée')
                digest.update(chunk)
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        media_type, metadata = metadata_for(temporary, filename, file.content_type)
        document_id = str(uuid4())
        with db.transaction() as connection:
            db.require_case(connection, case_id)
            if entity_id and db.require_entity(connection, entity_id)['investigation_id'] != str(case_id):
                raise HTTPException(422, 'Fiche absente de cette enquête')
            previous = connection.execute('SELECT * FROM documents WHERE investigation_id=? AND upload_key=?', (str(case_id), str(upload_key))).fetchone()
            if previous:
                if previous['sha256'] != digest.hexdigest() or previous['filename'] != filename or previous['entity_id'] != (str(entity_id) if entity_id else None):
                    raise HTTPException(409, 'Identifiant d’import déjà utilisé pour un autre fichier')
                return db.decode(previous)
            destination = original_path(case_id, document_id)
            destination.parent.mkdir(mode=0o700, parents=True, exist_ok=False)
            vault.write_encrypted(temporary, destination, 'document')
            for directory in (destination.parent, destination.parent.parent, settings.documents):
                directory_descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory_descriptor)
                finally:
                    os.close(directory_descriptor)
            # Originals remain immutable. An interrupted DB commit may leave an
            # unreferenced UUID directory, but never removes a committed original.
            connection.execute('''INSERT INTO documents (id,investigation_id,entity_id,filename,media_type,size,sha256,metadata,upload_key,created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)''',
                (document_id, str(case_id), str(entity_id) if entity_id else None, filename, media_type, size, digest.hexdigest(), json.dumps(metadata, ensure_ascii=False), str(upload_key), db.timestamp()))
            if entity_id:
                db.update_search(connection, entity_id)
            db.record_activity(connection, case_id, 'document.uploaded', document_id, entity_id, {'filename': filename, 'sha256': digest.hexdigest()}, session['name'])
            result = require_document(connection, document_id)
        return result
    finally:
        temporary.unlink(missing_ok=True)
        await file.close()


@router.post('/cases/{case_id}/documents/link')
def add_link(case_id: UUID, payload: WebDocument, session=Depends(authenticated)):
    def operation(connection):
        db.require_case(connection, case_id)
        if payload.entity_id and db.require_entity(connection, payload.entity_id)['investigation_id'] != str(case_id):
            raise HTTPException(422, 'Fiche absente de cette enquête')
        document_id = str(uuid4())
        connection.execute('''INSERT INTO documents (id,investigation_id,entity_id,kind,filename,url,caption,metadata,created_at)
            VALUES (?,?,?,?,?,?,?,?,?)''',
            (document_id, str(case_id), str(payload.entity_id) if payload.entity_id else None, 'link', payload.title, payload.url, payload.caption, '{"preview":"link"}', db.timestamp()))
        if payload.entity_id:
            db.update_search(connection, payload.entity_id)
        db.record_activity(connection, case_id, 'document.linked', document_id, payload.entity_id, {'title': payload.title}, session['name'])
        return require_document(connection, document_id)
    return db.mutate('document.link:' + str(case_id), mutation_payload(payload), operation)


@router.get('/documents/{document_id}')
def document_detail(document_id: UUID, session=Depends(authenticated)):
    with db.read() as connection:
        return require_document(connection, document_id)


@router.get('/documents/{document_id}/original')
def download(document_id: UUID, session=Depends(authenticated)):
    with db.read() as connection:
        document = require_document(connection, document_id)
    if document['kind'] != 'file':
        raise HTTPException(422, 'Ce document est un lien web')
    path = original_path(document['investigation_id'], document_id)
    if not path.is_file() or path.is_symlink():
        raise HTTPException(409, 'Original absent du stockage. Consulter les sauvegardes.')
    plain = vault.materialize_document(path, document)
    return FileResponse(plain, filename=document['filename'], media_type='application/octet-stream', background=BackgroundTask(plain.unlink, missing_ok=True),
                        headers={'Content-Security-Policy': "sandbox; default-src 'none'", 'X-Content-Type-Options': 'nosniff'})


@router.get('/documents/{document_id}/preview')
def preview(document_id: UUID, session=Depends(authenticated)):
    with db.read() as connection:
        document = require_document(connection, document_id)
    path = original_path(document['investigation_id'], document_id)
    if not path.is_file() or path.is_symlink():
        raise HTTPException(409, 'Original absent du stockage')
    kind = document['metadata'].get('preview')
    if kind not in ('text', 'image'):
        raise HTTPException(415, 'Prévisualisation image ou texte indisponible')
    with vault.decrypted(path, 'document', expected_hash=document['sha256'], expected_size=document['size']) as plain:
        if kind == 'text':
            with plain.open('rb') as original:
                content = original.read(256 * 1024 + 1)
            return {'text': content[:256 * 1024].decode('utf-8-sig', errors='replace'), 'truncated': len(content) > 256 * 1024}
        preview_path = vault.temporary_path(prefix='preview-', suffix='.png')
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                with Image.open(plain, formats=RASTER_FORMATS) as image:
                    image.thumbnail((1800, 1800))
                    image.convert('RGBA').save(preview_path, format='PNG')
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            preview_path.unlink(missing_ok=True)
            raise HTTPException(415, 'Prévisualisation indisponible pour cette image')
    return FileResponse(preview_path, media_type='image/png', background=BackgroundTask(preview_path.unlink, missing_ok=True), headers={'X-Content-Type-Options': 'nosniff'})


@router.patch('/documents/{document_id}')
def update_document(document_id: UUID, payload: Patch, session=Depends(authenticated)):
    def operation(connection):
        current = require_document(connection, document_id)
        db.check_version(current, payload.expected_version)
        allowed = {'caption', 'entity_id'}
        if not set(payload.changes).issubset(allowed):
            raise HTTPException(422, 'Champ de document non modifiable')
        caption = payload.changes.get('caption', current['caption'])
        if not isinstance(caption, str) or len(caption) > 5000:
            raise HTTPException(422, 'Commentaire de document trop long')
        entity_id = payload.changes.get('entity_id', current['entity_id'])
        if entity_id:
            try:
                entity_id = str(UUID(str(entity_id)))
            except ValueError:
                raise HTTPException(422, 'Identifiant de fiche invalide')
            if db.require_entity(connection, entity_id)['investigation_id'] != current['investigation_id']:
                raise HTTPException(422, 'Fiche absente de cette enquête')
        connection.execute('UPDATE documents SET caption=?,entity_id=?,version=version+1 WHERE id=?', (caption, entity_id, str(document_id)))
        for target in {current['entity_id'], entity_id} - {None}:
            db.update_search(connection, target)
        db.record_activity(connection, current['investigation_id'], 'document.updated', document_id, entity_id, {'fields': list(payload.changes)}, session['name'])
        return require_document(connection, document_id)
    return db.mutate('document.update:' + str(document_id), mutation_payload(payload), operation)


@router.post('/documents/{document_id}/trash')
def trash_document(document_id: UUID, payload: Versioned, session=Depends(authenticated)):
    def operation(connection):
        current = require_document(connection, document_id)
        db.check_version(current, payload.expected_version)
        connection.execute('UPDATE documents SET deleted_at=?,version=version+1 WHERE id=?', (db.timestamp(), str(document_id)))
        if current['entity_id']:
            db.update_search(connection, current['entity_id'])
        db.record_activity(connection, current['investigation_id'], 'document.deleted', document_id, current['entity_id'], {'filename': current['filename']}, session['name'])
        return require_document(connection, document_id, include_deleted=True)
    return db.mutate('document.trash:' + str(document_id), mutation_payload(payload), operation)


@router.post('/documents/{document_id}/restore')
def restore_document(document_id: UUID, payload: Versioned, session=Depends(authenticated)):
    def operation(connection):
        current = require_document(connection, document_id, include_deleted=True)
        db.check_version(current, payload.expected_version)
        connection.execute('UPDATE documents SET deleted_at=NULL,version=version+1 WHERE id=?', (str(document_id),))
        if current['entity_id']:
            db.update_search(connection, current['entity_id'])
        db.record_activity(connection, current['investigation_id'], 'document.restored', document_id, current['entity_id'], author=session['name'])
        return require_document(connection, document_id)
    return db.mutate('document.restore:' + str(document_id), mutation_payload(payload), operation)


@router.get('/documents/{document_id}/comments')
def document_comments(document_id: UUID, session=Depends(authenticated)):
    with db.read() as connection:
        require_document(connection, document_id)
        return [db.decode(row) for row in connection.execute('SELECT * FROM comments WHERE document_id=? AND deleted_at IS NULL ORDER BY created_at', (str(document_id),))]


@router.post('/documents/{document_id}/comments')
def add_document_comment(document_id: UUID, payload: CommentCreate, session=Depends(authenticated)):
    def operation(connection):
        document = require_document(connection, document_id)
        case_id = document['investigation_id']
        if payload.document_id and str(payload.document_id) != str(document_id):
            raise HTTPException(422, 'Document incohérent')
        for mention in payload.mentions:
            if db.require_entity(connection, mention)['investigation_id'] != case_id:
                raise HTTPException(422, 'Mention extérieure à cette enquête')
        comment_id = str(uuid4())
        connection.execute('INSERT INTO comments (id,investigation_id,entity_id,document_id,author,kind,body,mentions,created_at) VALUES (?,?,?,?,?,?,?,?,?)',
                           (comment_id, case_id, document['entity_id'], str(document_id), session['name'], payload.kind, payload.body,
                            json.dumps([str(item) for item in payload.mentions]), db.timestamp()))
        if document['entity_id']:
            db.update_search(connection, document['entity_id'])
        db.record_activity(connection, case_id, 'comment.created', comment_id, document['entity_id'], {'kind': payload.kind, 'document_id': str(document_id)}, session['name'])
        return db.decode(connection.execute('SELECT * FROM comments WHERE id=?', (comment_id,)).fetchone())
    return db.mutate('document.comment:' + str(document_id), mutation_payload(payload), operation)
