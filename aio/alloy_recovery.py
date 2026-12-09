"""Read-only Alloy recovery journal inspection. No Docker writes or retries."""
import json
import re
from itertools import islice
from .deployment_plan import IMAGE_ID, CONTAINER_ID
from .docker_api import DockerApiError
from .alloy_exchange import NAME, LABEL

TOKEN=re.compile(r"[0-9a-f]{24}")
PHASES=frozenset(("creating-candidate","candidate-created","candidate-config-mismatch",
    "rejected-before-stop","candidate-create-unconfirmed","disable-original-restart",
    "stop-original","rename-original","rename-candidate","start-candidate",
    "enable-candidate-restart","updated-original-retained","rollback-start",
    "rolled-back","manual-recovery-required"))
MAX_SIZE=65536
MAX_ROWS=16

def _read(path):
    if path.is_symlink() or not path.is_file() or not TOKEN.fullmatch(path.stem):
        raise ValueError("Ungültiges Journal")
    with path.open("rb") as f:raw=f.read(MAX_SIZE+1)
    if len(raw)>MAX_SIZE:raise ValueError("Journal zu groß")
    j=json.loads(raw)
    if not isinstance(j,dict) or j.get("token")!=path.stem or j.get("phase") not in PHASES:
        raise ValueError("Journal ungültig")
    for key,pattern in (("original_id",CONTAINER_ID),("original_image",IMAGE_ID),("candidate_image",IMAGE_ID)):
        if not isinstance(j.get(key),str) or not pattern.fullmatch(j[key]):
            raise ValueError("Identität ungültig")
    new=j.get("candidate_id")
    if new is not None and (not isinstance(new,str) or not CONTAINER_ID.fullmatch(new) or new==j["original_id"]):
        raise ValueError("Kandidaten-ID ungültig")
    if j.get("held_name")!="bocki-alloy-previous-"+path.stem or j.get("candidate_name")!="bocki-alloy-next-"+path.stem:
        raise ValueError("Containernamen ungültig")
    if j.get("original_policy")!={"Name":"unless-stopped","MaximumRetryCount":0}:
        raise ValueError("Neustartregel ungültig")
    return j

def _status(docker,listed,ident,image,names,token=None):
    if ident is None:
        return {"id":None,"state":"unrecorded","role":None,"restart_policy":None}
    result={"id":ident,"state":"unknown","role":None,"restart_policy":None}
    if listed is None:return result
    if ident not in listed:
        return dict(result,state="absent")
    try:
        o=docker.inspect(ident)
        if o.get("Id")!=ident or o.get("Image")!=image or o.get("Name") not in names:
            return dict(result,state="mismatch")
        if token is not None and (o.get("Config",{}).get("Labels") or {}).get(LABEL)!=token:
            return dict(result,state="mismatch")
        running=o["State"]["Running"]
        if type(running) is not bool:return result
        policy=o["HostConfig"]["RestartPolicy"]["Name"]
        if policy not in ("no","unless-stopped","always","on-failure"):policy="unknown"
        return dict(result,state="running" if running else "stopped",
                    role="primary" if o["Name"]=="/"+NAME else "retained" if token is None else "candidate",
                    restart_policy=policy)
    except (DockerApiError,OSError,ValueError,TypeError,KeyError,AttributeError):
        return result

def _classify(j,old,new,primary):
    if (j["phase"] in ("rolled-back","rejected-before-stop") and old["state"]=="running"
            and old["role"]=="primary" and old["restart_policy"]=="unless-stopped"
            and primary==old["id"] and new["state"] in ("absent","unrecorded")):
        return "original-observed"
    if (j["phase"]=="updated-original-retained" and old["state"]=="stopped"
            and old["role"]=="retained" and old["restart_policy"]=="no"
            and new["state"]=="running" and new["role"]=="primary"
            and new["restart_policy"]=="unless-stopped" and primary==new["id"]):
        return "replacement-observed"
    return "manual-review"

def overview(manager):
    directory=manager.data_dir/"alloy-exchange"
    result={"blocked":True,"journals":[],"status":"unknown","rollback_allowed":False}
    if directory.is_symlink():return result
    if not directory.exists():return dict(result,blocked=False,status="empty")
    if not directory.is_dir():return result
    try: paths=list(islice(directory.glob("*.json"),MAX_ROWS+1))
    except OSError:return result
    if not paths:return dict(result,blocked=False,status="empty")
    if len(paths)>MAX_ROWS:return result
    docker=manager.docker
    listed=None
    primary=None
    try:
        containers=docker.containers()
        if not isinstance(containers,list) or any(
            not isinstance(c,dict) or not isinstance(c.get("Id"),str) or not CONTAINER_ID.fullmatch(c["Id"])
            or not isinstance(c.get("Names"),list) for c in containers):
            raise ValueError("Containerliste ungültig")
        listed={c["Id"] for c in containers}
        primaries=[c["Id"] for c in containers if "/"+NAME in c["Names"]]
        primary=primaries[0] if len(primaries)==1 else None
    except (DockerApiError,OSError,ValueError,TypeError,KeyError):
        pass
    for path in sorted(paths):
        try:
            j=_read(path)
            token=j["token"]
            old=_status(docker,listed,j["original_id"],j["original_image"],("/"+NAME,"/"+j["held_name"]))
            new=_status(docker,listed,j.get("candidate_id"),j["candidate_image"],("/"+NAME,"/"+j["candidate_name"]),token)
            backup=j.get("recovery",{}).get("backup_id")
            if not isinstance(backup,str) or not TOKEN.fullmatch(backup):backup=None
            diff=j.get("differences",[])
            differences=[x for x in diff[:64] if isinstance(x,str) and re.fullmatch(r"(?:Config|HostConfig)\.[A-Za-z0-9-]{1,64}|Mounts",x)] if isinstance(diff,list) else []
            result["journals"].append({"journal":token,"phase":j["phase"],"original":old,"candidate":new,
                "backup_id":backup,"differences":differences,"observation":_classify(j,old,new,primary)})
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            result["journals"].append({"observation":"invalid-journal"})
    result["status"]="observed" if listed is not None else "unknown"
    return result
