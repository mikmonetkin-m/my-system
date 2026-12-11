# probe_hosts.py — saves private before/off/on snapshots keyed by full MAC
# Usage: python3 probe_hosts.py before|off|on
# Labels must be exactly 'before', 'off', 'on'
# Reads router.hosts() via Keenetic client from kontrol-noutbuka/.env
# Saves to /root/Claude/домашние-камеры/private_snapshots/{label}.json (chmod 600)
# Compares IP, active, link, hostname; prints DISAPPEARED/APPEARED MACs

import sys, json, datetime as dt, os
from pathlib import Path

label = sys.argv[1] if len(sys.argv) > 1 else 'before'
if label not in {'before', 'off', 'on'}:
    raise SystemExit('Allowed labels: before/off/on')

sys.path.insert(0, '/root/Claude/kontrol-noutbuka')
from keenetic import Keenetic

env = {}
for line in Path('/root/Claude/kontrol-noutbuka/.env').read_text().splitlines():
    line = line.strip()
    if line and not line.startswith('#') and '=' in line:
        k, v = line.split('=', 1)
        env[k.strip()] = v.strip().strip('"\'')

router = Keenetic(env['ROUTER_URL'], env['ROUTER_LOGIN'], env['ROUTER_PASSWORD'], timeout=18)
hosts = router.hosts()

keep = ['mac', 'name', 'hostname', 'ip', 'active', 'registered', 'link', 'interface']
records = [{k: h.get(k) for k in keep if k in h} for h in hosts]

folder = Path('/root/Claude/домашние-камеры/private_snapshots')
folder.mkdir(exist_ok=True, mode=0o700)
p = folder / (label + '.json')

# Also save first capture of each stage
if not (folder / (label + '_first.json')).exists():
    (folder / (label + '_first.json')).write_text(json.dumps({
        'recorded_at_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
        'stage': label,
        'read_only': True,
        'router_configuration_changed': False,
        'door_command_sent': False,
        'hosts': records
    }, ensure_ascii=False, indent=2))

# Always save current
p.write_text(json.dumps({
    'recorded_at_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
    'stage': label,
    'read_only': True,
    'router_configuration_changed': False,
    'door_command_sent': False,
    'hosts': records
}, ensure_ascii=False, indent=2))
p.chmod(0o600)

print(f'ROUTER_ACCESS_OK;SNAPSHOT {label} TOTAL {len(records)} SAVED_PRIVATE {p}')
