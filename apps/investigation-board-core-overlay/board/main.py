"""Local authenticated application, with independent state and static resources."""
import fcntl
import json
import logging
import os
from sqlcipher3 import dbapi2 as sqlite3
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.datastructures import MutableHeaders
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from . import auth, database as db, vault
from .config import settings
from .documents import router as document_routes
from .archives import router as archive_routes
from .backup_routes import router as backup_routes
from .routes import router as record_routes
from .core_routes import router as core_routes
from .core_collection import router as collector_routes

logger = logging.getLogger('investigation-board')
CSP = "; ".join([
    "default-src 'self'", "script-src 'self' 'wasm-unsafe-eval'", "style-src 'self' 'unsafe-inline'",
    "img-src 'self' blob: data:", "font-src 'self'", "connect-src 'self'", "worker-src 'self' blob:",
    "frame-ancestors 'none'", "object-src 'none'", "base-uri 'none'", "form-action 'self'",
])


class SecurityHeaders:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def secured_send(message):
            if message['type'] == 'http.response.start':
                headers = MutableHeaders(scope=message)
                headers.setdefault('Content-Security-Policy', CSP)
                headers.setdefault('X-Content-Type-Options', 'nosniff')
                headers.setdefault('X-Frame-Options', 'DENY')
                headers.setdefault('Referrer-Policy', 'no-referrer')
                headers.setdefault('Cache-Control', 'no-store')
                headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
            await send(message)
        await self.app(scope, receive, secured_send)


async def startup():
    os.umask(0o077)
    settings.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = (settings.data_dir / 'server.lock').open('a+')
    fcntl.flock(descriptor, fcntl.LOCK_SH)
    app.state.server_lock = descriptor
    credential = settings.authentication()
    if len(bytes.fromhex(credential['salt'])) != 16 or len(bytes.fromhex(credential['digest'])) != 64:
        raise RuntimeError('Configuration d’authentification invalide')
    if 'vault' not in credential:
        raise RuntimeError('Migration de chiffrement requise avant démarrage')
    vault.prepare_memory()


async def shutdown():
    descriptor = getattr(app.state, 'server_lock', None)
    if descriptor:
        descriptor.close()


app = FastAPI(title='OSINT Investigation Board', docs_url=None, redoc_url=None, openapi_url=None,
              on_startup=[startup], on_shutdown=[shutdown])
app.add_middleware(auth.BodyLimitMiddleware)
app.add_middleware(auth.AccessMiddleware)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost', 'investigation.localhost'])
app.add_middleware(SecurityHeaders)


@app.exception_handler(sqlite3.IntegrityError)
async def constraint_error(request, error):
    return JSONResponse({'detail': 'Référence de dossier incohérente ou identifiant déjà utilisé'}, status_code=409)


@app.exception_handler(sqlite3.OperationalError)
async def database_error(request, error):
    code = getattr(error, 'sqlite_errorcode', None)
    if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return JSONResponse({'detail': 'Stockage occupé, réessayer dans quelques secondes'}, status_code=503)
    if code == sqlite3.SQLITE_FULL:
        return JSONResponse({'detail': 'Espace de stockage insuffisant'}, status_code=507)
    logger.exception('Erreur de stockage')
    return JSONResponse({'detail': 'Erreur de stockage. Les modifications non confirmées restent en attente.'}, status_code=500)


def deferred_backup():
    from .backup import create_backup
    try:
        create_backup()
        (settings.data_dir / '.backup-due').unlink(missing_ok=True)
    except Exception:
        logger.exception('Sauvegarde différée à reprendre')


@app.exception_handler(ValueError)
async def encrypted_content_error(request, error):
    return JSONResponse({'detail': 'Contenu chiffré invalide ou mot de passe d’archive incorrect'}, status_code=409)


@app.post('/api/v1/login')
async def login(request: Request, response: Response, background: BackgroundTasks):
    result = await auth.login(request, response)
    if (settings.data_dir / '.backup-due').exists():
        background.add_task(deferred_backup)
    return result


@app.post('/api/v1/logout')
def logout(request: Request, response: Response, session=Depends(auth.authenticated)):
    auth.SESSIONS.pop(request.cookies.get(auth.COOKIE_NAME), None)
    response.delete_cookie(auth.COOKIE_NAME, path='/')
    return {'ok': True}


@app.get('/api/v1/me')
def profile(session=Depends(auth.authenticated)):
    return {'name': session['name'], 'csrf': session['csrf'], 'upload_limit': settings.upload_limit, 'draft_key': vault.browser_key()}


@app.get('/api/v1/health')
def health(session=Depends(auth.authenticated)):
    with db.read() as connection:
        connection.execute('SELECT 1').fetchone()
    return {'status': 'ok', 'version': '2.0.0', 'unlocked': vault.is_unlocked()}


app.include_router(record_routes)
app.include_router(core_routes)
app.include_router(collector_routes)
app.include_router(document_routes)
app.include_router(archive_routes)
app.include_router(backup_routes)


@app.get('/')
def index(request: Request):
    # Use a distinct local hostname so browser cookies are scoped separately.
    if request.url.hostname in ('127.0.0.1', 'localhost'):
        port = ':' + str(request.url.port) if request.url.port else ''
        query = '?' + request.url.query if request.url.query else ''
        return RedirectResponse('http://investigation.localhost' + port + '/' + query, status_code=307)
    if not (settings.frontend_dir / 'index.html').is_file():
        return JSONResponse({'detail': 'Interface en cours d’installation'}, status_code=503)
    from fastapi.responses import FileResponse
    return FileResponse(settings.frontend_dir / 'index.html')





@app.post('/internal/backup')
def scheduled_backup(request: Request):
    if request.client is not None:
        from fastapi import HTTPException
        raise HTTPException(403, 'Accès interne uniquement')
    if not vault.is_unlocked():
        (settings.data_dir / '.backup-due').touch(mode=0o600)
        return {'status': 'locked', 'message': 'Sauvegarde différée jusqu’au déverrouillage du coffre'}
    from .backup import create_backup
    result = create_backup()
    (settings.data_dir / '.backup-due').unlink(missing_ok=True)
    return result


app.mount('/', StaticFiles(directory=settings.frontend_dir, html=True, check_dir=False), name='frontend')
