"""Conservative one-shot Alloy exchange. Never delete the original container.

Opt-in only; journal before every transition. No unattended crash recovery.
"""
import json
import os
import re
import secrets
import time
from pathlib import Path
from urllib.parse import quote
from .adaptive import atomic_json
from .deployment_plan import inspect_plan, prepare_recovery, CONTAINER_ID
from .alloy_candidate import config_source, run_isolated, READY
from .docker_api import DockerApiError
from .orchestrator import StackOrchestrator, NETWORK_NAME

NAME="bocki-aio-alloy"
LABEL="org.bocki.aio.exchange"
FLAG="AIO_EXPERIMENTAL_ALLOY_EXCHANGE"

def enabled():
    return os.getenv(FLAG)=="1"

def _policy(d,ident,policy):
    d.request("POST","/containers/"+ident+"/update",{"RestartPolicy":policy})
    if d.inspect(ident)["HostConfig"]["RestartPolicy"]!=policy:
        raise ValueError("Neustartregel nicht bestätigt")

def _identity(d,ident,image,token=None):
    if not isinstance(ident,str) or not CONTAINER_ID.fullmatch(ident):
        raise ValueError("Container-ID ungültig")
    obj=d.inspect(ident)
    if obj.get("Id")!=ident or obj.get("Image")!=image:
        raise ValueError("Container-Identität geändert")
    if token is not None and obj.get("Config",{}).get("Labels",{}).get(LABEL)!=token:
        raise ValueError("Kandidaten-Eigentum nicht bestätigt")
    return obj

def _ready(d,ident,image,token=None,timeout=60):
    deadline=time.monotonic()+timeout
    good=0
    while time.monotonic()<deadline:
        obj=_identity(d,ident,image,token)
        if obj["State"].get("Running") is not True:
            raise ValueError("Dienst beendet")
        try:
            good=good+1 if d.exec_run(ident,READY).strip().startswith(("HTTP/1.0 200 ","HTTP/1.1 200 ")) else 0
        except (DockerApiError,OSError):
            good=0
        if good>=3:return
        time.sleep(1)
    raise ValueError("Bereitschaft nicht bestätigt")

def _normalized_config(obj):
    cfg=dict(obj["Config"])
    if cfg.get("Hostname")!=obj["Id"][:12]:
        raise ValueError("Individueller Hostname nicht unterstützt")
    cfg.pop("Hostname",None)
    cfg.pop("Image",None)
    labels=dict(cfg.get("Labels") or {})
    labels.pop(LABEL,None)
    cfg["Labels"]=labels
    # Compare complete effective Config rather than silently dropping custom settings.
    if isinstance(cfg.get("Env"),list):
        keys=[v.partition("=")[0] for v in cfg["Env"]]
        if len(set(keys))!=len(keys):raise ValueError("Doppelte Umgebungsvariablen nicht unterstützt")
        cfg["Env"]=sorted(cfg["Env"])
    return cfg

def _normalized_host(obj):
    host=dict(obj["HostConfig"])
    host.pop("RestartPolicy",None)
    # Moby initializes a nil OomKillDisable pointer to false. On hosts
    # without kernel support it can also discard the value back to nil.
    # Only normalize the default; true or invalid values never pass.
    oom=host.get("OomKillDisable")
    if oom is not None and type(oom) is not bool:
        raise ValueError("Ungültige OOM-Konfiguration")
    if oom is True:
        raise ValueError("Deaktivierter OOM-Killer nicht unterstützt")
    host["OomKillDisable"]=False
    # All other Docker defaults and security/resource options remain exact.
    return host

def _mounts(obj):
    return sorted((x["Type"],x["Source"],x["Destination"],x["RW"],x.get("Propagation","")) for x in obj["Mounts"])

def _differences(original,candidate):
    # Report only top-level Docker field names, never values, environment
    # keys, labels, mount sources or credentials. Unknown fields fail closed.
    result=[]
    for group,normalize in (("Config",_normalized_config),("HostConfig",_normalized_host)):
        a,b=normalize(original),normalize(candidate)
        for key in sorted(set(a)|set(b)):
            if key not in a or key not in b or a[key]!=b[key]:
                safe=key if re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,63}",key) else "unknown-field"
                result.append(group+"."+safe)
    if _mounts(original)!=_mounts(candidate):
        result.append("Mounts")
    return result


