import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from . import dashboard_folders as f
from .dashboard_catalog import ARCHIVE_UID
from .adaptive import atomic_json

UID="bocki-all-in-one"
BACKUP=UID+"-"+"a"*16+".json"

def obj(uid=UID,title="Alt",version=2,folder="",tags=None):
    return {"dashboard":{"uid":uid,"id":4,"title":title,"version":version,"tags":tags or ["bocki"],"panels":[{"id":7}]},"meta":{"folderUid":folder,"provisioned":False,"canSave":True}}

class FolderTests(unittest.TestCase):
    def test_role_requires_identity(self):
        uid="bocki-host-example"
        self.assertEqual(f._role(uid,obj(uid=uid,tags=["bocki",f.host.MANAGED,uid])["dashboard"]),"hosts")
        self.assertIsNone(f._role(uid,obj(uid=uid,tags=["bocki",f.host.MANAGED])["dashboard"]))
        self.assertIsNone(f._role(UID,obj()["dashboard"]))

    def test_organize_rejects_nonroot_and_stale(self):
        uid="bocki-host-example"
        with tempfile.TemporaryDirectory() as tmp, patch.object(f,"_get",return_value=obj(uid=uid,folder="custom",tags=["bocki",f.host.MANAGED,uid])),patch.object(f,"_api") as api:
            with self.assertRaises(ValueError):f.organize({},Path(tmp),{"uid":uid,"version":2,"confirm":True})
            api.assert_not_called()

    def test_restore_keeps_current_panels(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);atomic_json(root/"dashboard-archive"/BACKUP,obj())
            current=obj(title="Alt ["+UID+"]",version=3,folder=ARCHIVE_UID)
            current["dashboard"]["panels"].append({"id":8})
            with patch.object(f,"_get",return_value=current),patch.object(f,"_move") as move:
                result=f.restore({},root,{"uid":UID,"version":3,"backup":BACKUP,"confirm":True})
            self.assertTrue((root/"dashboard-folder-history"/result["backup"]).is_file())
            self.assertEqual(move.call_args.args[1]["dashboard"]["panels"],[{"id":7},{"id":8}])
            self.assertEqual(move.call_args.args[2:4],("","Alt"))

    def test_restore_rejects_wrong_backup_and_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);atomic_json(root/"dashboard-archive"/BACKUP,obj())
            current=obj(title="Alt ["+UID+"]",version=3,folder=ARCHIVE_UID)
            with patch.object(f,"_get",return_value=current),patch.object(f,"_api") as api:
                for version,backup in [(2,BACKUP),(3,"../"+BACKUP),(3,"missing.json")]:
                    with self.assertRaises(ValueError):f.restore({},root,{"uid":UID,"version":version,"backup":backup,"confirm":True})
                api.assert_not_called()

    def test_wrong_folder_uid_blocks(self):
        with patch.object(f,"_api",return_value=(200,{"uid":"bocki-hosts","title":"Other"})):
            with self.assertRaises(ValueError):f._ensure_folder({},"hosts")
