"""Native Grafana 11 unified alert list; independent of the metric host filter."""

def panel():
    return {
        "type":"alertlist",
        "title":"Alarme · Aufmerksamkeit erforderlich",
        "description":"Aktuelle Grafana-Alarme der sichtbaren Organisation: Alerting, Pending, No Data und Error. Nicht auf den Hostfilter begrenzt. Leere Liste ist kein Gesundheitsnachweis; Regeln müssen eingerichtet sein. Maximal 20 Einträge.",
        "gridPos":{"x":0,"y":0,"w":24,"h":8},
        "options":{
            "viewMode":"list","groupMode":"default","groupBy":[],
            "maxItems":20,"sortOrder":3,"dashboardAlerts":False,
            "alertName":"","alertInstanceLabelFilter":"","datasource":"-- Grafana --",
            "showInstances":True,"showInactiveAlerts":False,
            "stateFilter":{"firing":True,"pending":True,"noData":True,"normal":False,"error":True}
        },
        "links":[{"title":"Alle Alarmregeln öffnen","url":"/grafana/alerting/list","targetBlank":True}]
    }
