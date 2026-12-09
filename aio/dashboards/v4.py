"""Adaptive Grafana 11 dashboard. Optional panels depend on observed metric fields."""
from __future__ import annotations

import zlib
from . import v3, security, presentation, health_strip, alerts, wallboard

UID = 'bocki-adaptive-v4'
MANAGED_TAG = 'bocki-v4-managed'
# Each key denotes a concrete field contract, not physical hardware presence.
FIELDS = {
    'storage': ('disk/used_percent',),
    'network': ('net/bytes_recv', 'net/bytes_sent'),
    'smart': ('smart_device/health_ok', 'smart_device/temp_c'),
    'docker': ('docker/n_containers_running', 'docker/n_containers_stopped',
               'docker_container_cpu/usage_percent', 'docker_container_mem/usage'),
    'temperature': ('temp/temp', 'cpu_temperature/value'),
    'ups': tuple(f'{m}/{f}' for m in ('apcupsd', 'upsd') for f in
                 ('battery_charge_percent', 'load_percent', 'time_left_ns', 'input_voltage')) + ('upsd/real_power',),
    'kuma': ('prometheus/monitor_status', 'prometheus/monitor_response_time'),
    'firewall': ('loki/filterlog',),
}
LABELS = {'storage':'Speicher', 'network':'Netzwerk', 'smart':'SMART', 'docker':'Docker',
          'temperature':'Temperaturen', 'ups':'USV / UPS', 'kuma':'Uptime Kuma', 'firewall':'OPNsense · Firewall'}


def selected(module, modes, seen):
    mode = modes.get(module, 'auto')
    return mode == 'on' or (mode == 'auto' and bool(set(FIELDS[module]) & set(seen)))


def module_status(module, seen, fresh, errors):
    known = set(FIELDS[module]) & set(seen)
    source = 'loki' if module == 'firewall' else 'influx'
    if errors.get(source):
        return 'Datenquelle nicht prüfbar'
    current = known & set(fresh)
    if not known:
        return 'Noch keine Metriken erkannt'
    if not current:
        return 'Keine neuen Firewall-Logs (24 h)' if module == 'firewall' else 'Keine aktuellen Metriken (15 min)'
    if current != known:
        return 'Einzelne Messwerte fehlen (15 min)'
    return 'Erkannt'


def text_panel(title, content, width=24, height=3):
    return {'type':'text', 'title':title, 'options':{'mode':'markdown','content':content},
            'gridPos':{'x':0,'y':0,'w':width,'h':height}}


def ups_panels(known):
    result = []
    for measurement, driver in [('apcupsd','APC'),('upsd','NUT')]:
        for field, title, unit, conversion in [
            ('battery_charge_percent','Batterieladung','percent',''),
            ('load_percent','USV-Last','percent',''),
            ('time_left_ns','Restlaufzeit','s','float(v: r._value) / 1000000000.0'),
            ('input_voltage','Eingangsspannung','volt',''),
            ('real_power','Wirkleistung','watt','')]:
            if f'{measurement}/{field}' not in known:
                continue
            p = v3.panel(f'{driver} · {title}', v3.flux(measurement, field, latest=True, convert=conversion),
                         kind='stat', width=6, height=5, unit=unit,
                         label='${__field.labels.host} · ${__field.labels.ups_name}',
                         description='Aktuelle Messwerte der USV; Last in Prozent ist keine Leistung in Watt.')
            if field == 'battery_charge_percent':
                p['fieldConfig']['defaults'].update(color={'mode':'thresholds'}, thresholds={'mode':'absolute','steps':[
                    {'value':None,'color':'red'},{'value':30,'color':'orange'},{'value':60,'color':'green'}]})
            result.append(p)
    # Equal-sized stat tiles fill the final line, avoiding an empty slot.
    if result and len(result) % 4:
        last = result[-(len(result)%4):]
        for i,p in enumerate(last):
            p['gridPos']['w'] = 24//len(last) + (1 if i < 24%len(last) else 0)
    return result


