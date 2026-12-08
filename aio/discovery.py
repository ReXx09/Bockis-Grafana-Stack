"""Read-only per-host metric inventory. No network scans or remote installation."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
import http.client
import io
import json
import os
import re
import threading
import time
from urllib.parse import urlencode

from .adaptive import atomic_json, request, checked
from .dashboards import v4, hardware

INTERVAL = 300
WINDOW = 900
MAX_HOSTS = 512
SYSTEM = {'cpu/usage_idle', 'mem/used_percent', 'system/uptime'}
MODULE_FIELDS = {**v4.FIELDS, **hardware.FIELDS}
MODULE_LABELS = {**v4.LABELS, **hardware.LABELS}
FIELDS = SYSTEM | (set().union(*map(set, MODULE_FIELDS.values())) - {'loki/filterlog'})
HOSTNAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z')


def valid_host(host):
    return isinstance(host, str) and 0 < len(host) <= 128 and all(c.isprintable() for c in host)


def flux_string(value):
    # Flux supports string interpolation; reject it instead of inserting executable expressions.
    if not isinstance(value, str) or not value or '${' in value or any(ord(c) < 32 for c in value):
        raise ValueError('Ungültiger Bucket')
    return json.dumps(value, ensure_ascii=False)


def scope(config):
    return [config.get('organization', ''), config.get('bucket', '')]


def parse_inventory(raw, now):
    result = {}
    header = None
    for row in csv.reader(io.StringIO(raw.decode('utf-8')), strict=True):
        if not row or row[0].startswith('#'):
            continue
        if 'error' in row and 'reference' in row:
            raise ValueError('Flux-Abfrage fehlgeschlagen')
        if {'host', '_measurement', '_field', '_time'}.issubset(row):
            header = row
            continue
        if not header or len(row) != len(header):
            raise ValueError('Ungültige CSV-Antwort')
        d = dict(zip(header, row))
        host, field = d['host'], d['_measurement'] + '/' + d['_field']
        if not valid_host(host) or field not in FIELDS:
            raise ValueError('Unerwartete Metrik')
        timestamp = datetime.fromisoformat(d['_time'].replace('Z', '+00:00'))
        if timestamp.tzinfo is None:
            raise ValueError('Zeitzone fehlt')
        stamp = int(timestamp.timestamp())
        if stamp < now - WINDOW or stamp > now:
            raise ValueError('Messzeitpunkt außerhalb des Abfragefensters')
        fields = result.setdefault(host, {})
        fields[field] = max(stamp, fields.get(field, 0))
        if len(result) > MAX_HOSTS:
            raise ValueError('Inventargrenze überschritten')
    return result


def probe(config, now):
    token = os.getenv('AIO_ADAPTIVE_INFLUX_READ_TOKEN') or config.get('adaptive_influx_read_token') or config.get('influx_admin_token')
    if not token:
        raise ValueError('Kein InfluxDB-Lesetoken')
    clauses = ' or '.join(f'(r._measurement == {flux_string(m)} and r._field == {flux_string(f)})' for m, f in (k.split('/') for k in sorted(FIELDS)))
    # Explicit time bounds prevent future-dated samples being treated as fresh.
    start = datetime.fromtimestamp(now-WINDOW, timezone.utc).isoformat().replace('+00:00','Z')
    end = datetime.fromtimestamp(now+1, timezone.utc).isoformat().replace('+00:00','Z')
    query = (f'from(bucket: {flux_string(config["bucket"])}) |> range(start: {start}, stop: {end})'
             f' |> filter(fn: (r) => exists r.host and ({clauses}))'
             ' |> keep(columns: ["host", "_measurement", "_field", "_time"])'
             ' |> group(columns: ["host", "_measurement", "_field"])'
             ' |> sort(columns: ["_time"], desc: true) |> limit(n: 1)')
    code, raw = request('influxdb', 8086, '/api/v2/query?' + urlencode({'org': config['organization']}), method='POST',
                        headers={'Authorization': 'Token ' + token, 'Content-Type': 'application/vnd.flux', 'Accept': 'application/csv'}, body=query.encode())
    return parse_inventory(checked(code, raw), now)


def role_hint(host):
    name = host.lower()
    if name == 'bocki-aio' or name.startswith('unraid'):
        return 'Unraid (Namenshinweis)'
    if name.startswith(('raspi','raspberry')):
        return 'Raspberry Pi (Namenshinweis)'
    if name.startswith('opnsense'):
        return 'OPNsense (Namenshinweis)'
    return 'Nicht zugeordnet'


def agent_template(payload):
    """Portable native Linux template; all output secrets supplied locally via environment."""
    if set(payload) != {'host', 'profile'} or not isinstance(payload['host'],str) or not HOSTNAME.fullmatch(payload['host']):
        raise ValueError('Hostname: 1–128 Zeichen, nur Buchstaben, Zahlen, Punkt, Bindestrich, Unterstrich')
    if payload['profile'] not in ('basic', 'storage', 'docker', 'nvidia', 'zfs'):
        raise ValueError('Unbekanntes Agent-Profil')
    text = f'''# Native Linux installation. Environment must be set in Telegraf's service.
[agent]
  hostname = "{payload['host']}"
  interval = "10s"
  omit_hostname = false

[[outputs.influxdb_v2]]
  urls = ["${{INFLUX_URL}}"]
  token = "${{INFLUX_WRITE_TOKEN}}"
  organization = "${{INFLUX_ORG}}"
  bucket = "${{INFLUX_BUCKET}}"

[[inputs.cpu]]
  percpu = false
  totalcpu = true
[[inputs.mem]]
[[inputs.system]]
[[inputs.net]]
'''
    if payload['profile'] in ('storage','docker','nvidia','zfs'):
        text += '\n[[inputs.disk]]\n  ignore_fs = ["tmpfs", "devtmpfs", "overlay"]\n[[inputs.diskio]]\n'
    if payload['profile'] == 'docker':
        text += '\n# Docker socket grants extensive host privileges. Enable only on trusted agents.\n[[inputs.docker]]\n  endpoint = "unix:///var/run/docker.sock"\n'
    if payload['profile'] == 'nvidia':
        text += '\n# Requires native NVIDIA driver and accessible nvidia-smi.\n[[inputs.nvidia_smi]]\n  startup_error_behavior = "ignore"\n'
    if payload['profile'] == 'zfs':
        text += '\n# Requires a native Linux/FreeBSD host with ZFS.\n[[inputs.zfs]]\n  kstatMetrics = ["arcstats"]\n'
    return text


class Inventory:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.invalid = False
        self.state = dict(enabled=False, scope=[], hosts={}, checked_at=0, error='')
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if (not isinstance(data, dict) or set(data) != set(self.state) or type(data['enabled']) is not bool
                or not isinstance(data['scope'], list) or len(data['scope']) not in (0,2) or any(not isinstance(s,str) for s in data['scope'])
                or type(data['checked_at']) is not int or data['checked_at'] < 0 or not isinstance(data['error'],str)
                or not isinstance(data['hosts'],dict) or len(data['hosts']) > MAX_HOSTS
                or any(not valid_host(h) or not isinstance(fs,dict) or not fs or any(f not in FIELDS or type(t) is not int or t <= 0 for f,t in fs.items()) for h,fs in data['hosts'].items())):
                raise ValueError('Ungültiges Inventar')
            self.state = data
        except FileNotFoundError:
            pass
        except (ValueError, OSError, TypeError):
            self.invalid = True

    def _commit(self, state):
        atomic_json(self.path,state)
        self.state = state

    def configure(self, payload):
        with self.lock:
            if self.invalid:
                raise ValueError('Inventardatei beschädigt; zuerst sichern und reparieren')
            if set(payload) != {'enabled'} or type(payload['enabled']) is not bool:
                raise ValueError('Ungültige Inventarkonfiguration')
            self._commit(dict(self.state,enabled=payload['enabled']))

    def snapshot(self, config, now=None):
        now = int(time.time()) if now is None else now
        with self.lock:
            s = self.state
            same_scope = s['scope'] == scope(config)
            status = ('invalid' if self.invalid else 'unconfigured' if not config.get('configured') else 'paused' if not s['enabled'] else
                      'unknown' if s['error'] or not same_scope or not s['checked_at'] or now - s['checked_at'] > INTERVAL*2 else 'ok')
            hosts = []
            for name, fields in sorted(s['hosts'].items()) if same_scope else []:
                def field_status(keys, partial=False):
                    if status != 'ok': return 'unknown'
                    count = sum(now-WINDOW <= fields[k] <= now+60 for k in keys)
                    if partial and 0 < count < len(keys): return 'partial'
                    return 'recent' if count else 'stale'
                modules = []
                for key, keys in [('system', SYSTEM), *MODULE_FIELDS.items()]:
                    known = sorted(set(keys) & fields.keys())
                    if known:
                        modules.append(dict(key=key,label='System' if key=='system' else MODULE_LABELS[key],state=field_status(known,partial=True),last_seen=max(fields[k] for k in known),fields=known))
                hosts.append(dict(host=name, role=role_hint(name), last_seen=max(fields.values()),state=field_status(fields),modules=modules))
            return dict(enabled=s['enabled'], status=status, checked_at=s['checked_at'] if same_scope else 0,
                        error='Inventardatei beschädigt' if self.invalid else s['error'], scope_changed=bool(s['scope']) and not same_scope, hosts=hosts)

    def scan(self, config, now=None):
        now = int(time.time()) if now is None else now
        with self.lock:
            if self.invalid or not self.state['enabled'] or not config.get('configured'):
                return self.snapshot(config,now)
            s = self.state
            try:
                found = probe(config,now)
                hosts = {h:dict(fs) for h,fs in s['hosts'].items()} if s['scope']==scope(config) else {}
                for name, fs in found.items():
                    previous = hosts.setdefault(name,{})
                    for field, stamp in fs.items():
                        previous[field] = max(previous.get(field,0), stamp)
                if len(hosts) > MAX_HOSTS:
                    raise ValueError('Inventargrenze überschritten')
                candidate = dict(s, scope=scope(config), hosts=hosts, checked_at=now, error='')
            except (OSError, ValueError, KeyError, TypeError, csv.Error, http.client.HTTPException) as exc:
                candidate = dict(s, error='Abfrage nicht bestätigt: '+type(exc).__name__)
            self._commit(candidate)
            return self.snapshot(config,now)

    def run(self, config_provider, stop, operation_lock, after_scan=None):
        while not stop.is_set():
            acquired = operation_lock.acquire(blocking=False)
            if acquired:
                try:
                    config = config_provider()
                    result = self.scan(config)
                    if after_scan:
                        after_scan(config, result)
                except OSError:
                    # Disk failures must not erase the existing registry or kill the thread.
                    with self.lock:
                        self.state = dict(self.state, error='Inventar konnte nicht gespeichert werden')
                finally:
                    operation_lock.release()
            stop.wait(INTERVAL if acquired else 10)
