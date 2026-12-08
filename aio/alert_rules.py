"""Explicit, create-only paused Grafana alert templates from recent fields."""
import hashlib
import json
import re
from .adaptive import influx_fields
from .dashboard_catalog import _api

FOLDER = "bocki-alert-rules"
TITLE = "Bocki - Alarmregeln"
GROUP = "Bocki Hardware"
RULE_PATH = "/v1/provisioning/alert-rules"
# key, optional dashboard module, measurement/field, title, comparison, value,
# pending duration, unit, conversion. Fixed initial defaults, editable in Grafana.
SPECS = {
    "cpu": (None,"cpu/usage_idle","CPU-Auslastung","gt",90,"5m","%", "100.0 - float(v: r._value)"),
    "ram": (None,"mem/used_percent","RAM-Auslastung","gt",90,"5m","%", "float(v: r._value)"),
    "disk": ("storage","disk/used_percent","Dateisystem-Belegung","gt",90,"5m","%", "float(v: r._value)"),
    "smart": ("smart","smart_device/health_ok","SMART-Fehler","lt",1,"1m","Status", "if r._value then 1.0 else 0.0"),
    "temp": ("temperature","temp/temp","Temperatursensor","gt",80,"5m","°C", "float(v: r._value)"),
    "soc": ("temperature","cpu_temperature/value","SoC-Temperatur","gt",80,"5m","°C", "float(v: r._value) / 1000.0"),
    "apc": ("ups","apcupsd/battery_charge_percent","APC-Batterieladung","lt",30,"2m","%", "float(v: r._value)"),
    "nut": ("ups","upsd/battery_charge_percent","NUT-Batterieladung","lt",30,"2m","%", "float(v: r._value)"),
}

def model(key,bucket,org_id):
    # Avoid interpolated Flux strings or dashboard variables in server-side rules.
    if not isinstance(bucket,str) or not re.fullmatch(r"[a-zA-Z0-9_. -]{1,128}",bucket):
        raise ValueError("Bucketname nicht für diese Vorschau unterstützt")
    if type(org_id) is not int or org_id<1:
        raise ValueError("Organisation nicht bestätigt")
    _,field,title,op,value,wait,unit,convert=SPECS[key]
    measurement,field=field.split("/")
    extra=' and r.cpu == "cpu-total"' if key=="cpu" else ""
    query=(f'from(bucket: {json.dumps(bucket)}) |> range(start: -5m)'
           f' |> filter(fn: (r) => r._measurement == "{measurement}" and r._field == "{field}"{extra})'
           ' |> filter(fn: (r) => exists r.host)'
           ' |> last()'
           ' |> map(fn: (r) => ({r with _value: '+convert+'}))')
    ds={"type":"__expr__","uid":"__expr__"}
    def expression(ref,body):
        return {"refId":ref,"queryType":"","relativeTimeRange":{"from":0,"to":0},
                "datasourceUid":"__expr__","model":{"refId":ref,"datasource":ds,
                 "intervalMs":1000,"maxDataPoints":43200,**body}}
    a={"refId":"A","queryType":"","relativeTimeRange":{"from":300,"to":0},
       "datasourceUid":"InfluxDB","model":{"refId":"A","datasource":{"type":"influxdb","uid":"InfluxDB"},
       "query":query,"intervalMs":1000,"maxDataPoints":43200}}
    b=expression("B",{"type":"reduce","expression":"A","reducer":"last"})
    c=expression("C",{"type":"threshold","expression":"B","conditions":[{
        "type":"query","evaluator":{"type":op,"params":[value]},
        "operator":{"type":"and"},"query":{"params":["C"]},"reducer":{"type":"last","params":[]}}]})
    return {"uid":"bocki-alert-"+key,"orgID":org_id,"folderUID":FOLDER,"ruleGroup":GROUP,
            "title":"Bocki · "+title,"condition":"C","data":[a,b,c],
            "noDataState":"NoData","execErrState":"Error","for":wait,"isPaused":True,
            "labels":{"managed_by":"bocki-aio","bocki_rule":key},
            "annotations":{"summary":"Bocki "+title+" – gemeldete Messreihe",
                           "description":"Schwelle prüfen; fehlende einzelne Messreihen sind kein Gesundheitsnachweis."}}

