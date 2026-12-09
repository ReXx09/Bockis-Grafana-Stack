import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from . import deployment_plan as p
from .adaptive import atomic_json
from .jobs import now

OLD="sha256:"+"a"*64
NEW="sha256:"+"b"*64
CID="c"*64
class PlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.m=Mock()
        self.m.data_dir=Path(self.tmp.name)
        self.m.update_reports=self.m.data_dir/"reports"
        self.m.config={"configured":True,"password":"private"}
        self.obj={"Id":CID,"Image":OLD,"Name":"/bocki-aio-alloy","State":{"Running":True},
                  "Config":{"Env":["SECRET=private"]},"HostConfig":{},
                  "NetworkSettings":{"Networks":{"bocki-monitoring":{}}},
                  "Mounts":[{"Type":"bind","Destination":"/config","RW":False}]}
        self.m.docker.inspect.return_value=self.obj
        self.m.docker.image_id.return_value=NEW
        self.m.docker.request.side_effect=lambda method,path:{"Id":OLD if OLD[-64:] in path else NEW,"Os":"linux","Architecture":"amd64"}
        atomic_json(self.m.update_reports/"alloy.json",{"service":"alloy","status":"image-pulled","checked_at":now(),"container_id":CID,"previous_image_id":OLD,"candidate_image_id":NEW,"update_available":True})
    def test_preview_readonly_and_redacted(self):
        r=p.preview(self.m,"alloy")
        self.assertFalse(r["replacement_allowed"])
        self.assertNotIn("private",str(r))
        self.assertEqual(r["mount_count"],1)
        self.assertTrue(all(c.args[0]=="GET" for c in self.m.docker.request.call_args_list))
    def test_changed_tag_and_platform_block(self):
        self.m.docker.image_id.return_value=OLD
        with self.assertRaises(ValueError):p.preview(self.m,"alloy")
        self.m.docker.image_id.return_value=NEW
        self.m.docker.request.side_effect=[{"Id":OLD,"Os":"linux","Architecture":"amd64"},{"Id":NEW,"Os":"linux","Architecture":"arm64"}]
        with self.assertRaises(ValueError):p.preview(self.m,"alloy")
    def test_changed_container_block(self):
        self.obj["Id"]="d"*64
        with self.assertRaises(ValueError):p.preview(self.m,"alloy")
    def test_backup_verified_and_private_plan(self):
        plan=p.preview(self.m,"alloy")
        self.m.backups.create.return_value={"backup_id":"backup"}
        self.m.backups.verify.return_value={"grafana_sqlite":True}
        r=p.prepare_recovery(self.m,{"kind":"deployment-plan","service":"alloy","fingerprint":plan["fingerprint"],"confirm":True},lambda _:None)
        path=self.m.data_dir/"deployment-plans"/(r["plan_id"]+".json")
        self.assertEqual(path.stat().st_mode & 0o777,0o600)
        self.assertIn("SECRET=private",path.read_text())
        self.assertNotIn("private",str(r))
        self.assertFalse(r["replacement_allowed"])
        self.m.backups.verify.assert_called_once()
    def test_stale_before_backup_and_after_backup(self):
        plan=p.preview(self.m,"alloy")
        payload={"kind":"deployment-plan","service":"alloy","fingerprint":plan["fingerprint"],"confirm":True}
        with self.assertRaises(ValueError):p.prepare_recovery(self.m,{**payload,"fingerprint":"wrong"},lambda _:None)
        self.m.backups.create.assert_not_called()
        def change(*args,**kwargs):
            self.obj["Config"]["Env"]=["changed"]
            return {"backup_id":"backup"}
        self.m.backups.create.side_effect=change
        self.m.backups.verify.return_value={"grafana_sqlite":True}
        with self.assertRaises(ValueError):p.prepare_recovery(self.m,payload,lambda _:None)
        self.assertFalse((self.m.data_dir/"deployment-plans").exists())
