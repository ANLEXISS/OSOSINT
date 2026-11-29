"""Encrypted collection queue and capability-authenticated Tor worker protocol."""
import json
import secrets
import time
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import constr

from osint_core.exchange import validate_exchange
from osint_core.tor_transport import validate_url

from . import database as db, vault
from .config import settings
from .core_adapter import log, stage
from .schemas import Record

router = APIRouter(prefix='/api/v1/core-worker')


def configuration():
    try:
        config = json.loads(settings.config_file.with_name('core-worker.json').read_text())
    except FileNotFoundError:
        return None
    if config.get('enabled') is not True or not isinstance(config.get('token'), str) or len(config['token']) < 43:
        return None
    return config


def authenticate(request: Request):
    import hmac
    config = configuration()
    provided = request.headers.get('authorization', '')
    if not config or not hmac.compare_digest(provided, 'Bearer ' + config['token']):
        raise HTTPException(401, 'Authentification du collecteur requise')
    if not vault.is_unlocked():
        raise HTTPException(423, 'Coffre verrouillé')
    return 'Collecteur Tor'


def enqueue(connection, case_id, entity_id, url):
    if url:
        try:
            url = validate_url(url)
        except ValueError as error:
            raise HTTPException(422, str(error))
    ready = connection.execute('SELECT * FROM core_worker_status WHERE id=1').fetchone()
    if not configuration() or not ready or time.time() - ready['last_seen'] > 60 or not ready['tor_ready']:
        log(connection, str(case_id), 'collection.blocked', {'entity_id': str(entity_id), 'reason': 'Collecteur Tor indisponible'})
        return {'blocked': True, 'message': 'Collecte bloquée : le collecteur Tor est indisponible.'}
    if not url:
        raise HTTPException(422, 'Saisir une URL HTTP ou HTTPS à collecter via Tor.')
    previous = connection.execute("""SELECT id FROM core_jobs WHERE investigation_id=? AND entity_id=? AND url=?
                                    AND status IN ('pending','running')""", (str(case_id), str(entity_id), url)).fetchone()
    if previous:
        return {'blocked': False, 'queued': True, 'job_id': previous['id'], 'replayed': True}
    identifier, now = str(uuid4()), db.timestamp()
    connection.execute("""INSERT INTO core_jobs(id,investigation_id,entity_id,url,status,created_at,updated_at)
                          VALUES(?,?,?,?,'pending',?,?)""", (identifier, str(case_id), str(entity_id), url, now, now))
    log(connection, str(case_id), 'collection.queued', {'id': identifier, 'entity_id': str(entity_id), 'url': url})
    return {'blocked': False, 'queued': True, 'job_id': identifier, 'message': 'Collecte ajoutée à la file Tor.'}


class Poll(Record):
    tor_ready: bool
    detail: constr(max_length=500) = ''


class Result(Record):
    job_id: UUID
    lease_token: constr(min_length=32, max_length=100)
    error: constr(max_length=2000) = ''
    exchange: dict | None = None


@router.post('/claim')
def claim(payload: Poll, worker=Depends(authenticate)):
    now = time.time()
    with db.transaction() as connection:
        connection.execute("""INSERT INTO core_worker_status VALUES(1,?,?,?)
            ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen,tor_ready=excluded.tor_ready,detail=excluded.detail""",
            (now, int(payload.tor_ready), payload.detail))
        # A dead worker cannot leave requests indefinitely claimed.
        connection.execute("""UPDATE core_jobs SET status='failed',error='Collecteur interrompu : résultat non confirmé',
            lease_token=NULL,lease_until=NULL,updated_at=? WHERE status='running' AND lease_until<?""", (db.timestamp(), now))
        if not payload.tor_ready:
            return {'job': None}
        job = connection.execute("""SELECT j.* FROM core_jobs j JOIN investigations c ON c.id=j.investigation_id
            JOIN entities e ON e.id=j.entity_id WHERE j.status='pending' AND c.deleted_at IS NULL
            AND c.archived=0 AND e.deleted_at IS NULL ORDER BY j.created_at,j.id LIMIT 1""").fetchone()
        if not job:
            return {'job': None}
        token = secrets.token_urlsafe(32)
        connection.execute("""UPDATE core_jobs SET status='running',attempt=attempt+1,lease_token=?,lease_until=?,
            updated_at=? WHERE id=?""", (token, now + 180, db.timestamp(), job['id']))
        return {'job': {'id': job['id'], 'case_id': job['investigation_id'], 'entity_id': job['entity_id'],
                        'url': job['url'], 'lease_token': token}}


@router.post('/result')
def result(payload: Result, worker=Depends(authenticate)):
    import hmac
    with db.transaction() as connection:
        job = connection.execute('SELECT * FROM core_jobs WHERE id=?', (str(payload.job_id),)).fetchone()
        if not job or not job['lease_token'] or not hmac.compare_digest(payload.lease_token, job['lease_token']):
            raise HTTPException(409, 'Résultat extérieur à la tâche attribuée')
        if job['status'] == 'completed':
            if payload.error or not payload.exchange or payload.exchange.get('revision') != job['revision']:
                raise HTTPException(409, 'Résultat déjà confirmé avec un autre contenu')
            return {'completed': True, 'replayed': True}
        if job['status'] == 'failed' and payload.exchange is None and payload.error == job['error']:
            return {'completed': False, 'replayed': True}
        if job['status'] != 'running' or job['lease_until'] < time.time():
            raise HTTPException(409, 'Bail de collecte expiré')
        if payload.exchange is None:
            if not payload.error:
                raise HTTPException(422, 'Résultat ou erreur de collecte requis')
            connection.execute("UPDATE core_jobs SET status='failed',error=?,updated_at=? WHERE id=?",
                               (payload.error, db.timestamp(), job['id']))
            log(connection, job['investigation_id'], 'collection.failed', {'id': job['id'], 'error': payload.error})
            return {'completed': False}
        if payload.error:
            raise HTTPException(422, 'Une collecte ne peut pas être réussie et échouée à la fois')
        batch = payload.exchange
        try:
            validate_exchange(batch)
            # The worker may return only the requested document, without inferred entities.
            if batch['nodes'] or batch['assertions'] or len(batch['sources']) != 1:
                raise ValueError('Le résultat doit contenir uniquement la source collectée')
            source = batch['sources'][0]
            if source['uri'] != job['url'] or not source.get('document'):
                raise ValueError('La source ne correspond pas à l’URL demandée')
            if batch['producer'] != job['id'] or batch['case']['origin_id'] != job['investigation_id']:
                raise ValueError('Le résultat ne correspond pas au dossier demandé')
            if source.get('metadata', {}).get('requested_entity_id') != job['entity_id']:
                raise ValueError('La source ne correspond pas à la fiche demandée')
        except (KeyError, TypeError, ValueError) as error:
            raise HTTPException(422, 'Résultat du collecteur invalide : ' + str(error))
        stage(connection, job['investigation_id'], batch, worker)
        connection.execute("UPDATE core_jobs SET status='completed',revision=?,error='',updated_at=? WHERE id=?",
                           (batch['revision'], db.timestamp(), job['id']))
        log(connection, job['investigation_id'], 'collection.completed',
            {'id': job['id'], 'entity_id': job['entity_id'], 'revision': batch['revision']})
        return {'completed': True, 'replayed': False}
