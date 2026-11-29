"""Authenticated investigation API. Every write is transactional and retry-safe."""
import json
import re
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from . import database as db, records
from .auth import authenticated
from .schemas import (
    BoardCreate, BoardUpdate, CaseContent, CommentCreate, ControlledDelete,
    CreateCase, CreateEntity, Mutation, ObservationImport, Patch,
    RelationCreate, Versioned,
)

router = APIRouter(prefix='/api/v1')


def payload_dict(payload):
    return json.loads(payload.json())


def mutation_payload(payload):
    return {'mutation_id': str(payload.mutation_id), 'input': json.loads(payload.json(exclude_unset=True))}


@router.get('/cases')
def cases(mode: str = Query('active', regex='^(active|archived|trash|all)$'), session=Depends(authenticated)):
    filters = {'active': 'deleted_at IS NULL AND archived=0', 'archived': 'deleted_at IS NULL AND archived=1', 'trash': 'deleted_at IS NOT NULL', 'all': '1=1'}
    with db.read() as connection:
        rows = connection.execute('SELECT * FROM investigations WHERE ' + filters[mode] + ' ORDER BY updated_at DESC').fetchall()
        result = []
        for row in rows:
            case = db.decode(row)
            case['entity_count'] = connection.execute('SELECT COUNT(*) FROM entities WHERE investigation_id=? AND deleted_at IS NULL', (case['id'],)).fetchone()[0]
            case['document_count'] = connection.execute('SELECT COUNT(*) FROM documents WHERE investigation_id=? AND deleted_at IS NULL', (case['id'],)).fetchone()[0]
            case['board_count'] = connection.execute('SELECT COUNT(*) FROM boards WHERE investigation_id=? AND deleted_at IS NULL', (case['id'],)).fetchone()[0]
            result.append(case)
        return result


@router.post('/cases')
def new_case(payload: CreateCase, session=Depends(authenticated)):
    values = payload_dict(payload)
    return db.mutate('case.create', mutation_payload(payload), lambda connection: records.create_case(connection, values, session['name']))


@router.get('/cases/{case_id}')
def case_detail(case_id: UUID, session=Depends(authenticated)):
    with db.read() as connection:
        return db.require_case(connection, case_id)


@router.patch('/cases/{case_id}')
def update_case(case_id: UUID, payload: Patch, session=Depends(authenticated)):
    return db.mutate('case.update:' + str(case_id), mutation_payload(payload), lambda connection: records.update_case(connection, case_id, payload, session['name']))


@router.post('/cases/{case_id}/trash')
def trash_case(case_id: UUID, payload: ControlledDelete, session=Depends(authenticated)):
    def operation(connection):
        current = db.require_case(connection, case_id)
        db.check_version(current, payload.expected_version)
        if payload.confirmation != current['title']:
            raise HTTPException(422, 'Saisir le titre exact de l’enquête pour confirmer')
        connection.execute('UPDATE investigations SET deleted_at=?,updated_at=?,version=version+1 WHERE id=?', (db.timestamp(), db.timestamp(), str(case_id)))
        db.record_activity(connection, case_id, 'case.deleted', case_id, detail={'title': current['title']}, author=session['name'])
        return db.require_case(connection, case_id, include_deleted=True)
    return db.mutate('case.trash:' + str(case_id), mutation_payload(payload), operation)


@router.post('/cases/{case_id}/restore')
def restore_case(case_id: UUID, payload: Versioned, session=Depends(authenticated)):
    def operation(connection):
        current = db.require_case(connection, case_id, include_deleted=True)
        db.check_version(current, payload.expected_version)
        connection.execute('UPDATE investigations SET deleted_at=NULL,updated_at=?,version=version+1 WHERE id=?', (db.timestamp(), str(case_id)))
        db.record_activity(connection, case_id, 'case.restored', case_id, author=session['name'])
        return db.require_case(connection, case_id)
    return db.mutate('case.restore:' + str(case_id), mutation_payload(payload), operation)


@router.get('/cases/{case_id}/boards')
def boards(case_id: UUID, include_deleted: bool = False, session=Depends(authenticated)):
    with db.read() as connection:
        db.require_case(connection, case_id)
        query = 'SELECT * FROM boards WHERE investigation_id=?'
        if not include_deleted:
            query += ' AND deleted_at IS NULL'
        return [db.decode(row) for row in connection.execute(query + ' ORDER BY created_at', (str(case_id),))]


@router.post('/cases/{case_id}/boards')
def new_board(case_id: UUID, payload: BoardCreate, session=Depends(authenticated)):
    def operation(connection):
        db.require_case(connection, case_id)
        board_id, now = str(uuid4()), db.timestamp()
        connection.execute('INSERT INTO boards (id,investigation_id,title,created_at,updated_at) VALUES (?,?,?,?,?)', (board_id, str(case_id), payload.title, now, now))
        db.record_activity(connection, case_id, 'board.created', board_id, detail={'title': payload.title}, author=session['name'])
        return records.require_board(connection, board_id)
    return db.mutate('board.create:' + str(case_id), mutation_payload(payload), operation)


