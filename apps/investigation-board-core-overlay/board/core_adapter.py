"""Stage Core exchanges inside the Board vault; apply explicit decisions only."""
import base64
import json
from uuid import uuid4

from fastapi import HTTPException
from osint_core.exchange import validate_exchange

from . import database as db, records
from .schemas import CommentCreate, EntityContent, RelationContent


def scope(item):
    return (item['investigation_id'], item['producer'], item['core_case_id'])


def log(connection, case_id, action, detail):
    connection.execute('INSERT INTO core_sync_log(investigation_id,action,detail,created_at) VALUES(?,?,?,?)',
                       (case_id, action, json.dumps(detail, ensure_ascii=False), db.timestamp()))


def suggestion_records(payload):
    """Keep normalized identifiers and inference metadata with their proposal."""
    sources = {source['id']: source for source in payload['sources']}
    nodes = []
    for node in payload['nodes']:
        if node['kind'] == 'literal':
            continue
        item = dict(node)
        identifiers = [identifier for identifier in payload.get('identifiers', []) if identifier['entity_id'] == node['id']]
        if identifiers:
            item['_identifiers'] = identifiers
            item['_identifier_sources'] = [
                {key: value for key, value in sources[source_id].items() if key != 'document'}
                for source_id in sorted({identifier['source_id'] for identifier in identifiers})
            ]
        nodes.append(('node', item))
    nodes.extend(('node', {**source, 'kind': 'evidence', 'type': 'document', 'label': source['title']})
                 for source in payload['sources'])
    assertions = []
    for assertion in payload['assertions']:
        item = dict(assertion)
        inference = item.get('inference')
        if inference:
            run = next((run for run in payload.get('inference_runs', []) if run['run_key'] == inference['key']), None)
            if run:
                item['_inference_run'] = run
        assertions.append(('assertion', item))
    return nodes + assertions


def stage(connection, case_id, payload, author):
    db.require_case(connection, case_id)
    validate_exchange(payload)
    case_id = str(case_id)
    identity = (case_id, payload['producer'], payload['case']['id'])
    previous = connection.execute('''SELECT 1 FROM core_batches
        WHERE investigation_id=? AND producer=? AND core_case_id=? AND revision=?''',
                                  (*identity, payload['revision'])).fetchone()
    if previous:
        return {'created': 0, 'replayed': True}
    connection.execute('INSERT INTO core_batches VALUES(?,?,?,?,?,?)',
                       (*identity, payload['revision'], json.dumps(payload, ensure_ascii=False), db.timestamp()))
    created = 0
    for kind, item in suggestion_records(payload):
        # Keep historical decisions if a new batch contains an unchanged item.
        serialized = json.dumps(item, sort_keys=True, ensure_ascii=False)
        known = connection.execute('''SELECT payload FROM core_suggestions
            WHERE investigation_id=? AND producer=? AND core_case_id=? AND origin_id=?
            ORDER BY created_at DESC, rowid DESC LIMIT 1''', (*identity, item['id'])).fetchone()
        if known and known['payload'] == serialized:
            continue
        now = db.timestamp()
        connection.execute('''INSERT INTO core_suggestions
            (id,investigation_id,producer,core_case_id,origin_id,kind,revision,payload,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?)''',
            (str(uuid4()), *identity, item['id'], kind, payload['revision'], serialized, now, now))
        created += 1
    log(connection, case_id, 'exchange.staged', {'revision': payload['revision'], 'created': created})
    db.record_activity(connection, case_id, 'core.staged', detail={'created': created}, author=author)
    return {'created': created, 'replayed': False}


def mapping(connection, suggestion, origin):
    return connection.execute('''SELECT * FROM core_mappings
        WHERE investigation_id=? AND producer=? AND core_case_id=? AND origin_id=?''',
        (*scope(suggestion), origin)).fetchone()


