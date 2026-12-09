import itertools
import unittest
import tempfile
from pathlib import Path
from . import adaptive
from .dashboards import v4

class WallboardTests(unittest.TestCase):
    def test_existing_identity_and_data_contract(self):
        fields=set().union(*map(set,v4.FIELDS.values()))
        normal=v4.dashboard(seen=fields,fresh=fields)
        wall=v4.dashboard(seen=fields,fresh=fields,layout="wallboard")
        old={p["id"]:p for p in normal["panels"]}
        new={p["id"]:p for p in wall["panels"]}
        self.assertEqual(normal["uid"],wall["uid"])
        self.assertEqual(normal["templating"],wall["templating"])
        self.assertEqual(normal["links"],wall["links"])
        self.assertEqual(set(new)-set(old),{p["id"] for p in wall["panels"] if p["title"]=="Bocki · Homelab Cockpit"})
        self.assertTrue(set(old)<=set(new))
        for ident,p in old.items():
            n=new[ident]
            self.assertEqual(p.get("targets"),n.get("targets"))
            for key in ("unit","thresholds","mappings","min","max","noValue","displayName"):
                self.assertEqual(p.get("fieldConfig",{}).get("defaults",{}).get(key),n.get("fieldConfig",{}).get("defaults",{}).get(key))
        gauges=[p for p in wall["panels"] if p["type"]=="gauge"]
        self.assertEqual({p["title"] for p in gauges},{"CPU · aktuell","RAM · aktuell"})
        for p in gauges:
            self.assertTrue(p["options"]["showThresholdMarkers"])
            self.assertEqual(p["options"]["reduceOptions"]["calcs"],["lastNotNull"])
    def test_all_module_combinations_no_overlap(self):
        keys=list(v4.FIELDS)
        for flags in itertools.product((False,True),repeat=len(keys)):
            fields=set().union(*(set(v4.FIELDS[k]) for k,f in zip(keys,flags) if f))
            panels=v4.dashboard(seen=fields,fresh=fields,layout="wallboard")["panels"]
            self.assertEqual(len(panels),len({p["id"] for p in panels}))
            for p in panels:
                g=p["gridPos"]
                self.assertTrue(g["w"]>0 and g["x"]>=0 and g["y"]>=0 and g["x"]+g["w"]<=24)
            for a,b in itertools.combinations(panels,2):
                x,y=a["gridPos"],b["gridPos"]
                self.assertFalse(x["x"]<y["x"]+y["w"] and y["x"]<x["x"]+x["w"] and x["y"]<y["y"]+y["h"] and y["y"]<x["y"]+x["h"])
            for _,row in itertools.groupby(sorted(panels,key=lambda p:p["gridPos"]["y"]),key=lambda p:p["gridPos"]["y"]):
                self.assertEqual(sum(p["gridPos"]["w"] for p in row),24)
    def test_warnings_and_alerts_not_hidden(self):
        wall=v4.dashboard(seen={"net/bytes_recv"},fresh=set(),errors={"influx":True},layout="wallboard")
        self.assertTrue(any(p["title"]=="Erkennung eingeschränkt" for p in wall["panels"]))
        self.assertTrue(any(p["title"]=="Modulstatus" for p in wall["panels"]))
        self.assertTrue(any(p["type"]=="alertlist" for p in wall["panels"]))
        self.assertFalse(any(p.get("collapsed") for p in wall["panels"]))
        self.assertFalse(any(p["title"]=="USV / UPS" for p in wall["panels"]))
    def test_layout_persists_and_can_switch_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"adaptive.json"
            a=adaptive.AdaptiveManager(p)
            a.configure({"layout":"wallboard"},{})
            a=adaptive.AdaptiveManager(p)
            self.assertEqual(a.snapshot()["layout"],"wallboard")
            a.configure({"layout":"expanded"},{})
            self.assertEqual(adaptive.AdaptiveManager(p).snapshot()["layout"],"expanded")
