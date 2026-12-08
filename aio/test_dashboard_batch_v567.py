import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from . import dashboard_catalog as c
from .jobs import Jobs

ITEMS=[{"uid":"bocki-all-in-one","version":3},{"uid":"bocki-all-in-one-v2","version":4}]

class BatchTests(unittest.TestCase):
    def test_validate_rejects_protected_duplicate_and_stale_format(self):
        for items in ([],ITEMS*2,[{"uid":"bocki-adaptive-v4","version":1}],
                      [{"uid":"bocki-unraid","version":True}], [{"uid":[],"version":1}]):
            with self.assertRaises(ValueError):c.validate_batch(items)
        c.validate_batch([{"uid":"bocki-unraid","version":1}])

    def test_all_preflight_before_any_archive(self):
        with patch.object(c,"_archive_candidate",side_effect=[{},ValueError("stale")]),patch.object(c,"archive") as move:
            with self.assertRaises(ValueError):c.archive_batch({},Path("."),ITEMS,lambda _:None)
            move.assert_not_called()

    def test_partial_result_and_stop(self):
        items=ITEMS+[{"uid":"bocki-unraid","version":1}]
        with patch.object(c,"_archive_candidate"),patch.object(c,"archive",side_effect=[{"uid":ITEMS[0]["uid"],"backup":"first","status":"archived"},OSError("private secret")]) as move:
            r=c.archive_batch({},Path("."),items,lambda _:None)
        self.assertEqual(r["archive_outcome"],"unconfirmed")
        self.assertEqual(r["unconfirmed_uid"],ITEMS[1]["uid"])
        self.assertEqual(r["remaining"],["bocki-unraid"])
        self.assertEqual(move.call_count,2)
        self.assertNotIn("private secret",str(r))

    def test_batch_complete(self):
        with patch.object(c,"_archive_candidate"),patch.object(c,"archive",side_effect=[{"uid":x["uid"],"status":"archived"} for x in ITEMS]):
            r=c.archive_batch({},Path("."),ITEMS,lambda _:None)
        self.assertEqual(r["archive_outcome"],"complete")
        self.assertEqual(len(r["archived"]),2)

    def test_partial_job_marked_failed_and_persisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"jobs.json"
            jobs=Jobs(path)
            lock=threading.Lock();lock.acquire()
            result={"archive_outcome":"unconfirmed","archived":[],"remaining":[],"requested":1,"unconfirmed_uid":"bocki-unraid"}
            jobs.start_locked("dashboard-archive-batch",lambda _:result,lock)
            self.assertTrue(lock.acquire(timeout=5))
            lock.release()
            saved=Jobs(path).snapshot()[0]
            self.assertEqual(saved["status"],"failed")
            self.assertEqual(saved["result"],result)

    def test_unraid_uid_still_requires_bocki_tag(self):
        self.assertTrue(c._legacy({"dashboard":{"tags":["bocki"]}},"bocki-unraid"))
        self.assertFalse(c._legacy({"dashboard":{"tags":["custom"]}},"bocki-unraid"))
