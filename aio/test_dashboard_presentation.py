import itertools
import json
from pathlib import Path
import unittest
import zlib
from .dashboards import v4, v3, host, security, presentation

class PresentationTests(unittest.TestCase):
    def test_overview_kpi_first_and_compact(self):
        d=v4.dashboard()
        self.assertEqual(d["uid"],"bocki-adaptive-v4")
        self.assertEqual(d["panels"][0]["title"],"System · Status")
        tiles=d["panels"][1:5]
        self.assertEqual([p["gridPos"]["w"] for p in tiles],[6]*4)
        self.assertEqual({p["gridPos"]["h"] for p in tiles},{4})
        self.assertEqual(len({p["gridPos"]["y"] for p in tiles}),1)
        self.assertEqual(d["graphTooltip"],1)
        self.assertEqual(d["links"][0]["tags"],["bocki-v521-host-managed"])
        self.assertEqual(tiles[0]["targets"],v3.status()[0]["targets"])

    def test_semantics_and_ids_preserved(self):
        all_fields=set().union(*map(set,v4.FIELDS.values()))
        d=v4.dashboard(seen=all_fields,fresh=all_fields)
        section=""
        for p in d["panels"]:
            if p["type"]=="row":section=p["title"]
            self.assertEqual(p["id"],zlib.crc32((section+"|"+p["type"]+"|"+p["title"]).encode()) & 0x7fffffff or 1)
        self.assertEqual([p["title"] for p in d["panels"] if p["type"]=="row"][:4],["System · Status","System · Verlauf","USV / UPS","SMART"])
        self.assertNotIn("action",[x["name"] for x in d["templating"]["list"]])
        self.assertIn("v541",d["links"][1]["tags"])

    def test_partial_host_layout_and_fixed_query(self):
        h={"host":"test-host","state":"recent","modules":[{"key":"system","label":"System","fields":["cpu/usage_idle"],"state":"recent"}]}
        d=host.dashboard(["home","homelab"],h)
        self.assertEqual(len(d["panels"]),3)
        for p in d["panels"][1:]:
            self.assertEqual(p["gridPos"]["w"],24)
            self.assertIn('r.host == "test-host"',p["targets"][0]["query"])
        self.assertNotEqual(d["panels"][1]["gridPos"]["y"],d["panels"][2]["gridPos"]["y"])

    def test_security_imports_match_generator(self):
        root=Path(__file__).resolve().parents[1]/"dashboard-imports"/"v541-preview"
        for geo,name in [(False,"bocki-security-v541.json"),(True,"bocki-security-geo-v541.json")]:
            generated=security.dashboard(geo)
            imported=json.loads((root/name).read_text())
            self.assertEqual(imported,generated)

    def test_no_severity_changes(self):
        p=v3.smart()[0]; before=p["fieldConfig"]["defaults"]["thresholds"].copy()
        presentation.style_panel(p)
        self.assertEqual(p["fieldConfig"]["defaults"]["thresholds"],before)
        self.assertEqual(p["fieldConfig"]["defaults"]["mappings"][0]["options"]["0"]["text"],"FEHLER")
