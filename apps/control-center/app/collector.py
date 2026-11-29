"""Fixed read-only collection. No HTTP server and no command input."""
import hashlib
import json
import os
import pathlib
import re
import subprocess
import time
from tor_control import collect as collect_tor_control

BASE = pathlib.Path('/etc/osint/control-center')
OUTPUT = pathlib.Path('/run/osint-control-center-metrics/snapshot.json')
SERVICES = (
    'osint-tor-gateway.service', 'osint-tor-uplink.service', 'osint-network.service',
    'osint-host-guard.service', 'osint-spiderfoot.service', 'osint-postboot-check.service',
    'ssh.service', 'tailscaled.service', 'nftables.service', 'xrdp.service',
)


def command(arguments, namespace=None, structured=False):
    if namespace:
        arguments = ['/usr/bin/nsenter', '--net=/run/netns/' + namespace, '--'] + arguments
    completed = subprocess.run(arguments, capture_output=True, text=True, timeout=8, check=True)
    return json.loads(completed.stdout) if structured else completed.stdout.strip()


def gather():
    errors = []

    def read(label, arguments, namespace=None, structured=False):
        try:
            return command(arguments, namespace, structured)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            errors.append({'source': label, 'error': str(error)[:300]})
            return None

    baseline = json.loads((BASE / 'expected.json').read_text())
    manifest = json.loads(pathlib.Path('/etc/osint/network-validated').read_text())
    boot_id = pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    networks = {}
    for name in ('host', 'osint-collect', 'osint-tor-gw'):
        namespace = None if name == 'host' else name
        rules_command = ['/usr/sbin/nft', '-j', 'list', 'ruleset']
        if name == 'host':
            rules_command = ['/usr/sbin/nft', '-j', 'list', 'table', 'inet', 'osint_host_guard']
        networks[name] = {
            'rules': read(name + '/nft', rules_command, namespace, True),
            'links': read(name + '/links', ['/usr/sbin/ip', '-j', '-s', 'address', 'show'], namespace, True),
            'routes': read(name + '/routes', ['/usr/sbin/ip', '-j', 'route', 'show', 'table', 'all'], namespace, True),
            'connections': read(name + '/connections', ['/usr/bin/ss', '-H', '-tunap'], namespace),
        }
        if name == 'host':
            networks[name]['display_rules'] = read('host/all_rules', ['/usr/sbin/nft', '-j', 'list', 'ruleset'], structured=True)
        if namespace:
            networks[name]['ipv4_forward'] = read(name + '/forward', ['/usr/sbin/sysctl', '-n', 'net.ipv4.ip_forward'], namespace)
            networks[name]['ipv6_disabled'] = read(name + '/ipv6', ['/usr/sbin/sysctl', '-n', 'net.ipv6.conf.all.disable_ipv6'], namespace)
    services = {}
    for service in SERVICES:
        raw = read(service, ['/usr/bin/systemctl', 'show', service, '--property=ActiveState,SubState,MainPID,ActiveEnterTimestamp,ExecMainStartTimestamp,NRestarts,Result,InvocationID,ActiveEnterTimestampMonotonic'])
        services[service] = dict(line.split('=', 1) for line in raw.splitlines() if '=' in line) if raw is not None else {}
    mismatches = []
    for filename, expected in manifest['hashes'].items():
        try:
            actual = hashlib.sha256(pathlib.Path(filename).read_bytes()).hexdigest()
            if actual != expected:
                mismatches.append(filename)
        except OSError:
            mismatches.append(filename)
    validation = None
    report_path = manifest.get('reboot_validation', {}).get('report') or manifest.get('report')
    if report_path:
        try:
            path = pathlib.Path(report_path)
            report = json.loads(path.read_text())
            validation = {'path': str(path), 'mtime': path.stat().st_mtime, 'status': report.get('status'), 'boot_id': report.get('boot_id')}
        except (OSError, ValueError) as error:
            errors.append({'source': 'validation', 'error': str(error)[:300]})
    invocation = services['osint-tor-gateway.service'].get('InvocationID')
    tor_log = read('tor/journal', ['/usr/bin/journalctl', '-b', '_SYSTEMD_INVOCATION_ID=' + invocation, '-n', '120', '-o', 'cat', '--no-pager']) if invocation else None
    bootstrap = None
    tor_errors = []
    if tor_log is not None:
        percentages = re.findall(r'Bootstrapped (\d+)%', tor_log)
        bootstrap = int(percentages[-1]) if percentages else None
        tor_errors = [line[:400] for line in tor_log.splitlines() if '[warn]' in line.lower() or '[err]' in line.lower()][-8:]
    sockets = read('tor/listeners', ['/usr/bin/ss', '-H', '-lntu'], 'osint-tor-gw')
    listeners = {port: bool(re.search(r'10\.77\.0\.1:' + port + r'\s', sockets)) for port in ('9050', '9040', '5353')} if sockets is not None else {}
    control_required = (BASE / 'tor-control-required').exists()
    control = collect_tor_control() if control_required else {'available': False, 'error': 'Non configuré'}
    if control.get('available') and control.get('bootstrap') is not None:
        bootstrap = control['bootstrap']
    resolver = pathlib.Path('/etc/resolv.conf').read_text()
    return {
        'schema': 1, 'collected_at': time.time(), 'boot_id': boot_id,
        'uptime_seconds': float(pathlib.Path('/proc/uptime').read_text().split()[0]),
        'networks': networks, 'services': services, 'config_mismatches': mismatches,
        'expected_rules': baseline['rules'], 'validation': validation,
        'tor': {'bootstrap': bootstrap, 'listeners': listeners, 'errors': tor_errors,
                'control': control, 'control_required': control_required,
                'circuits': control.get('circuits'),
                'circuits_reason': 'États lus par ControlSocket authentifié.' if control.get('available') else 'Circuits indéterminés. ControlSocket absent ou indisponible.',
                'started_at': services['osint-tor-gateway.service'].get('ExecMainStartTimestamp')},
        'resolvers': {'administration': resolver, 'collection': pathlib.Path('/opt/osint/network/config/resolv.conf').read_text()},
        'errors': errors,
    }


def main():
    os.umask(0o027)
    while True:
        started = time.monotonic()
        try:
            snapshot = gather()
            temporary = OUTPUT.with_suffix('.tmp')
            temporary.write_text(json.dumps(snapshot, ensure_ascii=False))
            os.chmod(temporary, 0o640)
            os.replace(temporary, OUTPUT)
        except Exception as error:
            print(json.dumps({'collector_error': str(error)}), flush=True)
        time.sleep(max(1, 15 - (time.monotonic() - started)))


if __name__ == '__main__':
    main()
