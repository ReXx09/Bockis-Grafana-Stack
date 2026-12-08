"""Shared native Grafana 11 presentation, without changing metric queries or IDs."""
from . import v3

# Fixed layout categories, not dynamic measurement cardinality.
def kind(panel):
    if panel["type"] == "stat":
        return "stat"
    if panel["type"] in ("timeseries", "bargauge", "geomap"):
        return "chart"
    return "full"


def style_panel(panel):
    t = panel["type"]
    g = panel["gridPos"]
    options = panel.setdefault("options", {})
    defaults = panel.get("fieldConfig", {}).get("defaults", {})
    if t == "stat":
        g["h"] = 4
        options.update(orientation="auto", colorMode="value", graphMode="none",
                       justifyMode="auto", wideLayout=True)
        if defaults.get("displayName"):
            options["textMode"] = "value_and_name"
        # Neutral value if the metric has no defined severity or semantic color.
        if "color" not in defaults and "thresholds" not in defaults:
            options["colorMode"] = "none"
    elif t == "timeseries":
        g["h"] = 7
        defaults.setdefault("color", {"mode": "palette-classic"})
        custom = defaults.setdefault("custom", {})
        custom.update(lineWidth=2, fillOpacity=9, showPoints="never", spanNulls=False)
        options["legend"] = {"displayMode": "list", "placement": "bottom", "calcs": []}
        options["tooltip"] = {"mode": "multi", "sort": "desc"}
    elif t == "bargauge":
        g["h"] = max(6, min(g["h"], 8))
        options.update(orientation="horizontal", displayMode="basic", showUnfilled=True)
    elif t == "logs":
        g["h"] = 9
        options.update(showLabels=False, wrapLogMessage=True, enableLogDetails=True)
    elif t == "text":
        g["h"] = 3
    return panel


def modern_layout(sections):
    """Four KPI tiles, two charts, full-width notices/logs; fill incomplete lines.

    Keep section and panel order and titles. Never mix KPI and chart lines.
    All rows remain expanded so no nested-panel migration is needed.
    """
    for _, panels in sections:
        line = []
        current = None
        def flush():
            if line:
                width = 24 // len(line)
                for p in line:
                    p["gridPos"]["w"] = width
                line.clear()
        for p in panels:
            style_panel(p)
            group = kind(p)
            capacity = 4 if group == "stat" else 2 if group == "chart" else 1
            if group != current or len(line) >= capacity:
                flush()
            current = group
            line.append(p)
            if len(line) == capacity:
                flush()
        flush()
    return v3.row_layout(sections)


def links(*, overview=False, hosts=False, security=False):
    """Tag-filtered native dashboard links; no guessed destination UIDs."""
    result = []
    for enabled, title, tag in [
        (overview, "Homelab", "bocki-v4-managed"),
        (hosts, "Geräte", "bocki-v521-host-managed"),
        (security, "Firewall / Security", "v541"),
    ]:
        if enabled:
            result.append({"title":title,"type":"dashboards","tags":[tag],
                           "asDropdown":True,"keepTime":True,"includeVars":False})
    return result


def collapse_details(panels, section_names):
    """Collapse selected healthy rows after assigning stable IDs.

    Grafana 11 stores children inside collapsed row panels. Their coordinates
    remain absolute relative to the row's current position, while subsequent
    visible rows are shifted up by the hidden height.
    """
    result = []
    offset = 0
    i = 0
    while i < len(panels):
        row = panels[i]
        j = i + 1
        while j < len(panels) and panels[j]["type"] != "row":
            j += 1
        children = panels[i+1:j]
        original_y = row["gridPos"]["y"]
        row["gridPos"]["y"] -= offset
        for child in children:
            child["gridPos"]["y"] -= offset
        # A text warning must never be hidden inside a collapsed row.
        if (row["type"] == "row" and row["title"] in section_names and children
                and all(p["type"] != "text" for p in children)):
            row["collapsed"] = True
            row["panels"] = children
            offset += max(p["gridPos"]["y"] + p["gridPos"]["h"] for p in children) - row["gridPos"]["y"] - 1
            result.append(row)
        else:
            result.extend([row, *children])
        i = j
    return result
