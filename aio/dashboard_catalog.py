"""Read-only dashboard catalog and explicit, backed-up legacy archive moves."""
import base64
import json
import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode, quote
from .adaptive import request, atomic_json
from .dashboards import v4

ARCHIVE_UID = "bocki-legacy-archive"
ARCHIVE_TITLE = "Bocki - Archiv (alte Dashboards)"
LEGACY = {
    "bocki-all-in-one": "V1 Übersicht",
    "bocki-all-in-one-v2": "V2 Übersicht",
    "bocki-opnsense-firewall": "V1 Firewall",
    "bocki-system-metrics": "V1 System",
    "bocki-unraid": "V1 Unraid",
    "bocki-unraid-v2": "V2 Unraid",
    "bocki-raspberry": "V1 Raspberry",
    "bocki-opnsense": "V1 OPNsense",
    "bocki-opnsense-v2": "V2 OPNsense",
    **{f"bocki-{role}-v3": f"V3 {role}" for role in ("overview", "unraid", "raspi", "opnsense")},
}
SECURITY = {"bocki-security-v541", "bocki-security-geo-v541"}

def _api(config, path, method="GET", body=None, accepted=(200,), extra_headers=None):
    token = os.getenv("AIO_ADAPTIVE_GRAFANA_TOKEN")
    credentials = f'{config.get("grafana_admin_user", "admin")}:{config.get("grafana_admin_password", "")}'
    auth = "Bearer " + token if token else "Basic " + base64.b64encode(credentials.encode()).decode()
    status, raw = request("grafana", 3000, "/grafana/api" + path, method=method,
        headers={"Authorization": auth, "Content-Type": "application/json", **(extra_headers or {})},
        body=json.dumps(body).encode() if body is not None else None)
    if status not in accepted:
        raise ValueError(f"Grafana HTTP {status}")
    return status, json.loads(raw) if status != 404 else {}

def _get(config, uid):
    _, obj = _api(config, "/dashboards/uid/" + quote(uid, safe=""))
    if not isinstance(obj, dict) or obj.get("dashboard", {}).get("uid") != uid:
        raise ValueError("Grafana Dashboard-Identität nicht bestätigt")
    return obj

def _legacy(obj, uid):
    return uid in LEGACY and "bocki" in obj.get("dashboard", {}).get("tags", [])

def catalog(config):
    _, results = _api(config, "/search?" + urlencode({"type":"dash-db", "limit":1000, "page":1}))
    if not isinstance(results, list):
        raise ValueError("Grafana Suchergebnis ungültig")
    def classify(item):
        uid = item.get("uid", "")
        row = dict(uid=uid, title=str(item.get("title", "")), folder=str(item.get("folderTitle", "")),
                   category="Eigene / weitere", can_archive=False, version=None)
        if uid == v4.UID:
            row["category"] = "Hauptübersicht"
        elif uid in SECURITY:
            row["category"] = "Security"
        elif "bocki-v521-host-managed" in item.get("tags", []) and uid.startswith("bocki-host-"):
            row["category"] = "Host-Dashboard"
        elif uid in LEGACY:
            try:
                obj = _get(config, uid)
                d, meta = obj["dashboard"], obj.get("meta", {})
                if not _legacy(obj, uid):
                    return row
                row.update(title=d.get("title", row["title"]), version=d.get("version"))
                if meta.get("folderUid") == ARCHIVE_UID:
                    row["category"] = "Archiviert"
                elif meta.get("provisioned") is True:
                    row["category"] = "Altbestand – dateibasiert"
                elif meta.get("provisioned") is False and meta.get("canSave") is True and type(d.get("version")) is int:
                    row.update(category="Altbestand – verschiebbar", can_archive=True)
                else:
                    row["category"] = "Altbestand – geschützt / nicht prüfbar"
            except (OSError, ValueError, TypeError, KeyError):
                row["category"] = "Altbestand – nicht prüfbar"
        return row
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(classify, [x for x in results if isinstance(x, dict) and isinstance(x.get("uid"), str)]))
    return {"dashboards": sorted(rows, key=lambda x: (x["category"], x["title"], x["uid"])), "limit_reached": len(results) >= 1000}

