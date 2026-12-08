import itertools
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from . import dashboard_home as h, adaptive
from .dashboards import v4

class HomeTests(unittest.TestCase):
    def test_explicit_patch_and_backup(self):
        d={"dashboard":{"uid":v4.UID,"tags":[v4.MANAGED_TAG]},"meta":{"provisioned":False}}
        with tempfile.TemporaryDirectory() as tmp, patch.object(h,"_get",return_value=d), patch.object(h,"_api",side_effect=[(200,{"homeDashboardUID":"old","theme":"light"}),(200,{}),(200,{"homeDashboardUID":v4.UID,"theme":"light"})]) as api:
            r=h.set_home({},Path(tmp),{"confirm":True,"expected_uid":"old"})
            self.assertTrue(r["is_homelab"])
            self.assertTrue((Path(tmp)/"dashboard-home"/r["backup"]).is_file())
            self.assertEqual(api.call_args_list[1].kwargs,{"method":"PATCH","body":{"homeDashboardUID":v4.UID}})
    def test_protect_uid_and_stale_preference(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(h,"_get",return_value={"dashboard":{"tags":[]},"meta":{}}), patch.object(h,"_api") as api:
            with self.assertRaises(ValueError):h.set_home({},Path(tmp),{"confirm":True,"expected_uid":""})
            api.assert_not_called()
        with tempfile.TemporaryDirectory() as tmp, patch.object(h,"_get",return_value={"dashboard":{"tags":[v4.MANAGED_TAG]},"meta":{"provisioned":False}}),patch.object(h,"_api",return_value=(200,{"homeDashboardUID":"other"})) as api:
            with self.assertRaises(ValueError):h.set_home({},Path(tmp),{"confirm":True,"expected_uid":""})
            self.assertEqual(api.call_count,1)

class CompactTests(unittest.TestCase):
    def test_nested_panels_preserve_ids_queries_and_visible_layout(self):
        fields=set().union(*map(set,v4.FIELDS.values()))
        expanded=v4.dashboard(seen=fields,fresh=fields)
        compact=v4.dashboard(seen=fields,fresh=fields,layout="compact")
        flat=[x for p in compact["panels"] for x in [p,*p.get("panels",[])]]
        self.assertEqual({p["id"]:p.get("targets") for p in flat},{p["id"]:p.get("targets") for p in expanded["panels"]})
        self.assertEqual({p["title"] for p in compact["panels"] if p.get("collapsed")},{"Docker","Netzwerk","Temperaturen","Uptime Kuma"})
        for a,b in itertools.combinations(compact["panels"],2):
            x,y=a["gridPos"],b["gridPos"]
            self.assertFalse(x["x"]<y["x"]+y["w"] and y["x"]<x["x"]+x["w"] and x["y"]<y["y"]+y["h"] and y["y"]<x["y"]+x["h"])
        self.assertLess(max(p["gridPos"]["y"]+p["gridPos"]["h"] for p in compact["panels"]),max(p["gridPos"]["y"]+p["gridPos"]["h"] for p in expanded["panels"]))
    def test_stale_details_never_hidden(self):
        d=v4.dashboard(seen={"net/bytes_recv"},fresh=set(),layout="compact")
        self.assertFalse(next(p for p in d["panels"] if p["title"]=="Netzwerk")["collapsed"])
        self.assertTrue(any(p["title"]=="Modulstatus" for p in d["panels"]))
    def test_layout_persists_and_invalid_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"adaptive.json"
            a=adaptive.AdaptiveManager(path)
            a.configure({"layout":"compact"},{})
            self.assertEqual(adaptive.AdaptiveManager(path).snapshot()["layout"],"compact")
            before=path.read_bytes()
            with self.assertRaises(ValueError):a.configure({"layout":"other"},{})
            self.assertEqual(path.read_bytes(),before)
