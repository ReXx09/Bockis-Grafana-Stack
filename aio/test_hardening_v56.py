import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from aio import test_control_v5
from aio.security_center import Audit, inspect_service, private_file, report, token_for
from aio.orchestrator import grafana_datasource, telegraf_config, StackOrchestrator

class SecurityTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.root=Path(tmp.name)
    def test_audit_persists_only_allowlisted_routes(self):
        path=self.root/'audit.json'; a=Audit(path)
        a.record('/api/setup',200); a.record('/api/SECRET',400)
        self.assertEqual(len(Audit(path).snapshot()['events']),1)
        self.assertNotIn('SECRET',path.read_text()); self.assertEqual(path.stat().st_mode & 0o777,0o600)
    def test_audit_corruption_not_overwritten(self):
        path=self.root/'audit.json'; path.write_text('broken')
        a=Audit(path); a.record('/api/setup',200)
        self.assertFalse(a.snapshot()['available']); self.assertEqual(path.read_text(),'broken')
    def test_audit_retention(self):
        path=self.root/'audit.json'; a=Audit(path)
        for _ in range(501): a.record('/api/setup',200)
        self.assertEqual(len(Audit(path).snapshot()['events']),500)
    def test_private_file_rejects_symlink(self):
        f=self.root/'file'; f.write_text('x'); f.chmod(0o644)
        private_file(f); self.assertEqual(f.stat().st_mode & 0o777,0o600)
        link=self.root/'link'; link.symlink_to(f)
        with self.assertRaises(ValueError): private_file(link)
    def test_separate_token_config(self):
        c={'influx_admin_token':'admin','bucket':'bucket','organization':'org'}
        with patch.dict(os.environ,{'AIO_GRAFANA_INFLUX_READ_TOKEN':'read','AIO_TELEGRAF_INFLUX_WRITE_TOKEN':'write'},clear=True):
            self.assertEqual(json.loads(grafana_datasource(c))['datasources'][0]['secureJsonData']['token'],'read')
            self.assertIn('token = "write"',telegraf_config(c)); self.assertNotIn('admin',telegraf_config(c))
            self.assertEqual(token_for(c,'manager'),'admin')
            spec=StackOrchestrator(self.root,self.root,None).container_spec('telegraf',c)
            self.assertIn('INFLUX_TOKEN=write',spec['Env'])
    def test_inspect_redacts_and_detects_exposure(self):
        class Docker:
            def inspect(self,name):
                return {'HostConfig':{'PortBindings':{'3100/tcp':[{'HostIp':'0.0.0.0','HostPort':'3100'}], '12345/tcp':[{'HostIp':'::1'}]},'Binds':['/var/run/docker.sock:/var/run/docker.sock:ro'],'Privileged':True,'NetworkMode':'host'},'Config':{'Env':['SECRET=abc']}}
        result=inspect_service(Docker(),'loki')
        self.assertEqual([p['scope'] for p in result['ports']],['external','loopback']); self.assertTrue(result['socket']); self.assertTrue(result['privileged']); self.assertTrue(result['host_network']); self.assertNotIn('SECRET',json.dumps(result))
    def test_missing_inspect_is_unknown(self):
        self.assertEqual(inspect_service(None,'loki')['status'],'unknown')
    def test_internal_log_ports_opt_in(self):
        o=StackOrchestrator(self.root,self.root,None)
        with patch.dict(os.environ,{"AIO_INTERNAL_LOG_PORTS":"1"}):
            self.assertEqual(o.container_spec("loki",{})["HostConfig"]["PortBindings"],{})
            self.assertEqual(set(o.container_spec("alloy",{})["HostConfig"]["PortBindings"]),{"5514/udp"})
        with patch.dict(os.environ,{"AIO_INTERNAL_LOG_PORTS":"0"}):
            self.assertIn("3100/tcp",o.container_spec("loki",{})["HostConfig"]["PortBindings"])
    def test_generated_secrets_private(self):
        c={'influx_admin_token':'admin','bucket':'bucket','organization':'org'}
        o=StackOrchestrator(self.root/'data',self.root/'host',None); o.provision_files(c)
        for base in (o.generated_dir,o.host_generated_dir):
            for name in ('telegraf.conf','grafana-datasource.yml'):
                self.assertEqual((base/name).stat().st_mode & 0o777,0o600)

class SecurityApiTests(test_control_v5.ControlTests):
    # Inherit the fixture, but do not rerun its test methods in this suite.
    def test_security_and_audit(self):
        self.manager.config['influx_admin_token']='DO_NOT_RETURN'
        self.assertEqual(self.call('/api/security-center',auth=False)[0],401)
        self.assertEqual(self.call('/api/audit',auth=False)[0],401)
        status,_,raw=self.call('/api/security-center'); self.assertEqual(status,200); self.assertNotIn(b'DO_NOT_RETURN',raw)
        self.assertEqual(self.call('/api/setup',{'secret':'DO_NOT_RETURN'},{'X-Bocki-Action':'1'})[0],400)
        self.assertEqual(self.call('/api/install',{})[0],403)
        status,_,raw=self.call('/api/audit'); self.assertEqual(status,200); self.assertNotIn(b'DO_NOT_RETURN',raw)
        self.assertEqual([r['status'] for r in json.loads(raw)['events']],[403,400])
    def test_malformed_origin(self):
        self.assertEqual(self.call('/api/install',{}, {'X-Bocki-Action':'1','Origin':'http://['})[0],403)
# Use existing HTTP fixture without collecting inherited test methods twice.
for _name in dir(test_control_v5.ControlTests):
    if _name.startswith('test_'): setattr(SecurityApiTests,_name,None)
