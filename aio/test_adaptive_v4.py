import itertools
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from aio import adaptive
from aio.dashboards import v4

UPS={'apcupsd/battery_charge_percent','apcupsd/time_left_ns'}
CFG={'configured':True,'bucket':'test','organization':'home','influx_admin_token':'secret','grafana_admin_password':'secret'}

def titles(d): return [p['title'] for p in d['panels']]

class AdaptiveV4Tests(unittest.TestCase):
    def test_all_module_combinations_no_overlap_or_empty_row(self):
        keys=list(v4.FIELDS)
        for flags in itertools.product((False,True),repeat=len(keys)):
            seen=set().union(*(set(v4.FIELDS[k]) for k,f in zip(keys,flags) if f))
            panels=v4.dashboard(seen=seen,fresh=seen)['panels']
            self.assertEqual(len(panels),len({p['id'] for p in panels}))
            for p in panels:
                g=p['gridPos']; self.assertTrue(g['x']>=0 and g['y']>=0 and g['w']>0 and g['x']+g['w']<=24)
            for a,b in itertools.combinations(panels,2):
                x,y=a['gridPos'],b['gridPos']
                self.assertFalse(x['x']<y['x']+y['w'] and y['x']<x['x']+x['w'] and x['y']<y['y']+y['h'] and y['y']<x['y']+x['h'])
            for y, row in itertools.groupby(sorted(panels,key=lambda p:p['gridPos']['y']),key=lambda p:p['gridPos']['y']):
                self.assertEqual(sum(p['gridPos']['w'] for p in row),24)
    def test_absent_ups_hidden_detected_ups_only_supported_fields(self):
        self.assertNotIn(v4.LABELS['ups'],titles(v4.dashboard()))
        d=v4.dashboard(seen=UPS,fresh=UPS)
        self.assertIn(v4.LABELS['ups'],titles(d)); self.assertIn('APC · Batterieladung',titles(d))
        self.assertNotIn('APC · USV-Last',titles(d)); self.assertNotIn('NUT · Batterieladung',titles(d))
        self.assertIn('/ 1000000000.0',next(p for p in d['panels'] if p['title']=='APC · Restlaufzeit')['targets'][0]['query'])
    def test_modes_and_stale(self):
        self.assertNotIn(v4.LABELS['ups'],titles(v4.dashboard({'ups':'off'},UPS,UPS)))
        self.assertIn(v4.LABELS['ups'],titles(v4.dashboard({'ups':'on'})))
        d=v4.dashboard(seen=UPS,fresh=[])
        self.assertIn('APC · Batterieladung',titles(d)); self.assertIn('Keine aktuellen Metriken',json.dumps(d,ensure_ascii=False))
    def test_stable_ids(self):
        a=v4.dashboard(seen=UPS,fresh=UPS); b=v4.dashboard(seen=UPS|{'disk/used_percent'},fresh=UPS)
        self.assertEqual(next(p['id'] for p in a['panels'] if p['title']=='APC · Batterieladung'),next(p['id'] for p in b['panels'] if p['title']=='APC · Batterieladung'))
    def test_nut_real_power_only_when_reported(self):
        d=v4.dashboard(seen={'upsd/real_power'},fresh={'upsd/real_power'})
        self.assertIn('NUT · Wirkleistung',titles(d)); self.assertNotIn('APC · Wirkleistung',titles(d))
    def test_persistence_outage_recovery_and_no_redundant_publish(self):
        with tempfile.TemporaryDirectory() as t, patch.object(adaptive,'influx_fields',return_value=UPS) as influx, patch.object(adaptive,'loki_fields',return_value=set()), patch.object(adaptive,'publish') as publish:
            p=Path(t)/'adaptive.json'; m=adaptive.AdaptiveManager(p)
            m.scan(CFG); publish.assert_not_called()
            m.configure({'enabled':True},CFG); self.assertEqual(publish.call_count,1)
            m.scan(CFG); self.assertEqual(publish.call_count,1)
            influx.return_value=set(); m.scan(CFG); self.assertEqual(publish.call_count,2)
            m=adaptive.AdaptiveManager(p); self.assertEqual(set(m.state['seen']),UPS)
            self.assertTrue(next(x for x in m.snapshot()['modules'] if x['key']=='ups')['visible'])
            influx.side_effect=OSError('secret'); m.scan(CFG); self.assertEqual(set(m.state['seen']),UPS); self.assertNotIn('secret',p.read_text())
            influx.side_effect=None; influx.return_value=UPS; m.scan(CFG); self.assertEqual(m.state['errors'],{})
            m.configure({'modes':{'ups':'off'}},CFG); self.assertNotIn(v4.LABELS['ups'],titles(publish.call_args.args[1]))
    def test_failed_publish_retries(self):
        with tempfile.TemporaryDirectory() as t, patch.object(adaptive,'influx_fields',return_value=UPS),patch.object(adaptive,'loki_fields',return_value=set()),patch.object(adaptive,'publish',side_effect=OSError('secret')) as publish:
            m=adaptive.AdaptiveManager(Path(t)/'state.json'); m.configure({'enabled':True},CFG)
            self.assertFalse(m.snapshot()['published']); self.assertEqual(set(m.state['seen']),UPS)
            publish.side_effect=None; m.scan(CFG); self.assertTrue(m.snapshot()['published']); self.assertEqual(m.state['publish_error'],'')
    def test_invalid_config_and_corrupt_state(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'state.json'; m=adaptive.AdaptiveManager(p)
            with self.assertRaises(ValueError): m.configure({'modes':{'ups':'maybe'}},CFG)
            p.write_text('{"enabled":true}'); m=adaptive.AdaptiveManager(p)
            with self.assertRaises(ValueError): m.configure({'enabled':True},CFG)
            self.assertEqual(p.read_text(),'{"enabled":true}')
    def test_flux_csv_detection(self):
        data=b'#datatype,string,long,string,string,dateTime:RFC3339\n,result,table,_measurement,_field,_time\n,,0,apcupsd,battery_charge_percent,2026-01-01T00:00:00Z\n'
        with patch.object(adaptive,'request',return_value=(200,data)) as req:
            self.assertEqual(adaptive.influx_fields(CFG),{'apcupsd/battery_charge_percent'})
            self.assertIn(b'range(start: -15m)',req.call_args.kwargs['body'])
    def test_loki_empty_vs_error(self):
        with patch.object(adaptive,'request',return_value=(200,b'{"status":"success","data":{"resultType":"vector","result":[]}}')):
            self.assertEqual(adaptive.loki_fields(CFG),set())
        with patch.object(adaptive,'request',return_value=(503,b'')):
            with self.assertRaises(ValueError): adaptive.loki_fields(CFG)
    def test_grafana_publish_protects_uid_and_version(self):
        d=v4.dashboard()
        with patch.object(adaptive,'request',return_value=(200,b'{"dashboard":{"tags":[]},"meta":{}}')) as req:
            with self.assertRaises(ValueError): adaptive.publish(CFG,d)
            self.assertEqual(req.call_count,1)
        existing={'dashboard':{'tags':[v4.MANAGED_TAG],'id':5,'version':9},'meta':{'folderUid':'folder'}}
        with patch.object(adaptive,'request',side_effect=[(200,json.dumps(existing).encode()),(200,json.dumps({'status':'success','uid':v4.UID}).encode())]) as req:
            adaptive.publish(CFG,d); body=json.loads(req.call_args.kwargs['body']); self.assertEqual(body['dashboard']['version'],9); self.assertFalse(body['overwrite']); self.assertEqual(body['folderUid'],'folder')
    def test_publish_new_dashboard(self):
        with patch.object(adaptive,'request',side_effect=[(404,b''),(200,json.dumps({'status':'success','uid':v4.UID}).encode())]) as req:
            adaptive.publish(CFG,v4.dashboard()); self.assertIsNone(json.loads(req.call_args.kwargs['body'])['dashboard']['id'])
