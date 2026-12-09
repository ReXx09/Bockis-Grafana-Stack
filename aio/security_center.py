"""Read-only security inventory and bounded, local management audit trail."""
from concurrent.futures import ThreadPoolExecutor
import ipaddress
import json
import os
from pathlib import Path
import stat
import threading
import time

from .adaptive import atomic_json
from .services import SERVICE_DEFINITIONS

ROUTES = frozenset({
    '/api/setup', '/api/install', '/api/reinstall', '/api/manager/update', '/api/dashboard-catalog/archive', '/api/dashboard-catalog/organize', '/api/dashboard-catalog/restore', '/api/dashboard-home', '/api/alert-rules/create', '/api/host-watch', '/api/host-watch/rule',
    '/api/dashboard/v4', '/api/config/telegraf', '/api/jobs', '/api/energy-settings',
    '/api/inventory', '/api/inventory/host-modes', '/api/inventory/host-dashboard',
    '/api/inventory/agent-template', '/api/install-profile/preview',
    '/api/backup-schedule', '/api/backup/dashboards',
} | {f'/api/stack/{a}' for a in ('start','stop','restart','update')}
  | {f'/api/services/{s}/{a}' for s in SERVICE_DEFINITIONS for a in ('start','stop','restart','update')})

class Audit:
    """HTTP responses only; job completion remains in Jobs. No request values or identities."""
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.failed = False
        self.events = []
        try:
            if self.path.is_symlink():
                raise ValueError('symlink')
            rows = json.loads(self.path.read_text())
            if not isinstance(rows, list) or len(rows) > 500 or any(
                not isinstance(r, dict) or set(r) != {'time','action','status'} or
                type(r['time']) is not int or r['action'] not in ROUTES or
                type(r['status']) is not int or not 100 <= r['status'] <= 599 for r in rows):
                raise ValueError('invalid audit')
            self.events = rows
            self.path.chmod(0o600)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError):
            self.failed = True

    def record(self, action, status):
        if action not in ROUTES:
            return
        with self.lock:
            if self.failed:
                return
            rows = (self.events + [{'time':int(time.time()), 'action':action, 'status':int(status)}])[-500:]
            try:
                if self.path.is_symlink():
                    raise ValueError('symlink')
                atomic_json(self.path, rows)
                self.events = rows
            except (OSError, ValueError):
                # Preserve old evidence, expose failure; do not misreport the operation outcome.
                self.failed = True

    def snapshot(self):
        with self.lock:
            return {'available':not self.failed, 'events':list(reversed(self.events))}


def token_for(config, purpose):
    env, key = {
        'grafana':('AIO_GRAFANA_INFLUX_READ_TOKEN','grafana_influx_read_token'),
        'telegraf':('AIO_TELEGRAF_INFLUX_WRITE_TOKEN','telegraf_influx_write_token'),
        'manager':('AIO_ADAPTIVE_INFLUX_READ_TOKEN','adaptive_influx_read_token'),
    }[purpose]
    return os.getenv(env) or config.get(key) or config.get('influx_admin_token') or ''


def private_file(path):
    """Protect a manager-owned file, never follow a symlink."""
    if path.is_symlink():
        raise ValueError('Geheimnisdatei darf kein Symlink sein')
    if path.exists():
        if not path.is_file():
            raise ValueError('Geheimnisdatei ist keine reguläre Datei')
        path.chmod(0o600)


def exposure(host):
    try:
        return 'loopback' if ipaddress.ip_address(host).is_loopback else 'external'
    except ValueError:
        return 'external' if host in ('', '0.0.0.0', '::') else 'unknown'


def inspect_service(docker, service):
    name = 'bocki-grafana-aio' if service == 'manager' else 'bocki-aio-'+service
    try:
        data = docker.inspect(name)
        hc = data.get('HostConfig')
        if not isinstance(hc, dict):
            raise ValueError('missing config')
        bindings = hc.get('PortBindings')
        network_mode = hc.get('NetworkMode')
        # Host networking bypasses PortBindings, never treat as isolated.
        published = []
        if isinstance(bindings, dict):
            for port, values in bindings.items():
                if not isinstance(port, str) or not port.split('/')[0].isdigit() or port.split('/')[-1] not in ('tcp','udp'):
                    continue
                for item in values or []:
                    if not isinstance(item, dict):
                        continue
                    published.append({'port':port, 'scope':exposure(item.get('HostIp',''))})
        mounts = data.get('Mounts') or []
        binds = hc.get('Binds') or []
        socket = any(isinstance(m,dict) and (m.get('Source') == '/var/run/docker.sock' or m.get('Destination') == '/var/run/docker.sock') for m in mounts) or any(isinstance(b,str) and '/var/run/docker.sock' in b.split(':')[:2] for b in binds)
        return {'service':service, 'status':'observed', 'ports':published,
                'port_config_known':isinstance(bindings,dict) or ('PortBindings' in hc and bindings is None),
                'host_network':network_mode=='host' if isinstance(network_mode,str) else None, 'socket':socket if ('Mounts' in data or 'Binds' in hc) else None,
                'privileged':hc.get('Privileged') if type(hc.get('Privileged')) is bool else None}
    except Exception:
        return {'service':service,'status':'unknown'}


def report(manager):
    config = dict(manager.config)
    admin = config.get('influx_admin_token') or ''
    values = {p:token_for(config,p) for p in ('manager','grafana','telegraf')}
    # Distinct credentials are not proof of actual InfluxDB authorization or active config.
    tokens = {p: ('missing' if not v else 'admin-fallback' if v == admin else 'separate-configured') for p,v in values.items()}
    duplicate = bool(values['telegraf'] and values['telegraf'] in (values['manager'], values['grafana']))
    paths = [('Manager-Konfiguration',manager.config_path),('Manager-Passwort',manager.data_dir/'admin_password.txt'),('Telegraf-Konfiguration',manager.data_dir/'generated/telegraf.conf'),('Grafana-Datenquelle',manager.data_dir/'generated/grafana-datasource.yml'),('Host-Telegraf-Konfiguration',Path(config['host_data_dir'])/'telegraf.custom.conf'),('Host-Telegraf generiert',Path(config['host_data_dir'])/'generated/telegraf.conf'),('Host-Grafana-Datenquelle',Path(config['host_data_dir'])/'generated/grafana-datasource.yml')]
    permissions = []
    for name,path in paths:
        try:
            s = path.lstat()
            state = 'private' if stat.S_ISREG(s.st_mode) and not s.st_mode & 0o077 else 'review'
        except FileNotFoundError:
            state = 'missing'
        except OSError:
            state = 'unknown'
        permissions.append({'name':name,'state':state})
    with ThreadPoolExecutor(max_workers=6) as pool:
        services = list(pool.map(lambda s: inspect_service(manager.docker,s), ('manager',*SERVICE_DEFINITIONS)))
    return {'checked_at':int(time.time()),'tokens':tokens,'read_write_duplicate':duplicate,
            'permissions':permissions,'services':services,'audit_available':manager.audit.snapshot()['available']}