def panels_for(module, known):
    if module == 'ups':
        return ups_panels(known)
    if module == 'firewall':
        return security.panels(adaptive=True) if 'loki/filterlog' in known else []
    if module == 'storage':
        candidates = [('disk/used_percent',p) for p in v3.disks()]
    elif module == 'network':
        candidates = list(zip(FIELDS[module],v3.network()))
    elif module == 'smart':
        candidates = list(zip(FIELDS[module],v3.smart()))
    elif module == 'docker':
        keys = [*FIELDS[module][:2], FIELDS[module][2], FIELDS[module][2], FIELDS[module][3]]
        candidates = list(zip(keys,v3.docker()))
    elif module == 'temperature':
        candidates = [(FIELDS[module][0],v3.hardware()[1]),(FIELDS[module][1],v3.hardware(True)[1])]
    elif module == 'kuma':
        candidates = list(zip(FIELDS[module],v3.kuma()))
    else:
        raise ValueError('Unbekanntes Modul')
    return [p for key,p in candidates if key in known]


def dashboard(modes=None, seen=(), fresh=(), errors=None, *, layout='expanded'):
    if layout not in ('expanded', 'compact', 'wallboard'):
        raise ValueError('Ungültiger Ansichtsmodus')
    modes, errors = modes or {}, errors or {}
    seen, fresh = set(seen), set(fresh)
    sections = [('System · Status',v3.status()), ('System · Verlauf',v3.trends())]
    summaries = health_strip.summaries(modes, seen)
    active = [k for k in LABELS if selected(k, modes, seen)]
    if active:
        warnings = [LABELS[k] for k in active if module_status(k,seen,fresh,errors) != 'Erkannt']
        message = ('**Datenerfassung:** ' + str(len(active)-len(warnings)) + '/' + str(len(active)) +
                   ' sichtbare Module mit aktuellen bekannten Feldern. ' +
                   ('**Prüfen:** ' + ', '.join(warnings) + '. ' if warnings else '') +
                   'Stackweit, unabhängig vom Hostfilter. Keine Aussage über die Gesundheit aller Geräte.')
        sections[0][1].append(text_panel('Datenerfassung · Modulstatus',message))
    if summaries:
        sections[0][1].extend(summaries)
    sections[0][1].append(alerts.panel())
    if errors:
        sections.insert(0, ('Datenerfassung', [text_panel('Erkennung eingeschränkt', '**Datenquelle nicht prüfbar.** Bereits bekannte Module bleiben erhalten. Details im AIO-Manager.')]))
    for module in ('ups','smart','storage','temperature','docker','network','firewall','kuma'):
        label = LABELS[module]
        if not selected(module,modes,seen):
            continue
        status = module_status(module,seen,fresh,errors)
        panels = panels_for(module,seen)
        if status != 'Erkannt':
            panels.insert(0,text_panel('Modulstatus', '**'+status+'**. Das Modul bleibt sichtbar.'))
        if not panels:
            panels = [text_panel('Modulstatus','Keine unterstützten Felder erkannt.')]
        sections.append((label,panels))
    if layout == 'wallboard':
        sections_by_name = dict(sections)
        sections_by_name['System · Status'].insert(0,text_panel('Bocki · Homelab Cockpit',
            '# BOCKI · HOMELAB\nServer • Hardware • Netzwerk • Sicherheit  |  Hostfilter gilt für Influx-Metriken.'))
        panels = wallboard.layout(sections)
    else:
        panels = presentation.modern_layout(sections)
    # Stable IDs across module insertion/removal (also retain identity of stat panels).
    section = ''
    for p in panels:
        if p['type']=='row':
            section = p['title']
        p['id'] = zlib.crc32((section+'|'+p['type']+'|'+p['title']).encode()) & 0x7fffffff or 1
    assert len({p['id'] for p in panels}) == len(panels)
    if layout == 'wallboard':
        for p in panels:
            wallboard.style(p)
    if layout == 'compact':
        panels = presentation.collapse_details(panels, {LABELS[k] for k in ('temperature','docker','network','kuma')})
    variables = [v3.host_variable()]
    return {'uid':UID,'title':'Bocki · Homelab – Übersicht','tags':['bocki','bocki-v4',MANAGED_TAG],
            'description':'AIO-verwaltete Übersicht. Module werden stackweit erkannt; der Hostfilter betrifft nur Influx-Metriken. Eigene Anpassungen bitte in einer Kopie speichern.',
            'editable':False,'schemaVersion':39,'timezone':'browser','refresh':'1m','graphTooltip':1,
            'links':presentation.links(hosts=True,security=selected('firewall',modes,seen)),
            'time':{'from':'now-6h','to':'now'},'templating':{'list':variables},'panels':panels}
