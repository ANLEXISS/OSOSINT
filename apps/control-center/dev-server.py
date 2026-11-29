"""Run the portal against temporary state and a locally generated credential."""
import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile

import uvicorn


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8877)
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error('Lancer le portail de développement avec un compte non privilégié.')
    password = getpass.getpass('Mot de passe temporaire : ')
    if not password or len(json.dumps({'password': password}).encode()) > 1024:
        parser.error('Mot de passe vide ou trop long.')
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)
    del password
    sys.path.insert(0, str(Path(__file__).resolve().parent / 'app'))
    import main as portal

    with tempfile.TemporaryDirectory(prefix='ososint-control-dev-') as temporary:
        portal.DATA = Path(temporary)
        portal.METRICS = portal.DATA / 'snapshot.json'
        portal.CREDENTIAL = portal.DATA / 'auth.json'
        portal.CREDENTIAL.write_text(json.dumps({'salt': salt.hex(), 'digest': digest.hex()}))
        portal.CREDENTIAL.chmod(0o600)
        uvicorn.run(portal.app, host='127.0.0.1', port=args.port, access_log=False)


if __name__ == '__main__':
    main()
