"""Interpret observations without treating missing evidence as success."""
import copy
import hashlib
import json


def normalized_rules(document):
    def clean(value):
        if isinstance(value, list):
            return [clean(item) for item in value]
        if isinstance(value, dict):
            return {
                key: clean(item) for key, item in value.items()
                if key not in {'handle', 'packets', 'bytes', 'metainfo'}
            }
        return value
    entries = [item for item in document.get('nftables', []) if 'metainfo' not in item]
    return clean(entries)


def rules_digest(document):
    raw = json.dumps(normalized_rules(document), sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(raw.encode()).hexdigest()


def assess(snapshot, now, stale_seconds=45, test_max_age=86400):
    result = copy.deepcopy(snapshot)
    checks = []

    def check(name, state, detail):
        checks.append({'name': name, 'state': state, 'detail': detail})

    if not snapshot or now - snapshot.get('collected_at', 0) > stale_seconds:
        return {'state': 'unknown', 'checks': [], 'reason': 'Mesures absentes ou périmées', 'snapshot': result}
    for name in ('host', 'osint-collect', 'osint-tor-gw'):
        network = snapshot.get('networks', {}).get(name, {})
        rules = network.get('rules')
        expected = snapshot.get('expected_rules', {}).get(name)
        if rules is None or expected is None:
            check('rules_' + name, 'unknown', 'Règles ou référence indisponibles')
        else:
            valid = rules_digest(rules) == expected
            check('rules_' + name, 'ok' if valid else 'critical', 'Conformité au modèle validé' if valid else 'Modification inattendue des règles')
        if name != 'host':
            links = network.get('links')
            routes = network.get('routes')
            if links is None or routes is None:
                check('network_' + name, 'unknown', 'Namespace inaccessible')
            else:
                required = 'oc0' if name == 'osint-collect' else 'ot0'
                valid = any(link.get('ifname') == required and 'UP' in link.get('flags', []) for link in links)
                defaults = [route for route in routes if route.get('dst') == 'default']
                gateway = '10.77.0.1' if name == 'osint-collect' else '10.0.2.2'
                device = 'oc0' if name == 'osint-collect' else 'tap0'
                valid = valid and len(defaults) == 1 and defaults[0].get('gateway') == gateway and defaults[0].get('dev') == device
                if name == 'osint-tor-gw':
                    valid = valid and any(link.get('ifname') == 'tap0' and 'UP' in link.get('flags', []) for link in links)
                check('network_' + name, 'ok' if valid else 'critical', 'Interfaces et routes vérifiées')
            isolation = (network.get('ipv4_forward'), network.get('ipv6_disabled'))
            isolation_state = 'unknown' if None in isolation else ('ok' if isolation == ('0', '1') else 'critical')
            check('isolation_' + name, isolation_state, 'Routage IPv4 désactivé et IPv6 désactivé')
    mismatches = snapshot.get('config_mismatches')
    check('configuration', 'unknown' if mismatches is None else ('critical' if mismatches else 'ok'), mismatches)
    report = snapshot.get('validation')
    if not report:
        check('leak_test', 'unknown', 'Aucun rapport vérifiable')
    elif report.get('status') != 'PASS':
        check('leak_test', 'critical', 'Dernier contrôle en échec')
    elif report.get('boot_id') != snapshot.get('boot_id') or now - report.get('mtime', 0) > test_max_age:
        check('leak_test', 'unknown', 'Rapport ancien ou issu d’un autre démarrage')
    else:
        check('leak_test', 'ok', {'timestamp': report['mtime'], 'path': report['path']})
    tor = snapshot.get('tor', {})
    active = snapshot.get('services', {}).get('osint-tor-gateway.service', {}).get('ActiveState')
    listeners = tor.get('listeners', {})
    if active is None:
        tor_state = 'unknown'
    elif active != 'active':
        tor_state = 'unavailable'
    elif tor.get('bootstrap') is None or not listeners:
        tor_state = 'unknown'
    elif tor['bootstrap'] < 100 or not all(listeners.get(port) for port in ('9050', '9040', '5353')):
        tor_state = 'partial'
    else:
        tor_state = 'operational'
    if tor_state == 'operational' and tor.get('control_required'):
        control = tor.get('control', {})
        if not control.get('available') or not any(circuit.get('state') == 'BUILT' for circuit in control.get('circuits', [])):
            tor_state = 'partial'
    result['tor'] = dict(tor, state=tor_state)
    check('tor', {'operational': 'ok', 'partial': 'warning', 'unavailable': 'critical', 'unknown': 'unknown'}[tor_state], 'Bootstrap et ports locaux. La sortie Tor est couverte par le dernier test horodaté.')
    for name in ('ssh.service', 'tailscaled.service', 'osint-network.service', 'osint-host-guard.service', 'osint-spiderfoot.service'):
        state = snapshot.get('services', {}).get(name, {}).get('ActiveState')
        severity = 'critical' if name in ('osint-network.service', 'osint-host-guard.service') else 'warning'
        check(name, 'unknown' if state is None else ('ok' if state == 'active' else severity), state)
    postboot = snapshot.get('services', {}).get('osint-postboot-check.service', {}).get('ActiveState')
    check('postboot', 'unknown' if postboot is None else ('ok' if postboot == 'active' else 'critical' if postboot == 'failed' else 'warning'), postboot)
    states = {item['state'] for item in checks}
    overall = next((state for state in ('critical', 'unknown', 'warning') if state in states), 'ok')
    return {'state': overall, 'checks': checks, 'snapshot': result, 'reason': 'Contrôles explicites et rapport de non-contournement horodaté'}
