"""Authenticated management of local snapshots without privileged commands."""
import logging
import zipfile
from threading import Lock
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse
from . import backup, database as db
from .auth import authenticated
from .schemas import Mutation

router = APIRouter(prefix='/api/v1')
JOBS = {}
LOCK = Lock()
logger = logging.getLogger('investigation-board')


def run_backup(identifier):
    try:
        result = backup.create_backup(identifier)
    except Exception as error:
        logger.exception('Échec de sauvegarde locale')
        result = {'id': identifier, 'status': 'failed', 'error': str(error)[:300], 'created_at': db.timestamp()}
    with LOCK:
        JOBS[identifier] = result


@router.get('/backups')
def backups(session=Depends(authenticated)):
    completed = backup.list_backups()
    ids = {row['id'] for row in completed}
    with LOCK:
        running = [dict(row) for key, row in JOBS.items() if key not in ids]
    return sorted(completed + running, key=lambda row: row.get('created_at', ''), reverse=True)


@router.post('/backups')
def create_backup(payload: Mutation, background: BackgroundTasks, session=Depends(authenticated)):
    identifier = str(payload.mutation_id)
    try:
        return backup.backup_info(backup.find_backup(identifier))
    except ValueError:
        pass
    with LOCK:
        if identifier in JOBS and JOBS[identifier]['status'] == 'running':
            return JOBS[identifier]
        if any(job['status'] == 'running' for job in JOBS.values()):
            raise HTTPException(409, 'Une sauvegarde est déjà en cours')
        JOBS[identifier] = {'id': identifier, 'status': 'running', 'created_at': db.timestamp()}
        for old in list(JOBS)[:-30]:
            if JOBS[old]['status'] != 'running':
                del JOBS[old]
        result = dict(JOBS[identifier])
    background.add_task(run_backup, identifier)
    return result


@router.get('/backups/{backup_id}/download')
def download_backup(backup_id: UUID, session=Depends(authenticated)):
    try:
        path = backup.find_backup(backup_id)
        backup.backup_info(path)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        raise HTTPException(404, 'Sauvegarde absente ou illisible')
    return FileResponse(path, media_type='application/zip', filename=path.name)
