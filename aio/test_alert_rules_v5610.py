import unittest
from unittest.mock import Mock, patch
from . import alert_rules as a

class AlertRulesTests(unittest.TestCase):
    def manager(self):
        mgr=Mock()
        mgr.config={"configured":True,"bucket":"metrics","organization":"ci"}
        mgr.adaptive.snapshot.return_value={"modules":[{"key":"ups","mode":"off"}]}
        return mgr
    def test_preview_fresh_and_enabled_only(self):
        mgr=self.manager()
        with patch.object(a,"_context",return_value=1),patch.object(a,"influx_fields",return_value={"cpu/usage_idle","apcupsd/battery_charge_percent"}),patch.object(a,"_api",return_value=(200,[{"uid":"bocki-alert-cpu"}])):
            r=a.preview(mgr)
        self.assertEqual([x["key"] for x in r["rules"]],["cpu"])
        self.assertTrue(r["rules"][0]["exists"])
    def test_all_models_paused_and_no_dashboard_variables(self):
        for key in a.SPECS:
            rule=a.model(key,"metrics",1)
            self.assertTrue(rule["isPaused"])
            self.assertEqual(rule["noDataState"],"NoData")
            self.assertEqual(rule["execErrState"],"Error")
            self.assertEqual(rule["condition"],"C")
            self.assertNotIn("$",rule["data"][0]["model"]["query"])
            self.assertIn("last()",rule["data"][0]["model"]["query"])
            self.assertNotIn("notification_settings",rule)
        with self.assertRaises(ValueError):a.model("cpu",'${evil}',1)
    def test_existing_uid_never_updated(self):
        mgr=self.manager()
        payload={"key":"cpu","fingerprint":a._fingerprint(a.model("cpu","metrics",1)),"confirm":True}
        with patch.object(a,"_context",return_value=1),patch.object(a,"influx_fields",return_value={"cpu/usage_idle"}),patch.object(a,"_api",return_value=(200,{})) as api:
            with self.assertRaises(ValueError):a.create(mgr,payload)
            api.assert_called_once_with(mgr.config,a.RULE_PATH+"/bocki-alert-cpu",accepted=(200,404))
    def test_stale_or_missing_fields(self):
        mgr=self.manager()
        with patch.object(a,"_context",return_value=1),patch.object(a,"influx_fields",return_value=set()),patch.object(a,"_api") as api:
            for fp in ("wrong",a._fingerprint(a.model("cpu","metrics",1))):
                with self.assertRaises(ValueError):a.create(mgr,{"key":"cpu","fingerprint":fp,"confirm":True})
            api.assert_not_called()
    def test_create_and_verify_paused(self):
        mgr=self.manager()
        rule=a.model("cpu","metrics",1)
        payload={"key":"cpu","fingerprint":a._fingerprint(rule),"confirm":True}
        saved={"uid":rule["uid"],"isPaused":True}
        with patch.object(a,"_context",return_value=1),patch.object(a,"influx_fields",return_value={"cpu/usage_idle"}),patch.object(a,"_api",side_effect=[(404,{}),(200,{"uid":a.FOLDER,"title":a.TITLE}),(201,saved),(200,saved)]) as api:
            self.assertEqual(a.create(mgr,payload),{"uid":rule["uid"],"paused":True})
        self.assertEqual(api.call_args_list[2].kwargs["body"],rule)
        self.assertEqual(api.call_args_list[2].kwargs["extra_headers"],{"X-Disable-Provenance":"true"})
