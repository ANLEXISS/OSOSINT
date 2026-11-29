"""Local sessions, origin checks and request limits before multipart parsing."""
import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict, deque
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from starlette.requests import Request as StarletteRequest
from starlette.responses import JSONResponse
from .config import settings
from . import vault

COOKIE_NAME = 'oib_session'
SESSIONS = {}
ATTEMPTS = defaultdict(deque)


def session_for(request):
    token = request.cookies.get(COOKIE_NAME, '')
    session = SESSIONS.get(token)
    if session and session['expires'] > time.time():
        return session
    SESSIONS.pop(token, None)
    return None


def authenticated(request: Request):
    session = session_for(request)
    if not session:
        raise HTTPException(401, 'Authentification requise')
    return session


class AccessMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        request = StarletteRequest(scope)
        path = scope['path']
        if path.startswith('/api/v1/core-worker/'):
            from .core_collection import authenticate
            try:
                authenticate(request)
            except HTTPException as error:
                await JSONResponse({'detail': error.detail}, error.status_code)(scope, receive, send)
                return
            await self.app(scope, receive, send)
            return
        if path.startswith('/api/'):
            origin = request.headers.get('origin')
            expected_origin = str(request.base_url).rstrip('/')
            if request.method not in ('GET', 'HEAD') and origin != expected_origin:
                await JSONResponse({'detail': 'Origine invalide'}, 403)(scope, receive, send)
                return
            if path != '/api/v1/login':
                session = session_for(request)
                if not session:
                    await JSONResponse({'detail': 'Authentification requise'}, 401)(scope, receive, send)
                    return
                if request.method not in ('GET', 'HEAD') and not hmac.compare_digest(request.headers.get('x-csrf-token', ''), session['csrf']):
                    await JSONResponse({'detail': 'Jeton de session invalide'}, 403)(scope, receive, send)
                    return
        await self.app(scope, receive, send)


class RequestTooLarge(HTTPException):
    def __init__(self):
        super().__init__(413, 'Requête trop volumineuse')


class BodyLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        path = scope['path']
        limit = 2 * 1024 * 1024
        if path.endswith('/core/exchanges'):
            limit = 12 * 1024 * 1024 + 16384
        if path.endswith('/documents/upload'):
            limit = settings.upload_limit + 2 * 1024 * 1024
        if path.endswith('/imports/archive'):
            limit = settings.archive_limit + 2 * 1024 * 1024
        if path == '/api/v1/login':
            limit = 2048
        headers = dict(scope.get('headers', []))
        try:
            declared = int(headers.get(b'content-length', b'0'))
        except ValueError:
            await JSONResponse({'detail': 'Longueur de requête invalide'}, 400)(scope, receive, send)
            return
        if declared > limit:
            await JSONResponse({'detail': 'Requête trop volumineuse'}, 413)(scope, receive, send)
            return
        received = 0
        response_started = False

        async def bounded_receive():
            nonlocal received
            message = await receive()
            received += len(message.get('body', b''))
            if received > limit:
                raise RequestTooLarge()
            return message

        async def tracked_send(message):
            nonlocal response_started
            if message['type'] == 'http.response.start':
                response_started = True
            await send(message)

        try:
            await self.app(scope, bounded_receive, tracked_send)
        except RequestTooLarge:
            if response_started:
                raise
            await JSONResponse({'detail': 'Requête trop volumineuse'}, 413)(scope, receive, send)


async def login(request: Request, response):
    address = request.client.host if request.client else 'local'
    now = time.time()
    attempts = ATTEMPTS[address]
    while attempts and attempts[0] < now - 60:
        attempts.popleft()
    if len(attempts) >= 5:
        raise HTTPException(429, 'Attendre une minute avant de réessayer')
    attempts.append(now)
    try:
        payload = await request.json()
        password = payload.get('password', '')
        if not isinstance(password, str) or len(password) > 512:
            raise ValueError()
        password.encode('utf-8')
    except (ValueError, AttributeError, UnicodeError):
        raise HTTPException(400, 'Requête invalide')
    credential = settings.authentication()
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(credential['salt']), n=16384, r=8, p=1).hex()
    if not hmac.compare_digest(digest, credential['digest']):
        raise HTTPException(401, 'Mot de passe incorrect')
    from starlette.concurrency import run_in_threadpool
    def open_storage():
        with vault.LOCK:
            vault.unlock(password, credential)
            from .backup import recover_interrupted_restore
            from . import database as db
            recover_interrupted_restore()
            db.migrate()
            marker = settings.data_dir / ".seed-demo"
            if marker.exists():
                from .demo import seed
                seed()
                marker.unlink()
    try:
        await run_in_threadpool(open_storage)
    except ValueError:
        raise HTTPException(401, 'Mot de passe du coffre incorrect')
    for token in list(SESSIONS):
        if SESSIONS[token]['expires'] < now:
            del SESSIONS[token]
    if len(SESSIONS) >= 64:
        del SESSIONS[next(iter(SESSIONS))]
    token = secrets.token_urlsafe(32)
    session = {'csrf': secrets.token_urlsafe(24), 'expires': now + 28800, 'name': credential.get('display_name', 'Analyste')}
    SESSIONS[token] = session
    response.set_cookie(COOKIE_NAME, token, httponly=True, samesite='strict', max_age=28800, path='/')
    return {'csrf': session['csrf'], 'name': session['name'], 'upload_limit': settings.upload_limit, 'draft_key': vault.browser_key()}
