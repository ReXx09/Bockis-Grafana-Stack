"""Optional per-host hardware metric contracts (Telegraf 1.34 and explicit custom inputs)."""
from . import v3

# measurement/field: title, unit, conversion, label, latest
GPU_LABEL = '${__field.labels.name} · ${__field.labels.uuid}'
SPECS = {
    'gpu': ('NVIDIA GPU', {
        'nvidia_smi/utilization_gpu': ('GPU-Auslastung', 'percent', '', GPU_LABEL, False),
        'nvidia_smi/memory_used': ('VRAM belegt', 'bytes', 'float(v: r._value) * 1048576.0', GPU_LABEL, False),
        'nvidia_smi/memory_total': ('VRAM gesamt', 'bytes', 'float(v: r._value) * 1048576.0', GPU_LABEL, True),
        'nvidia_smi/temperature_gpu': ('GPU-Temperatur', 'celsius', '', GPU_LABEL, False),
        'nvidia_smi/fan_speed': ('GPU-Lüfter', 'percent', '', GPU_LABEL, False),
        'nvidia_smi/power_draw': ('GPU-Leistungsaufnahme', 'watt', '', GPU_LABEL, False),
    }),
    'zfs': ('ZFS · ARC & Pools', {
        'zfs/arcstats_size': ('ARC-Größe', 'bytes', '', '${__field.labels.host}', False),
        'zfs/arcstats_c': ('ARC-Zielgröße', 'bytes', '', '${__field.labels.host}', False),
        'bocki_zpool/used_percent': ('ZFS-Pool · Belegung', 'percent', '', '${__field.labels.pool}', True),
        'bocki_zpool/health_code': ('ZFS-Pool · Gesundheit', 'short', '', '${__field.labels.pool}', True),
    }),
    'array': ('Unraid · Array', {
        'bocki_unraid/array_started': ('Array-Status', 'short', '', '${__field.labels.host}', True),
        'bocki_unraid/parity_progress_percent': ('Array-Synchronisation · Fortschritt', 'percent', '', '${__field.labels.host}', True),
        'bocki_unraid/parity_errors': ('Letzte gemeldete Sync-Fehler', 'short', '', '${__field.labels.host}', True),
    }),
    'energy': ('Energie · Messwerte', {
        'upsd/real_power': ('USV · Wirkleistung', 'watt', '', '${__field.labels.ups_name}', False),
        'bocki_energy/power_w': ('Leistungsaufnahme', 'watt', '', '${__field.labels.meter}', False),
        'bocki_energy/energy_kwh_total': ('Zählerstand', 'kwatth', '', '${__field.labels.meter}', True),
    }),
    'fans': ('Lüfter', {
        'bocki_fan/rpm': ('Lüfterdrehzahl', 'rotrpm', '', '${__field.labels.sensor}', False),
    }),
}
FIELDS = {key: tuple(spec) for key, (_, spec) in SPECS.items()}
LABELS = {key: label for key, (label, _) in SPECS.items()}


def panels_for(module, known):
    panels = []
    for key, (title, unit, conversion, label, latest) in SPECS[module][1].items():
        if key not in known:
            continue
        measurement, field = key.split('/')
        p = v3.panel(title, v3.flux(measurement, field, latest=latest, convert=conversion),
                     kind='stat' if latest else 'timeseries', width=12, height=5 if latest else 8,
                     unit=unit, label=label, description='Nur tatsächlich empfangene Messwerte; keine Schätzung.')
        if key in ('bocki_zpool/health_code', 'bocki_unraid/array_started'):
            names = ('Nicht ONLINE', 'ONLINE') if module == 'zfs' else ('Gestoppt', 'Gestartet')
            p['fieldConfig']['defaults'].update(mappings=[{'type':'value','options':{
                '0':{'text':names[0],'color':'red'},'1':{'text':names[1],'color':'green'}}}],
                color={'mode':'thresholds'}, thresholds={'mode':'absolute','steps':[{'value':None,'color':'red'},{'value':1,'color':'green'}]})
        panels.append(p)
    return panels
