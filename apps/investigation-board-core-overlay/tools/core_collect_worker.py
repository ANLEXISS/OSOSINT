#!/usr/bin/python3
"""Poll the encrypted Board queue from the existing Tor collection namespace."""
import base64
from datetime import datetime, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'vendor'))
from osint_core.exchange import SCHEMA, stable_id, fingerprint
from osint_core.tor_transport import fetch, probe


def verify_confinement():
    record = json.loads(Path('/etc/osint/network-validated').read_text())
    if record.get('schema') != 1:
        raise RuntimeError('Configuration réseau non qualifiée')
    for name, expected in record['hashes'].items():
        if hashlib.sha256(Path(name).read_bytes()).hexdigest() != expected:
            raise RuntimeError('Configuration réseau modifiée')
    expected = int(Path('/etc/osint/current-netns').read_text())
    if os.stat('/proc/self/ns/net').st_ino != expected:
        raise RuntimeError('Collecteur extérieur au namespace Tor')


def api(socket_path, token, action, payload):
    class UnixConnection(http.client.HTTPConnection):
        def connect(self):
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.settimeout(30)
            self.sock.connect(socket_path)

    connection = UnixConnection('investigation.localhost', timeout=30)
    try:
        connection.request('POST', '/api/v1/core-worker/' + action, json.dumps(payload),
                           {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
        response = connection.getresponse()
        raw = response.read(2 * 1024 * 1024 + 1)
        if response.status != 200:
            raise OSError('Board indisponible (' + str(response.status) + ')')
        if len(raw) > 2 * 1024 * 1024:
            raise OSError('Réponse Board trop volumineuse')
        return json.loads(raw)
    finally:
        connection.close()


def exchange(job, result):
    producer, case = job['id'], job['case_id']
    source_id = stable_id(producer, case, 'source', job['id'])
    payload = {
        'schema': SCHEMA, 'producer': producer,
        'case': {'id': stable_id(producer, case, 'case', case), 'origin_id': case, 'title': 'Collecte ciblée'},
        'nodes': [], 'assertions': [], 'identifiers': [], 'inference_runs': [],
        'sources': [{
            'id': source_id, 'origin_id': job['id'], 'source_key': job['id'], 'case_id': case,
            'title': ('Document collecté · ' + job['url'])[:240], 'source_type': 'http_observation',
            'uri': job['url'], 'collected_at': datetime.now(timezone.utc).isoformat(),
            'sha256': hashlib.sha256(result['content']).hexdigest(),
            'metadata': {'http_status': result['status'], 'headers': result['headers'],
                         'transport': 'Tor SOCKS5 remote DNS', 'requested_entity_id': job['entity_id'],
                         'redirect_followed': False},
            'document': {'filename': 'collecte-' + job['id'] + '.bin', 'size': len(result['content']),
                         'content_base64': base64.b64encode(result['content']).decode('ascii')},
        }],
    }
    payload['revision'] = fingerprint(payload)
    return payload


def main():
    config = json.loads(Path('/run/core-credentials/worker.json').read_text())
    token = config['token']
    while True:
        verify_confinement()
        try:
            ready = probe()
            response = api('/run/core-board.sock', token, 'claim', {'tor_ready': ready,
                           'detail': 'SOCKS disponible' if ready else 'SOCKS indisponible'})
            job = response['job']
            if job:
                verify_confinement()
                try:
                    document = fetch(job['url'])
                    result = {'exchange': exchange(job, document), 'error': ''}
                except (OSError, ValueError, http.client.HTTPException) as error:
                    result = {'exchange': None, 'error': str(error)[:2000]}
                api('/run/core-board.sock', token, 'result',
                    {**result, 'job_id': job['id'], 'lease_token': job['lease_token']})
        except (OSError, ValueError, http.client.HTTPException):
            # Failed delivery leaves a lease that expires and is recorded by the Board.
            print('Collecteur en attente de la Board ou de Tor', flush=True)
        time.sleep(5)


if __name__ == '__main__':
    main()
