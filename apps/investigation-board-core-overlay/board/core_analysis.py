"""Run Core comparisons on a transient snapshot of an unlocked Board dossier."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from osint_core.analysis import analyze
from osint_core.db import create_case
from osint_core.exchange import fingerprint
from osint_core.normalize import identifier
import osint_core

from . import database as db, records
from .core_adapter import log
from .schemas import CommentCreate

IDENTIFIER_SCHEMES = {
    'email': 'email', 'e-mail': 'email', 'courriel': 'email',
    'domaine': 'domain', 'domain': 'domain',
    'registration_number': 'registration_number', 'siren': 'siren', 'siret': 'siret',
}


def snapshot_analysis(connection, case_id):
    """No on-disk Core copy of the encrypted dossier is created."""
    entities = [db.decode(row) for row in connection.execute(
        'SELECT * FROM entities WHERE investigation_id=? AND deleted_at IS NULL ORDER BY id', (str(case_id),))]
    relations = [db.decode(row) for row in connection.execute(
        """SELECT r.* FROM relations r JOIN entities s ON s.id=r.source_id JOIN entities t ON t.id=r.target_id
           WHERE r.investigation_id=? AND r.deleted_at IS NULL AND s.deleted_at IS NULL AND t.deleted_at IS NULL
           ORDER BY r.id""", (str(case_id),))]
    with closing(sqlite3.connect(':memory:')) as core:
        core.row_factory = sqlite3.Row
        core.executescript(Path(osint_core.__file__).with_name('schema.sql').read_text())
        core_case = create_case(core, 'Instantané local')
        endpoints = {}
        source_keys = {}
        source_details = {}

        def source_for(source, parent):
            # Use the actual embedded source record and any linked document.
            document = None
            if source.get('document_id'):
                document = records.document_in_case(connection, source['document_id'], case_id)
            key = source.get('external_id') or source.get('document_id') or source['id']
            key = str(key)
            details = {**source, 'document': document, 'board_origin': parent}
            source_details[key] = details
            if key not in source_keys:
                cursor = core.execute(
                    """INSERT INTO sources(case_id,source_key,source_type,title,uri,collected_at,sha256,metadata_json)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (core_case, key, source['source_type'], source['label'] or key, source.get('url'),
                     source.get('observed_at') or '', document.get('sha256') if document else None,
                     json.dumps({'board_origin': parent, 'date_missing': not source.get('observed_at')})))
                source_keys[key] = cursor.lastrowid
            return source_keys[key]

        for entity in entities:
            is_event = entity['type'] == 'event'
            table, key_field, type_field = ('events', 'event_key', 'event_type') if is_event else ('entities', 'entity_key', 'entity_type')
            cursor = core.execute(
                f"INSERT INTO {table}(case_id,{key_field},{type_field},label,attributes_json,created_at) VALUES(?,?,?,?,?,?)",
                (core_case, entity['id'], entity['type'], entity['title'], json.dumps(entity), entity['created_at']))
            endpoints[entity['id']] = ('event' if is_event else 'entity', cursor.lastrowid)
            if is_event:
                continue
            for prop in entity['properties']:
                scheme = IDENTIFIER_SCHEMES.get(prop['label'].strip().casefold())
                if not scheme or not prop['value'].strip():
                    continue
                for source in entity['provenance']:
                    core.execute(
                        """INSERT OR IGNORE INTO identifiers(entity_id,scheme,value,normalized_value,source_id,locator)
                           VALUES(?,?,?,?,?,?)""",
                        (cursor.lastrowid, scheme, prop['value'], identifier(scheme, prop['value']),
                         source_for(source, entity['id']), prop['id']))
        for relation in relations:
            if relation['status'] == 'hypothesis':
                continue
            subject_kind, subject_id = endpoints[relation['source_id']]
            object_kind, object_id = endpoints[relation['target_id']]
            predicate = relation['type'].strip()
            negative = predicate.upper().startswith('NON ')
            if negative:
                predicate = predicate[4:].strip()
            for index, source in enumerate(relation['sources']):
                core.execute(
                    """INSERT INTO assertions(case_id,assertion_key,layer,subject_kind,subject_id,predicate,
                       object_kind,object_id,polarity,source_id,source_locator,review_status,valid_from,valid_to,created_at)
                       VALUES(?,?,'evidence',?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (core_case, relation['id'] + ':' + str(index), subject_kind, subject_id, predicate.casefold(),
                     object_kind, object_id, -1 if negative else 1, source_for(source, relation['id']),
                     relation['id'], 'accepted' if relation['status'] == 'verified' else 'unreviewed',
                     relation['valid_from'], relation['valid_to'], relation['created_at']))
        result = analyze(core, core_case)
    return result, source_details


def run(connection, case_id, entity_id, action, author, *, url=None):
    db.require_case(connection, case_id)
    entity = db.require_entity(connection, entity_id)
    if entity['investigation_id'] != str(case_id):
        from fastapi import HTTPException
        raise HTTPException(422, 'Fiche absente de cette enquête')
    findings = []
    if action == 'search':
        import re
        words = re.findall(r'\w+', entity['title'])[:20]
        if words:
            expression = ' AND '.join('"' + word + '"*' for word in words)
            for row in connection.execute(
                """SELECT entity_id,title,snippet(entity_search,3,'','','…',24) AS snippet
                   FROM entity_search WHERE entity_search MATCH ? AND investigation_id=? AND entity_id!=?
                   ORDER BY rank LIMIT 50""", (expression, str(case_id), str(entity_id))):
                findings.append(('search', dict(row)))
    elif action == 'analyze':
        result, sources = snapshot_analysis(connection, case_id)
        related = {row['id'] for row in connection.execute(
            """SELECT id FROM relations WHERE investigation_id=? AND (source_id=? OR target_id=?)
               AND deleted_at IS NULL""", (str(case_id), str(entity_id), str(entity_id)))}
        for kind, key in (('identity', 'identity_candidates'), ('corroboration', 'corroboration_candidates'),
                          ('contradiction', 'contradiction_candidates')):
            for item in result[key]:
                if kind == 'identity':
                    selected = str(entity_id) in item['entities']
                else:
                    selected = any(key.rsplit(':', 1)[0] in related for key in item['assertions'])
                if selected:
                    findings.append((kind, {**item, 'provenance': [sources[key] for key in item.get('sources', [])]}))
    else:
        from .core_collection import enqueue
        return enqueue(connection, case_id, entity_id, url)
    created = 0
    for kind, item in findings:
        now = db.timestamp()
        cursor = connection.execute(
            """INSERT INTO core_findings(id,investigation_id,entity_id,kind,fingerprint,payload,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(investigation_id,entity_id,kind,fingerprint) DO NOTHING""",
            (str(uuid4()), str(case_id), str(entity_id), kind, fingerprint(item), json.dumps(item, ensure_ascii=False), now, now))
        created += cursor.rowcount
    log(connection, str(case_id), 'local.' + action, {'entity_id': str(entity_id), 'created': created, 'matches': len(findings)})
    return {'created': created, 'matches': len(findings), 'blocked': False}


def decide_finding(connection, case_id, finding_id, status, version, note, author):
    from fastapi import HTTPException
    db.require_case(connection, case_id)
    item = connection.execute('SELECT * FROM core_findings WHERE id=? AND investigation_id=?',
                              (str(finding_id), str(case_id))).fetchone()
    if not item:
        raise HTTPException(404, 'Résultat introuvable dans cette enquête')
    db.check_version(item, version)
    if status == 'accepted' and item['status'] != 'accepted':
        content = records.json_data(CommentCreate(
            body='Résultat Core (' + item['kind'] + ')\n' + item['payload'] + '\nRevue : ' + note,
            kind='observation'))
        records.create_comment(connection, item['entity_id'], content, author)
    connection.execute('UPDATE core_findings SET status=?,note=?,version=version+1,updated_at=? WHERE id=?',
                       (status, note, db.timestamp(), str(finding_id)))
    log(connection, str(case_id), 'finding.' + status, {'id': str(finding_id), 'author': author, 'note': note})
    return {'id': str(finding_id), 'status': status, 'version': version + 1}
