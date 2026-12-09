import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from . import alloy_recovery as r
from .adaptive import atomic_json
from . import alloy_exchange as x

OLD="a"*64
NEW="b"*64
OIMG="sha256:"+"c"*64
NIMG="sha256:"+"d"*64
TOKEN="e"*24
POLICY={"Name":"unless-stopped","MaximumRetryCount":0}
class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d=Mock()
        self.root=Path(self.tmp.name)
        self.manager=SimpleNamespace(data_dir=self.root,docker=self.d)
        self.path=self.root/"alloy-exchange"/(TOKEN+".json")
        self.j={"token":TOKEN,"phase":"updated-original-retained","original_id":OLD,"candidate_id":NEW,
                "original_image":OIMG,"candidate_image":NIMG,"held_name":"bocki-alloy-previous-"+TOKEN,
                "candidate_name":"bocki-alloy-next-"+TOKEN,"original_policy":POLICY,
                "recovery":{"backup_id":"f"*24,"secret":"not-public"}}
        self.old={"Id":OLD,"Image":OIMG,"Name":"/"+self.j["held_name"],"State":{"Running":False},
                  "HostConfig":{"RestartPolicy":{"Name":"no"}}}
        self.new={"Id":NEW,"Image":NIMG,"Name":"/"+x.NAME,"State":{"Running":True},
                  "Config":{"Labels":{x.LABEL:TOKEN},"Env":["PASSWORD=not-public"]},
                  "HostConfig":{"RestartPolicy":POLICY}}
        self.d.containers.return_value=[{"Id":OLD,"Names":[self.old["Name"]]},{"Id":NEW,"Names":[self.new["Name"]]}]
        self.d.inspect.side_effect=lambda ident:self.old if ident==OLD else self.new
    def test_empty(self):
        self.assertFalse(r.overview(self.manager)["blocked"])
        self.d.containers.assert_not_called()
    def test_retained_original(self):
        atomic_json(self.path,self.j)
        result=r.overview(self.manager)
        self.assertTrue(result["blocked"])
        self.assertFalse(result["rollback_allowed"])
        self.assertEqual(result["journals"][0]["observation"],"replacement-observed")
        self.assertNotIn("not-public",str(result))
        self.d.request.assert_not_called()
        self.d.remove.assert_not_called()
    def test_mismatch_and_unavailable(self):
        atomic_json(self.path,self.j)
        self.new["Config"]["Labels"]={}
        result=r.overview(self.manager)
        self.assertEqual(result["journals"][0]["observation"],"manual-review")
        self.assertEqual(result["journals"][0]["candidate"]["state"],"mismatch")
        self.d.containers.side_effect=OSError("private")
        result=r.overview(self.manager)
        self.assertEqual(result["status"],"unknown")
        self.assertEqual(result["journals"][0]["original"]["state"],"unknown")
    def test_invalid_journal_blocks(self):
        atomic_json(self.path,{**self.j,"candidate_id":OLD})
        result=r.overview(self.manager)
        self.assertTrue(result["blocked"])
        self.assertEqual(result["journals"],[{"observation":"invalid-journal"}])
    def test_config_difference_names_not_values(self):
        a={"Id":OLD,"Config":{"Hostname":OLD[:12],"Env":["TOKEN=private"]},"HostConfig":{},"Mounts":[]}
        b={"Id":NEW,"Config":{"Hostname":NEW[:12],"Env":["TOKEN=changed"]},"HostConfig":{},"Mounts":[]}
        self.assertEqual(x._differences(a,b),["Config.Env"])
