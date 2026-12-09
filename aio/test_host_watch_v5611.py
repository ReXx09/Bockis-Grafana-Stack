import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
from . import host_watch as w
from .discovery import Inventory

CFG={"configured":True,"organization":"ci","bucket":"metrics"}
class WatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p=Path(self.tmp.name)
        self.inv=Inventory(p/"inventory.json")
        self.reg=w.HostWatch(p/"watch.json")
        self.inv.state.update(enabled=True,scope=["ci","metrics"],checked_at=10000,
                              hosts={"server":{"system/uptime":9990,"cpu/usage_idle":10000},"other":{"cpu/usage_idle":10000}})
    def enroll(self):
        with patch.object(w.time,"time",return_value=10000):
            self.reg.configure(CFG,self.inv,{"host":"server","minutes":15,"enabled":True})
    def test_explicit_and_persistent(self):
        self.assertEqual(self.reg.snapshot(CFG,self.inv,10000)["candidates"],["server"])
        self.enroll()
        loaded=w.HostWatch(self.reg.path)
        self.assertEqual(loaded.snapshot(CFG,self.inv,10000)["hosts"][0]["state"],"recent")
        self.assertEqual(loaded.snapshot(dict(CFG,bucket="other"),self.inv,10000)["hosts"],[])
    def test_missing_and_failed_source(self):
        self.enroll()
        self.inv.state["checked_at"]=11000
        self.inv.state["hosts"]["server"]["cpu/usage_idle"]=11000
        self.assertEqual(self.reg.snapshot(CFG,self.inv,11000)["hosts"][0]["state"],"missing")
        self.inv.state["error"]="failed"
        self.assertEqual(self.reg.snapshot(CFG,self.inv,11000)["hosts"][0]["state"],"unknown")
        self.inv.state["error"]=""
        self.assertEqual(self.reg.snapshot(CFG,self.inv,12000)["hosts"][0]["state"],"unknown")
        self.inv.state["checked_at"]=12000
        del self.inv.state["hosts"]["server"]["system/uptime"]
        self.assertEqual(self.reg.snapshot(CFG,self.inv,12000)["hosts"][0]["state"],"unknown")
    def test_invalid_or_unseen_rejected(self):
        with patch.object(w.time,"time",return_value=10000):
            for host,minutes in [("other",15),("server",True),("server",5),('${x}',15)]:
                with self.assertRaises(ValueError):
                    self.reg.configure(CFG,self.inv,{"host":host,"minutes":minutes,"enabled":True})
        self.assertFalse(self.reg.path.exists())
    def test_model_exact_scoped_and_paused(self):
        r=w.model(CFG,"server",15,1)
        self.assertTrue(r["isPaused"])
        self.assertIn('r.host == "server"',r["data"][0]["model"]["query"])
        self.assertIn("array.from",r["data"][0]["model"]["query"])
        self.assertNotEqual(r["uid"],w.model(dict(CFG,bucket="other"),"server",15,1)["uid"])
        self.assertEqual(r["uid"],w.model(CFG,"server",30,1)["uid"])
    def test_rule_requires_current_enrollment(self):
        mgr=Mock(config=CFG,inventory=self.inv,host_watch=self.reg)
        with patch.object(w.alert_rules,"create_model") as create,patch.object(w.alert_rules,"_context",return_value=1),patch.object(w.time,"time",return_value=10000):
            with self.assertRaises(ValueError):w.create_rule(mgr,{"host":"server","minutes":15,"confirm":True})
            self.enroll()
            w.create_rule(mgr,{"host":"server","minutes":15,"confirm":True})
            self.assertTrue(create.call_args.args[1]["isPaused"])