def node_content(item):
    supported = {'person', 'organization', 'place', 'identity', 'infrastructure', 'document', 'event', 'note'}
    kind = 'event' if item['kind'] == 'event' else item['type']
    kind = {'account': 'identity', 'object': 'note', 'contract': 'document'}.get(kind, kind)
    dates = []
    for field, label in (('starts_at', 'Début rapporté'), ('ends_at', 'Fin rapportée')):
        if item.get(field):
            dates.append({'label': label, 'value': item[field]})
    return records.json_data(EntityContent(
        type=kind if kind in supported else 'note', title=item['label'], dates=dates,
        properties=[{'id': identifier['id'], 'label': identifier['scheme'], 'value': identifier['value']}
                    for identifier in item.get('_identifiers', [])],
        provenance=[{'id': source['id'], 'label': source['title'], 'source_type': source['source_type'],
                     'external_id': source['id'], 'observed_at': source['collected_at'],
                     'url': source.get('uri') if (source.get('uri') or '').startswith(('https://', 'http://')) else None}
                    for source in item.get('_identifier_sources', [])],
        status='À vérifier', description=json.dumps({
            'attributes': item.get('attributes', {}), 'identifiers': item.get('_identifiers', []),
        }, ensure_ascii=False),
    ))


def accept(connection, suggestion, author):
    item = json.loads(suggestion['payload'])
    existing = mapping(connection, suggestion, item['id'])
    if existing:
        if existing['kind'] == 'node':
            target = existing['board_id']
        else:
            relation = connection.execute('SELECT source_id FROM relations WHERE id=? AND investigation_id=?',
                                          (existing['board_id'], suggestion['investigation_id'])).fetchone()
            comment = connection.execute('SELECT entity_id FROM comments WHERE id=? AND investigation_id=?',
                                         (existing['board_id'], suggestion['investigation_id'])).fetchone()
            target = relation['source_id'] if relation else comment['entity_id'] if comment else None
        if not target:
            raise HTTPException(409, 'Élément lié indisponible. Examiner le conflit dans le journal.')
        records.create_comment(connection, target, records.json_data(CommentCreate(
            body='Révision Core acceptée comme annotation complémentaire.\n' + json.dumps(item, ensure_ascii=False),
            kind='hypothesis' if item.get('layer') == 'hypothesis' else 'observation')), author)
        connection.execute('''UPDATE core_mappings SET revision=? WHERE investigation_id=? AND producer=?
                              AND core_case_id=? AND origin_id=?''',
                           (suggestion['revision'], *scope(suggestion), item['id']))
        return existing['board_id']
    if suggestion['kind'] == 'node':
        if item['kind'] == 'literal':
            raise HTTPException(422, 'Une valeur littérale se consulte dans son assertion.')
        content = node_content(item)
        if item['kind'] == 'evidence':
            content['description'] = json.dumps({key: value for key, value in item.items() if key != 'document'}, ensure_ascii=False)
        result = records.create_entity(connection, suggestion['investigation_id'], content, author)
        if item['kind'] == 'evidence' and item.get('document'):
            document_id = store_source_document(connection, suggestion['investigation_id'], result['id'], item)
            job = connection.execute('''SELECT entity_id FROM core_jobs WHERE investigation_id=? AND revision=?
                                        AND status='completed' ''',
                                     (suggestion['investigation_id'], suggestion['revision'])).fetchone()
            if job:
                records.create_relation(connection, suggestion['investigation_id'], records.json_data(RelationContent(
                    source_id=result['id'], target_id=job['entity_id'], type='Collecté pour', status='reported',
                    description='Pièce collectée à la demande de l’enquêteur depuis cette fiche.',
                    sources=[{'label': item['title'], 'url': item.get('uri'), 'document_id': document_id,
                              'external_id': item['id'], 'observed_at': item['collected_at'],
                              'source_type': item['source_type']}],
                )), author)
    else:
        source = mapping(connection, suggestion, item['subject'])
        target = mapping(connection, suggestion, item['object'])
        batch = json.loads(connection.execute('''SELECT payload FROM core_batches WHERE investigation_id=?
                            AND producer=? AND core_case_id=? AND revision=?''',
                            (*scope(suggestion), suggestion['revision'])).fetchone()['payload'])
        object_node = next(node for node in batch['nodes'] if node['id'] == item['object'])
        if source and object_node['kind'] == 'literal':
            result = records.create_comment(connection, source['board_id'], records.json_data(CommentCreate(
                body=json.dumps(item, ensure_ascii=False) + '\nValeur : ' + json.dumps(object_node.get('value'), ensure_ascii=False),
                kind='hypothesis' if item['layer'] == 'hypothesis' else 'observation')), author)
            connection.execute('INSERT INTO core_mappings VALUES(?,?,?,?,?,?,?)',
                               (*scope(suggestion), item['id'], suggestion['kind'], result['id'], suggestion['revision']))
            return result['id']
        if not source or not target:
            raise HTTPException(409, 'Accepter les fiches des deux extrémités avant la relation.')
        provenance = item.get('provenance')
        sources = []
        if provenance:
            source_mapping = mapping(connection, suggestion, item['source_id'])
            document = connection.execute('SELECT id FROM documents WHERE entity_id=? AND investigation_id=? AND deleted_at IS NULL',
                                          (source_mapping['board_id'], suggestion['investigation_id'])).fetchone() if source_mapping else None
            sources.append({'label': provenance['title'], 'url': provenance.get('uri'),
                            'external_id': item['source_id'], 'source_type': provenance['type'],
                            'observed_at': provenance.get('collected_at'), 'document_id': document['id'] if document else None})
        content = records.json_data(RelationContent(
            source_id=source['board_id'], target_id=target['board_id'],
            type=('NON ' if item['polarity'] < 0 else '') + item['predicate'],
            description=json.dumps(item, ensure_ascii=False),
            status='hypothesis' if item['layer'] == 'hypothesis' else 'reported', sources=sources,
            valid_from=item.get('valid_from'), valid_to=item.get('valid_to'),
        ))
        result = records.create_relation(connection, suggestion['investigation_id'], content, author)
    connection.execute('INSERT INTO core_mappings VALUES(?,?,?,?,?,?,?)',
                       (*scope(suggestion), item['id'], suggestion['kind'], result['id'], suggestion['revision']))
    return result['id']


