"""Authenticated local supervision API and SQLite event history."""
import asyncio
import hashlib
import hmac
import json
import pathlib
import secrets
import sqlite3
import time

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from model import assess

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = pathlib.Path('/var/lib/osint-control-center')
METRICS = pathlib.Path('/run/osint-control-center-metrics/snapshot.json')
CREDENTIAL = pathlib.Path('/run/osint-control-center-config/auth.json')
DEFAULT_SETTINGS = {'stale_seconds': 60, 'test_max_age': 86400, 'blocked_threshold': 100, 'retention_days': 30}
SESSIONS = {}
ATTEMPTS = {}
CURRENT = {'state': 'unknown', 'checks': [], 'snapshot': {}, 'reason': 'Première collecte en attente'}


def database():
    connection = sqlite3.connect(DATA / 'history.sqlite3', timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def event(connection, severity, kind, detail):
    connection.execute('INSERT INTO events (timestamp,severity,kind,detail) VALUES (?,?,?,?)', (time.time(), severity, kind, json.dumps(detail, ensure_ascii=False)))


def settings():
    with database() as connection:
        row = connection.execute('SELECT value FROM settings WHERE key=?', ('monitor',)).fetchone()
    return dict(DEFAULT_SETTINGS, **(json.loads(row['value']) if row else {}))


def counters(snapshot):
    totals = {}
    for name, network in snapshot.get('networks', {}).items():
        for entry in (network.get('rules') or {}).get('nftables', []):
            counter = entry.get('counter')
            if counter and counter.get('name') in ('blocked', 'denied'):
                totals[name] = totals.get(name, 0) + counter.get('packets', 0)
    return totals


async def monitor():
    global CURRENT
    previous = {}
    previous_counters = {}
    previous_pid = None
    while True:
        try:
            config = settings()
            try:
                snapshot = json.loads(METRICS.read_text())
            except (OSError, ValueError):
                snapshot = {}
            current = assess(snapshot, time.time(), config['stale_seconds'], config['test_max_age'])
            with database() as connection:
                states = {check['name']: check['state'] for check in current['checks']}
                states['metrics'] = 'unknown' if not current['checks'] else 'ok'
                for name, state in states.items():
                    if previous.get(name) != state:
                        event(connection, 'info' if state == 'ok' else state, name, {'previous': previous.get(name), 'state': state})
                tor_pid = snapshot.get('services', {}).get('osint-tor-gateway.service', {}).get('MainPID')
                if previous_pid and tor_pid and previous_pid != tor_pid:
                    event(connection, 'warning', 'tor_restart', {'previous_pid': previous_pid, 'pid': tor_pid})
                previous_pid = tor_pid
                totals = counters(snapshot)
                for name, total in totals.items():
                    delta = total - previous_counters.get(name, total)
                    if delta >= config['blocked_threshold']:
                        event(connection, 'warning', 'blocked_traffic', {'namespace': name, 'packets': delta, 'meaning': 'Compteur de rejet. L’intention du trafic n’est pas déterminée.'})
                previous_counters = totals
                previous = states
                cutoff = time.time() - config['retention_days'] * 86400
                connection.execute('DELETE FROM events WHERE timestamp < ?', (cutoff,))
                connection.execute('DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT 10000)')
            CURRENT = current
        except Exception as error:
            CURRENT = {'state': 'unknown', 'checks': [], 'snapshot': {}, 'reason': 'Erreur interne de supervision'}
            print(json.dumps({'monitor_error': type(error).__name__}), flush=True)
        await asyncio.sleep(5)


async def startup():
    DATA.mkdir(exist_ok=True)
    with database() as connection:
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute('CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, timestamp REAL NOT NULL, severity TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL)')
        connection.execute('CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
    app.state.monitor_task = asyncio.create_task(monitor())


async def shutdown():
    app.state.monitor_task.cancel()
    try:
        await app.state.monitor_task
    except asyncio.CancelledError:
        pass


app = FastAPI(title='OSINT Control Center', on_startup=[startup], on_shutdown=[shutdown], docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost'])


@app.middleware('http')
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers.update({
        'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer',
        'Cache-Control': 'no-store', 'X-Frame-Options': 'DENY',
    })
    return response


def authenticated(request: Request):
    token = request.cookies.get('occ_session', '')
    now = time.time()
    expired = [key for key, value in SESSIONS.items() if value['expires'] < now]
    for key in expired:
        del SESSIONS[key]
    session = SESSIONS.get(token)
    if not session:
        raise HTTPException(401, 'Authentification requise')
    if request.method not in ('GET', 'HEAD'):
        origin = request.headers.get('origin')
        if origin != str(request.base_url).rstrip('/') or not hmac.compare_digest(request.headers.get('x-csrf-token', ''), session['csrf']):
            raise HTTPException(403, 'Origine ou jeton de session invalide')
    return session


@app.post('/api/login')
async def login(request: Request, response: Response):
    if request.headers.get('origin') != str(request.base_url).rstrip('/'):
        raise HTTPException(403, 'Origine invalide')
    address = request.client.host
    now = time.time()
    recent = [value for value in ATTEMPTS.get(address, []) if now - value < 60]
    ATTEMPTS[address] = recent
    if len(recent) >= 5:
        raise HTTPException(429, 'Attendre une minute avant de réessayer')
    recent.append(now)
    body = await request.body()
    if len(body) > 1024:
        raise HTTPException(413, 'Requête trop longue')
    try:
        supplied = json.loads(body).get('password', '')
        if not isinstance(supplied, str):
            raise ValueError()
    except (ValueError, AttributeError):
        raise HTTPException(400, 'Requête invalide')
    credential = json.loads(CREDENTIAL.read_text())
    digest = hashlib.scrypt(supplied.encode(), salt=bytes.fromhex(credential['salt']), n=16384, r=8, p=1).hex()
    if not hmac.compare_digest(digest, credential['digest']):
        raise HTTPException(401, 'Mot de passe incorrect')
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    if len(SESSIONS) >= 32:
        SESSIONS.pop(next(iter(SESSIONS)))
    SESSIONS[token] = {'expires': now + 28800, 'csrf': csrf}
    response.set_cookie('occ_session', token, httponly=True, samesite='strict', max_age=28800)
    return {'csrf': csrf}


@app.post('/api/logout')
def logout(request: Request, response: Response, session=Depends(authenticated)):
    SESSIONS.pop(request.cookies.get('occ_session'), None)
    response.delete_cookie('occ_session')
    return {'ok': True}


@app.get('/api/state')
def state(session=Depends(authenticated)):
    # Assess staleness on every request, even if the background loop is delayed.
    config = settings()
    result = assess(CURRENT.get('snapshot', {}), time.time(), config['stale_seconds'], config['test_max_age'])
    return dict(result, csrf=session['csrf'], settings=config, server_time=time.time())


@app.get('/api/events')
def events(session=Depends(authenticated)):
    with database() as connection:
        rows = connection.execute('SELECT * FROM events ORDER BY id DESC LIMIT 300').fetchall()
    return [dict(row, detail=json.loads(row['detail'])) for row in rows]


@app.put('/api/settings')
async def update_settings(request: Request, session=Depends(authenticated)):
    raw = await request.body()
    if len(raw) > 1024:
        raise HTTPException(413, 'Requête trop longue')
    try:
        values = json.loads(raw)
        limits = {'stale_seconds': (30, 600), 'test_max_age': (3600, 604800), 'blocked_threshold': (1, 1000000), 'retention_days': (1, 90)}
        if set(values) != set(limits):
            raise ValueError()
        if any(type(values[key]) is not int or not lower <= values[key] <= upper for key, (lower, upper) in limits.items()):
            raise ValueError()
    except (ValueError, TypeError):
        raise HTTPException(400, 'Seuils invalides')
    with database() as connection:
        connection.execute('INSERT OR REPLACE INTO settings (key,value) VALUES (?,?)', ('monitor', json.dumps(values)))
        event(connection, 'info', 'settings_updated', values)
    return values


@app.get('/')
def index():
    return FileResponse(ROOT / 'frontend' / 'index.html')


app.mount('/assets', StaticFiles(directory=ROOT / 'frontend'), name='assets')
