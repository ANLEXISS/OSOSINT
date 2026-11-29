import io
import pathlib
import sys
import unittest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'app'))
from tor_control import reply, summarize


class TorControlTests(unittest.TestCase):
    def test_multiline_and_privacy(self):
        message = b'250+circuits=\r\n..dot\r\n.\r\n250-traffic/read=100\r\n250 OK\r\n'
        self.assertEqual(reply(io.BytesIO(message)), {'circuits': '.dot', 'traffic/read': '100'})
        result = summarize({'circuit-status': '7 BUILT $PRIVATE1,$PRIVATE2 PURPOSE=GENERAL', 'orconn-status': '$PRIVATE1 CONNECTED', 'status/bootstrap-phase': 'NOTICE BOOTSTRAP PROGRESS=100 TAG=done', 'traffic/read': '12'})
        self.assertEqual(result['circuits'], [{'id': '7', 'state': 'BUILT'}])
        self.assertEqual(result['bootstrap'], 100)
        self.assertNotIn('PRIVATE', str(result))

    def test_error_reply_rejected(self):
        with self.assertRaises(ValueError):
            reply(io.BytesIO(b'515 Authentication failed\r\n'))

    def test_truncated_reply_rejected(self):
        with self.assertRaises(ValueError):
            reply(io.BytesIO(b'250+circuits=\r\ntruncated'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
