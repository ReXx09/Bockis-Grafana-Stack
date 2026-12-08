"""Bounded, local-only firewall sample. No raw lines persisted by the job."""
from collections import Counter
import json
import ipaddress
import time
from urllib.parse import urlencode
from .adaptive import request, checked
from .filterlog import parse_filterlog, FilterlogParseError

SELECTOR = '{source="opnsense",service="filterlog"}'
WINDOWS = (1, 6, 24)
LIMIT = 1000


def summarize(data, start, end):
    if not isinstance(data, dict) or data.get('status') != 'success' or data.get('data', {}).get('resultType') != 'streams':
        raise ValueError('Loki-Abfrage nicht bestätigt')
    streams = data['data']['result']
    if not isinstance(streams, list):
        raise ValueError('Ungültige Loki-Antwort')
    counters = {k: Counter() for k in ('actions','families','directions','interfaces','protocols','blocked_sources','blocked_ports','countries_pass','countries_block')}
    received = parsed = 0
    for stream in streams:
        for entry in stream['values']:
            if not isinstance(entry, list) or len(entry) < 2 or not isinstance(entry[0], str) or not entry[0].isdigit():
                raise ValueError('Ungültiger Loki-Messzeitpunkt')
            stamp = int(entry[0])
            if not start*10**9 <= stamp < end*10**9:
                raise ValueError('Loki-Messzeitpunkt außerhalb des Fensters')
            received += 1
            if received > LIMIT:
                raise ValueError('Stichprobenlimit überschritten')
            try:
                event = parse_filterlog(entry[1])
            except FilterlogParseError:
                continue
            parsed += 1
            for key, value in [('actions',event.action),('families',event.family),('directions',event.direction),('interfaces',event.interface),('protocols',event.protocol)]:
                counters[key][value[:80]] += 1
            if event.action == 'block':
                counters['blocked_sources'][event.source_ip] += 1
                if event.destination_port is not None:
                    counters['blocked_ports'][f'{event.protocol}/{event.destination_port}'] += 1
            country = stream.get('stream', {}).get('geoip_country_code')
            if isinstance(country,str) and len(country)==2 and country.isascii() and country.isalpha() and country.isupper() and event.action in ('pass','block') and ipaddress.ip_address(event.source_ip).is_global:
                counters['countries_'+event.action][country] += 1
    return {'start':start,'end':end,'limit':LIMIT,'received':received,'parsed':parsed,'unparsed':received-parsed,
            'limit_reached':received>=LIMIT,'counts':{k:[{'name':name,'count':n} for name,n in sorted(c.items(),key=lambda x:(-x[1],x[0]))[:10]] for k,c in counters.items()}}


def firewall_report(config, hours, stage=lambda _:None):
    if not config.get('configured') or type(hours) is not int or hours not in WINDOWS:
        raise ValueError('Stack und Zeitfenster prüfen')
    end=int(time.time()); start=end-hours*3600
    stage('Firewall-Log-Stichprobe aus Loki abrufen')
    args={'query':SELECTOR,'start':str(start*10**9),'end':str(end*10**9),'limit':LIMIT,'direction':'backward'}
    code,raw=request('loki',3100,'/loki/api/v1/query_range?'+urlencode(args))
    stage('IPv4- und IPv6-Ereignisse auswerten')
    return summarize(json.loads(checked(code,raw)),start,end)
