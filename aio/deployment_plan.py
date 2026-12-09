"""Read-only deployment validation and explicit private recovery snapshot.

A verified plan is not authorization to replace containers. No Docker writes.
"""
import hashlib
import json
import re
import secrets
from datetime import datetime, timezone
from urllib.parse import quote
from .adaptive import atomic_json
from .services import SERVICE_DEFINITIONS
from .update_worker import reports

IMAGE_ID=re.compile(r"sha256:[0-9a-f]{64}")
CONTAINER_ID=re.compile(r"[0-9a-f]{64}")
MAX_AGE=3600

def _fingerprint(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def _image(docker, ident):
    obj=docker.request("GET","/images/"+quote(ident,safe="")+"/json")
    if not isinstance(obj,dict) or obj.get("Id")!=ident:
        raise ValueError("Image-Identität nicht bestätigt")
    if not all(isinstance(obj.get(k),str) and obj[k] for k in ("Os","Architecture")):
        raise ValueError("Image-Plattform nicht bestätigt")
    return obj

def inspect_plan(manager,service):
    if not isinstance(service,str) or service not in SERVICE_DEFINITIONS:
        raise ValueError("Unbekannter Dienst")
    if not manager.config.get("configured"):
        raise ValueError("Stack zuerst konfigurieren")
    report=next((x for x in reports(manager.update_reports) if x["service"]==service),None)
    if not report or report.get("status")!="image-pulled" or report.get("update_available") is not True:
        raise ValueError("Zuerst ein abweichendes Image vorbereiten")
    stamp=datetime.fromisoformat(report["checked_at"])
    if stamp.tzinfo is None or not 0 <= (datetime.now(timezone.utc)-stamp).total_seconds() <= MAX_AGE:
        raise ValueError("Image-Vorbereitung abgelaufen; erneut ausführen")
    old,new,cid=(report.get(k) for k in ("previous_image_id","candidate_image_id","container_id"))
    if not all(isinstance(x,str) and IMAGE_ID.fullmatch(x) for x in (old,new)) or old==new or not isinstance(cid,str) or not CONTAINER_ID.fullmatch(cid):
        raise ValueError("Image- oder Container-Identität ungültig")
    docker=manager.docker
    obj=docker.inspect("bocki-aio-"+service)
    if (obj.get("Id")!=cid or obj.get("Image")!=old or obj.get("Name")!="/bocki-aio-"+service
            or obj.get("State",{}).get("Running") is not True):
        raise ValueError("Ausgangscontainer geändert oder nicht aktiv")
    if docker.image_id(SERVICE_DEFINITIONS[service]["image"])!=new:
        raise ValueError("Kandidaten-Tag inzwischen geändert")
    previous,candidate=_image(docker,old),_image(docker,new)
    platform=lambda x:(x["Os"],x["Architecture"],x.get("Variant",""))
    if platform(previous)!=platform(candidate):
        raise ValueError("Image-Plattform abweichend")
    config,host,network,mounts=(obj.get(k) for k in ("Config","HostConfig","NetworkSettings","Mounts"))
    if not isinstance(config,dict) or not isinstance(host,dict) or not isinstance(network,dict) or not isinstance(mounts,list):
        raise ValueError("Container-Konfiguration nicht vollständig")
    nets=network.get("Networks")
    if not isinstance(nets,dict) or not nets or any(not isinstance(n,dict) for n in nets.values()):
        raise ValueError("Netzwerk-Konfiguration nicht prüfbar")
    if any(not isinstance(x,dict) or not isinstance(x.get("Destination"),str) or not isinstance(x.get("Type"),str) for x in mounts):
        raise ValueError("Mounts nicht prüfbar")
    # Ignore transient stats, retain everything necessary to detect a changed spec.
    identity={"id":cid,"image":old,"candidate":new,"config":config,"host_config":host,
              "networks":nets,"mounts":mounts,"manager_config":manager.config}
    issues=[]
    if len(nets)!=1 or "bocki-monitoring" not in nets:
        issues.append("Abweichende oder mehrere Netzwerke; nicht automatisch rekonstruieren")
    if any(x["Type"]!="bind" for x in mounts):
        issues.append("Nicht ausschließlich Bind-Mounts; Volume-Lebenszyklus prüfen")
    if any(x.get("RW") is True for x in mounts):
        issues.append("Schreibbare Datenpfade; Image-Rollback stellt Daten nicht zurück")
    if host.get("Privileged"):
        issues.append("Privilegierter Container; Sicherheitskonfiguration erhalten")
    if service in ("grafana","influxdb","loki"):
        issues.append("Persistenter Datendienst; externes Datenbackup und Downgrade-Prüfung erforderlich")
    if service=="telegraf":
        issues.append("Metrikfluss muss nach Austausch pro Agent geprüft werden")
    if service=="alloy":
        issues.append("Logpositionen und mögliche Lücken oder Duplikate prüfen")
    summary={"service":service,"fingerprint":_fingerprint(identity),"container_id":cid,
             "previous_image_id":old,"candidate_image_id":new,"platform":"/".join(x for x in platform(candidate) if x),
             "network_count":len(nets),"mount_count":len(mounts),
             "mounts":[{"type":x["Type"],"destination":x["Destination"],"writable":x.get("RW") is True} for x in mounts],
             "warnings":issues,"replacement_allowed":False,"checked_at":datetime.now(timezone.utc).isoformat(timespec="seconds")}
    return summary, obj

def preview(manager,service):
    return inspect_plan(manager,service)[0]

def prepare_recovery(manager,payload,stage):
    if set(payload)!={"kind","service","fingerprint","confirm"} or payload["kind"]!="deployment-plan" or payload["confirm"] is not True:
        raise ValueError("Wartungsplan ausdrücklich bestätigen")
    stage("Container und Image-Identitäten erneut prüfen")
    plan,_=inspect_plan(manager,payload["service"])
    if plan["fingerprint"]!=payload["fingerprint"]:
        raise ValueError("Wartungsplan geändert; neu prüfen")
    stage("Private Konfigurations- und SQLite-Sicherung erstellen")
    backup=manager.backups.create(stage,origin="manual")
    verified=manager.backups.verify(backup["backup_id"],stage)
    stage("Nach Sicherung Ausgangscontainer erneut prüfen")
    latest,obj=inspect_plan(manager,payload["service"])
    if latest["fingerprint"]!=plan["fingerprint"]:
        raise ValueError("Ausgangscontainer geändert; keine Freigabe")
    directory=manager.data_dir/"deployment-plans"
    if directory.is_symlink():
        raise ValueError("Ungültiges Plan-Verzeichnis")
    directory.mkdir(mode=0o700,exist_ok=True)
    directory.chmod(0o700)
    ident=secrets.token_hex(12)
    # Inspect contains credentials, only in private local file, never API or job log.
    atomic_json(directory/(ident+".json"),{"plan":latest,"backup_id":backup["backup_id"],
                "grafana_sqlite":verified["grafana_sqlite"],"original_inspect":obj,
                "status":"prepared-not-authorized"})
    return {"plan_id":ident,"service":latest["service"],"backup_id":backup["backup_id"],
            "grafana_sqlite":verified["grafana_sqlite"],"replacement_allowed":False}
