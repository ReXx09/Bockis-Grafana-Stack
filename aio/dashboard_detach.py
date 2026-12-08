"""Explicit migration of the stock Bocki file provider to an empty directory.

Never delete dashboards or original JSON sources. Grafana 11.5.2 unprovisions
missing files when disableDeletion is true. Archive moves remain separate.
"""
import hashlib
import json
import os
import re
import stat
from pathlib import Path
from .adaptive import atomic_json
from .dashboard_catalog import _api, _get, LEGACY, _legacy
from .dashboard_migration import PROVIDER, ROOT, KNOWN_FILES
from .dashboards import v4

NAME = "bocki-aio-grafana"
PROVIDER_DIR = "/etc/grafana/provisioning/dashboards"
EMPTY = "/var/lib/grafana/bocki-retired-provisioning"
STOCK = """apiVersion: 1
providers:
  - name: Bocki
    type: file
    allowUiUpdates: true
    disableDeletion: false
    updateIntervalSeconds: 0
    options:
      path: /var/lib/grafana/dashboards
"""
GROUPED = STOCK.replace("    allowUiUpdates:", "    folder: Bocki - Vorlagen\n    folderUid: bocki-templates\n    allowUiUpdates:")
ALLOWED = {x.replace("disableDeletion: false", "disableDeletion: "+v)
           for x in (STOCK,GROUPED) for v in ("false","true")}
RETIRED = STOCK.replace("disableDeletion: false","disableDeletion: true").replace(ROOT,EMPTY)

def _regular(path):
    if path.is_symlink() or not path.is_file() or path.resolve()!=path:
        raise ValueError("Datei nicht eindeutig oder Symlink")
    return path

def _read(path):
    with _regular(path).open("rb") as f:
        raw=f.read(16385)
    if len(raw)>16384:
        raise ValueError("Provider-Datei zu groß")
    return raw.decode("utf-8")

