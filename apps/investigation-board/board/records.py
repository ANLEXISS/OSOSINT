"""Case, entity, board and relationship operations within SQLite transactions."""
import json
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from . import database as db
from .schemas import BoardState, CaseContent, EntityContent, RelationContent


def json_data(model):
    return json.loads(model.json())


def validated_changes(model, current, changes):
    allowed = set(model.__fields__)
    if not set(changes).issubset(allowed):
        raise HTTPException(422, 'Champ de modification inconnu')
    merged = {field: current[field] for field in allowed if field in current}
    merged.update(changes)
    try:
        return json_data(model(**merged))
    except ValidationError as error:
        raise HTTPException(422, error.errors())


def document_in_case(connection, document_id, case_id):
    document = connection.execute('SELECT * FROM documents WHERE id=?', (str(document_id),)).fetchone()
    if not document or document['investigation_id'] != str(case_id) or document['deleted_at']:
        raise HTTPException(422, 'Pièce justificative absente de cette enquête')
    return db.decode(document)


def sources_in_case(connection, sources, case_id):
    for source in sources:
        if source.get('document_id'):
            document_in_case(connection, source['document_id'], case_id)


def create_case(connection, content, author='Analyste'):
    case_id, board_id, now = str(uuid4()), str(uuid4()), db.timestamp()
    connection.execute('''INSERT INTO investigations (id,title,description,category,tags,archived,created_at,updated_at)
        VALUES (?,?,?,?,?,?,?,?)''',
        (case_id, content['title'], content.get('description', ''), content.get('category', ''),
         json.dumps(content.get('tags', []), ensure_ascii=False), bool(content.get('archived', False)), now, now))
    connection.execute('INSERT INTO boards (id,investigation_id,title,created_at,updated_at) VALUES (?,?,?,?,?)',
                       (board_id, case_id, 'Vue d’ensemble', now, now))
    db.record_activity(connection, case_id, 'case.created', case_id, detail={'title': content['title']}, author=author)
    result = db.require_case(connection, case_id)
    result['board_id'] = board_id
    return result


def update_case(connection, case_id, payload, author):
    current = db.require_case(connection, case_id)
    db.check_version(current, payload.expected_version)
    content = validated_changes(CaseContent, current, payload.changes)
    connection.execute('''UPDATE investigations SET title=?,description=?,category=?,tags=?,archived=?,version=version+1,updated_at=? WHERE id=?''',
                       (content['title'], content['description'], content['category'], json.dumps(content['tags'], ensure_ascii=False),
                        content['archived'], db.timestamp(), str(case_id)))
    db.record_activity(connection, case_id, 'case.updated', case_id, detail={'fields': list(payload.changes)}, author=author)
    return db.require_case(connection, case_id)


def create_entity(connection, case_id, content, author='Analyste', entity_id=None):
    db.require_case(connection, case_id)
    sources_in_case(connection, content.get('provenance', []), case_id)
    entity_id, now = entity_id or str(uuid4()), db.timestamp()
    fields = list(EntityContent.__fields__)
    values = [json.dumps(content[field], ensure_ascii=False) if field in db.JSON_COLUMNS else content[field] for field in fields]
    columns = ','.join(fields)
    placeholders = ','.join('?' for field in fields)
    connection.execute('INSERT INTO entities (id,investigation_id,' + columns + ',created_at,updated_at) VALUES (?,?,' + placeholders + ',?,?)',
                       [entity_id, str(case_id), *values, now, now])
    db.update_search(connection, entity_id)
    db.record_activity(connection, case_id, 'entity.created', entity_id, entity_id, {'title': content['title']}, author)
    return db.full_entity(connection, entity_id)


def update_entity(connection, entity_id, payload, author):
    current = db.require_entity(connection, entity_id)
    db.check_version(current, payload.expected_version)
    content = validated_changes(EntityContent, current, payload.changes)
    sources_in_case(connection, content['provenance'], current['investigation_id'])
    fields = list(EntityContent.__fields__)
    assignments = ','.join(field + '=?' for field in fields)
    values = [json.dumps(content[field], ensure_ascii=False) if field in db.JSON_COLUMNS else content[field] for field in fields]
    connection.execute('UPDATE entities SET ' + assignments + ',version=version+1,updated_at=? WHERE id=?',
                       [*values, db.timestamp(), str(entity_id)])
    db.update_search(connection, entity_id)
    db.record_activity(connection, current['investigation_id'], 'entity.updated', entity_id, entity_id,
                       {'fields': list(payload.changes)}, author)
    return db.full_entity(connection, entity_id)


def trash_entity(connection, entity_id, payload, author):
    current = db.require_entity(connection, entity_id)
    db.check_version(current, payload.expected_version)
    connection.execute('UPDATE entities SET deleted_at=?,updated_at=?,version=version+1 WHERE id=?',
                       (db.timestamp(), db.timestamp(), str(entity_id)))
    db.update_search(connection, entity_id)
    db.record_activity(connection, current['investigation_id'], 'entity.deleted', entity_id, entity_id, {'title': current['title']}, author)
    return db.full_entity(connection, entity_id, include_deleted=True)


