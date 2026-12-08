"""Opt-in, read-only energy reports and Grafana alerting inventory."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import base64
import csv
import io
import http.client
import json
import os
import re
import time
from urllib.parse import urlencode
from .adaptive import atomic_json, request, checked
from .discovery import flux_string, valid_host

MAX_GAP = 600
WINDOWS = (1, 6, 24)
TARIFF = re.compile(r'[0-9]{1,2}(?:\.[0-9]{1,4})?\Z')


def tariff_value(value):
    if value == '':
        return None
    if not isinstance(value, str) or not TARIFF.fullmatch(value) or Decimal(value) > 10:
        raise ValueError('Tarif: 0 bis 10 EUR/kWh, maximal vier Nachkommastellen')
    return value


class EnergySettings:
    def __init__(self, path):
        self.path = path
        self.tariff = None
        self.invalid = False
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if set(data) != {'tariff'}:
                raise ValueError('Ungültige Einstellungen')
            self.tariff = tariff_value(data['tariff']) if data['tariff'] is not None else None
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError):
            self.invalid = True

    def snapshot(self):
        return {'tariff': self.tariff, 'invalid': self.invalid}

    def configure(self, payload):
        if self.invalid or set(payload) != {'tariff'}:
            raise ValueError('Energie-Einstellungen ungültig; Datei prüfen')
        value = tariff_value(payload['tariff'])
        atomic_json(self.path, {'tariff': value})
        self.tariff = value
        return self.snapshot()


def instant(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat().replace('+00:00','Z')


def energy_query(config, start, end):
    # Preserve original group keys: multiple source series for one meter are ambiguous.
    return (f'from(bucket: {flux_string(config["bucket"])}) |> range(start: {instant(start)}, stop: {instant(end)})'
            ' |> filter(fn: (r) => r._measurement == "bocki_energy" and r._field == "energy_kwh_total" and exists r.host and exists r.meter)'
            ' |> sort(columns: ["_time"])')


def parse_counters(raw, start, end, tariff):
    groups = {}
    header = None
    rows = 0
    for row in csv.reader(io.StringIO(raw.decode('utf-8')), strict=True):
        if not row or row[0].startswith('#'):
            continue
        if 'error' in row and 'reference' in row:
            raise ValueError('Flux-Abfrage fehlgeschlagen')
        if {'host','meter','table','_time','_value'}.issubset(row):
            header = row
            continue
        if not header or len(row) != len(header):
            raise ValueError('Ungültige Energie-CSV')
        d = dict(zip(header,row))
        host, meter = d['host'], d['meter']
        if not valid_host(host) or not valid_host(meter) or not d['table'].isdigit():
            raise ValueError('Ungültige Zähleridentität')
        if d.get('_measurement') != 'bocki_energy' or d.get('_field') != 'energy_kwh_total':
            raise ValueError('Unerwartetes Messfeld')
        stamp = datetime.fromisoformat(d['_time'].replace('Z','+00:00'))
        if stamp.tzinfo is None or not start <= stamp.timestamp() < end:
            raise ValueError('Messzeitpunkt außerhalb des Fensters')
        try:
            value = Decimal(d['_value'])
            if not value.is_finite() or not 0 <= value <= Decimal('1e15'):
                raise ValueError('Ungültiger Zählerwert')
        except InvalidOperation:
            raise ValueError('Ungültiger Zählerwert') from None
        key = (host,meter)
        group = groups.setdefault(key, {'table':d['table'],'points':[], 'ambiguous':False})
        if group['table'] != d['table']:
            group['ambiguous'] = True
        group['points'].append((stamp.timestamp(),value))
        rows += 1
        if rows > 50000 or len(groups) > 128:
            raise ValueError('Zu viele Energie-Messwerte; kürzeres Zeitfenster wählen')
    result = []
    for (host,meter),group in sorted(groups.items()):
        points = sorted(group['points'])
        item = {'host':host,'meter':meter,'samples':len(points),'resets':0,'gaps':0,'coverage_seconds':0,'kwh':None,'cost_eur':None,'status':'insufficient'}
        if group['ambiguous'] or any(a[0]==b[0] for a,b in zip(points,points[1:])):
            item['status']='ambiguous'
        else:
            total = Decimal(0)
            coverage = 0.0
            for (t1,v1),(t2,v2) in zip(points,points[1:]):
                delta = v2-v1
                if delta < 0:
                    item['resets'] += 1
                if t2-t1 > MAX_GAP:
                    item['gaps'] += 1
                if delta < 0 or t2-t1 > MAX_GAP:
                    continue
                total += delta
                coverage += t2-t1
            item['coverage_seconds'] = round(coverage,3)
            if coverage > 0:
                item['kwh'] = float(total)
                item['cost_eur'] = float(total*Decimal(tariff)) if tariff is not None else None
                item['status'] = 'observed' if coverage >= (end-start)*0.99 else 'partial'
        result.append(item)
    return result


def energy_report(config, settings, hours, stage=lambda _:None):
    if type(hours) is not int or hours not in WINDOWS or settings.invalid or not config.get('configured'):
        raise ValueError('Stack, Tarif und Zeitfenster prüfen')
    token = os.getenv('AIO_ADAPTIVE_INFLUX_READ_TOKEN') or config.get('adaptive_influx_read_token') or config.get('influx_admin_token')
    if not token:
        raise ValueError('InfluxDB-Lesetoken fehlt')
    end = int(time.time()); start = end-hours*3600
    stage('Energiezähler abfragen')
    code, raw = request('influxdb',8086,'/api/v2/query?'+urlencode({'org':config['organization']}),method='POST',headers={'Authorization':'Token '+token,'Content-Type':'application/vnd.flux','Accept':'application/csv'},body=energy_query(config,start,end).encode())
    stage('Verbrauch und Messabdeckung berechnen')
    return {'start':start,'end':end,'hours':hours,'tariff':settings.tariff,'meters':parse_counters(checked(code,raw),start,end,settings.tariff)}


def alert_inventory(config):
    """Only aggregate configuration counts; no contact settings, names or raw errors."""
    result = {'checked_at':int(time.time()),'rules':None,'paused':None,'integrations':None,'channels':None}
    token = os.getenv('AIO_ADAPTIVE_GRAFANA_TOKEN')
    password = config.get('grafana_admin_password')
    if not config.get('configured') or not (token or password):
        return result
    auth = 'Bearer '+token if token else 'Basic '+base64.b64encode(f'{config.get("grafana_admin_user","admin")}:{password}'.encode()).decode()
    for kind in ('alert-rules','contact-points'):
        try:
            code,raw = request('grafana',3000,'/grafana/api/v1/provisioning/'+kind,headers={'Authorization':auth})
            data = json.loads(checked(code,raw))
            if not isinstance(data,list) or any(not isinstance(d,dict) for d in data):
                continue
            if kind == 'alert-rules':
                if any(type(d.get('isPaused',False)) is not bool for d in data):
                    continue
                result.update(rules=len(data),paused=sum(d.get('isPaused',False) for d in data))
            else:
                if any(not isinstance(d.get('type'),str) for d in data):
                    continue
                allowed={'email','telegram','discord','webhook','slack','teams','pushover','gotify','ntfy'}
                channels={}
                for d in data:
                    name=d['type'] if d['type'] in allowed else 'other'
                    channels[name]=channels.get(name,0)+1
                result.update(integrations=len(data),channels=channels)
        except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError):
            continue
    return result


def latest(jobs, kind):
    records=[r for r in jobs.snapshot() if r.get('kind')==kind]
    return {'status':records[0]['status'] if records else 'none',
            'report':next((r['result'] for r in records if r.get('status')=='succeeded' and 'result' in r),None)}