def _hash(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()

def _ls(docker,path):
    raw=docker.exec_run(NAME,["ls","-1a",path])
    if not isinstance(raw,str):
        raise ValueError("Verzeichnis nicht prüfbar")
    names=raw.splitlines()
    if "." not in names or ".." not in names:
        raise ValueError("Verzeichnis nicht eindeutig prüfbar")
    return set(names)-{".",".."}

def plan(manager):
    cfg=dict(manager.config)
    if not cfg.get("configured") or os.getenv("AIO_ADAPTIVE_GRAFANA_TOKEN"):
        raise ValueError("Konfigurierter Stack und Grafana-Serveradmin per Basic Auth erforderlich")
    host=Path(cfg["host_data_dir"])
    if not host.is_absolute() or host.resolve()!=host:
        raise ValueError("Appdata-Pfad nicht eindeutig")
    provider=host/"generated/grafana-dashboards.yml"
    data=host/"grafana"
    if not data.is_dir() or data.is_symlink() or data.resolve()!=data:
        raise ValueError("Grafana-Datenpfad nicht eindeutig")
    _regular(data/"grafana.db")
    details=manager.docker.inspect(NAME)
    if not details.get("Id") or details.get("State",{}).get("Running") is not True:
        raise ValueError("Grafana muss laufen")
    env=dict(x.split("=",1) for x in details.get("Config",{}).get("Env",[]) if isinstance(x,str) and "=" in x)
    if (env.get("GF_DATABASE_TYPE","sqlite3")!="sqlite3" or env.get("GF_DATABASE_URL")
        or env.get("GF_DATABASE_PATH","grafana.db")!="grafana.db"
        or env.get("GF_PATHS_DATA","/var/lib/grafana")!="/var/lib/grafana"
        or env.get("GF_PATHS_PROVISIONING","/etc/grafana/provisioning")!="/etc/grafana/provisioning"
        or env.get("GF_PATHS_CONFIG","/etc/grafana/grafana.ini")!="/etc/grafana/grafana.ini"):
        raise ValueError("Abweichende Grafana-Konfiguration")
    mounts=details.get("Mounts",[])
    for dest,source in ((PROVIDER,provider),("/var/lib/grafana",data)):
        found=[x for x in mounts if x.get("Destination")==dest]
        if len(found)!=1 or found[0].get("Type")!="bind" or found[0].get("Source")!=str(source):
            raise ValueError("Standard-Mount nicht bestätigt")
    for x in mounts:
        dest=x.get("Destination","")
        if dest in ("/var/lib/grafana",PROVIDER):
            continue
        if dest.startswith(ROOT+"/") and dest[len(ROOT)+1:] in KNOWN_FILES:
            continue
        if (dest.startswith("/var/lib/grafana/") or dest.startswith(PROVIDER_DIR)
            or dest in ("/etc","/etc/grafana","/etc/grafana/provisioning","/etc/grafana/grafana.ini")):
            raise ValueError("Zusätzlicher Grafana-Mount; manuelle Migration erforderlich")
    raw=_read(provider)
    if raw not in ALLOWED:
        raise ValueError("Provider ist bereits migriert oder nicht unveränderte Bocki-Standardkonfiguration")
    if manager.docker.exec_run(NAME,["cat",PROVIDER])!=raw:
        raise ValueError("Provider-Mount zeigt nicht die erwartete Datei")
    names=_ls(manager.docker,PROVIDER_DIR)
    if not names<= {"dashboards.yml","sample.yaml"} or "dashboards.yml" not in names:
        raise ValueError("Zusätzliche Provider vorhanden")
    if "sample.yaml" in names:
        sample=manager.docker.exec_run(NAME,["cat",PROVIDER_DIR+"/sample.yaml"])
        if any(l.strip() not in ("","apiVersion: 1") and not l.lstrip().startswith("#") for l in sample.splitlines()):
            raise ValueError("Zusätzlicher aktiver Provider")
    if not _ls(manager.docker,ROOT)<=KNOWN_FILES:
        raise ValueError("Unbekannte Dashboard-Dateien vorhanden")
    retired=data/Path(EMPTY).name
    if retired.exists() or retired.is_symlink():
        if retired.is_symlink() or not retired.is_dir() or any(retired.iterdir()):
            raise ValueError("Zielordner nicht leer")
    _, user=_api(cfg,"/user")
    _, org=_api(cfg,"/org")
    if user.get("isGrafanaAdmin") is not True or org.get("id")!=1:
        raise ValueError("Grafana-Serveradmin und Organisation 1 erforderlich")
    main=_get(cfg,v4.UID)
    if main.get("meta",{}).get("provisioned") is not False or v4.MANAGED_TAG not in main["dashboard"].get("tags",[]):
        raise ValueError("Zuerst adaptive Hauptübersicht veröffentlichen")
    _, listing=_api(cfg,"/search?type=dash-db&limit=1000&page=1")
    if not isinstance(listing,list) or len(listing)>100:
        raise ValueError("Dashboard-Bestand zu groß oder nicht vollständig prüfbar")
    snapshots={}
    targets=[]
    for item in listing:
        uid=item["uid"]
        obj=_get(cfg,uid)
        snapshots[uid]=obj
        meta=obj.get("meta",{})
        if meta.get("provisioned") is True:
            external=meta.get("provisionedExternalId","")
            if not _legacy(obj,uid) or not isinstance(external,str) or not external.startswith(ROOT+"/") or external[len(ROOT)+1:] not in KNOWN_FILES:
                raise ValueError("Unbekanntes provisioniertes Dashboard; keine Migration")
            targets.append(uid)
        elif meta.get("provisioned") is not False:
            raise ValueError("Provisionierungsstatus nicht eindeutig")
    if v4.UID not in snapshots or not targets:
        raise ValueError("Keine eindeutigen Altbestände oder Hauptübersicht fehlt")
    # Include models and current container ID; any edit invalidates the plan.
    fingerprint=_hash([details["Id"],raw,sorted(names),{k:v["dashboard"] for k,v in snapshots.items()},sorted(targets)])
    return {"fingerprint":fingerprint,"targets":sorted(targets),"provider":provider,"old":raw,
            "snapshots":snapshots,"retired":retired}

def preview(manager):
    p=plan(manager)
    return {"fingerprint":p["fingerprint"],"dashboards":[{"uid":u,"title":p["snapshots"][u]["dashboard"]["title"]} for u in p["targets"]],
            "message":"Löst die Dateiprovisionierung; alle Originaldateien und Dashboard-UIDs bleiben erhalten. Archivierung danach einzeln."}

def _write_provider(path,old,new):
    # File bind mounts reference an inode: do not use rename/atomic replace here.
    fd=os.open(path,os.O_RDWR|os.O_NOFOLLOW)
    with os.fdopen(fd,"r+b") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode) or f.read(16385)!=old.encode():
            raise ValueError("Provider-Datei inzwischen geändert")
        try:
            f.seek(0)
            f.write(new.encode())
            f.truncate()
            f.flush()
            os.fsync(f.fileno())
        except OSError:
            # No reload has been requested yet. Best-effort restore of original bytes.
            f.seek(0); f.write(old.encode()); f.truncate(); f.flush(); os.fsync(f.fileno())
            raise

