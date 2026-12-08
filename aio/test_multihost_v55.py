import itertools
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from aio import discovery, test_control_v5
from aio.dashboards import host
from aio.host_dashboards import HostDashboards
from aio.install_profiles import preview, CORE
from aio.services import SERVICE_DEFINITIONS

CFG = {'configured':True,'organization':'home','bucket':'homelab'}
SCOPE = ['home','homelab']
NOW = 1796660000


def titles(d):
    return {p['title'] for p in d['panels']}


class MultiHostTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'registry.json'
        self.registry = HostDashboards(self.path)
        self.inventory = discovery.Inventory(Path(tmp.name)/'inventory.json')
        self.inventory.configure({'enabled':True})
        with patch('aio.discovery.probe', return_value={'alpha':{'cpu/usage_idle':NOW,'apcupsd/load_percent':NOW},'beta':{'mem/used_percent':NOW}}):
            self.snapshot = self.inventory.scan(CFG,NOW)
        self.alpha,self.beta = self.snapshot['hosts']
        self.aid = self.registry.configure(CFG,self.snapshot,'alpha',True)
        self.bid = self.registry.configure(CFG,self.snapshot,'beta',True)

    def test_auto_and_off_do_not_affect_other_host(self):
        self.registry.configure_modes(CFG,'alpha',{'ups':'off'},self.aid)
        with patch('aio.host_dashboards.publish') as pub:
            self.registry.sync(CFG,self.snapshot)
        a,b = [c.args[1] for c in pub.call_args_list]
        self.assertNotIn('USV / UPS',titles(a)); self.assertNotIn('USV / UPS',titles(b))
        self.assertIn('CPU · aktuell',titles(a)); self.assertEqual(self.registry.snapshot(CFG)['entries']['beta']['modes'],{})
        self.assertIn('USV / UPS',titles(host.dashboard(SCOPE,self.alpha)))

    def test_force_on_unknown_only_text_no_fake_data(self):
        d=host.dashboard(SCOPE,self.beta,{'ups':'on','gpu':'on'})
        self.assertIn('USV / UPS',titles(d)); self.assertIn('NVIDIA GPU',titles(d))
        self.assertNotIn('APC · USV-Last',titles(d)); self.assertNotIn('GPU-Auslastung',titles(d))
        self.assertEqual(len([p for p in d['panels'] if p['type']=='text']),2)

    def test_legacy_migration_and_restart(self):
        old=json.loads(self.path.read_text())
        for entry in old.values(): entry.pop('modes')
        self.path.write_text(json.dumps(old))
        r=HostDashboards(self.path); self.assertFalse(r.invalid)
        self.assertEqual(r.snapshot(CFG)['entries']['alpha']['modes'],{})
        r.configure_modes(CFG,'alpha',{'ups':'off','gpu':'auto'},self.aid)
        self.assertEqual(HostDashboards(self.path).snapshot(CFG)['entries']['alpha']['modes'],{'ups':'off'})

    def test_invalid_modes_and_scope_do_not_change_disk(self):
        old=self.path.read_bytes()
        for modes in ({'firewall':'on'},{'system':'off'},{'ups':'invalid'},[],{'ups':True}):
            with self.assertRaises(ValueError): self.registry.configure_modes(CFG,'alpha',modes,self.aid)
        with self.assertRaises(ValueError): self.registry.configure_modes(CFG,'alpha',{'ups':'off'},self.bid)
        with self.assertRaises(ValueError): self.registry.configure_modes(dict(CFG,bucket='other'),'alpha',{'ups':'off'},self.aid)
        self.assertEqual(self.path.read_bytes(),old)

    def test_pause_resume_and_fingerprint(self):
        with patch('aio.host_dashboards.publish') as pub:
            self.registry.sync(CFG,self.snapshot); self.assertEqual(pub.call_count,2)
            self.registry.configure(CFG,self.snapshot,'alpha',False)
            self.registry.configure_modes(CFG,'alpha',{'ups':'off'},self.aid)
            self.registry.sync(CFG,self.snapshot); self.assertEqual(pub.call_count,2)
            self.registry.configure(CFG,self.snapshot,'alpha',True)
            self.registry.sync(CFG,self.snapshot); self.assertEqual(pub.call_count,3)
            self.registry.sync(CFG,self.snapshot); self.assertEqual(pub.call_count,3)
            self.registry.configure_modes(CFG,'alpha',{'ups':'auto'},self.aid)
            self.registry.sync(CFG,self.snapshot); self.assertEqual(pub.call_count,4)
            self.assertIn('USV / UPS',titles(pub.call_args.args[1]))

    def test_layout_and_stable_ids(self):
        old=host.dashboard(SCOPE,self.alpha)
        for mode in ('auto','on','off'):
            d=host.dashboard(SCOPE,self.alpha,{k:mode for k in host.MODULE_LABELS})
            self.assertEqual(d['uid'],old['uid']); self.assertEqual(len(d['panels']),len({p['id'] for p in d['panels']}))
            for a,b in itertools.combinations(d['panels'],2):
                x,y=a['gridPos'],b['gridPos']; self.assertFalse(x['x']<y['x']+y['w'] and y['x']<x['x']+x['w'] and x['y']<y['y']+y['h'] and y['y']<x['y']+x['h'])
            self.assertEqual(next(p['id'] for p in d['panels'] if p['title']=='CPU · aktuell'),next(p['id'] for p in old['panels'] if p['title']=='CPU · aktuell'))


