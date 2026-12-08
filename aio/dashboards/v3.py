"""Native Grafana panels for the existing InfluxDB/Flux and Loki contract.

New UIDs deliberately coexist with locally customised V1/V2 dashboards.
"""
from __future__ import annotations

import json
from typing import Any

INFLUX = {"type": "influxdb", "uid": "InfluxDB"}
LOKI = {"type": "loki", "uid": "Loki"}
HOST = 'r.host =~ /^${host:regex}$/'


def flux(measurement: str, field: str, *, extra: str = "", latest: bool = False,
         convert: str = "", rate: bool = False, host: bool = True) -> str:
    # Preserve the original series keys so different hosts/devices never mix.
    start = 'date.sub(d: 5m, from: v.timeRangeStop)' if latest else 'v.timeRangeStart'
    clauses = [f'r._measurement == "{measurement}"', f'r._field == "{field}"']
    if host:
        clauses.append(HOST)
    if extra:
        clauses.append(extra)
    query = ('import "date"\n' if latest else '') + f'from(bucket: v.defaultBucket)\n  |> range(start: {start}, stop: v.timeRangeStop)\n  |> filter(fn: (r) => {" and ".join(clauses)})'
    if rate:
        query += '\n  |> derivative(unit: 1s, nonNegative: true)'
    if convert:
        query += '\n  |> map(fn: (r) => ({r with _value: ' + convert + '}))'
    return query + ('\n  |> last()' if latest else '\n  |> aggregateWindow(every: v.windowPeriod, fn: mean, createEmpty: false)')


def defaults(unit: str, thresholds: tuple[int, int] | None = None, label: str = "", **kwargs: Any) -> dict:
    config = {"unit": unit, "noValue": "Keine Daten", **kwargs}
    if label:
        config["displayName"] = label
    if thresholds:
        config.update(color={"mode": "thresholds"}, thresholds={"mode": "absolute", "steps": [
            {"color": "green", "value": None}, {"color": "orange", "value": thresholds[0]},
            {"color": "red", "value": thresholds[1]}]})
    return config


def panel(title: str, query: str, *, kind: str = "timeseries", width: int = 12,
          unit: str = "short", label: str = "${__field.labels.host}",
          thresholds: tuple[int, int] | None = None, description: str = "", height: int = 8,
          datasource: dict = INFLUX, instant: bool = False, **kwargs: Any) -> dict:
    target = {"refId": "A", "datasource": datasource}
    if datasource == INFLUX:
        target["query"] = query
    else:
        target.update(expr=query, queryType="instant" if instant else "range", editorMode="code")
    config = defaults(unit, thresholds, label, **kwargs)
    options: dict = {}
    if kind in ("stat", "bargauge"):
        options = {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                   "orientation": "horizontal", "textMode": "auto"}
        if kind == "stat":
            options.update(colorMode="value", graphMode="none", justifyMode="auto", wideLayout=True)
        else:
            options.update(displayMode="gradient", showUnfilled=True)
    elif kind == "timeseries":
        config["custom"] = {"drawStyle": "line", "lineWidth": 2, "fillOpacity": 12,
                            "showPoints": "never", "spanNulls": False, "axisPlacement": "auto",
                            "scaleDistribution": {"type": "linear"}}
        options = {"legend": {"displayMode": "table", "placement": "bottom", "calcs": ["lastNotNull", "max"]},
                   "tooltip": {"mode": "multi", "sort": "desc"}}
    elif kind == "logs":
        options = {"showTime": True, "showLabels": True, "wrapLogMessage": True,
                   "sortOrder": "Descending", "enableLogDetails": True, "dedupStrategy": "none"}
    return {"type": kind, "title": title, "description": description, "datasource": datasource,
            "targets": [target], "fieldConfig": {"defaults": config, "overrides": []},
            "options": options, "gridPos": {"w": width, "h": height, "x": 0, "y": 0},
            "maxDataPoints": 600, "interval": "30s"}


