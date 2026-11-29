"""Install the separate local application. Run as root from this source tree."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import secrets
import getpass
import sys
import shutil
import subprocess

SOURCE = Path(__file__).resolve().parents[1]
DEST = Path('/opt/osint/investigation-board')
ACCOUNT = 'osint-investigation-board'


def run(*args):
    subprocess.run(args, check=True)


def main():
    if os.geteuid() != 0:
        raise SystemExit('Exécuter avec sudo')
    if not (SOURCE / 'frontend/dist/index.html').is_file():
        raise SystemExit('Construire le frontend avant installation')
    if not (SOURCE / 'vendor/sqlcipher3').is_dir():
        raise SystemExit('Préparer la dépendance SQLCipher dans vendor avant installation')
    try:
        account = pwd.getpwnam(ACCOUNT)
    except KeyError:
        run('useradd', '--system', '--user-group', '--home-dir', '/nonexistent', '--no-create-home', '--shell', '/usr/sbin/nologin', ACCOUNT)
        account = pwd.getpwnam(ACCOUNT)
    existing_auth = Path('/etc/osint/investigation-board/auth.json')
    if existing_auth.exists() and 'vault' not in json.loads(existing_auth.read_text()):
        raise SystemExit('La migration du stockage doit précéder l’installation de cette version')
    DEST.mkdir(mode=0o755, parents=True, exist_ok=True)
    for name in ('board', 'migrations', 'tests'):
        shutil.copytree(SOURCE / name, DEST / name, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__', 'browser-data', 'browser-profile', '*auth.json', 'fixture.*'))
    shutil.copytree(SOURCE / 'vendor', DEST / 'vendor', dirs_exist_ok=True)
    shutil.copytree(SOURCE / 'frontend/dist', DEST / 'frontend/dist', dirs_exist_ok=True)
    shutil.copytree(SOURCE / 'frontend/public', DEST / 'frontend/public', dirs_exist_ok=True)
    shutil.copytree(SOURCE / 'frontend/src', DEST / 'frontend/src', dirs_exist_ok=True)
    for name in ('prepare.mjs','package.json','package-lock.json','tsconfig.json','vite.config.ts','index.html'):
        shutil.copy2(SOURCE / 'frontend' / name, DEST / 'frontend' / name)
    (DEST / 'tools').mkdir(exist_ok=True)
    for name in ('install.py','investigation-board','set_password.py','backup_trigger.py','node-toolchain.json','sqlcipher-package.json'):
        shutil.copy2(SOURCE / 'tools' / name, DEST / 'tools' / name)
    data = Path('/srv/osint/investigation-board');data.mkdir(mode=0o700, exist_ok=True)
    os.chown(data,account.pw_uid,account.pw_gid);data.chmod(0o700)
    config = Path('/etc/osint/investigation-board');config.mkdir(mode=0o750, exist_ok=True)
    os.chown(config,0,account.pw_gid);config.chmod(0o750)
    auth = config / 'auth.json'
    if not auth.exists():
        sys.path.insert(0,str(SOURCE))
        from board import vault
        password = getpass.getpass('Mot de passe du nouveau coffre : ')
        if not password or password != getpass.getpass('Confirmer le mot de passe : '):
            raise SystemExit('Confirmation du mot de passe incorrecte')
        credential, master = vault.make_credential(password, previous={'display_name':'Analyste'})
        descriptor=os.open(auth,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o640)
        with os.fdopen(descriptor,'w') as stream: json.dump(credential,stream)
        os.chown(auth,0,account.pw_gid)
        marker=data / '.seed-demo';marker.touch(mode=0o600);os.chown(marker,account.pw_uid,account.pw_gid)
    for source in (SOURCE.parents[1] / 'configs' / 'systemd').glob('osint-investigation-board.*'):
        shutil.copy2(source,Path('/etc/systemd/system')/source.name)
    for source in (SOURCE.parents[1] / 'configs' / 'systemd').glob('osint-investigation-board-backup.*'):
        shutil.copy2(source,Path('/etc/systemd/system')/source.name)
    shutil.copy2(SOURCE / 'tools/investigation-board','/usr/local/sbin/investigation-board')
    Path('/usr/local/sbin/investigation-board').chmod(0o755)
    run('systemctl','daemon-reload')
    os.chdir(DEST)
    run('systemctl','enable','--now','osint-investigation-board.socket','osint-investigation-board-backup.timer')
    run('systemctl','start','osint-investigation-board.service')
    print('Installation terminée. La première connexion déverrouillera le coffre.')


if __name__ == '__main__':
    os.chdir(DEST if DEST.exists() else SOURCE)
    main()
