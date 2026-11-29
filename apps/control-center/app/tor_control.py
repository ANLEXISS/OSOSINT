"""Fixed GETINFO queries over an authenticated, root-accessible Unix socket."""
import collections
import pathlib
import os
import pwd
import stat
import re
import socket

SOCKET = pathlib.Path('/run/osint-tor-control/control')
COOKIE = pathlib.Path('/run/osint-tor-control/cookie')


def reply(stream):
    result = {}
    consumed = 0
    while True:
        line = stream.readline(8193)
        consumed += len(line)
        if not line or len(line) > 8192 or consumed > 262144:
            raise ValueError('Réponse de contrôle incomplète ou trop longue')
        text = line.decode('utf-8').rstrip('\r\n')
        if not text.startswith('250') or len(text) < 4:
            raise ValueError('Réponse de contrôle refusée')
        separator, content = text[3], text[4:]
        if separator == '+':
            key, _, value = content.partition('=')
            rows = []
            while True:
                line = stream.readline(8193)
                consumed += len(line)
                if not line or len(line) > 8192 or consumed > 262144:
                    raise ValueError('Bloc de contrôle incomplet ou trop long')
                if line == b'.\r\n':
                    break
                row = line.decode('utf-8').rstrip('\r\n')
                rows.append(row[1:] if row.startswith('..') else row)
            result[key] = '\n'.join(rows)
        elif content != 'OK':
            key, _, value = content.partition('=')
            result[key] = value
        if separator == ' ':
            return result
        if separator not in ('-', '+'):
            raise ValueError('Format de contrôle invalide')


def summarize(values):
    circuits = []
    for row in values.get('circuit-status', '').splitlines():
        parts = row.split()
        if len(parts) >= 2:
            circuits.append({'id': parts[0], 'state': parts[1]})
    connections = collections.Counter()
    for row in values.get('orconn-status', '').splitlines():
        parts = row.split()
        if len(parts) >= 2:
            connections[parts[1]] += 1
    progress = re.search(r'\bPROGRESS=(\d+)', values.get('status/bootstrap-phase', ''))
    return {
        'available': True,
        'circuits': circuits,
        'connection_states': dict(connections),
        'bootstrap': int(progress.group(1)) if progress else None,
        'bytes_read': int(values['traffic/read']) if 'traffic/read' in values else None,
        'bytes_written': int(values['traffic/written']) if 'traffic/written' in values else None,
    }


def collect():
    try:
        descriptor = os.open(COOKIE, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, 'rb') as cookie_file:
            metadata = os.fstat(cookie_file.fileno())
            owner = pwd.getpwnam('osint-tor').pw_uid
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != owner or stat.S_IMODE(metadata.st_mode) != 0o600 or metadata.st_size != 32:
                raise ValueError('Propriétaire ou permissions du cookie invalides')
            cookie = cookie_file.read(33)
        if len(cookie) != 32:
            raise ValueError('Cookie de contrôle invalide')
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(3)
            connection.connect(str(SOCKET))
            with connection.makefile('rb') as stream:
                connection.sendall(b'AUTHENTICATE ' + cookie.hex().encode() + b'\r\n')
                reply(stream)
                connection.sendall(b'GETINFO status/bootstrap-phase circuit-status orconn-status traffic/read traffic/written\r\n')
                return summarize(reply(stream))
    except (OSError, ValueError) as error:
        return {'available': False, 'error': type(error).__name__}
