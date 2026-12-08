"""Fixed-host dashboards with field-level visibility, no user interpolation in queries."""
import hashlib
import json
import re
import zlib
from . import v3, v4, hardware

HOSTNAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z')
MANAGED = 'bocki-v521-host-managed'


def uid(scope, host):
    return 'bocki-host-' + hashlib.sha256(json.dumps([scope,host], ensure_ascii=False).encode()).hexdigest()[:26]


MODULE_LABELS = {k:v for k,v in {**v4.LABELS, **hardware.LABELS}.items() if k != 'firewall'}


def validate_modes(modes):
    if not isinstance(modes, dict) or any(k not in MODULE_LABELS or v not in ('auto', 'on', 'off') for k,v in modes.items()):
        raise ValueError('Ungültige Host-Modulkonfiguration')
    return {k:v for k,v in modes.items() if v != 'auto'}


def dashboard(scope, host, modes=None):
    modes = validate_modes({} if modes is None else modes)
    name = host['host']
    if not HOSTNAME.fullmatch(name):
        raise ValueError('Hostname für festes Dashboard nicht unterstützt')
    bucket = scope[1]
    if not bucket or '${' in bucket or '$' in bucket or any(ord(c)<32 for c in bucket):
        raise ValueError('Bucket für festes Dashboard nicht unterstützt')
    sections = []
    state = host['state']
    if state != 'recent':
        sections.append(('Datenerfassung', [v4.text_panel('Hoststatus', 'Metriken veraltet oder Datenquelle nicht prüfbar. Kein Nachweis eines physischen Ausfalls.')]))
    for mod in host['modules']:
        key, known = mod['key'], set(mod['fields'])
        if modes.get(key) == 'off':
            continue
        if key == 'system':
            fields = ('cpu/usage_idle','mem/used_percent','system/uptime','system/uptime')
            panels = [p for f,p in zip(fields,v3.status()) if f in known]
            panels += [p for f,p in zip(fields,v3.trends()) if f in known]
        elif key in hardware.FIELDS:
            panels = hardware.panels_for(key, known)
        elif key in v4.FIELDS and key != 'firewall':
            panels = v4.panels_for(key,known)
            # Wirkleistung belongs to energy, not duplicated in the UPS section.
            if key == 'ups':
                panels = [p for p in panels if 'Wirkleistung' not in p['title']]
        else:
            continue
        if not panels:
            if modes.get(key) == 'on':
                sections.append((mod['label'], [v4.text_panel('Modulstatus', 'Modul manuell aktiviert. Keine unterstützten Messfelder für diese Sektion.')]))
            continue
        if mod['state'] != 'recent':
            panels.insert(0,v4.text_panel('Modulstatus', {'partial':'Einzelne bekannte Messfelder sind veraltet.', 'stale':'Keine aktuellen Messwerte (15 min). Modul bleibt sichtbar.', 'unknown':'Datenquelle bzw. Inventar nicht prüfbar.'}.get(mod['state'],'Messstatus unbekannt.')))
        line, used = [], 0
        for p in panels:
            w = p['gridPos']['w']
            if used+w > 24:
                line[-1]['gridPos']['w'] += 24-used
                line,used = [],0
            line.append(p); used+=w
            if used==24: line,used=[],0
        if line: line[-1]['gridPos']['w'] += 24-used
        sections.append((mod['label'],panels))
    known_modules = {m['key'] for m in host['modules']}
    for key,label in MODULE_LABELS.items():
        if modes.get(key) == 'on' and key not in known_modules:
            sections.append((label, [v4.text_panel('Modulstatus', 'Modul manuell aktiviert. Noch keine passenden Messfelder erkannt; Datenerfassung prüfen.')]))
    if not sections:
        sections=[('Datenerfassung',[v4.text_panel('Keine unterstützten Felder','Noch keine unterstützten Host-Metriken erkannt.')])]
    panels = v3.row_layout(sections)
    section = ''
    for p in panels:
        if p['type']=='row': section=p['title']
        p['id']=zlib.crc32((section+'|'+p['type']+'|'+p['title']).encode()) & 0x7fffffff or 1
        for t in p.get('targets',[]):
            if 'query' in t:
                query=t['query']
                if v3.HOST not in query:
                    # Kuma's stack-wide V3 queries deliberately lack a host filter.
                    query=query.replace(' |> filter(fn: (r) => ', ' |> filter(fn: (r) => '+v3.HOST+' and ',1)
                if v3.HOST not in query:
                    raise ValueError('Hostfilter fehlt')
                query=query.replace(v3.HOST,'r.host == '+json.dumps(name)).replace('v.defaultBucket',json.dumps(bucket,ensure_ascii=False))
                if 'r._measurement == "nvidia_smi"' in query:
                    # pstate and compute_mode change over time, but the GPU UUID does not.
                    query=query.replace('  |> aggregateWindow', '  |> group(columns: ["host", "uuid", "name", "_field", "_measurement", "_start", "_stop"])\n  |> aggregateWindow').replace('  |> last()', '  |> group(columns: ["host", "uuid", "name", "_field", "_measurement", "_start", "_stop"])\n  |> sort(columns: ["_time"])\n  |> last()')
                t['query']=query
    if len({p['id'] for p in panels}) != len(panels):
        raise ValueError('Kollision der Panel-IDs')
    ident=uid(scope,name)
    return {'uid':ident,'title':'Bocki · Host · '+name+' · '+ident[-6:], 'tags':['bocki', MANAGED, ident],
            'description':'AIO-verwaltetes Host-Dashboard. Fester Host- und Bucketfilter; Firewall-Logs nicht zugeordnet. Eigene Anpassungen in einer Kopie speichern.',
            'editable':False,'schemaVersion':39,'timezone':'browser','refresh':'1m',
            'time':{'from':'now-6h','to':'now'},'templating':{'list':[]},'panels':panels}
