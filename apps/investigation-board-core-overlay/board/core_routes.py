"""Authenticated local Core operations; all persisted writes use Board transactions."""
import json
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError, constr

from . import database as db, core_adapter, core_analysis
from .auth import authenticated
from .routes import mutation_payload
from .schemas import Mutation, Versioned

router = APIRouter(prefix='/api/v1/cases')


def mutate(scope, payload, case_id, operation):
    try:
        return db.mutate(scope, mutation_payload(payload), operation)
    except (HTTPException, ValidationError) as error:
        if isinstance(error, ValidationError):
            error = HTTPException(422, 'Proposition incompatible avec les champs de la Board : ' + str(error))
        # The failed operation has rolled back. Retain an error entry separately.
        with db.transaction() as connection:
            db.require_case(connection, case_id)
            core_adapter.log(connection, str(case_id), 'sync.error',
                             {'operation': scope, 'status': error.status_code, 'message': error.detail})
        raise error


class ExchangeImport(Mutation):
    exchange: dict


class Decision(Versioned):
    status: Literal['accepted', 'rejected', 'revised']
    note: constr(max_length=10000) = ''


class Run(Mutation):
    action: Literal['search', 'analyze', 'collect']
    url: constr(max_length=4000) | None = None


@router.post('/{case_id}/core/exchanges')
def import_exchange(case_id: UUID, payload: ExchangeImport, session=Depends(authenticated)):
    def operation(connection):
        try:
            return core_adapter.stage(connection, case_id, payload.exchange, session['name'])
        except (ValueError, KeyError, TypeError) as error:
            raise HTTPException(422, 'Lot Core invalide : ' + str(error))
    return mutate('core.exchange:' + str(case_id), payload, case_id, operation)


@router.get('/{case_id}/core/suggestions')
def suggestions(case_id: UUID, entity_id: UUID = None, session=Depends(authenticated)):
    with db.read() as connection:
        db.require_case(connection, case_id)
        imported = []
        for row in connection.execute('SELECT * FROM core_suggestions WHERE investigation_id=? ORDER BY created_at DESC',
                                      (str(case_id),)):
            item = dict(row)
            item['payload'] = json.loads(item['payload'])
            item['category'] = 'exchange'
            imported.append(item)
        query = 'SELECT * FROM core_findings WHERE investigation_id=?'
        arguments = [str(case_id)]
        if entity_id:
            entity = db.require_entity(connection, entity_id)
            if entity['investigation_id'] != str(case_id):
                raise HTTPException(422, 'Fiche absente de cette enquête')
            query += ' AND entity_id=?'
            arguments.append(str(entity_id))
        findings = []
        for row in connection.execute(query + ' ORDER BY created_at DESC', arguments):
            item = dict(row)
            item['payload'] = json.loads(item['payload'])
            item['category'] = 'finding'
            findings.append(item)
        return {'suggestions': imported + findings}


@router.get('/{case_id}/core/log')
def sync_log(case_id: UUID, session=Depends(authenticated)):
    with db.read() as connection:
        db.require_case(connection, case_id)
        return [{**dict(row), 'detail': json.loads(row['detail'])} for row in connection.execute(
            'SELECT * FROM core_sync_log WHERE investigation_id=? ORDER BY id DESC LIMIT 200', (str(case_id),))]


@router.post('/{case_id}/core/entities/{entity_id}/run')
def run(case_id: UUID, entity_id: UUID, payload: Run, session=Depends(authenticated)):
    return mutate('core.run:' + str(case_id) + ':' + str(entity_id), payload, case_id,
                     lambda connection: core_analysis.run(connection, case_id, entity_id, payload.action, session['name'], url=payload.url))


@router.post('/{case_id}/core/{category}/{suggestion_id}/decision')
def decision(case_id: UUID, category: Literal['exchange', 'finding'], suggestion_id: UUID,
             payload: Decision, session=Depends(authenticated)):
    if payload.status == 'revised' and not payload.note.strip():
        raise HTTPException(422, 'Décrire la révision à effectuer')
    operation = core_adapter.decide if category == 'exchange' else core_analysis.decide_finding
    return mutate('core.decision:' + str(case_id) + ':' + category + ':' + str(suggestion_id), payload, case_id,
                     lambda connection: operation(connection, case_id, suggestion_id, payload.status,
                                                  payload.expected_version, payload.note, session['name']))


@router.get('/{case_id}/core/jobs')
def jobs(case_id: UUID, session=Depends(authenticated)):
    with db.read() as connection:
        db.require_case(connection, case_id)
        return [dict(row) for row in connection.execute(
            '''SELECT id,entity_id,url,status,error,attempt,created_at,updated_at FROM core_jobs
               WHERE investigation_id=? ORDER BY created_at DESC LIMIT 100''', (str(case_id),))]
