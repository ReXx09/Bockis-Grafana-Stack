"""Exercise the actual exchange function on a disposable hosted CI runner."""
import os
import tempfile
import threading
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from aio.docker_api import DockerClient
from aio.orchestrator import StackOrchestrator
from aio.alloy_firewall import config
from aio import alloy_exchange as x
from aio.adaptive import atomic_json
from aio.jobs import now
from aio.safe_backup import BackupStore

if os.getenv('GITHUB_ACTIONS')!='true' or os.getenv('RUNNER_ENVIRONMENT')!='github-hosted':
    raise SystemExit('Hosted CI only; never run on a production host')
d=DockerClient()
if any(any(n=='/'+x.NAME or n.startswith(('/bocki-alloy-previous-','/bocki-alloy-next-')) for n in c.get('Names',[])) for c in d.containers()):
    raise SystemExit('Existing Alloy deployment; refusing rehearsal')
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    (root/"generated").mkdir()
    (root/"generated/alloy-config.alloy").write_text(config())
    (root/"generated/alloy-config.alloy").chmod(0o644)
    cfg={"configured":True,"host_data_dir":tmp,"syslog_port":15514,"alloy_port":22345}
    manager=SimpleNamespace(config=cfg,data_dir=root,update_reports=root/"reports",docker=d)
    atomic_json(root/"config.json",cfg)
    manager.adaptive=SimpleNamespace(lock=threading.RLock())
    manager.backups=BackupStore(manager)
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
        # Only this boolean/default is safe to print; never inspect environment.
        print("Original OomKillDisable:",d.inspect(old)["HostConfig"].get("OomKillDisable"))
        real_ready=x._ready
        def fail_candidate(docker,ident,im,token=None,timeout=60):
            if token:raise ValueError("CI intentional candidate readiness failure")
            return real_ready(docker,ident,im,token,timeout)
        try:
            with patch.dict(os.environ,{x.FLAG:"1"}),patch.object(x,"_ready",side_effect=fail_candidate):
                result=x.exchange(manager,{"kind":"alloy-exchange","service":"alloy","fingerprint":plan["fingerprint"],"confirm":True},print)
        except Exception:
            from aio.alloy_recovery import overview
            print("Redacted recovery report:",json.dumps(overview(manager)))
            raise
        assert result["exchange_outcome"]=="rolled-back",result
        assert manager.backups.verify(result["backup_id"],print)["files"]>=1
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
        # Clean only IDs that this rehearsal recorded, never a name pattern.
        for path in (root/"alloy-exchange").glob("*.json"):
            journal=json.loads(path.read_text())
            ident=journal.get("candidate_id")
            if ident and ident not in ids:
                ids.append(ident)
        existing={c["Id"] for c in d.containers()}
        for ident in set(ids+[old]):
            if ident in existing:
                d.remove(ident)
