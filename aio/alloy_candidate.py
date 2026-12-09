"""Explicit isolated Alloy startup check, not a production replacement."""
import hashlib
import secrets
import time
from pathlib import Path
from urllib.parse import quote
from .deployment_plan import inspect_plan, IMAGE_ID, CONTAINER_ID
from .docker_api import DockerApiError

DEST="/etc/alloy/config.alloy"
LABEL="org.bocki.aio.candidate"
# Ubuntu-based Alloy 1.7.5 has bash; query loopback inside the isolated container.
READY=["/bin/bash","-c","exec 3<>/dev/tcp/127.0.0.1/12345 && printf 'GET /-/ready HTTP/1.0\\r\\nHost: localhost\\r\\n\\r\\n' >&3 && IFS= read -r line <&3 && printf '%s' \"$line\""]

def config_source(manager,obj):
    expected=Path(manager.config["host_data_dir"])/"generated/alloy-config.alloy"
    if not expected.is_absolute() or expected.is_symlink() or not expected.is_file() or ":" in str(expected):
        raise ValueError("Standard-Konfiguration nicht zugänglich")
    mounts=[x for x in obj["Mounts"] if x.get("Destination")==DEST]
    if len(mounts)!=1 or mounts[0].get("Type")!="bind" or mounts[0].get("Source")!=str(expected) or mounts[0].get("RW") is not False:
        raise ValueError("Standard-Konfigurationsmount nicht bestätigt")
    # Only stock config, no extra components or secret environment copied.
    from .alloy_firewall import config
    raw=expected.read_bytes()
    if raw!=config().encode():
        raise ValueError("Individuelle Alloy-Konfiguration nicht für isolierte Prüfung freigegeben")
    if manager.docker.exec_run(obj["Id"],["/bin/cat",DEST]).encode()!=raw:
        raise ValueError("Live-Konfigurationsdatei stimmt nicht überein")
    return expected,hashlib.sha256(raw).hexdigest()

def isolated_spec(image,source,token):
    if not isinstance(image,str) or not IMAGE_ID.fullmatch(image):
        raise ValueError("Ungültige Kandidaten-ID")
    return {"Image":image,"Entrypoint":["/bin/alloy"],
            "Cmd":["run","--disable-reporting","--server.http.listen-addr=127.0.0.1:12345","--storage.path=/tmp/alloy-data",DEST],
            "Labels":{LABEL:token},"HostConfig":{"NetworkMode":"none","Binds":[str(source)+":"+DEST+":ro"],
                "ReadonlyRootfs":True,"Tmpfs":{"/tmp":"rw,nosuid,nodev,size=64m"},
                "CapDrop":["ALL"],"SecurityOpt":["no-new-privileges:true"],
                "RestartPolicy":{"Name":"no"},"Memory":268435456,"PidsLimit":128,
                "NanoCpus":500000000,"AutoRemove":False},"StopTimeout":3}

def _owned(docker,ident,token):
    obj=docker.inspect(ident)
    if obj.get("Id")!=ident or obj.get("Config",{}).get("Labels",{}).get(LABEL)!=token:
        raise ValueError("Prüfcontainer-Identität nicht bestätigt")
    return obj

def run_isolated(docker,image,source,stage,*,timeout=45):
    token=secrets.token_hex(12)
    name="bocki-alloy-check-"+token
    ident=None
    stage("Isolierten Prüfcontainer erstellen: "+name)
    spec=isolated_spec(image,source,token)
    try:
        result=docker.request("POST","/containers/create?name="+quote(name,safe=""),spec)
        ident=result.get("Id") if isinstance(result,dict) else None
        if not isinstance(ident,str) or not CONTAINER_ID.fullmatch(ident):
            raise ValueError("Prüfcontainer nicht bestätigt; Docker prüfen")
        obj=_owned(docker,ident,token)
        if obj.get("Image")!=image or obj.get("HostConfig",{}).get("NetworkMode")!="none":
            raise ValueError("Isolation nicht bestätigt")
        docker.start(ident)
        stage("Alloy-Bereitschaft im isolierten Container prüfen")
        deadline=time.monotonic()+timeout
        consecutive=0
        while time.monotonic()<deadline:
            obj=_owned(docker,ident,token)
            if obj.get("State",{}).get("Running") is not True:
                raise ValueError("Alloy-Kandidat beendet")
            try:
                line=docker.exec_run(ident,READY).strip()
                ready=line.startswith(("HTTP/1.0 200 ","HTTP/1.1 200 "))
            except (DockerApiError,OSError):
                ready=False
            consecutive=consecutive+1 if ready else 0
            if consecutive>=3:
                return
            time.sleep(1)
        raise ValueError("Alloy-Bereitschaft nicht bestätigt")
    finally:
        if isinstance(ident,str) and CONTAINER_ID.fullmatch(ident):
            stage("Eigenen Prüfcontainer entfernen: "+name)
            _owned(docker,ident,token)
            docker.request("DELETE","/containers/"+ident+"?force=1&v=1")

def check(manager,payload,stage):
    if set(payload)!={"kind","service","fingerprint","confirm"} or payload["kind"]!="alloy-candidate" or payload["service"]!="alloy" or payload["confirm"] is not True:
        raise ValueError("Alloy-Prüfung bestätigen")
    plan,obj=inspect_plan(manager,"alloy")
    if payload["fingerprint"]!=plan["fingerprint"]:
        raise ValueError("Wartungsplan geändert")
    source,digest=config_source(manager,obj)
    run_isolated(manager.docker,plan["candidate_image_id"],source,stage)
    latest,obj=inspect_plan(manager,"alloy")
    if latest["fingerprint"]!=plan["fingerprint"] or config_source(manager,obj)[1]!=digest:
        raise ValueError("Ausgangskonfiguration während Prüfung geändert")
    return {"service":"alloy","candidate_image_id":plan["candidate_image_id"],
            "isolated_ready":True,"replacement_allowed":False}
