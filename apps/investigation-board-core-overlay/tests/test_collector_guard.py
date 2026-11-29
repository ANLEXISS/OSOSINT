"""The Tor worker refuses stale validation and the wrong network namespace."""
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from tools import core_collect_worker as worker


class CollectorGuardTests(unittest.TestCase):
    def content(self, path):
        files = {
            '/etc/osint/network-validated': json.dumps({'schema': 1, 'hashes': {
                '/fixture/config': hashlib.sha256(b'validated').hexdigest()}}),
            '/etc/osint/current-netns': '123',
            '/fixture/config': 'validated',
        }
        return files[str(path)]

    def test_wrong_namespace_is_refused(self):
        with patch.object(Path, 'read_text', lambda path: self.content(path)), patch.object(Path, 'read_bytes', return_value=b'validated'), patch.object(
                worker.os, 'stat', return_value=SimpleNamespace(st_ino=999)):
            with self.assertRaisesRegex(RuntimeError, 'namespace'):
                worker.verify_confinement()

    def test_modified_configuration_is_refused(self):
        with patch.object(Path, 'read_text', lambda path: self.content(path)), patch.object(Path, 'read_bytes', return_value=b'modified'):
            with self.assertRaisesRegex(RuntimeError, 'modifiée'):
                worker.verify_confinement()

    def test_expected_namespace_and_validated_files(self):
        with patch.object(Path, 'read_text', lambda path: self.content(path)), patch.object(Path, 'read_bytes', return_value=b'validated'), patch.object(
                worker.os, 'stat', return_value=SimpleNamespace(st_ino=123)):
            worker.verify_confinement()
