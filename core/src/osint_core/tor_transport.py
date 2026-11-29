"""Bounded HTTP retrieval through a fixed Tor SOCKS5 gateway, with remote DNS."""
import http.client
import ipaddress
import socket
import ssl
import time
from urllib.parse import quote, urlsplit

GATEWAY = ('10.77.0.1', 9050)
MAX_BYTES = 1024 * 1024


def validate_url(value):
    if not isinstance(value, str) or len(value) > 4000 or any(ord(char) <= 32 or ord(char) == 127 for char in value):
        raise ValueError('URL invalide')
    parsed = urlsplit(value)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('URL HTTP ou HTTPS publique attendue, sans identifiants')
    hostname = parsed.hostname.rstrip('.')
    if not hostname or '%' in hostname or '\\' in hostname:
        raise ValueError('Nom de destination invalide')
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        if '.' not in hostname or hostname.lower().endswith(('.localhost', '.local', '.internal')) or hostname.lower() == 'localhost':
            raise ValueError('Destination locale interdite')
        hostname.encode('idna')
    else:
        if address.version != 4 or not address.is_global:
            raise ValueError('Adresse locale ou IPv6 interdite')
    if parsed.port not in (None, 80 if parsed.scheme == 'http' else 443):
        raise ValueError('Seuls les ports HTTP et HTTPS standards sont pris en charge')
    if parsed.fragment:
        raise ValueError('Retirer le fragment de l’URL')
    return value


def _read_exact(connection, count):
    chunks = bytearray()
    while len(chunks) < count:
        chunk = connection.recv(count - len(chunks))
        if not chunk:
            raise OSError('Connexion SOCKS interrompue')
        chunks.extend(chunk)
    return bytes(chunks)


def _proxy():
    connection = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        connection.settimeout(30)
        # This is the sole IP connection in the collector transport.
        connection.connect(GATEWAY)
        connection.sendall(b'\x05\x01\x00')
        if _read_exact(connection, 2) != b'\x05\x00':
            raise OSError('Passerelle Tor SOCKS indisponible')
        return connection
    except BaseException:
        connection.close()
        raise


def probe():
    try:
        connection = _proxy()
    except OSError:
        return False
    connection.close()
    return True


def _tunnel(hostname, port):
    connection = _proxy()
    try:
        host = hostname.encode('idna')
        if len(host) > 255:
            raise ValueError('Nom de destination trop long')
        connection.sendall(b'\x05\x01\x00\x03' + bytes([len(host)]) + host + port.to_bytes(2, 'big'))
        version, code, reserved, address_type = _read_exact(connection, 4)
        if version != 5 or code != 0 or reserved != 0:
            raise OSError('Tor a refusé la destination')
        lengths = {1: 4, 4: 16}
        count = _read_exact(connection, 1)[0] if address_type == 3 else lengths.get(address_type)
        if count is None:
            raise OSError('Réponse SOCKS invalide')
        _read_exact(connection, count + 2)
        return connection
    except BaseException:
        connection.close()
        raise


def fetch(url):
    validate_url(url)
    parsed = urlsplit(url)
    hostname = parsed.hostname.encode('idna').decode('ascii')
    secure = parsed.scheme == 'https'
    port = 443 if secure else 80

    class Connection(http.client.HTTPConnection):
        def connect(self):
            self.sock = _tunnel(hostname, port)
            if secure:
                try:
                    self.sock = ssl.create_default_context().wrap_socket(self.sock, server_hostname=hostname)
                except BaseException:
                    self.sock.close()
                    self.sock = None
                    raise

    connection = Connection(hostname, port=port, timeout=30)
    started = time.monotonic()
    try:
        path = quote(parsed.path or '/', safe="/%:@!$&'()*+,;=-._~")
        if parsed.query:
            path += '?' + quote(parsed.query, safe="/?%:@!$&'()*+,;=-._~")
        connection.request('GET', path, headers={'User-Agent': 'OSINT-Core/0.1', 'Accept-Encoding': 'identity',
                                                  'Connection': 'close'})
        response = connection.getresponse()
        length = response.getheader('Content-Length')
        if length is not None and int(length) > MAX_BYTES:
            raise ValueError('Document supérieur à la limite de 1 Mio')
        content = bytearray()
        while True:
            if time.monotonic() - started > 90:
                raise TimeoutError('Durée maximale de collecte dépassée')
            chunk = response.read(min(65536, MAX_BYTES + 1 - len(content)))
            if not chunk:
                break
            content.extend(chunk)
            if len(content) > MAX_BYTES:
                raise ValueError('Document supérieur à la limite de 1 Mio')
        if response.length not in (None, 0):
            raise http.client.IncompleteRead(bytes(content), response.length)
        return {'content': bytes(content), 'status': response.status,
                'headers': list(response.getheaders()), 'url': url}
    finally:
        connection.close()
