"""Persistent opt-in discovery and Grafana API publisher; standard library only."""
from __future__ import annotations

import base64
import csv
import hashlib
import http.client
import io
import json
import os
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlencode
from .dashboards import v4

INTERVAL = 300
ALL_FIELDS = set().union(*map(set,v4.FIELDS.values()))


def request(host, port, path, *, method='GET', headers=None, body=None):
    conn = http.client.HTTPConnection(host,port,timeout=10)
    try:
        conn.request(method,path,body=body,headers=headers or {})
        response=conn.getresponse()
        raw=response.read(4*1024*1024+1)
        if len(raw)>4*1024*1024:
            raise ValueError('Antwort zu groß')
        return response.status,raw
    finally:
        conn.close()


def checked(status, raw):
    if status != 200:
        raise ValueError(f'HTTP {status}')
    return raw


def influx_fields(config, fields=None):
    allowed = ALL_FIELDS - {'loki/filterlog'} if fields is None else set(fields)
    pairs = sorted(allowed)
    clauses = ' or '.join(f'(r._measurement == {json.dumps(m)} and r._field == {json.dumps(f)}' + (' and r.cpu == "cpu-total"' if (m,f)==('cpu','usage_idle') else '') + ')' for m,f in (key.split('/') for key in pairs))
    query = (f'from(bucket: {json.dumps(config["bucket"])}) |> range(start: -15m)'
             f' |> filter(fn: (r) => {clauses})'
             ' |> keep(columns: ["_measurement", "_field", "_time"])'
             ' |> group(columns: ["_measurement", "_field"]) |> limit(n: 1)')
    status,raw=request('influxdb',8086,'/api/v2/query?'+urlencode({'org':config['organization']}),method='POST',
                       headers={'Authorization':'Token '+(os.getenv('AIO_ADAPTIVE_INFLUX_READ_TOKEN') or config.get('adaptive_influx_read_token') or config['influx_admin_token']),
                                'Content-Type':'application/vnd.flux','Accept':'application/csv'},body=query.encode())
    result=set(); header=None
    for row in csv.reader(io.StringIO(checked(status,raw).decode('utf-8'))):
        if not row or row[0].startswith('#'):
            continue
        if '_measurement' in row and '_field' in row:
            header=row; continue
        if 'error' in row and 'reference' in row:
            raise ValueError('Flux-Abfrage meldet einen Fehler')
        if header is not None and len(row)==len(header):
            d=dict(zip(header,row)); key=d['_measurement']+'/'+d['_field']
            if key in allowed:
                result.add(key)
    return result


def loki_fields(config):
    q='sum(count_over_time({source="opnsense",service="filterlog"}[24h]))'
    status,raw=request('loki',3100,'/loki/api/v1/query?'+urlencode({'query':q}))
    result=json.loads(checked(status,raw))
    if result.get('status')!='success' or result.get('data',{}).get('resultType')!='vector':
        raise ValueError('Ungültige Loki-Antwort')
    return {'loki/filterlog'} if any(float(x['value'][1])>0 for x in result['data']['result']) else set()


def publish(config, dashboard, *, uid=v4.UID, managed_tag=v4.MANAGED_TAG, identity_tag=None):
    token=os.getenv('AIO_ADAPTIVE_GRAFANA_TOKEN')
    auth='Bearer '+token if token else 'Basic '+base64.b64encode(f'{config.get("grafana_admin_user","admin")}:{config["grafana_admin_password"]}'.encode()).decode()
    headers={'Authorization':auth,'Content-Type':'application/json'}
    status,raw=request('grafana',3000,'/grafana/api/dashboards/uid/'+uid,headers=headers)
    payload=dict(dashboard)
    folder_uid=None
    if status==200:
        existing=json.loads(raw); old=existing['dashboard']
        if managed_tag not in old.get('tags',[]) or (identity_tag and identity_tag not in old.get('tags',[])) or existing.get('meta',{}).get('provisioned'):
            raise ValueError('UID bereits durch ein nicht verwaltetes Dashboard belegt')
        payload.update(id=old['id'],version=old['version'])
        folder_uid=existing.get('meta',{}).get('folderUid')
    elif status==404:
        payload.update(id=None,version=0)
    else:
        checked(status,raw)
    body={'dashboard':payload,'overwrite':False,'message':'Bocki AIO: Modulkonfiguration aktualisiert'}
    if folder_uid:
        body['folderUid']=folder_uid
    status,raw=request('grafana',3000,'/grafana/api/dashboards/db',method='POST',headers=headers,body=json.dumps(body).encode())
    result=json.loads(checked(status,raw))
    if result.get('status')!='success' or result.get('uid')!=uid:
        raise ValueError('Grafana hat die Speicherung nicht bestätigt')


def atomic_json(path, state):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.adaptive-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            json.dump(state,f,ensure_ascii=False,indent=2); f.write('\n'); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