def restore_entity(connection, entity_id, payload, author):
    current = db.require_entity(connection, entity_id, include_deleted=True)
    db.check_version(current, payload.expected_version)
    connection.execute('UPDATE entities SET deleted_at=NULL,updated_at=?,version=version+1 WHERE id=?', (db.timestamp(), str(entity_id)))
    db.update_search(connection, entity_id)
    db.record_activity(connection, current['investigation_id'], 'entity.restored', entity_id, entity_id, author=author)
    return db.full_entity(connection, entity_id)


def require_board(connection, board_id, include_deleted=False):
    board = connection.execute('SELECT * FROM boards WHERE id=?', (str(board_id),)).fetchone()
    if not board or (board['deleted_at'] and not include_deleted):
        raise HTTPException(404, 'Tableau introuvable')
    db.require_case(connection, board['investigation_id'])
    return db.decode(board)


def update_board(connection, board_id, payload, author):
    current = require_board(connection, board_id)
    db.check_version(current, payload.expected_version)
    state = json_data(payload.state)
    ids = [item['entity_id'] for item in state['placements']]
    for entity_id in ids:
        entity = connection.execute('SELECT investigation_id FROM entities WHERE id=?', (entity_id,)).fetchone()
        if not entity or entity['investigation_id'] != current['investigation_id']:
            raise HTTPException(422, 'Fiche absente de cette enquête')
    title = payload.title or current['title']
    connection.execute('UPDATE boards SET title=?,state=?,version=version+1,updated_at=? WHERE id=?',
                       (title, json.dumps(state, ensure_ascii=False), db.timestamp(), str(board_id)))
    # A board save records placement metadata, without duplicating entity contents.
    db.record_activity(connection, current['investigation_id'], 'board.updated', board_id,
                       detail={'title': title, 'placements': len(ids)}, author=author)
    return require_board(connection, board_id)


def relation_in_case(connection, content, case_id):
    for field in ('source_id', 'target_id'):
        entity = db.require_entity(connection, content[field])
        if entity['investigation_id'] != str(case_id):
            raise HTTPException(422, 'Une relation doit rester dans la même enquête')
    sources_in_case(connection, content['sources'], case_id)


def create_relation(connection, case_id, content, author):
    db.require_case(connection, case_id)
    relation_in_case(connection, content, case_id)
    relation_id, now = str(uuid4()), db.timestamp()
    fields = list(RelationContent.__fields__)
    values = [json.dumps(content[field], ensure_ascii=False) if field in db.JSON_COLUMNS else content[field] for field in fields]
    connection.execute('INSERT INTO relations (id,investigation_id,' + ','.join(fields) + ',created_at,updated_at) VALUES (?,?,' + ','.join('?' for field in fields) + ',?,?)',
                       [relation_id, str(case_id), *values, now, now])
    db.record_activity(connection, case_id, 'relation.created', relation_id, content['source_id'], {'target_id': content['target_id'], 'type': content['type']}, author)
    return db.decode(connection.execute('SELECT * FROM relations WHERE id=?', (relation_id,)).fetchone())


def require_relation(connection, relation_id):
    row = connection.execute('SELECT * FROM relations WHERE id=? AND deleted_at IS NULL', (str(relation_id),)).fetchone()
    if not row:
        raise HTTPException(404, 'Relation introuvable')
    db.require_case(connection, row['investigation_id'])
    return db.decode(row)


def update_relation(connection, relation_id, payload, author):
    current = require_relation(connection, relation_id)
    db.check_version(current, payload.expected_version)
    content = validated_changes(RelationContent, current, payload.changes)
    relation_in_case(connection, content, current['investigation_id'])
    fields = list(RelationContent.__fields__)
    values = [json.dumps(content[field], ensure_ascii=False) if field in db.JSON_COLUMNS else content[field] for field in fields]
    connection.execute('UPDATE relations SET ' + ','.join(field + '=?' for field in fields) + ',version=version+1,updated_at=? WHERE id=?',
                       [*values, db.timestamp(), str(relation_id)])
    db.record_activity(connection, current['investigation_id'], 'relation.updated', relation_id, current['source_id'], {'fields': list(payload.changes)}, author)
    return require_relation(connection, relation_id)


def create_comment(connection, entity_id, content, author):
    entity = db.require_entity(connection, entity_id)
    case_id = entity['investigation_id']
    if content.get('document_id'):
        document = document_in_case(connection, content['document_id'], case_id)
        if document['entity_id'] != str(entity_id):
            raise HTTPException(422, 'Le document doit être associé à cette fiche')
    for mention in content['mentions']:
        target = db.require_entity(connection, mention)
        if target['investigation_id'] != case_id:
            raise HTTPException(422, 'Mention extérieure à cette enquête')
    comment_id = str(uuid4())
    connection.execute('INSERT INTO comments (id,investigation_id,entity_id,document_id,author,kind,body,mentions,created_at) VALUES (?,?,?,?,?,?,?,?,?)',
                       (comment_id, case_id, str(entity_id), content.get('document_id'), author, content['kind'], content['body'],
                        json.dumps(content['mentions']), db.timestamp()))
    db.update_search(connection, entity_id)
    db.record_activity(connection, case_id, 'comment.created', comment_id, entity_id, {'kind': content['kind'], 'document_id': content.get('document_id')}, author)
    return db.decode(connection.execute('SELECT * FROM comments WHERE id=?', (comment_id,)).fetchone())
