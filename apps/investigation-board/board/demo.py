"""Create an explicitly fictitious, self-contained dossier once per installation."""
import json
import hashlib
import os
from .config import settings
from uuid import uuid4
from . import database as db, records, vault
from .schemas import EntityContent, RelationContent, CommentCreate

TITLE = 'Démonstration · Le dossier Aster'


def sample_pdf():
    text = b'BT /F1 21 Tf 55 750 Td (DOSSIER ASTER - DEMONSTRATION) Tj 0 -40 Td /F1 12 Tf (Donnees entierement fictives. Aucune collecte reelle.) Tj 0 -30 Td (Observation: relation Camille - ASTER a recouper.) Tj ET'
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>', b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>', b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>', b'<< /Length ' + str(len(text)).encode() + b' >>\nstream\n' + text + b'\nendstream']
    data = b'%PDF-1.4\n';offsets = [0]
    for index, content in enumerate(objects,1):
        offsets.append(len(data));data += str(index).encode()+b' 0 obj\n'+content+b'\nendobj\n'
    start = len(data)
    data += b'xref\n0 6\n0000000000 65535 f \n'+b''.join(('%010d 00000 n \n' % offset).encode() for offset in offsets[1:])
    return data+b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n'+str(start).encode()+b'\n%%EOF\n'


def seed():
    os.umask(0o077)
    db.migrate()
    with db.transaction() as connection:
        existing = connection.execute('SELECT id FROM investigations WHERE title=?', (TITLE,)).fetchone()
        if existing:
            return existing['id']
        case = records.create_case(connection, {'title': TITLE, 'description': 'Données entièrement fictives pour découvrir les fiches, les sources et les vues partagées. Aucun résultat de collecte réelle.', 'category': 'Démonstration', 'tags': ['Fictif', 'Prise en main']}, 'Démonstration')
        definitions = [
            ('organization', 'ASTER Technologies', 'Organisation fictive mentionnée dans le dossier de démonstration.', [('Raison sociale', 'ASTER Technologies'), ('Secteur', 'Recherche fictive')]),
            ('person', 'Camille Exemple', 'Personnage fictif. Son rôle reste à recouper avec les pièces du dossier.', [('Activité', 'Responsable de projet fictif')]),
            ('identity', '@aster_demo', 'Identité numérique inventée pour illustrer les liens entre fiches.', [('Plateforme', 'Plateforme de démonstration')]),
            ('infrastructure', 'aster.example.org', 'Domaine réservé aux exemples. Aucune résolution ni collecte.', [('Domaine', 'aster.example.org')]),
            ('place', 'Bureau des archives', 'Lieu inventé associé à la réunion de démonstration.', [('Adresse', '12, allée Fictive')]),
            ('event', 'Réunion de lancement', 'Événement fictif rapporté dans une note interne.', [('Date', '2026-10-15')]),
            ('document', 'Note de synthèse A-01', 'Document de démonstration à confronter aux autres observations.', [('Référence', 'DEMO-A-01')]),
            ('note', 'Pistes à recouper', 'Conserver les hypothèses, vérifier les sources et consigner les conclusions.', []),
        ]
        entities = []
        for index, (kind, title, summary, properties) in enumerate(definitions):
            model = EntityContent(type=kind, title=title, summary=summary, description='Cette fiche appartient à un scénario entièrement fictif.', tags=['Démonstration'], properties=[{'label': label, 'value': value} for label, value in properties], checklists=[{'title': 'Vérifications', 'items': [{'text': 'Identifier la source primaire', 'done': index == 0}, {'text': 'Recouper l’information'}, {'text': 'Rédiger la conclusion'}]}] if index < 2 else [], provenance=[{'label': 'Scénario fictif local', 'source_type': 'demo', 'confidence': 30}])
            entities.append(records.create_entity(connection, case['id'], json.loads(model.json()), 'Démonstration'))
        for source, target, kind, status in [(1, 0, 'Travaille pour', 'reported'), (0, 3, 'Utilise', 'hypothesis'), (2, 0, 'Représente', 'hypothesis'), (5, 4, 'Se déroule à', 'reported'), (6, 5, 'Documente', 'verified'), (1, 5, 'Participe à', 'hypothesis')]:
            model = RelationContent(source_id=entities[source]['id'], target_id=entities[target]['id'], type=kind, status=status, confidence=40, sources=[{'label': 'Scénario fictif de démonstration', 'source_type': 'demo'}])
            records.create_relation(connection, case['id'], json.loads(model.json()), 'Démonstration')
        records.create_comment(connection, entities[0]['id'], json.loads(CommentCreate(body='Exemple d’observation. Le lien entre Camille et ASTER reste à vérifier.', kind='observation', mentions=[entities[1]['id']]).json()), 'Démonstration')
        positions = [(110,110),(500,110),(110,390),(890,110),(890,390),(500,390),(500,670),(110,670)]
        state = {'placements': [{'entity_id': entity['id'], 'x': x, 'y': y, 'group_id': None} for entity, (x,y) in zip(entities, positions)], 'groups': [], 'viewport': {'x': 0, 'y': 0, 'zoom': .65}}
        connection.execute('UPDATE boards SET state=? WHERE id=?', (json.dumps(state),case['board_id']))
        second = str(uuid4())
        state['placements'] = [{'entity_id': entities[index]['id'], 'x': 120 + position * 340, 'y': 180, 'group_id': None} for position,index in enumerate([1,5,6])]
        connection.execute('INSERT INTO boards (id,investigation_id,title,state,created_at,updated_at) VALUES (?,?,?,?,?,?)', (second,case['id'],'Chronologie',json.dumps(state),db.timestamp(),db.timestamp()))
        from .documents import metadata_for
        examples = [('synthese-fictive.pdf', sample_pdf(), entities[6]['id']), ('observations-fictives.csv', b'entite,observation,statut\nASTER,Organisation fictive,a verifier\nCamille,Personnage fictif,a recouper\n', entities[0]['id'])]
        for filename, content, entity_id in examples:
            identifier = str(uuid4())
            folder = settings.documents / case['id'] / identifier
            folder.mkdir(mode=0o700, parents=True)
            original = folder / 'original'
            plain = vault.temporary_path()
            try:
                plain.write_bytes(content)
                media_type, metadata = metadata_for(plain, filename, 'application/octet-stream')
                vault.write_encrypted(plain, original, 'document')
            finally:
                plain.unlink(missing_ok=True)
            connection.execute('INSERT INTO documents (id,investigation_id,entity_id,kind,filename,media_type,size,sha256,caption,metadata,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)', (identifier,case['id'],entity_id,'file',filename,media_type,len(content),hashlib.sha256(content).hexdigest(),'Pièce entièrement fictive de démonstration',json.dumps(metadata),db.timestamp()))
            db.update_search(connection,entity_id)
            db.record_activity(connection,case['id'],'document.uploaded',identifier,entity_id,{'filename':filename},'Démonstration')
        return case['id']


if __name__ == '__main__':
    import getpass
    vault.unlock(getpass.getpass('Mot de passe du coffre : '), settings.authentication())
    print(seed())