class AdaptiveManager:
    def __init__(self,path:Path):
        self.path=path
        self.lock=threading.RLock()
        self.state={'enabled':False,'modes':{},'seen':[],'fresh':[],'errors':{},'fingerprint':'','publish_error':'','layout':'expanded'}
        try:
            loaded=json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(loaded,dict) or type(loaded.get('enabled')) is not bool or not isinstance(loaded.get('modes'),dict) or any(k not in v4.FIELDS or v not in ('auto','on','off') for k,v in loaded['modes'].items()) or any(not isinstance(loaded.get(k),list) or any(not isinstance(x,str) or x not in ALL_FIELDS for x in loaded[k]) for k in ('seen','fresh')) or not isinstance(loaded.get('errors'),dict) or not isinstance(loaded.get('fingerprint'),str) or not isinstance(loaded.get('publish_error'),str):
                raise ValueError('Ungültige Registry')
            if loaded.get('layout','expanded') not in ('expanded','compact','wallboard'):
                raise ValueError('Ungültige Layout-Einstellung')
            self.state.update(loaded)
        except FileNotFoundError:
            pass
        except (ValueError,OSError):
            # Never reset the remembered inventory silently after corruption.
            self.state['enabled']=False
            self.state['publish_error']='Registry unlesbar; Datei sichern und reparieren.'
            self.invalid=True
        else:
            self.invalid=False
        self.invalid=getattr(self,'invalid',False)

    def snapshot(self):
        with self.lock:
            s=self.state
            return {'enabled':s['enabled'],'errors':dict(s['errors']),'publish_error':s['publish_error'],
                    'published':bool(s['fingerprint']), 'layout':s['layout'], 'modules':[
                        {'key':k,'label':label,'mode':s['modes'].get(k,'auto'),
                         'visible':v4.selected(k,s['modes'],s['seen']),
                         'status':v4.module_status(k,s['seen'],s['fresh'],s['errors'])}
                        for k,label in v4.LABELS.items()]}

    def configure(self,payload,config):
        with self.lock:
            if self.invalid: raise ValueError('Registry unlesbar; Datei zuerst reparieren.')
            if not isinstance(payload,dict): raise ValueError('Ungültige Modulkonfiguration')
            enabled=payload.get('enabled',self.state['enabled'])
            modes=payload.get('modes',self.state['modes'])
            if type(enabled) is not bool or not isinstance(modes,dict) or any(k not in v4.FIELDS or v not in ('auto','on','off') for k,v in modes.items()):
                raise ValueError('Ungültige Modulkonfiguration')
            layout=payload.get('layout',self.state['layout'])
            if layout not in ('expanded','compact','wallboard'):
                raise ValueError('Ungültiger Ansichtsmodus')
            self.state.update(enabled=enabled,modes=dict(modes),layout=layout)
            atomic_json(self.path,self.state)
            if enabled:
                self.scan(config,force=True)
            return self.snapshot()

    def scan(self,config,force=False):
        with self.lock:
            if not self.state['enabled'] or self.invalid or not config.get('configured'):
                return self.snapshot()
            s=self.state; fresh=set(s['fresh']); seen=set(s['seen']); errors={}
            for source,probe in [('influx',influx_fields),('loki',loki_fields)]:
                try:
                    found=probe(config)
                    subset={'loki/filterlog'} if source=='loki' else ALL_FIELDS-{'loki/filterlog'}
                    fresh=(fresh-subset)|found
                    seen|=found
                except (OSError,ValueError,KeyError,TypeError,http.client.HTTPException) as exc:
                    # No credentials or response body in UI or persisted errors.
                    errors[source]=type(exc).__name__
            s.update(seen=sorted(seen),fresh=sorted(fresh),errors=errors)
            # Save discoveries before publishing, so a Grafana outage cannot erase them.
            atomic_json(self.path,s)
            data=v4.dashboard(s['modes'],seen,fresh,errors,layout=s['layout'])
            digest=hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
            if force or digest!=s['fingerprint'] or s['publish_error']:
                try:
                    publish(config,data)
                    s.update(fingerprint=digest,publish_error='')
                except (OSError,ValueError,KeyError,TypeError,http.client.HTTPException) as exc:
                    s['publish_error']=str(exc) if type(exc) is ValueError and str(exc).startswith(('HTTP ', 'UID bereits', 'Grafana hat', 'Antwort zu')) else type(exc).__name__
                atomic_json(self.path,s)
            return self.snapshot()

    def run(self,config_provider,stop,operation_lock=None):
        while not stop.is_set():
            acquired = operation_lock is None or operation_lock.acquire(blocking=False)
            if acquired:
                try:
                    self.scan(config_provider())
                except Exception as exc:
                    with self.lock:
                        self.state['publish_error']='Synchronisierung fehlgeschlagen: '+type(exc).__name__
                finally:
                    if operation_lock is not None:
                        operation_lock.release()
            stop.wait(INTERVAL if acquired else 10)
