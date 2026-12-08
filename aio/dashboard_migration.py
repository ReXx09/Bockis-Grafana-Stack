"""Read-only assessment of the existing Grafana provisioning layout.

No provider writes, dashboard deletes, restarts or shell commands.
"""
from pathlib import PurePosixPath
from .dashboard_catalog import catalog

PROVIDER="/etc/grafana/provisioning/dashboards/dashboards.yml"
ROOT="/var/lib/grafana/dashboards"
KNOWN_FILES=frozenset((
    "system-metrics-v1.json","bocki-all-in-one-v1.json","bocki-all-in-one-v2.json",
    "bocki-unraid-v2.json","bocki-raspberry-v1.json","bocki-opnsense-v2.json",
    "opnsense-firewall-v1.json",
    *(f"bocki-{role}-v3.json" for role in ("overview","unraid","raspi","opnsense"))))

def assess(config,docker):
    details=docker.inspect("bocki-aio-grafana")
    mounts=details.get("Mounts")
    if not isinstance(mounts,list):
        raise ValueError("Grafana-Mounts nicht prüfbar")
    relevant=[]
    for mount in mounts:
        dest=mount.get("Destination")
        if not isinstance(dest,str):
            continue
        if not (dest==PROVIDER or dest==ROOT or dest.startswith(ROOT+"/")
                or dest=="/var/lib/grafana" or dest.startswith("/etc/grafana/provisioning")):
            continue
        source=mount.get("Source","")
        filename=PurePosixPath(dest).name
        role=("Provider" if dest==PROVIDER else "Bekannte Vorlage" if dest==ROOT+"/"+filename and filename in KNOWN_FILES
              else "Grafana-Daten" if dest=="/var/lib/grafana" else "Weitere / prüfen")
        relevant.append({"destination":dest,"source":source if isinstance(source,str) else "",
                         "type":mount.get("Type",""),"role":role,"read_only":mount.get("RW") is False})
    result=catalog(config)
    rows=result["dashboards"]
    counts={"active":0,"archive_candidates":0,"provisioned_legacy":0,"archived":0,"other":0}
    for row in rows:
        category=row["category"]
        key=("active" if category in ("Hauptübersicht","Host-Dashboard","Security") else
             "archive_candidates" if row["can_archive"] else
             "provisioned_legacy" if category=="Altbestand – dateibasiert" else
             "archived" if category=="Archiviert" else "other")
        counts[key]+=1
    return {"preview_only":True,"counts":counts,"mounts":sorted(relevant,key=lambda m:m["destination"]),
            "limit_reached":result["limit_reached"],
            "provider_found":any(m["role"]=="Provider" for m in relevant),
            "message":"Nur Bestandsaufnahme. Dateibasierte Dashboards benötigen eine separat geprüfte Provider-Migration. Keine Änderungen durchgeführt."}
