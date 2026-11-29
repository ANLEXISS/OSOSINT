"""Rewrap the stable master key with a new password, stored only as a verifier."""
import sys
import getpass
import json
import fcntl
import os
from pathlib import Path
import pwd
import subprocess
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from board import vault

AUTH = Path('/etc/osint/investigation-board/auth.json')


def atomic_write(path, content, uid, gid, mode):
    descriptor, name = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            os.fchown(stream.fileno(), uid, gid)
            os.fchmod(stream.fileno(), mode)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if os.geteuid() != 0:
        raise SystemExit('Exécuter avec sudo investigation-board password')
    credential = json.loads(AUTH.read_text())
    try:
        master = vault.unwrap(getpass.getpass('Mot de passe actuel : '), credential)
    except ValueError:
        raise SystemExit('Mot de passe actuel incorrect')
    password = getpass.getpass('Nouveau mot de passe : ')
    if password != getpass.getpass('Confirmer le nouveau mot de passe : '):
        raise SystemExit('Les deux saisies diffèrent.')
    if not password or len(password) > 512 or '\n' in password or '\r' in password or '\0' in password:
        raise SystemExit('Le mot de passe doit contenir entre 1 et 512 caractères sur une ligne.')
    vault.activate(master, credential)
    credential, master = vault.make_credential(password, master, credential)
    subprocess.run(['systemctl', 'stop', 'osint-investigation-board.socket', 'osint-investigation-board.service', 'osint-investigation-board-backup.timer', 'osint-investigation-board-backup.service'], check=True)
    try:
        data = Path('/srv/osint/investigation-board')
        with (data / 'backup.lock').open('a+') as backup_lock, (data / 'server.lock').open('a+') as server_lock:
            fcntl.flock(backup_lock, fcntl.LOCK_EX)
            fcntl.flock(server_lock, fcntl.LOCK_EX)
            for archive in (data / 'backups').glob('board-*.oib'):
                vault.rewrap_archive(archive, credential)
            account = pwd.getpwnam('osint-investigation-board')
            atomic_write(AUTH, json.dumps(credential), 0, account.pw_gid, 0o640)
    finally:
        subprocess.run(['systemctl', 'start', 'osint-investigation-board.socket', 'osint-investigation-board.service', 'osint-investigation-board-backup.timer'], check=True)
    print('Mot de passe mis à jour. Service redémarré.')


if __name__ == '__main__':
    main()