class ProfilesTests(unittest.TestCase):
    def setUp(self):
        self.state={'services':{k:{'status':'not-created'} for k in SERVICE_DEFINITIONS}}
        self.state['services']['loki']['status']='running'

    def test_minimal_keeps_existing_outside_profile(self):
        p=preview({'profile':'minimal'},self.state); self.assertTrue(p['preview_only'])
        self.assertEqual({r['service'] for r in p['services'] if r['selected']},set(CORE))
        self.assertEqual(next(r for r in p['services'] if r['service']=='loki')['proposal'],'keep-outside-profile')

    def test_custom_dependency_and_unknown_status(self):
        p=preview({'profile':'custom','services':['alloy']},dict(self.state,docker_error='secret'))
        self.assertEqual({r['service'] for r in p['services'] if r['selected']},set(SERVICE_DEFINITIONS))
        self.assertTrue(all(r['proposal']=='check' for r in p['services']));self.assertNotIn('secret',json.dumps(p))

    def test_ultimate_no_new_containers_and_invalid(self):
        p=preview({'profile':'ultimate'},self.state);self.assertEqual(len(p['services']),5);self.assertIn('geoip',p['optional_integrations'])
        for req in ({'profile':'other'},{'profile':'custom','services':['evil']},{'profile':'custom','services':'loki'},{'profile':'minimal','services':[]},{'profile':[]}):
            with self.assertRaises(ValueError):preview(req,self.state)


class MultiHostAPI(unittest.TestCase):
    setUp=test_control_v5.ControlTests.setUp
    tearDown=test_control_v5.ControlTests.tearDown
    call=test_control_v5.ControlTests.call

    def test_host_modes_auth_validation_and_no_publish(self):
        self.manager.config.update(CFG)
        inv={'status':'ok','hosts':[{'host':'alpha','state':'recent','modules':[]}]}
        uid=self.manager.host_dashboards.configure(CFG,inv,'alpha',True)
        data={'host':'alpha','uid':uid,'modes':{'ups':'on'}}; h={'X-Bocki-Action':'1'}
        with patch('aio.host_dashboards.publish') as pub:
            self.assertEqual(self.call('/api/inventory/host-modes',data,auth=False)[0],401)
            self.assertEqual(self.call('/api/inventory/host-modes',data)[0],403)
            self.assertEqual(self.call('/api/inventory/host-modes',dict(data,uid='bad'),h)[0],400)
            self.assertEqual(self.call('/api/inventory/host-modes',data,h)[0],200)
            pub.assert_not_called()
        result=json.loads(self.call('/api/inventory')[2]); self.assertEqual(result['host_dashboards']['entries']['alpha']['modes'],{'ups':'on'}); self.assertIn('ups',result['module_labels'])

    def test_profile_api_read_only(self):
        h={'X-Bocki-Action':'1'}; data={'profile':'minimal'}; old=list(self.manager.docker.calls)
        self.assertEqual(self.call('/api/install-profile/preview',data,auth=False)[0],401)
        self.assertEqual(self.call('/api/install-profile/preview',data)[0],403)
        self.assertEqual(self.call('/api/install-profile/preview',data,h)[0],200)
        self.assertEqual(self.manager.docker.calls,old)
