import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from aio import monitoring_plus as m
from aio import test_control_v5

START=1767225600
END=START+3600
HEADER=',result,table,_time,_value,_measurement,_field,host,meter\n'
def samples(*points):
    return (HEADER+''.join(f',,{table},{m.instant(START+t)},{v},bocki_energy,energy_kwh_total,{host},{meter}\n' for t,v,table,host,meter in points)).encode()

class EnergyTests(unittest.TestCase):
    def test_consumption_and_cost(self):
        rows=m.parse_counters(samples((0,100,0,'h','m'),(300,101,0,'h','m'),(600,102.5,0,'h','m')),START,END,'0.30')
        r=rows[0];self.assertEqual(r['kwh'],2.5);self.assertEqual(r['cost_eur'],.75);self.assertEqual(r['coverage_seconds'],600);self.assertEqual(r['status'],'partial')
    def test_resets_gaps_and_no_estimation(self):
        r=m.parse_counters(samples((0,10,0,'h','m'),(60,12,0,'h','m'),(120,1,0,'h','m'),(180,2,0,'h','m'),(1000,10,0,'h','m')),START,END,None)[0]
        self.assertEqual((r['kwh'],r['resets'],r['gaps'],r['coverage_seconds'],r['cost_eur']),(3,1,1,120,None))
    def test_zero_vs_insufficient(self):
        self.assertIsNone(m.parse_counters(samples((0,1,0,'h','m')),START,END,None)[0]['kwh'])
        self.assertEqual(m.parse_counters(samples((0,1,0,'h','m'),(60,1,0,'h','m')),START,END,'0')[0]['kwh'],0)
        self.assertEqual(m.parse_counters(b'',START,END,None),[])
    def test_duplicate_sources_and_hosts(self):
        r=m.parse_counters(samples((0,1,0,'h','m'),(60,2,1,'h','m'),(0,10,2,'other','m'),(60,12,2,'other','m')),START,END,None)
        self.assertEqual(r[0]['status'],'ambiguous');self.assertIsNone(r[0]['kwh']);self.assertEqual(r[1]['kwh'],2)
    def test_duplicate_timestamp(self):
        r=m.parse_counters(samples((0,1,0,'h','m'),(0,2,0,'h','m')),START,END,None)[0];self.assertEqual(r['status'],'ambiguous')
    def test_invalid_values_and_flux_error(self):
        for value in ('NaN','Infinity','-1','1e99'):
            with self.assertRaises(ValueError):m.parse_counters(samples((0,value,0,'h','m')),START,END,None)
        with self.assertRaises(ValueError):m.parse_counters(b',error,reference\n,failed,1\n',START,END,None)
        with self.assertRaises(ValueError):m.parse_counters(samples((3600,1,0,'h','m')),START,END,None)
    def test_tariff_persistence_and_corrupt_file(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'energy.json';s=m.EnergySettings(p)
            self.assertIsNone(s.tariff);s.configure({'tariff':'0.3245'});self.assertEqual(m.EnergySettings(p).tariff,'0.3245')
            for v in (True,0.3,'NaN','-1','11','0.12345','1e-2'):
                with self.assertRaises(ValueError):s.configure({'tariff':v})
            s.configure({'tariff':''});self.assertIsNone(m.EnergySettings(p).tariff)
            p.write_text('{');s=m.EnergySettings(p);self.assertTrue(s.invalid)
            with self.assertRaises(ValueError):s.configure({'tariff':'1'})
    def test_query_contract(self):
        q=m.energy_query({'bucket':'homelab'},START,END)
        self.assertIn('bocki_energy',q);self.assertIn('energy_kwh_total',q);self.assertNotIn('power_w',q);self.assertNotIn('group(',q)
        with self.assertRaises(ValueError):m.energy_query({'bucket':'${bad}'},START,END)
    def test_alert_inventory_redaction(self):
        config={'configured':True,'grafana_admin_password':'SECRET'}
        with patch('aio.monitoring_plus.request',side_effect=[(200,b'[{"isPaused":true,"title":"SECRET"}]'),(200,b'[{"type":"telegram","settings":{"token":"SECRET"}},{"type":"SECRET"}]')]) as req:
            r=m.alert_inventory(config)
        self.assertEqual((r['rules'],r['paused'],r['integrations']),(1,1,2));self.assertEqual(r['channels'],{'telegram':1,'other':1});self.assertNotIn('SECRET',json.dumps(r));self.assertTrue(all(c.args[0]=='grafana' and c.kwargs.get('method','GET')=='GET' for c in req.call_args_list))
    def test_alert_inventory_partial_failure(self):
        with patch('aio.monitoring_plus.request',side_effect=[(403,b'secret'),(200,b'[]')]):
            r=m.alert_inventory({'configured':True,'grafana_admin_password':'x'})
        self.assertIsNone(r['rules']);self.assertEqual(r['integrations'],0)

class MonitoringAPI(unittest.TestCase):
    setUp = test_control_v5.ControlTests.setUp
    tearDown = test_control_v5.ControlTests.tearDown
    call = test_control_v5.ControlTests.call
    def test_settings_auth_and_job(self):
        path='/api/energy-settings';h={'X-Bocki-Action':'1'}
        self.assertEqual(self.call('/api/monitoring-plus',auth=False)[0],401)
        self.assertEqual(self.call(path,{'tariff':'0.32'})[0],403)
        self.assertEqual(self.call(path,{'tariff':'0.32'},h)[0],200)
        self.assertEqual(self.call('/api/jobs',{'kind':'energy-report','hours':True},h)[0],400)
        with patch('aio.app.energy_report',return_value={'meters':[],'tariff':'0.32'}):
            self.assertEqual(self.call('/api/jobs',{'kind':'energy-report','hours':1},h)[0],202)
            deadline=time.monotonic()+2
            while self.manager.operation_lock.locked() and time.monotonic()<deadline:time.sleep(.01)
        r=json.loads(self.call('/api/monitoring-plus')[2]);self.assertEqual(r['energy']['status'],'succeeded');self.assertEqual(r['settings']['tariff'],'0.32')
