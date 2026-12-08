import unittest
from unittest.mock import patch
from . import alert_center as a
from .dashboards import v4

def response(rules):
    return {"status":"success","data":{"groups":[{"rules":rules}]}}

class AlertCenterTests(unittest.TestCase):
    def test_empty_and_unknown_are_distinct(self):
        self.assertEqual(a.summarize(response([]))["rules"],0)
        with patch.object(a,"_api",side_effect=ValueError("private secret")):
            r=a.live({"configured":True})
        self.assertIsNone(r["counts"])
        self.assertEqual(r["status"],"unknown")
        self.assertNotIn("secret",str(r))

    def test_overlapping_rule_states(self):
        rules=[
            {"type":"alerting","state":"firing","health":"error","totals":{"alerting":1,"pending":2,"error":1}},
            {"type":"alerting","state":"inactive","health":"nodata","totals":{"nodata":2}},
            {"type":"alerting","state":"inactive","health":"ok","totals":{"normal":1}},
            {"type":"alerting","state":"inactive","health":"ok","totals":{}},
            {"type":"recording","health":"ok"},
        ]
        self.assertEqual(a.summarize(response(rules)),{"rules":4,"firing":1,"pending":1,"error":1,"no_data":1,"inactive":1,"unknown":1})

    def test_invalid_or_partial_payload(self):
        for r in ({}, {"status":"success","data":{}}, response([{"type":"alerting","totals":{"error":True}}]),
                  {"status":"success","data":{"groups":[],"nextToken":"more"}}):
            with self.assertRaises(ValueError):a.summarize(r)

    def test_live_does_not_return_rule_details(self):
        rule={"type":"alerting","state":"pending","health":"ok","totals":{"pending":1},"query":"secret","annotations":{"password":"secret"}}
        with patch.object(a,"_api",return_value=(200,response([rule]))) as api:
            r=a.live({"configured":True})
        self.assertEqual(r["counts"]["pending"],1)
        self.assertNotIn("secret",str(r))
        api.assert_called_once_with({"configured":True},a.PATH)

    def test_native_panel_visible_in_both_layouts(self):
        for layout in ("expanded","compact"):
            d=v4.dashboard(layout=layout)
            panels=[p for p in d["panels"] if p["type"]=="alertlist"]
            self.assertEqual(len(panels),1)
            p=panels[0]
            self.assertEqual(p["gridPos"]["w"],24)
            self.assertTrue(p["options"]["stateFilter"]["noData"])
            self.assertTrue(p["options"]["stateFilter"]["error"])
            self.assertFalse(p["options"]["dashboardAlerts"])
            self.assertFalse(p["options"]["stateFilter"]["normal"])
