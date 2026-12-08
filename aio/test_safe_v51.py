import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from aio.app import Manager
from aio.jobs import Jobs
from aio.adaptive import atomic_json
from aio.docker_api import DockerClient, DockerApiError
from aio import test_app
from aio import test_control_v5


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        socket=self.root/'socket'; socket.touch()
        self.m=Manager(self.root/'data',test_app.ManagerTests.FakeDocker(str(socket)))
        self.m.config={**self.m.config,'host_data_dir':str(self.root/'host'),'configured':True,'influx_admin_token':'SECRET_TEST_TOKEN'}
        atomic_json(self.m.config_path,self.m.config)
        self.db=self.root/'host/grafana/grafana.db'
        self.db.parent.mkdir(parents=True)
        self.conn=sqlite3.connect(self.db)
        self.addCleanup(self.conn.close)
        self.conn.execute('PRAGMA journal_mode=WAL')
        self.conn.execute('CREATE TABLE test (value TEXT)')
        self.conn.execute("INSERT INTO test VALUES ('committed WAL data')")
        self.conn.commit()
        self.stage=lambda _:None

    def test_wal_consistent_and_private(self):
        result=self.m.backups.create(self.stage)
        directory=self.m.backups.root/result['backup_id']
        with sqlite3.connect(directory/'grafana/grafana.db') as c:
            self.assertEqual(c.execute('SELECT value FROM test').fetchone()[0],'committed WAL data')
        self.assertEqual(directory.stat().st_mode & 0o777,0o700)
        self.assertEqual((directory/'manager/config.json').stat().st_mode & 0o777,0o600)
        self.assertNotIn('SECRET_TEST_TOKEN',json.dumps(self.m.backups.list()))
        self.assertTrue(self.m.backups.verify(result['backup_id'],self.stage)['grafana_sqlite'])

    def test_corruption_rejected(self):
        result=self.m.backups.create(self.stage)
        (self.m.backups.root/result['backup_id']/'manager/config.json').write_text('{}')
        with self.assertRaises(ValueError): self.m.backups.verify(result['backup_id'],self.stage)

    def test_extra_file_rejected(self):
        r=self.m.backups.create(self.stage)
        (self.m.backups.root/r['backup_id']/'unexpected').touch()
        with self.assertRaises(ValueError): self.m.backups.verify(r['backup_id'],self.stage)

    def test_invalid_id_and_symlink(self):
        with self.assertRaises(ValueError): self.m.backups.verify('../config.json',self.stage)
        link=self.m.backups.root/('a'*24); link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError): self.m.backups.verify('a'*24,self.stage)

    def test_restore_modes_preserves_inventory_and_creates_rollback(self):
        a=self.m.adaptive
        a.state.update(enabled=False,modes={'ups':'off'},seen=['cpu/usage_idle'])
        atomic_json(a.path,a.state)
        r=self.m.backups.create(self.stage)
        a.state.update(modes={'ups':'on'},seen=['cpu/usage_idle','loki/filterlog'])
        atomic_json(a.path,a.state)
        out=self.m.backups.restore_modules(r['backup_id'],self.stage)
        self.assertEqual(a.state['modes'],{'ups':'off'})
        self.assertIn('loki/filterlog',a.state['seen'])
        old=json.loads((self.m.backups.root/out['rollback_backup_id']/'manager/adaptive-v4.json').read_text())
        self.assertEqual(old['modes'],{'ups':'on'})

    def test_failed_sqlite_snapshot_not_published(self):
        with patch('aio.safe_backup.sqlite_snapshot',side_effect=sqlite3.DatabaseError):
            with self.assertRaises(sqlite3.DatabaseError): self.m.backups.create(self.stage)
        self.assertEqual(self.m.backups.list(),[])
        self.assertEqual(list(self.m.backups.root.iterdir()),[])

    def test_missing_database_with_grafana_fails(self):
        self.conn.close(); self.db.unlink()
        with self.assertRaises(ValueError): self.m.backups.create(self.stage)
        self.assertEqual(self.m.backups.list(),[])

    def test_config_only_without_grafana(self):
        self.conn.close(); self.db.unlink()
        with patch.object(self.m.docker,'containers',return_value=[]):
            r=self.m.backups.create(self.stage)
        self.assertFalse(r['grafana_sqlite'])


class JobTests(unittest.TestCase):
    def test_restart_marks_running_job_interrupted(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'jobs.json'; atomic_json(path,[{'status':'running','id':'a'}])
            self.assertEqual(Jobs(path).snapshot()[0]['status'],'interrupted')

    def test_failed_job_redacts_exception_and_unlocks(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'jobs.json'; jobs=Jobs(path); lock=threading.Lock(); lock.acquire()
            def fail(stage): raise RuntimeError('secret token')
            jobs.start_locked('backup',fail,lock)
            self.assertTrue(lock.acquire(timeout=3)); lock.release()
            self.assertEqual(jobs.snapshot()[0]['status'],'failed')
            self.assertNotIn('secret token',path.read_text())

    def test_docker_pull_stream_error(self):
        docker=DockerClient()
        with patch.object(docker,'_transact',return_value=({},b'{"status":"Pulling"}\n{"error":"denied"}\n')):
            with self.assertRaises(DockerApiError): docker.pull('test:tag')


class ApiTests(test_control_v5.ControlTests):
    # Reuse the existing HTTP fixture, not its inherited test cases in discovery below.
    def test_job_api_auth_confirmation_and_completion(self):
        h={'X-Bocki-Action':'1'}
        self.assertEqual(self.call('/api/jobs',auth=False)[0],401)
        self.assertEqual(self.call('/api/jobs',{'kind':'stage-image','service':'grafana'})[0],403)
        self.assertEqual(self.call('/api/jobs',{'kind':'stage-image','service':'other'},h)[0],400)
        self.assertEqual(self.call('/api/jobs',{'kind':'restore-modules','backup_id':'../foo'},h)[0],400)
        status,_,body=self.call('/api/jobs',{'kind':'stage-image','service':'grafana'},h)
        self.assertEqual(status,202)
        ident=json.loads(body)['id']
        for _ in range(100):
            jobs=json.loads(self.call('/api/jobs')[2])['jobs']
            if jobs[0]['status'] in ('succeeded','failed'): break
            time.sleep(.02)
        self.assertEqual(jobs[0]['id'],ident); self.assertEqual(jobs[0]['status'],'succeeded')
        self.assertFalse(any(c[0] in ('remove','rename','create','start') for c in self.manager.docker.calls))

    def test_concurrent_job_conflict(self):
        self.manager.operation_lock.acquire()
        try: self.assertEqual(self.call('/api/jobs',{'kind':'backup'},{'X-Bocki-Action':'1'})[0],409)
        finally: self.manager.operation_lock.release()

# Avoid counting inherited fixture tests twice.
for name in dir(test_control_v5.ControlTests):
    if name.startswith('test_'):
        setattr(ApiTests,name,None)