def _stock(manager,obj):
    source,digest=config_source(manager,obj)
    cfg=manager.config
    spec=StackOrchestrator(manager.data_dir,Path(cfg["host_data_dir"]),manager.docker).container_spec("alloy",cfg)
    host=obj["HostConfig"]
    expected=spec["HostConfig"]
    net=obj["NetworkSettings"]["Networks"]
    if (set(net)!={NETWORK_NAME} or host.get("NetworkMode")!=NETWORK_NAME
            or net[NETWORK_NAME].get("IPAMConfig") or net[NETWORK_NAME].get("Links")
            or net[NETWORK_NAME].get("DriverOpts")
            or "alloy" not in (net[NETWORK_NAME].get("Aliases") or [])
            or set(net[NETWORK_NAME].get("Aliases") or [])-{NAME,"alloy",obj["Id"][:12]}
            or host.get("Privileged") or host.get("AutoRemove")
            or host.get("RestartPolicy")!={"Name":"unless-stopped","MaximumRetryCount":0}
            or host.get("Binds")!=expected["Binds"]
            or len(obj["Mounts"])!=1
            or obj["Config"].get("Cmd")!=spec["Cmd"]):
        raise ValueError("Nur unveränderte Standard-Alloy-Topologie unterstützt")
    # Docker adds empty HostIp fields to port bindings.
    normalize=lambda ports:{k:sorted((b.get("HostIp",""),b.get("HostPort","")) for b in v) for k,v in (ports or {}).items()}
    if normalize(host.get("PortBindings"))!=normalize(expected.get("PortBindings")):
        raise ValueError("Port-Konfiguration abweichend")
    return source,digest,spec

def _journal(directory,token,state,**values):
    state.update(values)
    atomic_json(directory/(token+".json"),state)

def _rollback(d,old,new,old_image,new_image,token,held,policy,stage):
    stage("Rückwechsel: Container-Identitäten prüfen")
    original=_identity(d,old,old_image)
    if original["Name"] not in ("/"+NAME,"/"+held):
        raise ValueError("Originalname geändert")
    if new:
        candidate=_identity(d,new,new_image,token)
        if candidate["Name"] not in ("/"+NAME,"/bocki-alloy-next-"+token):
            raise ValueError("Kandidatenname geändert")
        if candidate["State"]["Running"]:
            d.action(new,"stop")
        if _identity(d,new,new_image,token)["State"]["Running"]:
            raise ValueError("Kandidat noch aktiv")
        d.remove(new)
    # Never remove any occupant by name. Rename fails on a foreign name collision.
    original=_identity(d,old,old_image)
    if original["Name"]=="/"+held:d.rename(old,NAME)
    if d.inspect(NAME)["Id"]!=old:raise ValueError("Originalname nicht bestätigt")
    if not _identity(d,old,old_image)["State"]["Running"]:d.start(old)
    _policy(d,old,policy)
    _ready(d,old,old_image)