def _archive_candidate(config, uid, version):
    if not isinstance(uid, str) or uid not in LEGACY or type(version) is not int:
        raise ValueError("Nur bekannte Altbestände sind archivierbar")
    obj = _get(config, uid)
    d, meta = obj["dashboard"], obj.get("meta", {})
    if not _legacy(obj, uid) or meta.get("provisioned") is not False or meta.get("canSave") is not True:
        raise ValueError("Dashboard geschützt oder dateibasiert")
    if meta.get("folderUid") == ARCHIVE_UID or d.get("version") != version or type(d.get("id")) is not int:
        raise ValueError("Dashboard geändert oder bereits archiviert; Liste neu laden")
    return obj

def archive(config, data_dir, payload):
    if set(payload) != {"uid", "version", "confirm"} or payload["confirm"] is not True:
        raise ValueError("Archivierung ausdrücklich bestätigen")
    uid, version = payload["uid"], payload["version"]
    obj = _archive_candidate(config, uid, version)
    d = obj["dashboard"]
    # Keep full original dashboard and metadata before any remote mutation.
    directory = data_dir / "dashboard-archive"
    if directory.is_symlink():
        raise ValueError("Archiv-Sicherungspfad ungültig")
    directory.mkdir(mode=0o700, exist_ok=True)
    directory.chmod(0o700)
    name = uid + "-" + secrets.token_hex(8) + ".json"
    atomic_json(directory / name, obj)
    status, folder = _api(config, "/folders/" + ARCHIVE_UID, accepted=(200,404))
    if status == 404:
        _, folder = _api(config, "/folders", method="POST", body={"uid":ARCHIVE_UID,"title":ARCHIVE_TITLE})
    if folder.get("uid") != ARCHIVE_UID or folder.get("title") != ARCHIVE_TITLE:
        raise ValueError("Archivordner nicht bestätigt; keine Verschiebung")
    # UID and version preserved for optimistic concurrency; never overwrite another dashboard.
    updated = dict(d, title=(str(d["title"])[:140] + " [" + uid + "]"))
    _, result = _api(config, "/dashboards/db", method="POST", body={
        "dashboard":updated,"folderUid":ARCHIVE_UID,"overwrite":False,"message":"Bocki AIO: Altbestand archiviert"})
    if result.get("status") != "success" or result.get("uid") != uid:
        raise ValueError("Grafana hat Verschiebung nicht bestätigt")
    moved = _get(config, uid)
    if moved.get("meta", {}).get("folderUid") != ARCHIVE_UID:
        raise ValueError("Archivordner nicht bestätigt; Sicherung erhalten")
    return {"uid":uid,"backup":name,"status":"archived"}


def validate_batch(items):
    """Only explicit known UIDs with optimistic dashboard versions, no wildcards."""
    if not isinstance(items, list) or not 1 <= len(items) <= 16:
        raise ValueError("1 bis 16 Dashboards ausdrücklich auswählen")
    seen = set()
    for item in items:
        if (not isinstance(item, dict) or set(item) != {"uid", "version"}
                or not isinstance(item["uid"], str) or item["uid"] not in LEGACY
                or type(item["version"]) is not int or item["version"] < 1
                or item["uid"] in seen):
            raise ValueError("Ungültige oder doppelte Dashboard-Auswahl")
        seen.add(item["uid"])


def archive_batch(config, data_dir, items, stage):
    """Preflight every item, then reuse the individually backed-up archive move.

    Stop at first unconfirmed move. A failed response may still have applied
    the move; never silently retry or mark the remaining items as archived.
    """
    validate_batch(items)
    stage("Alle ausgewählten Dashboard-Versionen prüfen")
    for item in items:
        _archive_candidate(config, item["uid"], item["version"])
    completed = []
    for index, item in enumerate(items):
        stage(f"{index}/{len(items)} bestätigt; prüfe {item['uid']}")
        try:
            completed.append(archive(config, data_dir, {**item, "confirm": True}))
        except Exception:
            return {"archive_outcome": "unconfirmed", "archived": completed,
                    "unconfirmed_uid": item["uid"],
                    "remaining": [x["uid"] for x in items[index+1:]],
                    "requested": len(items)}
    return {"archive_outcome": "complete", "archived": completed,
            "remaining": [], "requested": len(items)}
