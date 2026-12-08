import json
from pathlib import Path
import tempfile
import time
import tomllib
import unittest
from unittest.mock import patch
from aio import adaptive, discovery, test_control_v5
from aio.dashboards import host, hardware, v4
from aio.host_dashboards import HostDashboards
from telegraf.collectors import bocki_hardware as collector

CFG={'configured':True,'organization':'home','bucket':'homelab','grafana_admin_password':'secret'}
SCOPE=['home','homelab']
NOW=1796660000


def titles(d): return {p['title'] for p in d['panels']}


def dashboard_for(inv,name): return host.dashboard(SCOPE,next(h for h in inv['hosts'] if h['host']==name))


class HardwareTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        self.inv=discovery.Inventory(self.path/'inventory.json'); self.inv.configure({'enabled':True})
        self.manager=HostDashboards(self.path/'host.json')

    def scan(self,data,now=NOW):
        with patch('aio.discovery.probe',return_value=data): return self.inv.scan(CFG,now)

    def test_isolated_host_queries_and_no_unseen_modules(self):
        inv=self.scan({'unraid-1':{'cpu/usage_idle':NOW,'apcupsd/load_percent':NOW,'nvidia_smi/memory_used':NOW},'raspi-1':{'mem/used_percent':NOW,'prometheus/monitor_status':NOW}})
        a,b=dashboard_for(inv,'unraid-1'),dashboard_for(inv,'raspi-1')
        self.assertIn('USV / UPS',titles(a)); self.assertNotIn('USV / UPS',titles(b)); self.assertIn('VRAM belegt',titles(a))
        self.assertNotIn('CPU · aktuell',titles(b)); self.assertNotIn('GPU-Temperatur',titles(a))
        self.assertIn('Uptime Kuma',titles(b)); self.assertNotEqual(a['uid'],b['uid'])
        for name,d in [('unraid-1',a),('raspi-1',b)]:
            for p in d['panels']:
                for t in p.get('targets',[]):
                    self.assertIn('r.host == "'+name+'"',t['query']); self.assertIn('from(bucket: "homelab")',t['query']); self.assertNotIn('${host',t['query'])
        self.assertIn('1048576.0',next(p for p in a['panels'] if p['title']=='VRAM belegt')['targets'][0]['query'])

    def test_all_modules_layout_and_stable_ids(self):
        data={f:NOW for f in discovery.FIELDS}
        d=dashboard_for(self.scan({'host':data}),'host')
        ids={p['id'] for p in d['panels']}; self.assertEqual(len(ids),len(d['panels']))
        for i,p in enumerate(d['panels']):
            a=p['gridPos']; self.assertLessEqual(a['x']+a['w'],24)
            for q in d['panels'][i+1:]:
                b=q['gridPos']; self.assertFalse(a['x']<b['x']+b['w'] and b['x']<a['x']+a['w'] and a['y']<b['y']+b['h'] and b['y']<a['y']+a['h'])
        self.assertNotIn('Wirkleistung',titles(v4.dashboard(seen={'apcupsd/load_percent'})))
        self.assertIn('USV · Wirkleistung',titles(d)); self.assertNotIn('NUT · Wirkleistung',titles(d))
        self.assertIn('ZFS · ARC & Pools',titles(d)); self.assertIn('Unraid · Array',titles(d))

    def test_stale_ups_is_preserved_and_recovers(self):
        first=self.scan({'host':{'cpu/usage_idle':NOW,'apcupsd/load_percent':NOW}})
        old=dashboard_for(first,'host')
        new=dashboard_for(self.scan({'host':{'cpu/usage_idle':NOW+1000}},NOW+1000),'host')
        self.assertIn('USV / UPS',titles(new)); self.assertIn('Modulstatus',titles(new)); self.assertEqual(old['uid'],new['uid'])
        old_id=next(p['id'] for p in old['panels'] if p['title']=='APC · USV-Last')
        self.assertEqual(old_id,next(p['id'] for p in new['panels'] if p['title']=='APC · USV-Last'))
        recovery=dashboard_for(self.scan({'host':{'apcupsd/load_percent':NOW+1001}},NOW+1001),'host')
        self.assertNotIn('Modulstatus',titles(recovery))

    def test_registry_opt_in_no_redundant_publish_pause_restart(self):
        inv=self.scan({'host':{'mem/used_percent':NOW}})
        with patch('aio.host_dashboards.publish') as pub:
            self.manager.sync(CFG,inv); pub.assert_not_called()
            ident=self.manager.configure(CFG,inv,'host',True)
            self.manager.sync(CFG,inv); self.manager.sync(CFG,inv); self.assertEqual(pub.call_count,1)
            self.manager=HostDashboards(self.manager.path)
            self.assertTrue(self.manager.snapshot(CFG)['entries']['host']['published'])
            self.manager.configure(CFG,inv,'host',False); self.manager.sync(CFG,inv,force=True); self.assertEqual(pub.call_count,1)
            self.assertEqual(self.manager.snapshot(dict(CFG,bucket='other'))['entries'],{})
            self.assertEqual(pub.call_args.kwargs['identity_tag'],ident)

    def test_source_error_and_publish_failure(self):
        inv=self.scan({'host':{'apcupsd/load_percent':NOW}})
        self.manager.configure(CFG,inv,'host',True)
        with patch('aio.host_dashboards.publish',side_effect=OSError('secret')):
            self.manager.sync(CFG,inv)
        self.assertNotIn('secret',self.manager.path.read_text()); self.assertFalse(self.manager.snapshot(CFG)['entries']['host']['published'])
        with patch('aio.discovery.probe',side_effect=OSError('bad')):
            inv=self.inv.scan(CFG,NOW+1)
        with patch('aio.host_dashboards.publish') as pub:
            self.manager.sync(CFG,inv)
            self.assertIn('USV / UPS',titles(pub.call_args.args[1])); self.assertIn('Hoststatus',titles(pub.call_args.args[1]))

    def test_invalid_registry_and_reject_injection(self):
        inv=self.scan({'host':{'mem/used_percent':NOW},'${bad}':{'mem/used_percent':NOW}})
        for name in ('${bad}','missing'):
            with self.assertRaises(ValueError): self.manager.configure(CFG,inv,name,True)
        with self.assertRaises(ValueError): host.dashboard(['home','${bad}'],inv['hosts'][0])
        self.manager.path.write_text('{broken'); self.manager=HostDashboards(self.manager.path)
        self.assertTrue(self.manager.invalid)
        with self.assertRaises(ValueError): self.manager.configure(CFG,inv,'host',True)
        self.assertEqual(self.manager.path.read_text(),'{broken')

    def test_publisher_does_not_overwrite_unmanaged_or_provisioned(self):
        data=dashboard_for(self.scan({'host':{'cpu/usage_idle':NOW}}),'host')
        ident=data['uid']
        for existing in ({'dashboard':{'tags':[host.MANAGED]},'meta':{}},{'dashboard':{'tags':[host.MANAGED,ident]},'meta':{'provisioned':True}}):
            with patch('aio.adaptive.request',return_value=(200,json.dumps(existing).encode())) as req:
                with self.assertRaises(ValueError): adaptive.publish(CFG,data,uid=ident,managed_tag=host.MANAGED,identity_tag=ident)
                self.assertEqual(req.call_count,1)
        with patch('aio.adaptive.request',side_effect=[(404,b''),(200,json.dumps({'status':'success','uid':ident}).encode())]) as req:
            adaptive.publish(CFG,data,uid=ident,managed_tag=host.MANAGED,identity_tag=ident)
            self.assertFalse(json.loads(req.call_args.kwargs['body'])['overwrite'])

    def test_native_agent_templates(self):
        for profile in ('nvidia','zfs'):
            t=tomllib.loads(discovery.agent_template({'host':'linux','profile':profile}))
            self.assertIn('nvidia_smi' if profile=='nvidia' else 'zfs',t['inputs'])
            self.assertEqual(t['outputs']['influxdb_v2'][0]['token'],'${INFLUX_WRITE_TOKEN}')

    def test_unraid_allowlisted_fields(self):
        text='mdState="STARTED"\nmdResyncPos="50"\nmdResyncSize="100"\nmdResync=100\nsbSyncErrs=2\npassword="secret"'
        self.assertEqual(collector.parse_unraid(text),['bocki_unraid array_started=1i,parity_errors=2i,parity_progress_percent=50.0000'])
        self.assertEqual(collector.parse_unraid('mdState="STOPPED"\nmdResync=0\nmdResyncPos=0\nmdResyncSize=100'),['bocki_unraid array_started=0i'])
        self.assertEqual(collector.parse_unraid('mdState=UNKNOWN\nmdResync=1\nmdResyncPos=101\nmdResyncSize=100'),[])

    def test_zpool_and_fans(self):
        self.assertEqual(collector.parse_zpool('pool\t1000\t500\tDEGRADED\ninvalid\t0\t1\tONLINE\n'),['bocki_zpool,pool=pool used_percent=50.0000,health_code=0i'])
        root=self.path/'hwmon'; chip=root/'hwmon0'; chip.mkdir(parents=True)
        (chip/'name').write_text('nct6775'); (chip/'fan1_input').write_text('1250'); (chip/'fan2_input').write_text('bad')
        result=collector.fans(root); self.assertEqual(len(result),1); self.assertTrue(result[0].endswith(' rpm=1250i'))


