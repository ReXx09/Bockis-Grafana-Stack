"""Read-only diagnostics. Reports are constructed from fixed messages, not raw logs.

No configuration, response bodies, host identifiers, credentials or metric values
are copied into the support report. Counts and timestamps remain operational data.
"""
from datetime import datetime, timezone
import base64
import json
import os
import time
import tomllib
from .adaptive import request, loki_fields
from .health import overview
from .services import SERVICE_DEFINITIONS

VERSION = '0.5.6-preview'
LABELS = {'grafana':'Grafana', 'influxdb':'InfluxDB', 'telegraf':'Telegraf', 'loki':'Loki', 'alloy':'Alloy'}


def diagnose(manager, stage=lambda _: None):
    checks = []
    cfg = dict(manager.config)
    configured = bool(cfg.get('configured'))
    def add(key, title, state, detail, action=''):
        checks.append(dict(id=key, title=title, state=state, detail=detail, recommendation=action))
    def unknown(key, title, action):
        add(key, title, 'unknown', 'Prüfung nicht bestätigt.', action)
    stage('Dienste und Datenfluss prüfen')
    add('setup','Einrichtung','ok' if configured else 'skipped', 'Stack konfiguriert.' if configured else 'Einrichtung noch nicht abgeschlossen.', '' if configured else 'Einrichtung öffnen und Einstellungen speichern.')
    try:
        health = overview(manager)
    except Exception:
        health = {'docker_available':False, 'services':{}}
    available = health['docker_available']
    add('docker','Docker API','ok' if available else 'unknown','Docker-Status abrufbar.' if available else 'Docker-Status nicht abrufbar.', '' if available else 'Socket, Docker-Dienst und Berechtigungen prüfen.')
    if available:
        try:
            net = manager.docker.request('GET','/networks/bocki-monitoring')
            if not isinstance(net,dict) or net.get('Name') != 'bocki-monitoring':
                raise ValueError('network')
            members = net.get('Containers') or {}
            names = {m.get('Name') for m in members.values()}
            missing = sum('bocki-aio-'+s not in names for s in SERVICE_DEFINITIONS if health['services'].get(s,{}).get('state') in ('ready','observed','warning'))
            add('network','Monitoring-Netzwerk','warning' if missing else 'ok',f'{missing} aktive Dienste ohne bestätigte Netzwerkmitgliedschaft.' if missing else 'Netzwerk vorhanden; geprüfte aktive Dienste zugeordnet.', 'Netzwerkzuordnung in Unraid prüfen.' if missing else '')
        except Exception:
            unknown('network','Monitoring-Netzwerk','Docker-Netzwerk und Containerzuordnung prüfen.')
    else:
        unknown('network','Monitoring-Netzwerk','Zuerst Docker-Zugriff prüfen.')
    for key in SERVICE_DEFINITIONS:
        state = health['services'].get(key,{}).get('state','unknown') if available else 'unknown'
        title = LABELS[key] + (' · CPU-Datenfluss (stackweit)' if key=='telegraf' else ' · Bereitschaft')
        action = 'Dienstestatus und lokale Container-Logs prüfen.' if key!='telegraf' else 'Telegraf-Logs, InfluxDB-Zugang, Bucket und Agent-Konfiguration prüfen.'
        status,detail = {
            'ready':('ok','HTTP-Bereitschaft bestätigt.'),
            'observed':('ok','CPU-Messwerte im Bucket innerhalb der letzten zwei Minuten beobachtet; kein Nachweis pro Agent.'),
            'warning':('warning','Bereitschaft oder aktueller Datenfluss nicht bestätigt.'),
            'inactive':('error' if configured else 'skipped','Container nicht aktiv.'),
        }.get(state,('unknown','Dienst nicht zuverlässig prüfbar.'))
        add('service-'+key,title,status,detail,action if status not in ('ok','skipped') else '')
    stage('Grafana-Datenquellen und Firewall prüfen')
    token = os.getenv('AIO_ADAPTIVE_GRAFANA_TOKEN')
    password = cfg.get('grafana_admin_password')
    auth = 'Bearer '+token if token else 'Basic '+base64.b64encode(f'{cfg.get("grafana_admin_user","admin")}:{password}'.encode()).decode() if password else None
    for uid,kind in [('InfluxDB','influxdb'),('Loki','loki')]:
        key='datasource-'+kind; title='Grafana · '+uid+'-Datenquelle'
        action='Datenquelle in Grafana öffnen und Save & test ausführen; Zugang und interne URL prüfen.'
        if not configured or not auth:
            add(key,title,'skipped' if not configured else 'unknown','Keine Prüfung ohne eingerichteten Grafana-Zugang.',action)
            continue
        try:
            code,raw=request('grafana',3000,'/grafana/api/datasources/uid/'+uid,headers={'Authorization':auth})
            if code==404:
                add(key,title,'error','Erwartete Datenquellen-UID nicht gefunden.',action); continue
            if code!=200: raise ValueError('request')
            ds=json.loads(raw)
            if ds.get('uid')!=uid or ds.get('type')!=kind:
                add(key,title,'warning','Datenquellen-Typ oder UID weicht ab.',action); continue
            code,raw=request('grafana',3000,'/grafana/api/datasources/uid/'+uid+'/health',headers={'Authorization':auth})
            if code==200 and json.loads(raw).get('status')=='OK':
                add(key,title,'ok','Grafana-Datenquellen-Healthcheck bestätigt.')
            elif code in (401,403,404,405,501):
                add(key,title,'unknown','Datenquelle vorhanden; Healthcheck nicht verfügbar oder nicht autorisiert.',action)
            else:
                add(key,title,'warning','Datenquelle vorhanden; Healthcheck nicht erfolgreich bestätigt.',action)
        except Exception:
            unknown(key,title,action)
    if configured:
        try:
            seen=bool(loki_fields(cfg))
            add('firewall','OPNsense · Logfluss','ok' if seen else 'info','Firewall-Logs in den letzten 24 Stunden beobachtet.' if seen else 'Keine passenden Firewall-Logs in 24 Stunden; optionales Modul oder ruhiges Netzwerk möglich.', '' if seen else 'Falls OPNsense erwartet wird: Syslog-Ziel, Alloy und Loki-Labels prüfen.')
        except Exception:
            unknown('firewall','OPNsense · Logfluss','Loki-Erreichbarkeit und Syslog-Konfiguration prüfen.')
    else:
        add('firewall','OPNsense · Logfluss','skipped','Stack nicht eingerichtet.')
    stage('Inventar und Dashboard-Synchronisierung prüfen')
    try:
        inv=manager.inventory.snapshot(cfg)
        state=inv['status']; hosts=inv['hosts']
        if state=='ok':
            stale=sum(h['state']=='stale' for h in hosts)
            modules=sum(m['state'] in ('stale','partial') for h in hosts for m in h['modules'])
            add('inventory','Geräteinventar','warning' if stale or modules else 'ok' if hosts else 'info', f'{len(hosts)} bekannte Hosts; {stale} mit veralteten Metriken; {modules} veraltete oder teilweise veraltete Module.', 'Geräteansicht öffnen und Agenten prüfen; kein physischer Ausfallnachweis.' if stale or modules else '')
        else:
            add('inventory','Geräteinventar',{'invalid':'error','paused':'skipped','unconfigured':'skipped'}.get(state,'unknown'),'Inventar nicht aktuell prüfbar.', 'Geräteansicht und letzte erfolgreiche Abfrage prüfen.')
    except Exception:
        unknown('inventory','Geräteinventar','Inventar und lokale Konfiguration prüfen.')
    try:
        a=manager.adaptive.snapshot()
        failed=bool(a['errors'] or a['publish_error'])
        status='error' if manager.adaptive.invalid else 'skipped' if not a['enabled'] else 'warning' if failed or not a['published'] else 'ok'
        add('adaptive','Adaptive V4-Dashboards',status,'Gespeicherter Synchronisierungsstand; kein Live-Nachweis des Dashboards.', 'Dashboard-Module öffnen und letzte Synchronisierung prüfen.' if status!='ok' else '')
    except Exception:
        unknown('adaptive','Adaptive V4-Dashboards','Dashboard-Registry lokal prüfen.')
    try:
        h=manager.host_dashboards.snapshot(cfg)
        enabled=[e for e in h['entries'].values() if e['enabled']]
        bad=sum(bool(e['error']) or not e['published'] for e in enabled)
        add('host-dashboards','Host-Dashboards','error' if h['invalid'] else 'warning' if bad else 'ok' if enabled else 'skipped',f'{len(enabled)} aktive Veröffentlichungen; {bad} ohne bestätigten gespeicherten Stand.', 'Geräteansicht und Synchronisierung prüfen.' if bad or h['invalid'] else '')
    except Exception:
        unknown('host-dashboards','Host-Dashboards','Host-Dashboard-Registry lokal prüfen.')
    stage('Konfiguration und Sicherungen prüfen')
    try:
        if configured:
            tomllib.loads(manager.telegraf_config())
            add('telegraf-config','Telegraf-Konfiguration','ok','TOML-Syntax gültig; keine Plugin- oder Laufzeitvalidierung.')
        else:
            add('telegraf-config','Telegraf-Konfiguration','skipped','Stack nicht eingerichtet.')
    except Exception:
        add('telegraf-config','Telegraf-Konfiguration','warning','TOML-Syntax oder Dateizugriff nicht bestätigt.', 'Telegraf-Editor und lokale Konfiguration prüfen.')
    try:
        backups=manager.backups.list()
        invalid=sum(bool(b.get('invalid')) for b in backups)
        valid=[]
        for b in backups:
            if b.get('invalid'): continue
            try:
                dt=datetime.fromisoformat(b['created'])
                age=time.time()-dt.timestamp()
                if dt.tzinfo is None or age<0: raise ValueError('date')
                valid.append(age)
            except (ValueError,TypeError,KeyError,OverflowError): invalid+=1
        stale=not valid or min(valid)>7*86400
        add('backups','Backup-Bestand','warning' if stale or invalid else 'ok',f'{len(valid)} lesbare Backup-Manifeste; {invalid} auffällig. '+('Keine Sicherung innerhalb von sieben Tagen.' if stale else 'Mindestens eine Sicherung innerhalb von sieben Tagen.')+' Prüfsummen hier nicht erneut geprüft.', 'Wartung öffnen, Sicherung erstellen oder explizit verifizieren.' if stale or invalid else 'Bei Bedarf Prüfsummen über Wartung prüfen.')
    except Exception:
        unknown('backups','Backup-Bestand','Backup-Verzeichnis lokal prüfen.')
    try:
        s=manager.backup_schedule.snapshot()
        add('schedule','Backup-Zeitplan','warning' if s['invalid'] or s['last_error'] else 'ok' if s['enabled'] else 'info','Zeitplan beschädigt oder letzter Lauf mit Fehler.' if s['invalid'] or s['last_error'] else 'Automatik aktiviert.' if s['enabled'] else 'Automatik deaktiviert.', 'Wartung und Zeitplan prüfen.' if s['invalid'] or s['last_error'] or not s['enabled'] else '')
    except Exception:
        unknown('schedule','Backup-Zeitplan','Zeitplan lokal prüfen.')
    return dict(schema=1,manager_version=VERSION,checked_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),checks=checks,summary={s:sum(c['state']==s for c in checks) for s in ('ok','warning','error','unknown','info','skipped')})


def latest(jobs):
    """Return only newest doctor job status and newest successful report."""
    records=[j for j in jobs.snapshot() if j.get('kind')=='doctor']
    return {'status':records[0]['status'] if records else 'none', 'report':next((j['result'] for j in records if j['status']=='succeeded' and 'result' in j),None)}
