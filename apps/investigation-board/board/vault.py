"""Password-wrapped master key and authenticated streaming encryption at rest."""
import base64
import contextlib
import ctypes
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import struct
import tempfile
from threading import RLock

from argon2.low_level import hash_secret_raw, Type
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from .config import settings

MAGIC = b'OIBENC2\n'
LOCK = RLock()
_MASTER = None
_CREDENTIAL = None


def b64(value):
    return base64.b64encode(value).decode('ascii')


def unb64(value):
    return base64.b64decode(value, validate=True)


def derive(password, salt):
    return hash_secret_raw(password.encode('utf-8'), salt, time_cost=3, memory_cost=65536,
                           parallelism=2, hash_len=32, type=Type.ID)


def make_credential(password, master=None, previous=None):
    """Separate authentication salt and wrapping salt, with a stable random master."""
    master = master or secrets.token_bytes(32)
    credential = dict(previous or {})
    salt, wrapping_salt, nonce = secrets.token_bytes(16), secrets.token_bytes(16), secrets.token_bytes(12)
    credential.update(salt=salt.hex(), digest=hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1).hex())
    vault_id = credential.get('vault', {}).get('id') or secrets.token_hex(16)
    wrapped = AESGCM(derive(password, wrapping_salt)).encrypt(nonce, master, ('oib-master-v2:' + vault_id).encode())
    credential['vault'] = {'version': 2, 'id': vault_id, 'kdf': 'argon2id', 'memory_kib': 65536,
                           'iterations': 3, 'parallelism': 2, 'salt': b64(wrapping_salt),
                           'nonce': b64(nonce), 'wrapped_key': b64(wrapped)}
    return credential, master


def unwrap(password, credential):
    envelope = credential['vault']
    if envelope['version'] != 2 or envelope['kdf'] != 'argon2id' or (envelope['memory_kib'], envelope['iterations'], envelope['parallelism']) != (65536, 3, 2):
        raise ValueError('Paramètres de coffre incompatibles')
    salt, nonce, wrapped = unb64(envelope['salt']), unb64(envelope['nonce']), unb64(envelope['wrapped_key'])
    if len(salt) != 16 or len(nonce) != 12 or len(wrapped) != 48 or len(envelope['id']) != 32:
        raise ValueError('Enveloppe de clé invalide')
    try:
        return AESGCM(derive(password, salt)).decrypt(nonce, wrapped, ('oib-master-v2:' + envelope['id']).encode())
    except InvalidTag:
        raise ValueError('Mot de passe du coffre incorrect') from None


def is_unlocked():
    return _MASTER is not None


def activate(master, credential):
    global _MASTER, _CREDENTIAL
    if len(master) != 32:
        raise ValueError('Clé de coffre invalide')
    _MASTER = bytes(master)
    _CREDENTIAL = credential


def unlock(password, credential):
    with LOCK:
        master = unwrap(password, credential)
        if _MASTER is not None and not hmac.compare_digest(master, _MASTER):
            raise ValueError('Coffre différent déjà ouvert')
        activate(master, credential)


def master_key():
    if _MASTER is None:
        raise RuntimeError('Coffre verrouillé. Ouvrir une session avec le mot de passe.')
    return _MASTER


def key(purpose, master=None):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                info=('osint-investigation-board/v2/' + purpose).encode()).derive(master or master_key())


def browser_key():
    return b64(key('browser-drafts'))


def prepare_memory():
    settings.work_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    settings.work_dir.chmod(0o700)
    # Linux tmpfs magic. Refuse a configured disk directory for plaintext work.
    class StatFS(ctypes.Structure):
        _fields_ = [('f_type', ctypes.c_long), ('rest', ctypes.c_byte * 248)]
    result = StatFS()
    if ctypes.CDLL(None).statfs(os.fsencode(settings.work_dir), ctypes.byref(result)) != 0 or result.f_type != 0x01021994:
        raise RuntimeError('Le répertoire de travail déchiffré doit être sur tmpfs')
    tempfile.tempdir = str(settings.work_dir)


def temporary_path(prefix='plain-', suffix=''):
    prepare_memory()
    descriptor, name = tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=settings.work_dir)
    os.close(descriptor)
    return Path(name)


def write_encrypted(source, destination, purpose, portable=False, credential=None, master=None):
    """Publish ciphertext only after the complete authenticated file has been fsynced."""
    credential = credential or _CREDENTIAL
    header = {'version': 2, 'purpose': purpose, 'vault_id': credential['vault']['id']}
    if portable:
        header['credential'] = {'vault': credential['vault']}
    encoded = json.dumps(header, sort_keys=True, separators=(',', ':')).encode()
    nonce = secrets.token_bytes(12)
    encryptor = Cipher(algorithms.AES(key(purpose, master)), modes.GCM(nonce)).encryptor()
    encryptor.authenticate_additional_data((purpose + ':' + header['vault_id']).encode())
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix='.encrypt-', dir=destination.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, 'wb') as output, source.open('rb') as original:
            output.write(MAGIC + struct.pack('>I', len(encoded)) + encoded + nonce)
            for chunk in iter(lambda: original.read(1024 * 1024), b''):
                output.write(encryptor.update(chunk))
            output.write(encryptor.finalize())
            output.write(encryptor.tag)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, destination)
        directory = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        temporary.unlink(missing_ok=True)


