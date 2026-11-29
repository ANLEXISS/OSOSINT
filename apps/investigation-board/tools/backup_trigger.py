"""Ask the running, unlocked server to snapshot without transferring its key."""
import http.client
import json
import socket


class LocalConnection(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect('/run/osint-investigation-board.sock')


connection = LocalConnection('localhost', timeout=1800)
try:
    connection.request('POST', '/internal/backup', body=b'{}', headers={'Content-Type': 'application/json'})
    response = connection.getresponse()
    result = json.loads(response.read())
    if response.status != 200:
        raise SystemExit('Échec de sauvegarde interne, HTTP ' + str(response.status))
    print(json.dumps(result, ensure_ascii=False))
finally:
    connection.close()