def _context(config):
    if not config.get("configured"):
        raise ValueError("Stack zuerst konfigurieren")
    _,org=_api(config,"/org")
    _,ds=_api(config,"/datasources/uid/InfluxDB")
    if (ds.get("uid")!="InfluxDB" or ds.get("type")!="influxdb"
            or ds.get("jsonData",{}).get("version")!="Flux"
            or ds.get("jsonData",{}).get("defaultBucket")!=config.get("bucket")
            or ds.get("jsonData",{}).get("organization")!=config.get("organization")):
        raise ValueError("InfluxDB-Datenquelle nicht eindeutig")
    org_id=org.get("id")
    if type(org_id) is not int or org_id<1:
        raise ValueError("Organisation nicht bestätigt")
    return org_id

def _modes(manager):
    return {m["key"]:m["mode"] for m in manager.adaptive.snapshot()["modules"]}

def _fingerprint(rule):
    return hashlib.sha256(json.dumps(rule,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def preview(manager):
    cfg=dict(manager.config)
    org_id=_context(cfg)
    modes=_modes(manager)
    seen=influx_fields(cfg,{s[1] for s in SPECS.values()})
    _, existing=_api(cfg,RULE_PATH)
    if not isinstance(existing,list) or any(not isinstance(x,dict) or not isinstance(x.get("uid"),str) for x in existing):
        raise ValueError("Regelbestand nicht prüfbar")
    existing_uids={x["uid"] for x in existing}
    rows=[]
    for key,(module,field,title,op,value,wait,unit,_) in SPECS.items():
        if field not in seen or modes.get(module)=="off":
            continue
        rule=model(key,cfg["bucket"],org_id)
        rows.append({"key":key,"uid":rule["uid"],"title":title,"field":field,
                     "threshold":value,"operator":op,"unit":unit,"pending":wait,
                     "exists":rule["uid"] in existing_uids,"fingerprint":_fingerprint(rule)})
    return {"rules":rows,"window_minutes":15,"paused":True}

def create(manager,payload):
    if set(payload)!={"key","fingerprint","confirm"} or payload["confirm"] is not True:
        raise ValueError("Pausierte Regelerstellung bestätigen")
    key=payload["key"]
    if not isinstance(key,str) or key not in SPECS:
        raise ValueError("Unbekannte Regel")
    cfg=dict(manager.config)
    org_id=_context(cfg)
    rule=model(key,cfg["bucket"],org_id)
    if payload["fingerprint"]!=_fingerprint(rule):
        raise ValueError("Vorschau geändert; neu laden")
    module,field,*_=SPECS[key]
    if _modes(manager).get(module)=="off" or field not in influx_fields(cfg,{field}):
        raise ValueError("Aktuelles Messfeld fehlt oder Modul deaktiviert")
    return create_model(cfg,rule)


def create_model(cfg,rule):
    status,_=_api(cfg,RULE_PATH+"/"+rule["uid"],accepted=(200,404))
    if status!=404:
        raise ValueError("UID bereits belegt; keine Änderung")
    status,folder=_api(cfg,"/folders/"+FOLDER,accepted=(200,404))
    if status==404:
        _,folder=_api(cfg,"/folders",method="POST",body={"uid":FOLDER,"title":TITLE})
    if folder.get("uid")!=FOLDER or folder.get("title")!=TITLE:
        raise ValueError("Alarmordner nicht bestätigt")
    # POST only: never replace an existing UID or evaluation group.
    _,saved=_api(cfg,RULE_PATH,method="POST",body=rule,accepted=(201,),
                 extra_headers={"X-Disable-Provenance":"true"})
    if saved.get("uid")!=rule["uid"] or saved.get("isPaused") is not True:
        raise ValueError("Regelerstellung nicht bestätigt; Grafana prüfen")
    _,confirmed=_api(cfg,RULE_PATH+"/"+rule["uid"])
    if confirmed.get("uid")!=rule["uid"] or confirmed.get("isPaused") is not True:
        raise ValueError("Pausierter Zustand nicht bestätigt; Grafana prüfen")
    return {"uid":rule["uid"],"paused":True}
