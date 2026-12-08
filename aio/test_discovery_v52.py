import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import time
import tomllib
import unittest
from unittest.mock import patch
from aio.discovery import Inventory, agent_template, parse_inventory, probe
from aio import test_control_v5

NOW = 1796660000
CFG = {'configured':True,'organization':'home','bucket':'homelab','influx_admin_token':'SECRET_DO_NOT_RETURN'}


def sample(*rows):
    return (',result,table,host,_measurement,_field,_time\n' + '\n'.join(f',,0,{h},{m},{f},{datetime.fromtimestamp(t, timezone.utc).isoformat()}' for h,m,f,t in rows)+'\n').encode()


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/'inventory.json'
        self.inv = Inventory(self.path)
        self.inv.configure({'enabled':True})

    def scan(self, data, now=NOW, cfg=CFG):
        with patch('aio.discovery.probe', return_value=data):
            return self.inv.scan(cfg,now)

    def test_per_host_and_per_module(self):
        result = self.scan({'bocki-aio':{'cpu/usage_idle':NOW,'apcupsd/load_percent':NOW-10},'raspi-01':{'cpu/usage_idle':NOW}})
        self.assertEqual(result['status'],'ok')
        a,b = result['hosts']
        self.assertEqual([m['key'] for m in a['modules']],['system','ups'])
        self.assertEqual([m['key'] for m in b['modules']],['system'])
        self.assertNotIn('SECRET_DO_NOT_RETURN',json.dumps(result))

    def test_stale_module_and_host_persist_after_restart(self):
        self.scan({'host1':{'cpu/usage_idle':NOW,'apcupsd/load_percent':NOW},'host2':{'cpu/usage_idle':NOW}})
        self.inv=Inventory(self.path)
        result=self.scan({'host1':{'cpu/usage_idle':NOW+1000}},NOW+1000)
        a,b=result['hosts']
        self.assertEqual(a['state'],'recent'); self.assertEqual(a['modules'][1]['state'],'stale')
        self.assertEqual(b['state'],'stale'); self.assertEqual(b['last_seen'],NOW)
        self.assertEqual(self.scan({'host1':{'apcupsd/load_percent':NOW+1001}},NOW+1001)['hosts'][0]['modules'][1]['state'],'recent')

    def test_source_error_and_paused_unknown(self):
        self.scan({'host':{'cpu/usage_idle':NOW}})
        with patch('aio.discovery.probe',side_effect=ValueError('secret token')):
            r=self.inv.scan(CFG,NOW+1)
        self.assertEqual(r['hosts'][0]['state'],'unknown'); self.assertNotIn('secret token',json.dumps(r))
        self.inv.configure({'enabled':False})
        self.assertEqual(self.inv.snapshot(CFG,NOW+2)['status'],'paused')
        self.assertEqual(self.inv.snapshot(CFG,NOW+2)['hosts'][0]['state'],'unknown')

    def test_old_scan_unknown(self):
        self.scan({'host':{'cpu/usage_idle':NOW}})
        self.assertEqual(self.inv.snapshot(CFG,NOW+601)['hosts'][0]['state'],'unknown')

    def test_scope_isolated(self):
        self.scan({'old':{'cpu/usage_idle':NOW}})
        cfg=dict(CFG,bucket='other')
        self.assertTrue(self.inv.snapshot(cfg,NOW)['scope_changed'])
        self.assertEqual(self.inv.snapshot(cfg,NOW)['hosts'],[])
        self.assertEqual(self.scan({'new':{'cpu/usage_idle':NOW}},cfg=cfg)['hosts'][0]['host'],'new')
        self.assertEqual(self.inv.snapshot(CFG,NOW)['hosts'],[])

    def test_corruption_not_overwritten(self):
        self.path.write_text('{broken')
        i=Inventory(self.path)
        self.assertEqual(i.snapshot(CFG,NOW)['status'],'invalid')
        with self.assertRaises(ValueError): i.configure({'enabled':True})
        i.scan(CFG,NOW); self.assertEqual(self.path.read_text(),'{broken')

    def test_no_scan_when_paused(self):
        self.inv.configure({'enabled':False})
        with patch('aio.discovery.probe') as p:
            self.inv.scan(CFG,NOW); p.assert_not_called()

    def test_parse_annotated_and_latest_timestamp(self):
        raw=b'#datatype,string,long,string,string,string,dateTime:RFC3339\n'+sample(('host','cpu','usage_idle',NOW-10),('host','cpu','usage_idle',NOW))
        self.assertEqual(parse_inventory(raw,NOW),{'host':{'cpu/usage_idle':NOW}})
        self.assertEqual(parse_inventory(b'',NOW),{})
        for raw in (b',error,reference\n,bad,ref',b'garbage',sample(('host','cpu','usage_idle',NOW+10000)),sample(('host','bad','field',NOW))):
            with self.assertRaises(ValueError):parse_inventory(raw,NOW)

    def test_probe_request_and_token(self):
        with patch.dict('os.environ',{'AIO_ADAPTIVE_INFLUX_READ_TOKEN':'READ_ONLY'}),patch('aio.discovery.request',return_value=(200,sample(('host','cpu','usage_idle',NOW)))) as req:
            self.assertEqual(probe(CFG,NOW),{'host':{'cpu/usage_idle':NOW}})
            self.assertEqual(req.call_args.kwargs['headers']['Authorization'],'Token READ_ONLY')
            query=req.call_args.kwargs['body'].decode()
            self.assertIn('exists r.host',query); self.assertIn('group(columns: ["host", "_measurement", "_field"])',query)
            self.assertNotIn('SECRET_DO_NOT_RETURN',query)
        with self.assertRaises(ValueError):probe(dict(CFG,bucket='${bad}'),NOW)

    def test_agent_profiles_valid_toml_and_no_admin_secret(self):
        for profile in ('basic','storage','docker'):
            text=agent_template({'host':'raspi-01','profile':profile})
            data=tomllib.loads(text)
            self.assertEqual(data['agent']['hostname'],'raspi-01')
            self.assertEqual(data['outputs']['influxdb_v2'][0]['token'],'${INFLUX_WRITE_TOKEN}')
            self.assertEqual('docker' in data['inputs'],profile=='docker')
            self.assertEqual('disk' in data['inputs'],profile!='basic')
        for payload in ({'host':'bad"\n[[inputs.exec]]','profile':'basic'},{'host':'ok','profile':'invalid'},{'host':'ok','profile':'basic','token':'secret'}):
            with self.assertRaises(ValueError):agent_template(payload)