def exchange(manager,payload,stage):
    if not enabled():
        raise ValueError("Experimenteller Austausch nicht aktiviert")
    if set(payload)!={"kind","service","fingerprint","confirm"} or payload["kind"]!="alloy-exchange" or payload["service"]!="alloy" or payload["confirm"] is not True:
        raise ValueError("Austausch ausdrücklich bestätigen")
    directory=manager.data_dir/"alloy-exchange"
    if directory.is_symlink():raise ValueError("Journalpfad ungültig")
    directory.mkdir(mode=0o700,exist_ok=True)
    directory.chmod(0o700)
    # One exchange at a time; even successful retained originals need manual review.
    if any(directory.glob("*.json")):
        raise ValueError("Vorheriges Austauschjournal vorhanden; manuell prüfen")
    plan,obj=inspect_plan(manager,"alloy")
    if payload["fingerprint"]!=plan["fingerprint"]:
        raise ValueError("Wartungsplan geändert")
    old,new_image,old_image=plan["container_id"],plan["candidate_image_id"],plan["previous_image_id"]
    d=manager.docker
    source,digest,spec=_stock(manager,obj)
    _ready(d,old,old_image)
    run_isolated(d,new_image,source,stage)
    recovery=prepare_recovery(manager,{"kind":"deployment-plan","service":"alloy","fingerprint":plan["fingerprint"],"confirm":True},stage)
    latest,obj=inspect_plan(manager,"alloy")
    if latest["fingerprint"]!=plan["fingerprint"] or _stock(manager,obj)[1]!=digest:
        raise ValueError("Ausgangskonfiguration geändert")
    token=secrets.token_hex(12)
    held="bocki-alloy-previous-"+token
    next_name="bocki-alloy-next-"+token
    policy=obj["HostConfig"]["RestartPolicy"]
    spec["Image"]=new_image
    spec["Labels"]={**spec["Labels"],LABEL:token}
    spec["HostConfig"]["RestartPolicy"]={"Name":"no","MaximumRetryCount":0}
    new=None
    state={"original_id":old,"original_image":old_image,"candidate_image":new_image,
           "original_policy":policy,"held_name":held,"candidate_name":next_name,
           "recovery":recovery,"token":token}
    save=lambda phase,**kw:_journal(directory,token,state,phase=phase,**kw)
    save("creating-candidate")
    try:
        # Docker create does not bind listening ports until start. Compare effective
        # configuration BEFORE any disruption. Any mismatch fails closed.
        result=d.request("POST","/containers/create?name="+quote(next_name,safe=""),spec)
        new=result.get("Id") if isinstance(result,dict) else None
        candidate=_identity(d,new,new_image,token)
        save("candidate-created",candidate_id=new)
        differences=_differences(obj,candidate)
        if differences:
            save("candidate-config-mismatch",differences=differences[:64])
            stage("Konfigurationsabweichung: "+", ".join(differences[:16]))
            raise ValueError("Effektive Konfiguration abweichend")
        current,current_obj=inspect_plan(manager,"alloy")
        if current["fingerprint"]!=plan["fingerprint"] or _stock(manager,current_obj)[1]!=digest:
            raise ValueError("Ausgangscontainer geändert")
    except Exception:
        # No original mutation yet. Only remove verified owned candidate.
        if new:
            _identity(d,new,new_image,token)
            d.remove(new)
            save("rejected-before-stop")
        else:save("candidate-create-unconfirmed")
        raise
    try:
        save("disable-original-restart")
        if _identity(d,old,old_image)["Name"]!="/"+NAME or d.inspect(NAME)["Id"]!=old:
            raise ValueError("Originalname geändert")
        _policy(d,old,{"Name":"no","MaximumRetryCount":0})
        save("stop-original")
        d.action(old,"stop")
        if _identity(d,old,old_image)["State"]["Running"]:
            raise ValueError("Original noch aktiv")
        save("rename-original")
        d.rename(old,held)
        save("rename-candidate")
        d.rename(new,NAME)
        save("start-candidate")
        d.start(new)
        stage("Alloy-Kandidat prüfen")
        _ready(d,new,new_image,token)
        actual=_identity(d,new,new_image,token)
        nets=actual["NetworkSettings"]["Networks"]
        if (d.inspect(NAME)["Id"]!=new or set(nets)!={NETWORK_NAME}
                or "alloy" not in (nets[NETWORK_NAME].get("Aliases") or [])
                or _identity(d,old,old_image)["State"]["Running"]):
            raise ValueError("Produktive Topologie nicht bestätigt")
        save("enable-candidate-restart")
        _policy(d,new,policy)
        save("updated-original-retained")
        return {"exchange_outcome":"updated","original_id":old,"candidate_id":new,
                "backup_id":recovery["backup_id"],"journal":token}
    except Exception:
        save("rollback-start")
        try:
            _rollback(d,old,new,old_image,new_image,token,held,policy,stage)
            save("rolled-back")
            return {"exchange_outcome":"rolled-back","original_id":old,"journal":token,
                    "backup_id":recovery["backup_id"]}
        except Exception:
            save("manual-recovery-required")
            raise ValueError("Rückwechsel nicht bestätigt; Journal manuell prüfen") from None