def row_layout(sections: list[tuple[str, list[dict]]]) -> list[dict]:
    """Pack entire lines using their maximum height; no absolute y offsets."""
    result = []
    y = 0
    for title, panels in sections:
        result.append({"type": "row", "title": title, "collapsed": False, "panels": [],
                       "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}})
        y += 1
        x = line_height = 0
        for item in panels:
            g = item["gridPos"]
            if x + g["w"] > 24:
                y += line_height
                x = line_height = 0
            g.update(x=x, y=y)
            result.append(item)
            x += g["w"]
            line_height = max(line_height, g["h"])
        y += line_height
    for i, item in enumerate(result, 1):
        item["id"] = i
    return result


def host_variable(role: str = "") -> dict:
    predicate = 'r._measurement == "system"'
    if role:
        predicate += f' and r.host =~ /{role}/'
    query = ('import "influxdata/influxdb/schema"\n'
             'schema.tagValues(bucket: v.defaultBucket, tag: "host", '
             f'predicate: (r) => {predicate}, start: -30d)')
    return {"name": "host", "label": "Host", "type": "query", "datasource": INFLUX,
            "query": query, "definition": query, "refresh": 1, "sort": 1, "multi": True,
            "includeAll": True, "allValue": ".*", "current": {"text": "All", "value": "$__all"},
            "options": [], "hide": 0}


def cpu(latest: bool = False) -> str:
    return flux("cpu", "usage_idle", extra='r.cpu == "cpu-total"', latest=latest, convert='100.0 - float(v: r._value)')


def status() -> list[dict]:
    age = ('import "date"\nfrom(bucket: v.defaultBucket)\n'
           '  |> range(start: date.sub(d: 24h, from: v.timeRangeStop), stop: v.timeRangeStop)\n'
           f'  |> filter(fn: (r) => r._measurement == "system" and r._field == "uptime" and {HOST})\n'
           '  |> last()\n  |> map(fn: (r) => ({r with _value: float(v: int(v: v.timeRangeStop) - int(v: r._time)) / 1000000000.0}))')
    return [panel("CPU · aktuell", cpu(True), kind="stat", width=6, height=5, unit="percent", thresholds=(70, 90), min=0, max=100),
            panel("RAM · aktuell", flux("mem", "used_percent", latest=True), kind="stat", width=6, height=5, unit="percent", thresholds=(80, 90), min=0, max=100),
            panel("Uptime", flux("system", "uptime", latest=True), kind="stat", width=6, height=5, unit="dtdurations"),
            panel("Letztes Lebenszeichen", age, kind="stat", width=6, height=5, unit="s", thresholds=(90, 300),
                  description="Alter des letzten Uptime-Messpunkts relativ zum Ende des Zeitraums; Suche bis 24h zurück. Fehlende Hosts sind nicht automatisch offline.")]


def trends() -> list[dict]:
    return [panel("CPU-Auslastung", cpu(), unit="percent", min=0, max=100),
            panel("RAM-Auslastung", flux("mem", "used_percent"), unit="percent", min=0, max=100)]


def disks() -> list[dict]:
    label = "${__field.labels.host} · ${__field.labels.path}"
    return [panel("Dateisysteme · Belegung", flux("disk", "used_percent", latest=True), kind="bargauge", unit="percent", thresholds=(80, 90), label=label, min=0, max=100),
            panel("Dateisysteme · Verlauf", flux("disk", "used_percent"), unit="percent", label=label, min=0, max=100)]


def network() -> list[dict]:
    label = "${__field.labels.host} · ${__field.labels.interface}"
    return [panel(title, flux("net", field, rate=True, convert="float(v: r._value) * 8.0"), unit="bps", label=label, min=0,
                  description="Durchsatz pro Interface aus Byte-Zählern; negative Zählerdifferenzen werden verworfen.")
            for title, field in [("Netzwerk · Empfang", "bytes_recv"), ("Netzwerk · Versand", "bytes_sent")]]


def hardware(raspi: bool = False) -> list[dict]:
    core = panel("CPU-Threads · aktuell", flux("cpu", "usage_idle", extra='r.cpu != "cpu-total"', latest=True, convert='100.0 - float(v: r._value)'),
                 kind="bargauge", unit="percent", thresholds=(70, 90), label="${__field.labels.host} · ${__field.labels.cpu}", min=0, max=100)
    temp = panel("CPU-Temperatur · SoC" if raspi else "Temperatursensoren", flux("cpu_temperature", "value", convert="float(v: r._value) / 1000.0") if raspi else flux("temp", "temp"),
                 unit="celsius", label="${__field.labels.host}" if raspi else "${__field.labels.host} · ${__field.labels.sensor}",
                 description="Raspberry-Dateisensor in Milligrad, umgerechnet in °C." if raspi else "Sensoren aus inputs.temp; Zuordnung abhängig von der Hardware.")
    return [core, temp]


def smart() -> list[dict]:
    label = "${__field.labels.host} · ${__field.labels.device}"
    health = panel("SMART · Gesundheitsstatus", flux("smart_device", "health_ok", latest=True, convert="if r._value then 1 else 0"), kind="stat", unit="short", label=label,
                   description="Nur vom Agent gemeldete Laufwerke; fehlende Werte bedeuten nicht gesund.",
                   mappings=[{"type": "value", "options": {"0": {"text": "FEHLER", "color": "red", "index": 0}, "1": {"text": "OK", "color": "green", "index": 1}}}])
    health["fieldConfig"]["defaults"].update(color={"mode": "thresholds"}, thresholds={"mode": "absolute", "steps": [{"value": None, "color": "red"}, {"value": 1, "color": "green"}]})
    return [health, panel("SMART · Laufwerkstemperatur", flux("smart_device", "temp_c", latest=True), kind="bargauge", unit="celsius", label=label, thresholds=(45, 55), min=0, max=80,
                          description="Orientierungswerte; Grenzwerte je HDD-/SSD-Modell prüfen.")]


def docker() -> list[dict]:
    label = "${__field.labels.host} · ${__field.labels.container_name}"
    return [panel("Docker · laufend", flux("docker", "n_containers_running", latest=True), kind="stat", width=6, height=5),
            panel("Docker · gestoppt", flux("docker", "n_containers_stopped", latest=True), kind="stat", width=6, height=5),
            panel("Docker · CPU aktuell", flux("docker_container_cpu", "usage_percent", latest=True, extra='r.cpu == "cpu-total"'), kind="bargauge", width=12, height=5, unit="percent", label=label),
            panel("Docker · CPU-Verlauf", flux("docker_container_cpu", "usage_percent", extra='r.cpu == "cpu-total"'), unit="percent", label=label),
            panel("Docker · RAM aktuell", flux("docker_container_mem", "usage", latest=True), kind="bargauge", unit="bytes", label=label)]


def firewall(full: bool = False) -> list[dict]:
    base = '{source="opnsense",service="filterlog"'
    panels = []
    for action, color, title in [("block", "red", "Firewall · blockiert"), ("pass", "green", "Firewall · erlaubt")]:
        p = panel(title, f'sum(count_over_time({base},action="{action}"}}[$__range]))', kind="stat", width=6, height=5, label="", datasource=LOKI, instant=True,
                  description="Anzahl protokollierter Ereignisse im gewählten Zeitraum, nicht Anzahl eindeutiger Verbindungen. Keine Daten können auch fehlende Log-Erfassung bedeuten.")
        p["fieldConfig"]["defaults"]["color"] = {"mode": "fixed", "fixedColor": color}
        panels.append(p)
    p = panel("Firewall · Ereignisse/s", f'sum by (action) (rate({base},action=~"pass|block"}}[$__interval]))', datasource=LOKI, label="${__field.labels.action}", height=5, unit="ops", min=0)
    p["fieldConfig"]["overrides"] = [{"matcher": {"id": "byName", "options": a}, "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": c}}]} for a,c in [("block","red"),("pass","green")]]
    panels.append(p)
    if full:
        panels += [panel("Blockierungen · Top-Interfaces", f'topk(10, sum by (interface) (count_over_time({base},action="block"}}[$__range])))', kind="bargauge", label="${__field.labels.interface}", datasource=LOKI, instant=True),
                   panel("Blockierungen · Richtung", f'sum by (direction) (count_over_time({base},action="block"}}[$__range]))', kind="bargauge", label="${__field.labels.direction}", datasource=LOKI, instant=True),
                   panel("Firewall · Ereignisprotokoll", base + ',action=~"${action:regex}"}', kind="logs", width=24, height=12, label="", datasource=LOKI)]
    return panels


