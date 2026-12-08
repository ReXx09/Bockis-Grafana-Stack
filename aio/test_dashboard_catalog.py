import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from . import dashboard_catalog as c

UID = "bocki-all-in-one"
def dashboard(provisioned=False, version=3, folder=""):
    return {"dashboard":{"uid":UID,"id":1,"version":version,"title":"Bocki Gesamtuebersicht","tags":["bocki"],"panels":[{"id":42}]},"meta":{"provisioned":provisioned,"canSave":True,"folderUid":folder}}

class CatalogTests(unittest.TestCase):
    def test_inventory(self):
        with patch.object(c,"_api", side_effect=[(200,[{"uid":UID,"title":"Alt"},{"uid":"my-own","title":"Bocki Gesamtuebersicht"},{"uid":"bocki-adaptive-v4","title":"Übersicht"}]),(200,dashboard(True))]):
            rows={x["uid"]:x for x in c.catalog({})["dashboards"]}
        self.assertFalse(rows[UID]["can_archive"])
        self.assertEqual(rows[UID]["category"],"Altbestand – dateibasiert")
        self.assertFalse(rows["my-own"]["can_archive"])
        self.assertEqual(rows["bocki-adaptive-v4"]["category"],"Hauptübersicht")

    def test_archive_preserves_dashboard_and_creates_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            original=dashboard()
            with patch.object(c,"_api", side_effect=[(200,original),(200,{"uid":c.ARCHIVE_UID,"title":c.ARCHIVE_TITLE}),(200,{"status":"success","uid":UID}),(200,dashboard(folder=c.ARCHIVE_UID))]) as api:
                result=c.archive({},root,{"uid":UID,"version":3,"confirm":True})
            self.assertTrue((root/"dashboard-archive"/result["backup"]).is_file())
            body=api.call_args_list[2].kwargs["body"]
            self.assertFalse(body["overwrite"])
            self.assertEqual(body["dashboard"]["uid"],UID)
            self.assertEqual(body["dashboard"]["panels"],original["dashboard"]["panels"])
            self.assertEqual(body["dashboard"]["version"],3)
            self.assertEqual(body["folderUid"],c.ARCHIVE_UID)

    def test_protected_and_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            for obj in (dashboard(True),dashboard(version=4),dashboard(folder=c.ARCHIVE_UID)):
                with patch.object(c,"_api",return_value=(200,obj)) as api:
                    with self.assertRaises(ValueError):
                        c.archive({},Path(tmp),{"uid":UID,"version":3,"confirm":True})
                    self.assertEqual(api.call_count,1)
            with patch.object(c,"_api") as api:
                with self.assertRaises(ValueError):
                    c.archive({},Path(tmp),{"uid":"my-own","version":3,"confirm":True})
                api.assert_not_called()

    def test_folder_collision_no_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(c,"_api", side_effect=[(200,dashboard()),(200,{"uid":c.ARCHIVE_UID,"title":"Other"})]) as api:
                with self.assertRaises(ValueError):
                    c.archive({},Path(tmp),{"uid":UID,"version":3,"confirm":True})
                self.assertEqual(api.call_count,2)
            self.assertEqual(len(list((Path(tmp)/"dashboard-archive").glob("*.json"))),1)
