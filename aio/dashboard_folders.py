"""Explicit folder organization and non-destructive archive return.

Only known Bocki identities may be moved; no provider changes or deletes.
"""
import json
import re
import secrets
from pathlib import Path
from .adaptive import atomic_json
from .dashboard_catalog import _api, _get, _legacy, ARCHIVE_UID, LEGACY, SECURITY
from .dashboards import host

FOLDERS = {"hosts": ("bocki-hosts", "Bocki - Geräte"),
           "security": ("bocki-security", "Bocki - Network & Security")}
BACKUP = re.compile(r"[a-zA-Z0-9_-]+-[0-9a-f]{16}\.json")
MAX_BACKUP = 8 * 1024 * 1024


def _folder(meta):
    value = meta.get("folderUid")
    if isinstance(value, str):
        return value
    if meta.get("folderId") == 0:
        return ""
    raise ValueError("Ordner nicht eindeutig")


def _role(uid, model):
    tags = model.get("tags", [])
    if "bocki" not in tags:
        return None
    if uid.startswith("bocki-host-") and host.MANAGED in tags and uid in tags:
        return "hosts"
    if uid in SECURITY and "security" in tags and "v541" in tags:
        return "security"
    return None


def _editable(obj, version):
    d, meta = obj["dashboard"], obj.get("meta", {})
    if (type(version) is not int or d.get("version") != version
            or type(d.get("id")) is not int or meta.get("provisioned") is not False
            or meta.get("canSave") is not True):
        raise ValueError("Dashboard geschützt oder zwischenzeitlich geändert")
    return d, meta


def _backup(data_dir, obj):
    directory = data_dir / "dashboard-folder-history"
    if directory.is_symlink():
        raise ValueError("Sicherungspfad ungültig")
    directory.mkdir(mode=0o700, exist_ok=True)
    directory.chmod(0o700)
    name = secrets.token_hex(16) + ".json"
    atomic_json(directory / name, obj)
    return name


def _ensure_folder(config, role):
    uid, title = FOLDERS[role]
    status, f = _api(config, "/folders/" + uid, accepted=(200,404))
    if status == 404:
        _, f = _api(config, "/folders", method="POST", body={"uid":uid,"title":title})
    if f.get("uid") != uid or f.get("title") != title:
        raise ValueError("Zielordner nicht bestätigt")
    return uid


def _move(config, obj, folder, title, message):
    d = obj["dashboard"]
    model = dict(d, title=title)
    _, result = _api(config, "/dashboards/db", method="POST", body={
        "dashboard":model, "folderUid":folder, "overwrite":False, "message":message})
    if result.get("status") != "success" or result.get("uid") != d["uid"]:
        raise ValueError("Verschiebung nicht bestätigt")
    after = _get(config, d["uid"])
    if (_folder(after.get("meta",{})) != folder or after["dashboard"].get("title") != title
            or after["dashboard"].get("id") != d["id"]
            or after["dashboard"].get("panels") != d.get("panels")):
        raise ValueError("Ergebnis nicht bestätigt; Sicherung prüfen")


def organize(config, data_dir, payload):
    if set(payload) != {"uid","version","confirm"} or payload["confirm"] is not True:
        raise ValueError("Verschiebung bestätigen")
    uid = payload["uid"]
    if not isinstance(uid,str) or not (uid.startswith("bocki-host-") or uid in SECURITY):
        raise ValueError("Dashboard nicht verwaltet")
    obj = _get(config,uid)
    d, meta = _editable(obj,payload["version"])
    role = _role(uid,d)
    if not role or _folder(meta) != "":
        raise ValueError("Nur bestätigte aktive Bocki-Dashboards im Hauptordner")
    name = _backup(data_dir,obj)
    folder = _ensure_folder(config,role)
    _move(config,obj,folder,d["title"],"Bocki AIO: Dashboard einsortiert")
    return {"uid":uid,"folder_uid":folder,"backup":name}


def _original(data_dir, uid, filename):
    if not isinstance(filename,str) or not BACKUP.fullmatch(filename) or not filename.startswith(uid+"-"):
        raise ValueError("Ungültige Archivsicherung")
    directory = data_dir / "dashboard-archive"
    path = directory / filename
    if directory.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("Archivsicherung fehlt")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BACKUP+1)
    if len(raw)>MAX_BACKUP:
        raise ValueError("Archivsicherung zu groß")
    obj = json.loads(raw)
    if obj["dashboard"].get("uid") != uid or not _legacy(obj,uid) or obj.get("meta",{}).get("provisioned") is not False:
        raise ValueError("Archivsicherung nicht eindeutig")
    return obj


def _restore_match(data_dir, obj, filename):
    d, meta = obj["dashboard"], obj.get("meta",{})
    original = _original(data_dir,d["uid"],filename)
    old = original["dashboard"]
    folder = _folder(original["meta"])
    if (_folder(meta)!=ARCHIVE_UID or folder==ARCHIVE_UID or old.get("id")!=d.get("id")
            or type(old.get("version")) is not int or old["version"]>=d["version"]
            or not isinstance(old.get("title"),str)
            or d.get("title") != old["title"][:140]+" ["+d["uid"]+"]"):
        raise ValueError("Archivsicherung passt nicht zum aktuellen Dashboard")
    return old["title"],folder


def restore(config,data_dir,payload):
    if set(payload)!={"uid","version","backup","confirm"} or payload["confirm"] is not True:
        raise ValueError("Wiederherstellung bestätigen")
    uid=payload["uid"]
    if not isinstance(uid,str) or uid not in LEGACY:
        raise ValueError("Kein bekannter Altbestand")
    obj=_get(config,uid)
    d,meta=_editable(obj,payload["version"])
    if not _legacy(obj,uid) or _folder(meta)!=ARCHIVE_UID:
        raise ValueError("Dashboard nicht im Archiv")
    title,folder=_restore_match(data_dir,obj,payload["backup"])
    if folder:
        from urllib.parse import quote
        _, target=_api(config,"/folders/"+quote(folder,safe=""))
        if target.get("uid")!=folder:
            raise ValueError("Ursprünglicher Ordner nicht bestätigt")
    name=_backup(data_dir,obj)
    # Keep current archived model, including subsequent panel edits.
    _move(config,obj,folder,title,"Bocki AIO: Archiv-Rückkehr")
    return {"uid":uid,"folder_uid":folder,"backup":name}


def enrich(config,data_dir,rows):
    """Expose available actions and matching local backup names, not models."""
    directory=data_dir/"dashboard-archive"
    for row in rows:
        row.update(can_organize=False,restore_options=[])
        if row["category"] not in ("Host-Dashboard","Security","Archiviert"):
            continue
        try:
            obj=_get(config,row["uid"])
            version=obj["dashboard"].get("version")
            d,meta=_editable(obj,version)
            row["version"]=version
            role=_role(row["uid"],d)
            if role and _folder(meta)=="":
                row.update(can_organize=True,target_folder=FOLDERS[role][1])
            if row["category"]=="Archiviert" and _legacy(obj,row["uid"]) and not directory.is_symlink() and directory.is_dir():
                # Bounded scan; ambiguous alternatives are presented explicitly.
                from itertools import islice
                for path in islice(directory.glob(row["uid"]+"-*.json"),50):
                    try:
                        title,folder=_restore_match(data_dir,obj,path.name)
                        row["restore_options"].append({"backup":path.name,"title":title,"folder_uid":folder})
                    except (OSError,ValueError,TypeError,KeyError):
                        continue
        except (OSError,ValueError,TypeError,KeyError):
            continue
    return rows