def kuma() -> list[dict]:
    # metric_version=2 stores Prometheus metric names as fields.
    label = "${__field.labels.monitor_name}"
    p = panel("Uptime Kuma · Statuscode", flux("prometheus", "monitor_status", latest=True, host=False), kind="stat", label=label,
              description="Rohstatus des Prometheus-Exports; tatsächliches Feld und Statuscodes in deiner Kuma-Version prüfen.")
    return [p, panel("Uptime Kuma · Antwortzeit", flux("prometheus", "monitor_response_time", host=False), unit="ms", label=label)]


def dashboard(role: str, include_uptime_kuma: bool = False) -> dict:
    titles = {"overview": "Bocki V3 · Homelab", "unraid": "Bocki V3 · Unraid", "raspi": "Bocki V3 · Raspberry Pi", "opnsense": "Bocki V3 · OPNsense"}
    roles = {"overview": "", "unraid": "^bocki-aio$", "raspi": "^raspi", "opnsense": "^opnsense$"}
    sections = [("01 · Status", status()), ("02 · Auslastung", trends())]
    if role in ("overview", "opnsense"):
        sections.append(("03 · Firewall", firewall(role == "opnsense")))
    if role in ("unraid", "raspi"):
        sections.append(("03 · Hardware", hardware(role == "raspi")))
    sections.extend([("04 · Speicher", disks()), ("05 · Netzwerk", network())])
    if role == "unraid":
        sections.extend([("06 · SMART", smart()), ("07 · Docker", docker())])
    if role == "overview":
        sections.append(("06 · SMART und Docker", [*smart(), *docker()[:2]]))
    if role == "overview" and include_uptime_kuma:
        sections.append(("07 · Uptime Kuma (optional)", kuma()))
    variables = [host_variable(roles[role])]
    if role == "opnsense":
        variables.append({"name": "action", "label": "Firewall-Logfilter", "type": "custom", "query": "pass,block", "multi": True,
                          "includeAll": True, "allValue": "pass|block", "current": {"text": "All", "value": "$__all"}, "options": []})
    panels = row_layout(sections)
    # The variable's All option is .*; enforce role scope independently.
    if roles[role]:
        for item in panels:
            for target in item.get("targets", []):
                if "query" in target:
                    target["query"] = target["query"].replace(HOST, HOST + f' and r.host =~ /{roles[role]}/')
    return {"uid": f"bocki-{role}-v3", "title": titles[role], "description": "V3 · Native Grafana-Panels. Hostfilter gilt nur für InfluxDB-Metriken; Firewall verwendet OPNsense-Loki-Logs.",
            "tags": ["bocki", "bocki-v3", role], "timezone": "browser", "schemaVersion": 39, "version": 1, "editable": True,
            "refresh": "1m", "time": {"from": "now-6h", "to": "now"}, "graphTooltip": 1,
            "templating": {"list": variables}, "links": [{"title": "Bocki V3 · Dashboards", "type": "dashboards", "tags": ["bocki-v3"], "asDropdown": True, "keepTime": True, "includeVars": False}],
            "panels": panels}


def dashboard_files(include_uptime_kuma: bool = False) -> dict[str, str]:
    return {f"bocki-{role}-v3.json": json.dumps(dashboard(role, include_uptime_kuma), indent=2, ensure_ascii=False) + "\n"
            for role in ("overview", "unraid", "raspi", "opnsense")}


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--uptime-kuma", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for name, content in dashboard_files(args.uptime_kuma).items():
        (args.output / name).write_text(content, encoding="utf-8")