@router.get('/boards/{board_id}')
def board_detail(board_id: UUID, session=Depends(authenticated)):
    with db.read() as connection:
        return records.require_board(connection, board_id)


@router.put('/boards/{board_id}')
def update_board(board_id: UUID, payload: BoardUpdate, session=Depends(authenticated)):
    return db.mutate('board.update:' + str(board_id), mutation_payload(payload), lambda connection: records.update_board(connection, board_id, payload, session['name']))


@router.post('/boards/{board_id}/trash')
def trash_board(board_id: UUID, payload: Versioned, session=Depends(authenticated)):
    def operation(connection):
        current = records.require_board(connection, board_id)
        db.check_version(current, payload.expected_version)
        connection.execute('UPDATE boards SET deleted_at=?,version=version+1,updated_at=? WHERE id=?', (db.timestamp(), db.timestamp(), str(board_id)))
        db.record_activity(connection, current['investigation_id'], 'board.deleted', board_id, detail={'title': current['title']}, author=session['name'])
        return records.require_board(connection, board_id, include_deleted=True)
    return db.mutate('board.trash:' + str(board_id), mutation_payload(payload), operation)


@router.post('/boards/{board_id}/restore')
def restore_board(board_id: UUID, payload: Versioned, session=Depends(authenticated)):
    def operation(connection):
        current = records.require_board(connection, board_id, include_deleted=True)
        db.check_version(current, payload.expected_version)
        connection.execute('UPDATE boards SET deleted_at=NULL,version=version+1,updated_at=? WHERE id=?', (db.timestamp(), str(board_id)))
        db.record_activity(connection, current['investigation_id'], 'board.restored', board_id, author=session['name'])
        return records.require_board(connection, board_id)
    return db.mutate('board.restore:' + str(board_id), mutation_payload(payload), operation)


@router.get('/cases/{case_id}/entities')
def entities(case_id: UUID, deleted: bool = False, session=Depends(authenticated)):
    with db.read() as connection:
        db.require_case(connection, case_id)
        predicate = 'IS NOT NULL' if deleted else 'IS NULL'
        ids = connection.execute('SELECT id FROM entities WHERE investigation_id=? AND deleted_at ' + predicate + ' ORDER BY title COLLATE NOCASE', (str(case_id),)).fetchall()
        return [db.entity_summary(connection, row['id']) for row in ids]


@router.post('/cases/{case_id}/entities')
def new_entity(case_id: UUID, payload: CreateEntity, session=Depends(authenticated)):
    values = payload_dict(payload)
    content = {key: value for key, value in values.items() if key != 'mutation_id'}
    return db.mutate('entity.create:' + str(case_id), mutation_payload(payload), lambda connection: records.create_entity(connection, case_id, content, session['name']))


@router.get('/entities/{entity_id}')
def entity_detail(entity_id: UUID, session=Depends(authenticated)):
    with db.read() as connection:
        return db.full_entity(connection, entity_id)


@router.patch('/entities/{entity_id}')
def update_entity(entity_id: UUID, payload: Patch, session=Depends(authenticated)):
    return db.mutate('entity.update:' + str(entity_id), mutation_payload(payload), lambda connection: records.update_entity(connection, entity_id, payload, session['name']))


@router.post('/entities/{entity_id}/trash')
def trash_entity(entity_id: UUID, payload: Versioned, session=Depends(authenticated)):
    return db.mutate('entity.trash:' + str(entity_id), mutation_payload(payload), lambda connection: records.trash_entity(connection, entity_id, payload, session['name']))


@router.post('/entities/{entity_id}/restore')
def restore_entity(entity_id: UUID, payload: Versioned, session=Depends(authenticated)):
    return db.mutate('entity.restore:' + str(entity_id), mutation_payload(payload), lambda connection: records.restore_entity(connection, entity_id, payload, session['name']))


@router.get('/cases/{case_id}/relations')
def relations(case_id: UUID, session=Depends(authenticated)):
    with db.read() as connection:
        db.require_case(connection, case_id)
        rows = connection.execute('''SELECT r.* FROM relations r JOIN entities source ON source.id=r.source_id JOIN entities target ON target.id=r.target_id
            WHERE r.investigation_id=? AND r.deleted_at IS NULL AND source.deleted_at IS NULL AND target.deleted_at IS NULL ORDER BY r.created_at''', (str(case_id),))
        return [db.decode(row) for row in rows]


@router.post('/cases/{case_id}/relations')
def new_relation(case_id: UUID, payload: RelationCreate, session=Depends(authenticated)):
    values = payload_dict(payload)
    content = {key: value for key, value in values.items() if key != 'mutation_id'}
    return db.mutate('relation.create:' + str(case_id), mutation_payload(payload), lambda connection: records.create_relation(connection, case_id, content, session['name']))