def read_header(source):
    if source.read(len(MAGIC)) != MAGIC:
        raise ValueError('Fichier chiffré non reconnu')
    length = source.read(4)
    if len(length) != 4:
        raise ValueError('En-tête tronqué')
    length = struct.unpack('>I', length)[0]
    if not 1 <= length <= 8192:
        raise ValueError('En-tête invalide')
    header = json.loads(source.read(length))
    if not isinstance(header, dict) or header.get('version') != 2 or not isinstance(header.get('vault_id'), str) or len(header['vault_id']) != 32:
        raise ValueError('Version de fichier incompatible')
    if header.get('purpose') not in ('backup', 'case-archive', 'document', 'legacy-recovery'):
        raise ValueError('Type de conteneur invalide')
    return header


@contextlib.contextmanager
def decrypted(path, purpose, password=None, expected_hash=None, expected_size=None):
    """Authenticate the whole file before exposing any plaintext to an HTTP client."""
    output_path = temporary_path()
    try:
        with path.open('rb') as source:
            header = read_header(source)
            if header['purpose'] != purpose:
                raise ValueError('Type de fichier chiffré incorrect')
            if password is not None:
                master = unwrap(password, header['credential'])
            else:
                if header['vault_id'] != _CREDENTIAL['vault']['id']:
                    raise ValueError('Mot de passe de l’archive requis pour ce coffre')
                master = master_key()
            nonce = source.read(12)
            start = source.tell()
            size = os.fstat(source.fileno()).st_size - start - 16
            if size < 0 or (expected_size is not None and size != expected_size):
                raise ValueError('Taille de fichier chiffré incorrecte')
            source.seek(-16, os.SEEK_END)
            tag = source.read(16)
            source.seek(start)
            decryptor = Cipher(algorithms.AES(key(purpose, master)), modes.GCM(nonce, tag)).decryptor()
            decryptor.authenticate_additional_data((purpose + ':' + header['vault_id']).encode())
            digest = hashlib.sha256()
            remaining = size
            with output_path.open('wb') as output:
                while remaining:
                    chunk = source.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise ValueError('Fichier chiffré tronqué')
                    remaining -= len(chunk)
                    plain = decryptor.update(chunk)
                    digest.update(plain)
                    output.write(plain)
                output.write(decryptor.finalize())
            if expected_hash is not None and digest.hexdigest() != expected_hash:
                raise ValueError('Empreinte de l’original incorrecte')
        yield output_path
    except InvalidTag:
        raise ValueError('Authentification du fichier chiffré incorrecte') from None
    finally:
        output_path.unlink(missing_ok=True)


def materialize_document(path, document):
    """Return a RAM file owned by the response cleanup callback."""
    destination = temporary_path()
    try:
        with decrypted(path, 'document', expected_hash=document['sha256'], expected_size=document['size']) as plain:
            os.replace(plain, destination)
        return destination
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def encrypt_database(plain, destination):
    from sqlcipher3 import dbapi2 as sqlcipher
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    connection = sqlcipher.connect(plain)
    try:
        connection.execute('PRAGMA temp_store=MEMORY')
        connection.execute('ATTACH DATABASE ? AS encrypted KEY ?', (str(destination), "x'" + key('database').hex() + "'"))
        connection.execute("SELECT sqlcipher_export('encrypted')")
        connection.execute('DETACH DATABASE encrypted')
    finally:
        connection.close()


def plain_snapshot(connection, destination):
    connection.execute('ATTACH DATABASE ? AS snapshot KEY ""', (str(destination),))
    try:
        connection.execute('BEGIN')
        connection.execute("SELECT sqlcipher_export('snapshot')")
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.execute('DETACH DATABASE snapshot')


def rewrap_archive(path, credential):
    """Change the password envelope while retaining the authenticated data key."""
    with path.open('rb') as source:
        header = read_header(source)
    if header['purpose'] != 'backup' or header['vault_id'] != credential['vault']['id']:
        raise ValueError('Sauvegarde appartenant à un autre coffre')
    with decrypted(path, 'backup'):
        pass
    header['credential'] = {'vault': credential['vault']}
    encoded = json.dumps(header, sort_keys=True, separators=(',', ':')).encode()
    descriptor, name = tempfile.mkstemp(prefix='.rewrap-', dir=path.parent)
    temporary = Path(name)
    try:
        with path.open('rb') as source, os.fdopen(descriptor, 'wb') as target:
            read_header(source)
            target.write(MAGIC + struct.pack('>I', len(encoded)) + encoded)
            for chunk in iter(lambda: source.read(1024 * 1024), b''):
                target.write(chunk)
            target.flush()
            os.fsync(target.fileno())
            original = path.stat()
            os.fchown(target.fileno(), original.st_uid, original.st_gid)
            os.fchmod(target.fileno(), original.st_mode & 0o777)
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        temporary.unlink(missing_ok=True)
