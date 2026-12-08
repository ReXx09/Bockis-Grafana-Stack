import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from . import dashboard_detach as d

class DetachTests(unittest.TestCase):
    def test_write_preserves_inode_and_rejects_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"provider.yml"
            p.write_text(d.STOCK)
            inode=p.stat().st_ino
            d._write_provider(p,d.STOCK,d.RETIRED)
            self.assertEqual(p.stat().st_ino,inode)
            self.assertEqual(p.read_text(),d.RETIRED)
            with self.assertRaises(ValueError):d._write_provider(p,d.STOCK,d.RETIRED)
    def test_stock_variants(self):
        self.assertIn(d.STOCK,d.ALLOWED)
        self.assertIn(d.GROUPED,d.ALLOWED)
        self.assertNotIn(d.RETIRED,d.ALLOWED)
        self.assertIn("disableDeletion: true",d.RETIRED)
        self.assertIn(d.EMPTY,d.RETIRED)
    def test_stale_preview_and_missing_backup(self):
        mgr=Mock()
        with patch.object(d,"plan",return_value={"fingerprint":"a"*64}),patch.object(d,"_write_provider") as write:
            with self.assertRaises(ValueError):d.detach(mgr,"b"*64,lambda _:None)
            mgr.backups.create.assert_not_called()
            mgr.backups.create.return_value={"grafana_sqlite":False}
            with self.assertRaises(ValueError):d.detach(mgr,"a"*64,lambda _:None)
            write.assert_not_called()
    def test_detach_keeps_models_and_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr=Mock();mgr.data_dir=Path(tmp);mgr.config={}
            provider=Path(tmp)/"provider.yml";provider.write_text(d.STOCK)
            retired=Path(tmp)/"retired"
            obj={"dashboard":{"uid":"legacy","panels":[{"id":7}]},"meta":{"provisioned":True}}
            p=dict(fingerprint="a"*64,provider=provider,old=d.STOCK,retired=retired,targets=["legacy"],snapshots={"legacy":obj})
            mgr.backups.create.return_value={"grafana_sqlite":True,"backup_id":"test"}
            mgr.docker.exec_run.return_value=d.RETIRED
            with patch.object(d,"plan",return_value=p),patch.object(d,"_ls",return_value=set()),patch.object(d,"_api") as api,patch.object(d,"_get",return_value={**obj,"meta":{"provisioned":False}}):
                result=d.detach(mgr,"a"*64,lambda _:None)
            self.assertEqual(result["detached"],1)
            self.assertEqual(provider.read_text(),d.RETIRED)
            self.assertIn('"verified"',(Path(tmp)/"dashboard-detach/test.json").read_text())
            api.assert_called_once_with({},"/admin/provisioning/dashboards/reload",method="POST")
            mgr.backups.verify.assert_called_once()
