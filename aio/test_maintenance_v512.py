import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from aio.app import Manager
from aio.adaptive import atomic_json
from aio.backup_schedule import BackupSchedule
from aio.update_worker import prepare, reports, run_worker
from aio.docker_api import DockerApiError, DockerClient
from aio import test_app, test_control_v5


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.socket = self.root/'socket'; self.socket.touch()
        self.docker = test_app.ManagerTests.FakeDocker(str(self.socket))
        self.m = Manager(self.root/'data', self.docker)
        self.m.config = {**self.m.config,'configured':True,'host_data_dir':str(self.root/'host')}
        atomic_json(self.m.config_path, self.m.config)
        self.t = 1_800_000_000
        self.s = BackupSchedule(self.m,clock=lambda:self.t)
        self.m.backup_schedule = self.s
        self.settings = {'enabled':True,'interval_hours':24,'keep':2}
        self.stage = lambda _:None
        self.docker.containers = lambda: []

    def backup(self, origin='manual'):
        return self.m.backups.create(self.stage,origin=origin)['backup_id']

    def wait(self):
        self.assertTrue(self.m.operation_lock.acquire(timeout=3))
        self.m.operation_lock.release()

    def test_schedule_opt_in_and_persistence(self):
        self.assertFalse(self.s.tick())
        self.s.configure(self.settings)
        due = self.s.state['next_due']
        self.t += 60
        self.s.configure(self.settings)
        self.assertEqual(self.s.state['next_due'],due)
        restarted = BackupSchedule(self.m,clock=lambda:self.t)
        self.assertEqual(restarted.state,self.s.state)
        self.assertFalse(restarted.tick())

    def test_schedule_missed_interval_runs_once(self):
        self.s.configure(self.settings); self.t += 4*86400
        self.assertTrue(self.s.tick()); self.wait()
        self.assertEqual(self.m.jobs.snapshot()[0]['status'],'succeeded')
        self.assertEqual(self.m.jobs.snapshot()[0]['kind'],'scheduled-backup')
        self.assertEqual(self.s.state['last_success'],self.t)
        self.assertEqual(self.s.state['next_due'],self.t+86400)
        self.assertFalse(self.s.tick())
        self.assertEqual(len(self.m.backups.list()),1)

    def test_busy_schedule_defers_without_losing_due(self):
        self.s.configure(self.settings); self.t += 86400
        self.m.operation_lock.acquire()
        try: self.assertFalse(self.s.tick())
        finally: self.m.operation_lock.release()
        self.assertTrue(self.s.tick()); self.wait()

    def test_failed_schedule_retries_without_pruning(self):
        before=self.backup('scheduled'); self.s.configure(self.settings); self.t+=86400
        with patch.object(self.m.backups,'create',side_effect=OSError('secret')):
            self.assertTrue(self.s.tick()); self.wait()
        self.assertEqual(self.s.state['next_due'],self.t+900)
        self.assertEqual(self.s.state['last_error'],'OSError')
        self.assertEqual(self.m.jobs.snapshot()[0]['status'],'failed')
        self.assertTrue((self.m.backups.root/before).exists())
        self.assertNotIn('secret',self.s.path.read_text())

    def test_invalid_schedule_is_fail_closed(self):
        self.s.path.write_text('{broken')
        restarted=BackupSchedule(self.m,clock=lambda:self.t)
        self.assertTrue(restarted.snapshot()['invalid'])
        self.assertFalse(restarted.tick())
        restarted.configure(self.settings)
        self.assertFalse(restarted.snapshot()['invalid'])

    def test_strict_settings(self):
        for bad in ({**self.settings,'keep':0},{**self.settings,'interval_hours':True},
                    {**self.settings,'enabled':'yes'},{**self.settings,'keep':91}):
            with self.assertRaises(ValueError): self.s.configure(bad)
        self.m.config['configured']=False
        with self.assertRaises(ValueError): self.s.configure(self.settings)

    def test_retention_preserves_manual_restore_and_damaged(self):
        manual=self.backup(); restore=self.backup('restore'); damaged=self.backup('scheduled')
        (self.m.backups.root/damaged/'manager/config.json').write_text('{}')
        a=self.backup('scheduled'); b=self.backup('scheduled'); c=self.backup('scheduled')
        result=self.m.backups.prune_scheduled(1,c)
        self.assertEqual(result,{'pruned':2,'retention_skipped':1})
        remaining={x['id'] for x in self.m.backups.list()}
        self.assertEqual(remaining,{manual,restore,damaged,c})

    def test_bad_new_backup_cannot_trigger_retention(self):
        old=self.backup('scheduled'); new=self.backup('scheduled')
        (self.m.backups.root/new/'manager/config.json').write_text('{}')
        with self.assertRaises(ValueError): self.m.backups.prune_scheduled(1,new)
        self.assertTrue((self.m.backups.root/old).exists())

    def test_old_legacy_manifest_not_deleted(self):
        old=self.backup(); p=self.m.backups.root/old/'manifest.json'
        data=json.loads(p.read_text()); del data['origin']; atomic_json(p,data)
        new=self.backup('scheduled'); self.m.backups.prune_scheduled(1,new)
        self.assertTrue((self.m.backups.root/old).exists())

    def test_preflight_has_no_container_mutations(self):
        r=prepare(self.docker,'grafana',self.m.update_reports)
        self.assertTrue(r['previous_image_available']); self.assertTrue(r['update_available'])
        self.assertFalse(r['replacement_allowed']); self.assertEqual(r['previous_image_id'],'sha256:old')
        self.assertEqual(reports(self.m.update_reports)[0]['candidate_image_id'],'sha256:new')
        self.assertFalse(any(c[0] in ('remove','rename','create','start') for c in self.docker.calls))

    def test_preflight_detects_changed_container(self):
        with patch.object(self.docker,'inspect',side_effect=[{'Id':'a','Image':'sha256:old'},{'Id':'b','Image':'sha256:old'}]):
            with self.assertRaises(DockerApiError): prepare(self.docker,'grafana',self.m.update_reports)
        self.assertEqual(reports(self.m.update_reports)[0]['status'],'failed')

    def test_preflight_invalidates_previous_report(self):
        prepare(self.docker,'grafana',self.m.update_reports)
        with patch.object(self.docker,'pull',side_effect=DockerApiError('private token')):
            with self.assertRaises(DockerApiError): prepare(self.docker,'grafana',self.m.update_reports)
        r=reports(self.m.update_reports)[0]
        self.assertEqual(r['status'],'failed'); self.assertNotIn('candidate_image_id',r)
        self.assertNotIn('private token',json.dumps(r))

    def test_worker_subprocess_failure(self):
        import subprocess
        with patch('aio.update_worker.subprocess.run',side_effect=subprocess.TimeoutExpired('worker',1)):
            with self.assertRaises(DockerApiError): run_worker(DockerClient(), 'grafana',self.m.update_reports)


class ApiTests(test_control_v5.ControlTests):
    def test_schedule_auth_csrf_and_validation(self):
        self.assertEqual(self.call('/api/backup-schedule',auth=False)[0],401)
        payload={'enabled':False,'interval_hours':24,'keep':7}
        self.assertEqual(self.call('/api/backup-schedule',payload)[0],403)
        h={'X-Bocki-Action':'1'}
        self.assertEqual(self.call('/api/backup-schedule',{**payload,'keep':0},h)[0],400)
        self.assertEqual(self.call('/api/backup-schedule',payload,h)[0],200)
        self.assertFalse(json.loads(self.call('/api/backup-schedule')[2])['enabled'])
        self.assertEqual(self.call('/api/update-preflight',auth=False)[0],401)
        self.assertEqual(json.loads(self.call('/api/update-preflight')[2]),{'reports':[]})

for name in dir(test_control_v5.ControlTests):
    if name.startswith('test_'): setattr(ApiTests,name,None)