def store_source_document(connection, case_id, entity_id, item):
    from . import vault
    from .documents import original_path, metadata_for, safe_filename
    original = item['document']
    document_id = str(uuid4())
    plain = vault.temporary_path()
    try:
        plain.write_bytes(base64.b64decode(original['content_base64'], validate=True))
        filename = safe_filename(original['filename'])
        media_type, metadata = metadata_for(plain, filename, 'application/octet-stream')
        destination = original_path(case_id, document_id)
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=False)
        vault.write_encrypted(plain, destination, 'document')
    finally:
        plain.unlink(missing_ok=True)
    connection.execute('''INSERT INTO documents(id,investigation_id,entity_id,kind,filename,media_type,size,
                       sha256,metadata,created_at) VALUES(?,?,?,'file',?,?,?,?,?,?)''',
                       (document_id, case_id, entity_id, filename, media_type,
                        original['size'], item['sha256'], json.dumps(metadata), db.timestamp()))
    db.update_search(connection, entity_id)
    return document_id


def decide(connection, case_id, suggestion_id, status, version, note, author):
    db.require_case(connection, case_id)
    suggestion = connection.execute('SELECT * FROM core_suggestions WHERE id=? AND investigation_id=?',
                                    (str(suggestion_id), str(case_id))).fetchone()
    if not suggestion:
        raise HTTPException(404, 'Suggestion introuvable dans cette enquête')
    db.check_version(suggestion, version)
    if status not in ('accepted', 'rejected', 'revised'):
        raise HTTPException(422, 'Décision inconnue')
    if status == 'revised' and not note.strip():
        raise HTTPException(422, 'Décrire la révision à effectuer')
    board_id = suggestion['board_id']
    if status == 'accepted' and suggestion['status'] != 'accepted':
        board_id = accept(connection, suggestion, author)
    connection.execute('''UPDATE core_suggestions SET status=?,board_id=?,version=version+1,note=?,updated_at=?
                          WHERE id=?''', (status, board_id, note, db.timestamp(), str(suggestion_id)))
    log(connection, str(case_id), 'suggestion.' + status,
        {'id': str(suggestion_id), 'note': note, 'author': author, 'board_id': board_id})
    db.record_activity(connection, case_id, 'core.' + status, target_id=suggestion_id,
                       detail={'board_id': board_id, 'note': note}, author=author)
    return {'id': str(suggestion_id), 'status': status, 'board_id': board_id, 'version': version + 1}