@router.get('/relations/{relation_id}')
def relation_detail(relation_id: UUID, session=Depends(authenticated)):
    with db.read() as connection:
        return records.require_relation(connection, relation_id)


@router.patch('/relations/{relation_id}')
def update_relation(relation_id: UUID, payload: Patch, session=Depends(authenticated)):
    return db.mutate('relation.update:' + str(relation_id), mutation_payload(payload), lambda connection: records.update_relation(connection, relation_id, payload, session['name']))


@router.post('/relations/{relation_id}/trash')
def trash_relation(relation_id: UUID, payload: Versioned, session=Depends(authenticated)):
    def operation(connection):
        current = records.require_relation(connection, relation_id)
        db.check_version(current, payload.expected_version)
        connection.execute('UPDATE relations SET deleted_at=?,version=version+1,updated_at=? WHERE id=?', (db.timestamp(), db.timestamp(), str(relation_id)))
        db.record_activity(connection, current['investigation_id'], 'relation.deleted', relation_id, current['source_id'], {'type': current['type']}, session['name'])
        return {'id': str(relation_id), 'deleted': True}
    return db.mutate('relation.trash:' + str(relation_id), mutation_payload(payload), operation)


@router.get('/entities/{entity_id}/comments')
def comments(entity_id: UUID, session=Depends(authenticated)):
    with db.read() as connection:
        db.require_entity(connection, entity_id)
        return [db.decode(row) for row in connection.execute('SELECT * FROM comments WHERE deleted_at IS NULL AND (entity_id=? OR document_id IN (SELECT id FROM documents WHERE entity_id=? AND deleted_at IS NULL)) ORDER BY created_at', (str(entity_id), str(entity_id)))]


@router.post('/entities/{entity_id}/comments')
def new_comment(entity_id: UUID, payload: CommentCreate, session=Depends(authenticated)):
    return db.mutate('comment.create:' + str(entity_id), mutation_payload(payload), lambda connection: records.create_comment(connection, entity_id, payload_dict(payload), session['name']))


@router.get('/cases/{case_id}/activity')
def activity(case_id: UUID, entity_id: UUID = None, limit: int = Query(200, ge=1, le=1000), session=Depends(authenticated)):
    with db.read() as connection:
        db.require_case(connection, case_id)
        query = 'SELECT * FROM activity WHERE investigation_id=?'
        arguments = [str(case_id)]
        if entity_id:
            entity = db.require_entity(connection, entity_id, include_deleted=True)
            if entity['investigation_id'] != str(case_id):
                raise HTTPException(422, 'Fiche absente de cette enquête')
            query += ' AND entity_id=?'
            arguments.append(str(entity_id))
        query += ' ORDER BY id DESC LIMIT ?'
        arguments.append(limit)
        return [db.decode(row) for row in connection.execute(query, arguments)]


@router.get('/cases/{case_id}/search')
def search(case_id: UUID, q: str = Query('', max_length=240), session=Depends(authenticated)):
    with db.read() as connection:
        db.require_case(connection, case_id)
        words = re.findall(r'\w+', q, flags=re.UNICODE)[:20]
        if not words:
            return []
        expression = ' AND '.join('"' + word.replace('"', '""') + '"*' for word in words)
        rows = connection.execute('''SELECT entity_id,title,snippet(entity_search,3,'','','…',24) AS snippet
            FROM entity_search WHERE entity_search MATCH ? AND investigation_id=? ORDER BY rank LIMIT 1000''', (expression, str(case_id)))
        return [dict(row) for row in rows]


@router.post('/cases/{case_id}/imports/observations')
def import_observations(case_id: UUID, payload: ObservationImport, session=Depends(authenticated)):
    def operation(connection):
        db.require_case(connection, case_id)
        created, existing = [], []
        for observation in payload.observations:
            previous = connection.execute('SELECT entity_id FROM external_refs WHERE investigation_id=? AND source=? AND external_id=?',
                                          (str(case_id), payload.source, observation.external_id)).fetchone()
            if previous:
                existing.append(previous['entity_id'])
                continue
            content = records.json_data(observation.entity)
            content['provenance'].append({'id': str(uuid4()), 'label': payload.source, 'source_type': 'import', 'external_id': observation.external_id,
                                          'url': None, 'document_id': None, 'observed_at': db.timestamp(), 'confidence': content['confidence']})
            entity = records.create_entity(connection, case_id, content, session['name'])
            connection.execute('INSERT INTO external_refs VALUES (?,?,?,?)', (str(case_id), payload.source, observation.external_id, entity['id']))
            created.append(entity['id'])
        db.record_activity(connection, case_id, 'observations.imported', detail={'source': payload.source, 'created': len(created), 'existing': len(existing)}, author=session['name'])
        return {'created': created, 'existing': existing}
    return db.mutate('observations.import:' + str(case_id), mutation_payload(payload), operation)
