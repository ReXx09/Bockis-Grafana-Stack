"""Worst reported recent reading per host, not a physical health guarantee."""
from . import v3

def summaries(modes, seen):
    from . import v4
    result=[]
    def enabled(module, field):
        return field in seen and v4.selected(module,modes,seen)
    if enabled("smart","smart_device/health_ok"):
        p=v3.smart()[0]
        p["title"]="SMART · schlechtester gemeldeter Status"
        p["targets"][0]["query"]+='\n  |> group(columns: ["host"])\n  |> min()'
        p["fieldConfig"]["defaults"]["displayName"]="${__field.labels.host}"
        p["fieldConfig"]["defaults"]["mappings"][0]["options"]["1"]["text"]="Gemeldet OK"
        p["description"]="Schlechtester gemeldeter SMART-Status je Host aus den letzten 5 Minuten vor Zeitraumende. Nicht meldende Laufwerke sind nicht bewertet."
        result.append(p)
    if enabled("storage","disk/used_percent"):
        q=v3.flux("disk","used_percent",latest=True)+'\n  |> group(columns: ["host"])\n  |> max()'
        result.append(v3.panel("Speicher · höchste gemeldete Belegung",q,kind="stat",unit="percent",thresholds=(80,90),min=0,max=100,description="Höchste gemeldete Dateisystembelegung je Host; fehlende Dateisysteme sind nicht bewertet. Letzte 5 Minuten vor Zeitraumende."))
    for measurement,driver in (("apcupsd","APC"),("upsd","NUT")):
        field=measurement+"/battery_charge_percent"
        if enabled("ups",field):
            p=next(p for p in v4.ups_panels({field}) if p["title"].startswith(driver))
            p["title"]=driver+" · niedrigste gemeldete Batterieladung"
            p["targets"][0]["query"]+='\n  |> group(columns: ["host"])\n  |> min()'
            p["fieldConfig"]["defaults"]["displayName"]="${__field.labels.host}"
            p["description"]="Niedrigste gemeldete Batterieladung je Host. Nicht meldende USV sind nicht bewertet. Letzte 5 Minuten vor Zeitraumende."
            result.append(p)
    return result
