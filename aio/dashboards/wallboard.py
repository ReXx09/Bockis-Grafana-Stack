"""Native Grafana 11 wallboard inspired by dense Unraid monitoring dashboards.

Keep all existing query contracts, field mappings and semantic thresholds.
Only the new layout adds a static header. No external images, CSS or plugins.
"""
from . import presentation, v3

GAUGES={"CPU · aktuell","RAM · aktuell"}
COLOR_STATUS={"Letztes Lebenszeichen","SMART · Gesundheitsstatus",
              "SMART · schlechtester gemeldeter Status"}

def layout(sections):
    # Reuse the normal layout's grouping, then fit a denser 24-column grid.
    # A stat and a bar gauge may share a line only with similar heights.
    for title,panels in sections:
        line=[]
        category=None
        def flush():
            if line:
                width=24//len(line)
                for p in line:p["gridPos"]["w"]=width
                line.clear()
        for p in panels:
            presentation.style_panel(p)
            t=p["type"]
            group="stat" if t=="stat" else "chart" if t in ("timeseries","bargauge","geomap") else "full"
            capacity=4 if group=="stat" else 2 if group=="chart" else 1
            if group!=category:flush()
            category=group
            g=p["gridPos"]
            if t=="stat":g["h"]=6 if title=="System · Status" else 4
            elif t in ("timeseries","bargauge","geomap"):g["h"]=6
            elif t=="alertlist":g["h"]=6
            elif t=="logs":g["h"]=8
            elif t=="text":g["h"]=3
            line.append(p)
            if len(line)==capacity:flush()
        flush()
    return v3.row_layout(sections)

def style(p):
    t=p["type"]
    opts=p.get("options",{})
    defaults=p.get("fieldConfig",{}).get("defaults",{})
    if t=="stat" and p["title"] in GAUGES:
        # Called AFTER IDs are assigned using the legacy stat identity.
        # Native gauge keeps the original query, per-host series and thresholds.
        p["type"]="gauge"
        p["options"]={"reduceOptions":opts["reduceOptions"],
                      "orientation":"auto","showThresholdLabels":False,
                      "showThresholdMarkers":True,"sizing":"auto"}
    elif t=="stat":
        opts.update(orientation="auto",wideLayout=True,graphMode="none",
                    textMode="value_and_name" if defaults.get("displayName") else "auto")
        if p["title"] in COLOR_STATUS and defaults.get("thresholds"):
            opts["colorMode"]="background_solid"
        if p["title"]=="Uptime":
            opts["colorMode"]="none"
    elif t=="timeseries":
        custom=defaults.setdefault("custom",{})
        custom.update(fillOpacity=22,lineWidth=1,showPoints="never",spanNulls=False)
        opts["legend"]={"displayMode":"table","placement":"bottom","calcs":["lastNotNull","max"]}
        opts["tooltip"]={"mode":"multi","sort":"desc"}
    elif t=="bargauge":
        opts.update(orientation="horizontal",displayMode="gradient",showUnfilled=True)
    return p
