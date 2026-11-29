"""Preserve Core synchronization state when cloning a portable Board dossier."""
import json
from uuid import UUID, uuid4

from osint_core.exchange import fingerprint, validate_exchange
from .core_adapter import suggestion_records

TABLE_COLUMNS = {
    'core_batches': ('investigation_id', 'producer', 'core_case_id', 'revision', 'payload', 'received_at'),
    'core_suggestions': ('id', 'investigation_id', 'producer', 'core_case_id', 'origin_id', 'kind', 'revision',
                         'payload', 'status', 'board_id', 'version', 'note', 'created_at', 'updated_at'),
    'core_mappings': ('investigation_id', 'producer', 'core_case_id', 'origin_id', 'kind', 'board_id', 'revision'),
    'core_findings': ('id', 'investigation_id', 'entity_id', 'kind', 'fingerprint', 'payload', 'status',
                      'version', 'note', 'created_at', 'updated_at'),
    'core_sync_log': ('id', 'investigation_id', 'action', 'detail', 'created_at'),
    'core_jobs': ('id', 'investigation_id', 'entity_id', 'url', 'status', 'attempt', 'lease_token',
                  'lease_until', 'error', 'revision', 'created_at', 'updated_at'),
}


def require_uuid(value):
    if not isinstance(value, str):
        raise ValueError('Identifiant de synchronisation invalide')
    UUID(value)


def snapshot(connection, case_id):
    return {table: [dict(row) for row in connection.execute(
        'SELECT * FROM ' + table + ' WHERE investigation_id=? ORDER BY rowid', (str(case_id),))]
        for table in TABLE_COLUMNS}


def validate(state, case_id, entities, relations, comments):
    if state is None:
        return
    if isinstance(state, dict):
        state.setdefault('core_jobs', [])
    if not isinstance(state, dict) or set(state) != set(TABLE_COLUMNS):
        raise ValueError('Tables de synchronisation absentes ou inconnues')
    board_ids = entities | relations | comments
    seen = set()
    for table, columns in TABLE_COLUMNS.items():
        rows = state[table]
        if not isinstance(rows, list) or len(rows) > 100000:
            raise ValueError('Liste de synchronisation trop longue')
        for row in rows:
            if not isinstance(row, dict) or set(row) != set(columns) or row['investigation_id'] != case_id:
                raise ValueError('Ligne de synchronisation incohérente')
            for key, value in row.items():
                if key in ('id', 'version', 'attempt') and isinstance(value, int) and not isinstance(value, bool):
                    if value < (0 if key == 'attempt' else 1):
                        raise ValueError('Version de synchronisation invalide')
                elif key in ('board_id', 'lease_token', 'lease_until', 'revision') and value is None:
                    continue
                elif key == 'lease_until' and type(value) in (int, float):
                    continue
                elif not isinstance(value, str):
                    raise ValueError('Valeur de synchronisation invalide')
            for key in ('producer', 'core_case_id', 'origin_id'):
                if key in row:
                    require_uuid(row[key])
            if table in ('core_suggestions', 'core_findings'):
                require_uuid(row['id'])
                if row['id'] in seen or row['id'] in board_ids:
                    raise ValueError('Identifiant de suggestion dupliqué')
                seen.add(row['id'])
                if type(row['version']) is not int or row['status'] not in ('pending', 'accepted', 'rejected', 'revised'):
                    raise ValueError('Décision de synchronisation invalide')
            if row.get('board_id') and row['board_id'] not in board_ids:
                raise ValueError('Cible Board absente de l’archive')
            if table == 'core_findings':
                if row['entity_id'] not in entities or row['kind'] not in ('identity', 'corroboration', 'contradiction', 'search'):
                    raise ValueError('Résultat ciblé extérieur au dossier')
                if fingerprint(json.loads(row['payload'])) != row['fingerprint']:
                    raise ValueError('Empreinte de résultat incohérente')
            if table == 'core_jobs':
                require_uuid(row['id'])
                if row['entity_id'] not in entities or row['status'] not in ('pending', 'running', 'completed', 'failed', 'cancelled'):
                    raise ValueError('Tâche de collecte incohérente')
            if table == 'core_sync_log':
                if type(row['id']) is not int:
                    raise ValueError('Identifiant de journal invalide')
                json.loads(row['detail'])

    batches = {}
    for row in state['core_batches']:
        payload = json.loads(row['payload'])
        validate_exchange(payload)
        if (payload['producer'], payload['case']['id'], payload['revision']) != (
                row['producer'], row['core_case_id'], row['revision']):
            raise ValueError('Identité de lot incohérente')
        key = row['producer'], row['core_case_id'], row['revision']
        if key in batches:
            raise ValueError('Lot dupliqué')
        batches[key] = payload
    for row in state['core_suggestions']:
        if row['kind'] not in ('node', 'assertion'):
            raise ValueError('Type de suggestion inconnu')
        batch = batches.get((row['producer'], row['core_case_id'], row['revision']))
        if batch is None:
            raise ValueError('Lot parent de suggestion absent')
        source_nodes = [{**source, 'kind': 'evidence', 'type': 'document', 'label': source['title']}
                        for source in batch['sources']]
        items = batch['assertions'] if row['kind'] == 'assertion' else batch['nodes'] + source_nodes
        expected = next((item for kind, item in suggestion_records(batch)
                         if kind == row['kind'] and item['id'] == row['origin_id']), None)
        original = next((item for item in items if item['id'] == row['origin_id']), None)
        if expected is None or json.loads(row['payload']) not in (expected, original):
            raise ValueError('Suggestion différente de son lot parent')
    for row in state['core_mappings']:
        if row['kind'] not in ('node', 'assertion'):
            raise ValueError('Type de correspondance inconnu')
        if row['kind'] == 'node' and row['board_id'] not in entities:
            raise ValueError('Fiche liée absente de l’archive')
        if not any(item['producer'] == row['producer'] and item['core_case_id'] == row['core_case_id']
                   and item['origin_id'] == row['origin_id'] and item['revision'] == row['revision']
                   for item in state['core_suggestions']):
            raise ValueError('Origine de correspondance absente')


