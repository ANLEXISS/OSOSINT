import copy
import json
import pathlib
import sys
import time
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'app'))
from model import assess, rules_digest


class SupervisionTests(unittest.TestCase):
    def setUp(self):
        self.now = time.time()
        fixture = pathlib.Path(__file__).parent / 'healthy-snapshot.json'
        self.snapshot = json.loads(fixture.read_text())['snapshot']
        self.snapshot['collected_at'] = self.now
        self.snapshot['validation']['mtime'] = self.now

    def test_synthetic_healthy_fixture(self):
        self.assertEqual(assess(self.snapshot, self.now)['state'], 'ok')

    def test_tor_stopped_is_critical(self):
        self.snapshot['services']['osint-tor-gateway.service']['ActiveState'] = 'inactive'
        result = assess(self.snapshot, self.now)
        self.assertEqual(result['state'], 'critical')
        self.assertEqual(result['snapshot']['tor']['state'], 'unavailable')

    def test_bootstrap_partial(self):
        self.snapshot['tor']['bootstrap'] = 70
        self.assertEqual(assess(self.snapshot, self.now)['snapshot']['tor']['state'], 'partial')

    def test_missing_metrics_never_succeeds(self):
        self.assertEqual(assess({}, self.now)['state'], 'unknown')
        self.assertEqual(assess(self.snapshot, self.now + 100)['state'], 'unknown')

    def test_rule_deletion_is_critical(self):
        self.snapshot['networks']['osint-collect']['rules']['nftables'].pop()
        self.assertEqual(assess(self.snapshot, self.now)['state'], 'critical')

    def test_counter_updates_do_not_change_policy_digest(self):
        rules = self.snapshot['networks']['osint-collect']['rules']
        changed = copy.deepcopy(rules)
        for entry in changed['nftables']:
            if 'counter' in entry:
                entry['counter']['packets'] += 100
        self.assertEqual(rules_digest(rules), rules_digest(changed))

    def test_missing_namespace_is_unknown(self):
        self.snapshot['networks']['osint-collect']['links'] = None
        self.assertEqual(assess(self.snapshot, self.now)['state'], 'unknown')

    def test_unexpected_routing_is_critical(self):
        self.snapshot['networks']['osint-collect']['ipv4_forward'] = '1'
        self.assertEqual(assess(self.snapshot, self.now)['state'], 'critical')

    def test_stale_validation_is_unknown(self):
        self.snapshot['validation']['mtime'] = self.now - 90000
        self.assertEqual(assess(self.snapshot, self.now)['state'], 'unknown')

    def test_wrong_boot_validation_is_unknown(self):
        self.snapshot['validation']['boot_id'] = 'previous-boot'
        self.assertEqual(assess(self.snapshot, self.now)['state'], 'unknown')

    def test_failed_postboot_is_critical(self):
        self.snapshot['services']['osint-postboot-check.service']['ActiveState'] = 'failed'
        self.assertEqual(assess(self.snapshot, self.now)['state'], 'critical')

    def test_gateway_route_loss_is_critical(self):
        self.snapshot['networks']['osint-tor-gw']['routes'] = []
        self.assertEqual(assess(self.snapshot, self.now)['state'], 'critical')

    def test_control_source_failure_is_partial(self):
        self.snapshot['tor']['control_required'] = True
        self.snapshot['tor']['control'] = {'available': False}
        self.assertEqual(assess(self.snapshot, self.now)['snapshot']['tor']['state'], 'partial')

    def test_missing_bootstrap_is_unknown(self):
        self.snapshot['tor']['bootstrap'] = None
        self.assertEqual(assess(self.snapshot, self.now)['snapshot']['tor']['state'], 'unknown')


if __name__ == '__main__':
    unittest.main(verbosity=2)
