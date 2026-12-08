"""Opt-in expected hosts, scoped to the Influx organization and bucket."""
import hashlib
import json
import threading
import time
from .adaptive import atomic_json
from .discovery import HOSTNAME, scope, WINDOW
from . import alert_rules

LIMIT=64
TIMEOUTS=(15,30,60)
FIELD="system/uptime"

def identity(sc,name):
    return hashlib.sha256(json.dumps([sc,name],ensure_ascii=False).encode()).hexdigest()[:24]

def valid_entry(e):
    return (isinstance(e,dict) and set(e)=={"scope","host","minutes"}
            and isinstance(e["scope"],list) and len(e["scope"])==2
            and all(isinstance(s,str) and s for s in e["scope"])
            and isinstance(e["host"],str) and HOSTNAME.fullmatch(e["host"])
            and type(e["minutes"]) is int and e["minutes"] in TIMEOUTS)

def observations(inventory,cfg,now):
    # Read exact uptime timestamps and source status from one locked snapshot.
    with inventory.lock:
        info=inventory.snapshot(cfg,now)
        stamps={h:fs[FIELD] for h,fs in inventory.state["hosts"].items()
                if FIELD in fs} if inventory.state["scope"]==scope(cfg) else {}
        checked=info["checked_at"]
        ok=info["status"]=="ok" and 0<checked<=now
        return ok,checked,stamps

class HostWatch:
    def __init__(self,path):
        self.path=path
        self.lock=threading.RLock()
        self.entries={}
        self.invalid=False
        try:
            data=json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data,dict) or len(data)>LIMIT or any(
                not valid_entry(e) or ident!=identity(e["scope"],e["host"])
                for ident,e in data.items()):
                raise ValueError("Ungültige Überwachungsliste")
            self.entries=data
        except FileNotFoundError:
            pass
        except (ValueError,TypeError,OSError):
            self.invalid=True

    def snapshot(self,cfg,inventory,now=None):
        now=int(time.time()) if now is None else now
        ok,checked,stamps=observations(inventory,cfg,now)
        sc=scope(cfg)
        with self.lock:
            entries=[dict(e) for e in self.entries.values() if e["scope"]==sc]
            invalid=self.invalid
        rows=[]
        for e in sorted(entries,key=lambda e:e["host"]):
            stamp=stamps.get(e["host"],0)
            age=checked-stamp if stamp and stamp<=checked else None
            # Classify only as of last successful scan, never extrapolate a failure.
            state="unknown"
            if ok and not invalid and age is not None:
                state="recent" if age<e["minutes"]*60 else "missing"
            elif ok and not invalid and not stamp:
                # Missing registry history (e.g. restored inventory) is not evidence.
                state="unknown"
            rows.append({"host":e["host"],"minutes":e["minutes"],"last_seen":stamp,
                         "state":state,"rule_uid":"bocki-hb-"+identity(sc,e["host"])})
        candidates=sorted(h for h,t in stamps.items() if HOSTNAME.fullmatch(h)
                          and ok and 0<=checked-t<WINDOW and h not in {e["host"] for e in entries})
        return {"invalid":invalid,"source_ok":ok,"checked_at":checked,
                "hosts":rows,"candidates":candidates,"limit":LIMIT}

    def configure(self,cfg,inventory,payload):
        if set(payload)!={"host","minutes","enabled"} or type(payload["enabled"]) is not bool:
            raise ValueError("Ungültige Host-Auswahl")
        e={"scope":scope(cfg),"host":payload["host"],"minutes":payload["minutes"]}
        if not cfg.get("configured") or not valid_entry(e):
            raise ValueError("Ungültiger Host oder Zeitlimit")
        ident=identity(e["scope"],e["host"])
        with self.lock:
            if self.invalid:
                raise ValueError("Überwachungsliste beschädigt")
            result=dict(self.entries)
            if payload["enabled"]:
                current=self.snapshot(cfg,inventory)
                if ident not in result and e["host"] not in current["candidates"]:
                    raise ValueError("Zuerst aktuelle Uptime-Metrik erkennen")
                if ident not in result and len(result)>=LIMIT:
                    raise ValueError("Überwachungsgrenze erreicht")
                result[ident]=e
            else:
                if ident not in result:
                    raise ValueError("Host nicht ausgewählt")
                result.pop(ident)
            atomic_json(self.path,result)
            self.entries=result

def model(cfg,host,minutes,org_id):
    e={"scope":scope(cfg),"host":host,"minutes":minutes}
    if not valid_entry(e):
        raise ValueError("Ungültiger Host")
    rule=alert_rules.model("cpu",cfg["bucket"],org_id)
    # Seed a zero for exactly the selected host, even when its series vanished.
    # A query/authorization error still fails rather than producing a zero.
    h=json.dumps(host)
    b=json.dumps(cfg["bucket"])
    query=('import "array"\n'
           f'seen = from(bucket: {b}) |> range(start: -{minutes}m)'
           f' |> filter(fn: (r) => r._measurement == "system" and r._field == "uptime" and r.host == {h})'
           ' |> limit(n: 1) |> map(fn: (r) => ({_time: now(), _value: 1.0, host: r.host}))\n'
           f'seed = array.from(rows: [{{_time: now(), _value: 0.0, host: {h}}}])\n'
           'union(tables: [seed, seen]) |> group(columns: ["host"]) |> max(column: "_value")')
    rule.update(uid="bocki-hb-"+identity(e["scope"],host),title="Bocki · Heartbeat "+host,
                ruleGroup="Bocki Heartbeats",labels={"managed_by":"bocki-aio","bocki_rule":"heartbeat","host":host},
                annotations={"summary":"Keine Uptime-Metrik von "+host,
                             "description":f"Keine Uptime-Metrik innerhalb von {minutes} Minuten. Agent, Netzwerk und Datenpipeline prüfen; kein Beweis für einen physischen Host-Ausfall."},
                **{"for":"1m"})
    rule["data"][0]["relativeTimeRange"]["from"]=minutes*60
    rule["data"][0]["model"]["query"]=query
    rule["data"][2]["model"]["conditions"][0]["evaluator"]={"type":"lt","params":[1]}
    return rule

def create_rule(manager,payload):
    if set(payload)!={"host","minutes","confirm"} or payload["confirm"] is not True:
        raise ValueError("Pausierte Regelerstellung bestätigen")
    cfg=dict(manager.config)
    h,minutes=payload["host"],payload["minutes"]
    if not isinstance(h,str) or type(minutes) is not int:
        raise ValueError("Ungültiger Host")
    state=manager.host_watch.snapshot(cfg,manager.inventory)
    if state["invalid"] or not state["source_ok"] or not any(
        x["host"]==h and x["minutes"]==minutes and x["state"]=="recent" for x in state["hosts"]):
        raise ValueError("Host-Auswahl oder aktuelle Uptime-Metrik nicht bestätigt")
    return alert_rules.create_model(cfg,model(cfg,h,minutes,alert_rules._context(cfg)))
