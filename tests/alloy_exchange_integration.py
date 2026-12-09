"""Exercise the actual exchange function on a disposable hosted CI runner."""
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from aio.docker_api import DockerClient
from aio.orchestrator import StackOrchestrator
from aio.alloy_firewall import config
from aio import alloy_exchange as x
from aio.adaptive import atomic_json
from aio.jobs import now

d=DockerClient()
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    (root/"generated").mkdir()
    (root/"generated/alloy-config.alloy").write_text(config())
    (root/"generated/alloy-config.alloy").chmod(0o644)
    cfg={"configured":True,"host_data_dir":tmp,"syslog_port":15514,"alloy_port":22345}
    manager=SimpleNamespace(config=cfg,data_dir=root,update_reports=root/"reports",docker=d)
    # The backup implementation is already tested separately. Do not claim a data backup here.
    manager.backups=SimpleNamespace(create=lambda stage,origin:{"backup_id":"ci"},verify=lambda ident,stage:{"grafana_sqlite":False})
    ids=[]
    old=None
    try:
        d.ensure_network("bocki-monitoring")
        d.pull("grafana/alloy:v1.7.5")
        image=d.image_id("grafana/alloy:v1.7.5")
        # A distinct image ID with identical effective runtime config; tests the
        # engine transitions, not compatibility with a different Alloy release.
        import subprocess
        subprocess.run(["docker","build","-t","bocki-ci-alloy-old","-"],input=b"FROM grafana/alloy:v1.7.5\nRUN touch /ci-image-marker\n",check=True)
        old_image=d.image_id("bocki-ci-alloy-old")
        assert old_image!=image
        spec=StackOrchestrator(root,root,d).container_spec("alloy",cfg)
        spec["Image"]=old_image
        d.create_container(x.NAME,spec)
        old=d.inspect(x.NAME)["Id"]
        d.start(old)
        x._ready(d,old,old_image)
        atomic_json(manager.update_reports/"alloy.json",{"service":"alloy","status":"image-pulled","checked_at":now(),"container_id":old,"previous_image_id":old_image,"candidate_image_id":image,"update_available":True})
        plan=x.inspect_plan(manager,"alloy")[0]
        real_ready=x._ready
        def fail_candidate(docker,ident,im,token=None,timeout=60):
            if token:raise ValueError("CI intentional candidate readiness failure")
            return real_ready(docker,ident,im,token,timeout)
        with patch.dict(os.environ,{x.FLAG:"1"}),patch.object(x,"_ready",side_effect=fail_candidate):
            result=x.exchange(manager,{"kind":"alloy-exchange","service":"alloy","fingerprint":plan["fingerprint"],"confirm":True},print)
        assert result["exchange_outcome"]=="rolled-back",result
        assert d.inspect(x.NAME)["Id"]==old
        assert d.inspect(old)["HostConfig"]["RestartPolicy"]["Name"]=="unless-stopped"
        # CI only: clear reviewed test journal, stage fresh plan, test success.
        for path in (root/"alloy-exchange").glob("*.json"):path.unlink()
        plan=x.inspect_plan(manager,"alloy")[0]
        with patch.dict(os.environ,{x.FLAG:"1"}):
            result=x.exchange(manager,{"kind":"alloy-exchange","service":"alloy","fingerprint":plan["fingerprint"],"confirm":True},print)
        assert result["exchange_outcome"]=="updated",result
        ids.append(result["candidate_id"])
        assert d.inspect(x.NAME)["Id"]==result["candidate_id"]
        assert d.inspect(old)["State"]["Running"] is False
        assert d.inspect(old)["HostConfig"]["RestartPolicy"]["Name"]=="no"
        assert d.inspect(result["candidate_id"])["HostConfig"]["RestartPolicy"]["Name"]=="unless-stopped"
    finally:
        # Dedicated CI network and container names only; never run on production.
        for c in d.containers():
            if any(n=="/"+x.NAME or n.startswith(("/bocki-alloy-previous-","/bocki-alloy-next-")) for n in c.get("Names",[])):
                d.remove(c["Id"])
