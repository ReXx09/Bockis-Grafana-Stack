"""Read-only stack planning. Never changes containers or configuration."""
from .services import SERVICE_DEFINITIONS

CORE = ('influxdb', 'grafana', 'telegraf')
LOGGING = ('loki', 'alloy')
PROFILES = {'minimal': CORE, 'standard': CORE + LOGGING, 'ultimate': CORE + LOGGING}


def preview(payload, state):
    if not isinstance(payload, dict) or set(payload) not in ({'profile'}, {'profile', 'services'}):
        raise ValueError('Ungültiges Installationsprofil')
    profile = payload['profile']
    if not isinstance(profile,str):
        raise ValueError('Ungültiges Installationsprofil')
    if profile == 'custom':
        requested = payload.get('services')
        if not isinstance(requested,list) or any(not isinstance(s,str) or s not in SERVICE_DEFINITIONS for s in requested):
            raise ValueError('Ungültige Dienstauswahl')
        selected = set(requested) | set(CORE)
        if 'alloy' in selected:
            selected.add('loki')
    elif profile in PROFILES and set(payload)=={'profile'}:
        selected = set(PROFILES[profile])
    else:
        raise ValueError('Unbekanntes Installationsprofil')
    rows = []
    for key, definition in SERVICE_DEFINITIONS.items():
        status = 'unknown' if state.get('docker_error') else state['services'].get(key,{}).get('status','unknown')
        rows.append({'service':key,'image':definition['image'],'selected':key in selected,
                     'status':status,'proposal': 'keep-outside-profile' if key not in selected else 'check' if status=='unknown' else 'install-candidate' if status=='not-created' else 'keep'})
    return {'profile':profile,'preview_only':True,'services':rows,
            'optional_integrations':['uptime-kuma','geoip','alerting','energy'] if profile=='ultimate' else [],
            'note':'Nur Planung. Vorhandene Container werden weder gestoppt noch entfernt. Die bisherige Installation bleibt unverändert.'}