def detach(manager, expected, stage):
    if not isinstance(expected,str) or not re.fullmatch("[0-9a-f]{64}",expected):
        raise ValueError("Ungültige Migrationsvorschau")
    stage("Bestand erneut prüfen")
    p=plan(manager)
    if p["fingerprint"]!=expected:
        raise ValueError("Bestand geändert; Vorschau neu laden")
    stage("Verifizierte Vorsicherung erstellen")
    backup=manager.backups.create(stage,origin="manual")
    if backup.get("grafana_sqlite") is not True:
        raise ValueError("Grafana-Datenbanksicherung fehlt")
    manager.backups.verify(backup["backup_id"],stage)
    # Revalidate after the potentially long backup, before any provider mutation.
    p=plan(manager)
    if p["fingerprint"]!=expected:
        raise ValueError("Bestand während Sicherung geändert")
    directory=manager.data_dir/"dashboard-detach"
    if directory.is_symlink():
        raise ValueError("Ungültiger Protokollpfad")
    directory.mkdir(mode=0o700,exist_ok=True)
    directory.chmod(0o700)
    journal=directory/(backup["backup_id"]+".json")
    state={"backup_id":backup["backup_id"],"phase":"prepared","old_provider":p["old"],
           "targets":p["targets"],"snapshots":p["snapshots"]}
    atomic_json(journal,state)
    p["retired"].mkdir(mode=0o755,exist_ok=True)
    if p["retired"].is_symlink() or any(p["retired"].iterdir()) or _ls(manager.docker,EMPTY):
        raise ValueError("Leerer Zielordner nicht bestätigt")
    stage("Provider umstellen; Vorsicherung "+backup["backup_id"])
    _write_provider(p["provider"],p["old"],RETIRED)
    state["phase"]="provider-written"
    atomic_json(journal,state)
    if manager.docker.exec_run(NAME,["cat",PROVIDER])!=RETIRED:
        raise ValueError("Neue Provider-Datei im Container nicht bestätigt")
    # Server-admin endpoint requires Basic auth, checked during preflight.
    _api(dict(manager.config),"/admin/provisioning/dashboards/reload",method="POST")
    state["phase"]="reload-returned"
    atomic_json(journal,state)
    stage("Dashboard-Identitäten und Inhalte prüfen")
    for uid,before in p["snapshots"].items():
        after=_get(dict(manager.config),uid)
        if after["dashboard"]!=before["dashboard"]:
            raise ValueError("Dashboard-Inhalt geändert; Vorsicherung prüfen")
        if uid in p["targets"] and after.get("meta",{}).get("provisioned") is not False:
            raise ValueError("Dateiprovisionierung noch aktiv")
    state["phase"]="verified"
    atomic_json(journal,state)
    return {"backup_id":backup["backup_id"],"detached":len(p["targets"])}
