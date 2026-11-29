import http.client
import io
import unittest
from unittest.mock import patch

from osint_core import tor_transport as transport


class FakeSocket:
    def __init__(self, reply=b'\x05\x00\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00',
                 http=b'HTTP/1.1 200 OK\r\nContent-Length: 4\r\nConnection: close\r\n\r\ntest'):
        self.reply = io.BytesIO(reply)
        self.http = http
        self.sent = []
        self.closed = False
        self.address = None

    def settimeout(self, value):
        pass

    def connect(self, address):
        self.address = address

    def sendall(self, data):
        self.sent.append(bytes(data))

    def recv(self, size):
        return self.reply.read(size)

    def makefile(self, mode):
        return io.BytesIO(self.http)

    def close(self):
        self.closed = True


class TorTransportTests(unittest.TestCase):
    def test_remote_dns_and_only_gateway_connection(self):
        connection = FakeSocket()
        with patch.object(transport.socket, 'socket', return_value=connection) as factory, patch.object(
                transport.socket, 'getaddrinfo', side_effect=AssertionError('Direct DNS forbidden')):
            result = transport.fetch('http://example.invalid/path')
        self.assertEqual(result['content'], b'test')
        self.assertEqual(connection.address, transport.GATEWAY)
        self.assertEqual(factory.call_count, 1)
        self.assertIn(b'example.invalid', connection.sent[1])
        self.assertEqual(connection.sent[1][:4], b'\x05\x01\x00\x03')
        self.assertTrue(connection.closed)

    def test_socks_failure_and_partial_reply_have_no_fallback(self):
        for reply in (b'', b'\x05\xff', b'\x05\x00\x05\x01\x00\x01'):
            with self.subTest(reply=reply):
                connection = FakeSocket(reply=reply)
                with patch.object(transport.socket, 'socket', return_value=connection) as factory:
                    with self.assertRaises(OSError):
                        transport.fetch('http://example.invalid/')
                self.assertEqual(factory.call_count, 1)
                self.assertTrue(connection.closed)

    def test_redirects_are_preserved_and_limits_are_enforced(self):
        response = b'HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/\r\nContent-Length: 0\r\n\r\n'
        with patch.object(transport.socket, 'socket', return_value=FakeSocket(http=response)) as factory:
            self.assertEqual(transport.fetch('http://example.invalid/')['status'], 302)
            self.assertEqual(factory.call_count, 1)
        response = b'HTTP/1.1 200 OK\r\nContent-Length: 1048577\r\n\r\n'
        with patch.object(transport.socket, 'socket', return_value=FakeSocket(http=response)):
            with self.assertRaisesRegex(ValueError, 'limite'):
                transport.fetch('http://example.invalid/')

    def test_truncated_document_is_rejected(self):
        response = b'HTTP/1.1 200 OK\r\nContent-Length: 20\r\n\r\nshort'
        with patch.object(transport.socket, 'socket', return_value=FakeSocket(http=response)):
            with self.assertRaises(http.client.IncompleteRead):
                transport.fetch('http://example.invalid/')

    def test_private_destinations_and_credentials_rejected_before_connect(self):
        urls = ('http://127.0.0.1/', 'http://10.0.0.1/', 'http://[::1]/', 'http://host.local/',
                'file:///etc/passwd', 'http://user:password@example.org/', 'http://example.org:8080/')
        with patch.object(transport.socket, 'socket', side_effect=AssertionError('Unexpected connection')):
            for url in urls:
                with self.subTest(url=url), self.assertRaises(ValueError):
                    transport.fetch(url)