def remap_references(value, mappings):
    """Map UUID references in analytical payloads while keeping their text intact."""
    if isinstance(value, dict):
        return {mappings.get(key, key): remap_references(item, mappings) for key, item in value.items()}
    if isinstance(value, list):
        return [remap_references(item, mappings) for item in value]
    if isinstance(value, str):
        return mappings.get(value, value)
    return value


def restore(connection, state, case_id, mappings):
    if state is None:
        return dict(mappings)
    identifiers = dict(mappings)
    for table in ('core_suggestions', 'core_findings', 'core_jobs'):
        identifiers.update({row['id']: str(uuid4()) for row in state[table]})
    for table, columns in TABLE_COLUMNS.items():
        for original in state[table]:
            row = dict(original, investigation_id=case_id)
            if table == 'core_sync_log':
                del row['id']
                row['detail'] = json.dumps(remap_references(json.loads(row['detail']), identifiers), ensure_ascii=False)
            elif table == 'core_jobs':
                row['id'] = identifiers[row['id']]
                row['entity_id'] = identifiers[row['entity_id']]
                row['lease_token'] = None
                row['lease_until'] = None
                if row['status'] in ('pending', 'running'):
                    row['status'] = 'cancelled'
                    row['error'] = 'Collecte à relancer explicitement après restauration'
            elif table == 'core_findings':
                row['id'] = identifiers[row['id']]
                row['entity_id'] = identifiers[row['entity_id']]
                payload = remap_references(json.loads(row['payload']), identifiers)
                row['payload'] = json.dumps(payload, ensure_ascii=False)
                row['fingerprint'] = fingerprint(payload)
            elif table == 'core_suggestions':
                row['id'] = identifiers[row['id']]
            if row.get('board_id'):
                row['board_id'] = identifiers[row['board_id']]
            selected = [column for column in columns if column in row]
            connection.execute('INSERT INTO ' + table + '(' + ','.join(selected) + ') VALUES(' +
                               ','.join('?' for _ in selected) + ')', [row[column] for column in selected])
    return identifiers