class HostApiTests(test_control_v5.ControlTests):
    def test_host_publish_job_and_pause(self):
        self.manager.config.update(CFG)
        self.manager.inventory.configure({'enabled':True})
        with patch('aio.discovery.probe',return_value={'raspi-1':{'cpu/usage_idle':int(time.time())}}): self.manager.inventory.scan(CFG)
        headers={'X-Bocki-Action':'1'}
        self.assertEqual(self.call('/api/inventory/host-dashboard',{'host':'raspi-1','enabled':False},auth=False)[0],401)
        self.assertEqual(self.call('/api/jobs',{'kind':'host-dashboard','host':'raspi-1'})[0],403)
        with patch('aio.host_dashboards.publish'):
            self.assertEqual(self.call('/api/jobs',{'kind':'host-dashboard','host':'raspi-1'},headers)[0],202)
            for _ in range(100):
                if not self.manager.operation_lock.locked(): break
                time.sleep(.02)
        self.assertEqual(self.manager.jobs.snapshot()[0]['status'],'succeeded')
        self.assertTrue(json.loads(self.call('/api/inventory')[2])['host_dashboards']['entries']['raspi-1']['published'])
        self.assertEqual(self.call('/api/inventory/host-dashboard',{'host':'raspi-1','enabled':False},headers)[0],200)
        self.assertFalse(self.manager.host_dashboards.snapshot(CFG)['entries']['raspi-1']['enabled'])

for name in dir(test_control_v5.ControlTests):
    if name.startswith('test_'): setattr(HostApiTests,name,None)
