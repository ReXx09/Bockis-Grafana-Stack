"""Read-only service readiness checks; no changes to Docker or data sources."""
from concurrent.futures import ThreadPoolExecutor
import csv
import http.client
import io
import json
import os
import time
from urllib.parse import urlencode
from .adaptive import request
from .services import SERVICE_DEFINITIONS

ENDPOINTS = {'grafana': ('grafana', 3000, '/grafana/api/health'),
             'influxdb': ('influxdb', 8086, '/health'),
             'loki': ('loki', 3100, '/ready'), 'alloy': ('alloy', 12345, '/-/ready')}

def check_service(name, item, config, docker_error):
    if docker_error:
        return {'state': 'unknown', 'detail': 'Docker nicht erreichbar'}
    status = str(item.get('status', '')).lower()
    if not (status.startswith('up') or status == 'running'):
        return {'state': 'inactive', 'detail': 'Container nicht aktiv'}
    started = time.monotonic()
    try:
        if name == 'telegraf':
            if not config.get('configured'):
                return {'state': 'unknown', 'detail': 'Noch nicht eingerichtet'}
            token = os.getenv('AIO_ADAPTIVE_INFLUX_READ_TOKEN') or config.get('adaptive_influx_read_token') or config.get('influx_admin_token')
            if not token:
                return {'state': 'unknown', 'detail': 'Kein Lesetoken verfügbar'}
            query = (f'from(bucket: {json.dumps(config["bucket"])}) |> range(start: -2m)'
                     ' |> filter(fn: (r) => r._measurement == "cpu" and r._field == "usage_idle")'
                     ' |> group() |> limit(n: 1)')
            code, raw = request('influxdb', 8086, '/api/v2/query?' + urlencode({'org': config['organization']}), method='POST', headers={'Authorization': 'Token '+token, 'Content-Type': 'application/vnd.flux', 'Accept': 'application/csv'}, body=query.encode())
            if code != 200:
                return {'state': 'unknown', 'detail': f'Metrikabfrage HTTP {code}'}
            rows = list(csv.reader(io.StringIO(raw.decode())))
            header = next((i for i,row in enumerate(rows) if '_time' in row and '_value' in row), None)
            if any('error' in row and 'reference' in row for row in rows):
                return {'state': 'unknown', 'detail': 'Flux-Abfrage fehlgeschlagen'}
            recent = header is not None and any(len(row)==len(rows[header]) and row[rows[header].index('_time')] and row[0]=='' and '_time' not in row for row in rows[header+1:])
            return {'state': 'observed' if recent else 'warning', 'detail': 'CPU-Daten im Bucket (stackweit, letzte 2 min)' if recent else 'Keine CPU-Daten in den letzten 2 min'}
        code, raw = request(*ENDPOINTS[name])
        ready = code == 200
        if ready and name == 'grafana':
            ready = json.loads(raw).get('database') == 'ok'
        if ready and name == 'influxdb':
            ready = json.loads(raw).get('status') == 'pass'
        return {'state': 'ready' if ready else 'warning', 'detail': f'Bereitschaft HTTP {code}' if ready else f'Bereitschaft nicht bestätigt (HTTP {code})', 'latency_ms': round((time.monotonic()-started)*1000)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, http.client.HTTPException):
        return {'state': 'unknown', 'detail': 'Prüfung nicht möglich'}

def overview(manager):
    state = manager.state()
    config = dict(manager.config)
    with ThreadPoolExecutor(max_workers=5) as pool:
        checks = list(pool.map(lambda name: check_service(name, state['services'][name], config, state['docker_error']), SERVICE_DEFINITIONS))
    adaptive = manager.adaptive.snapshot()
    return {'version': os.getenv('AIO_VERSION','0.5.6.11-preview'), 'checked_at': int(time.time()), 'configured': state['configured'], 'docker_available': not bool(state['docker_error']),
            'services': {name: {**state['services'][name], **check} for name,check in zip(SERVICE_DEFINITIONS, checks)},
            'adaptive': {'enabled': adaptive['enabled'], 'published': adaptive['published'], 'visible': sum(m['visible'] for m in adaptive['modules']), 'total': len(adaptive['modules'])}}
