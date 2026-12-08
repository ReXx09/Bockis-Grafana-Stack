import unittest
from unittest.mock import Mock, patch
from .dashboards import v4, health_strip
from . import dashboard_migration as migration

class HealthStripTests(unittest.TestCase):
    def test_only_seen_enabled_metrics(self):
        fields={"smart_device/health_ok","disk/used_percent","apcupsd/battery_charge_percent"}
        panels=health_strip.summaries({},fields)
        self.assertEqual(len(panels),3)
        self.assertEqual(len(health_strip.summaries({"smart":"off"},fields)),2)
        self.assertEqual(health_strip.summaries({},set()),[])
        for p in panels:
            query=p["targets"][0]["query"]
            self.assertIn("last()",query)
            self.assertIn('group(columns: ["host"])',query)
            self.assertIn('${host:regex}',query)
            self.assertNotIn("fill(",query)
    def test_status_distinguishes_freshness_and_health(self):
        d=v4.dashboard(seen={"disk/used_percent"},fresh=[])
        p=next(p for p in d["panels"] if p["title"]=="Datenerfassung · Modulstatus")
        self.assertIn("0/1",p["options"]["content"])
        self.assertIn("Speicher",p["options"]["content"])
        self.assertIn("Keine Aussage",p["options"]["content"])
        self.assertFalse(any("Batterieladung" in p["title"] for p in d["panels"]))

class MigrationTests(unittest.TestCase):
    def test_read_only_and_counts(self):
        docker=Mock()
        docker.inspect.return_value={"Mounts":[
            {"Destination":migration.PROVIDER,"Source":"/data/provider.yml","Type":"bind","RW":False},
            {"Destination":migration.ROOT+"/bocki-unraid-v2.json","Source":"/data/template.json","Type":"bind","RW":False},
            {"Destination":"/etc/secret","Source":"secret"}]}
        rows=[{"category":"Hauptübersicht","can_archive":False},{"category":"Altbestand – dateibasiert","can_archive":False},{"category":"Altbestand – verschiebbar","can_archive":True}]
        with patch.object(migration,"catalog",return_value={"dashboards":rows,"limit_reached":False}):
            r=migration.assess({},docker)
        self.assertTrue(r["preview_only"])
        self.assertTrue(r["provider_found"])
        self.assertEqual(r["counts"]["provisioned_legacy"],1)
        self.assertEqual(r["counts"]["archive_candidates"],1)
        self.assertEqual(len(r["mounts"]),2)
        docker.inspect.assert_called_once_with("bocki-aio-grafana")
        self.assertEqual(len(docker.mock_calls),1)
    def test_unavailable_mounts(self):
        docker=Mock();docker.inspect.return_value={}
        with self.assertRaises(ValueError):migration.assess({},docker)