class ApiTests(test_control_v5.ControlTests):
    def test_inventory_and_template_auth(self):
        h={'X-Bocki-Action':'1'}
        self.assertEqual(self.call('/api/inventory',auth=False)[0],401)
        self.assertEqual(self.call('/api/inventory',{'enabled':True})[0],403)
        self.assertEqual(self.call('/api/inventory',{'enabled':'yes'},h)[0],400)
        self.assertEqual(self.call('/api/inventory',{'enabled':True},h)[0],200)
        self.assertEqual(self.call('/api/inventory/agent-template',{'host':'raspi-01','profile':'basic'},h)[0],200)
        self.assertEqual(self.call('/api/jobs',{'kind':'inventory-scan'},h)[0],400)

    def test_inventory_job_and_backup(self):
        self.manager.config.update(CFG)
        self.manager.inventory.configure({'enabled':True})
        with patch('aio.discovery.probe',return_value={'raspi-01':{'cpu/usage_idle':int(time.time())}}):
            self.assertEqual(self.call('/api/jobs',{'kind':'inventory-scan'},{'X-Bocki-Action':'1'})[0],202)
            for _ in range(100):
                jobs=self.manager.jobs.snapshot()
                if jobs[0]['status'] in ('succeeded','failed') and not self.manager.operation_lock.locked():break
                time.sleep(.02)
        self.assertEqual(jobs[0]['status'],'succeeded')
        self.assertEqual(jobs[0]['result']['hosts'],1)
        self.assertEqual(json.loads(self.call('/api/inventory')[2])['hosts'][0]['host'],'raspi-01')
        # The existing configuration backup includes the newly persisted inventory.
        from aio.adaptive import atomic_json
        self.manager.config['host_data_dir']=str(self.manager.data_dir/'host')
        atomic_json(self.manager.config_path,self.manager.config)
        with patch.object(self.manager.docker,'containers',return_value=[]):
            b=self.manager.backups.create(lambda _:None)
        self.assertTrue((self.manager.backups.root/b['backup_id']/'manager/inventory-v52.json').is_file())

for name in dir(test_control_v5.ControlTests):
    if name.startswith('test_'): setattr(ApiTests,name,None)
