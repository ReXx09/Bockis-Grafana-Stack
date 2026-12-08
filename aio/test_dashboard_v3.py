"""Structural regression checks; real queries require live Grafana and data."""
import itertools
import json
from pathlib import Path
import tempfile
import unittest
from aio.dashboards.v3 import dashboard, dashboard_files
from aio.orchestrator import StackOrchestrator
from aio import test_app


class DashboardV3Tests(unittest.TestCase):
    def test_grid_and_ids(self):
        for name, content in dashboard_files(True).items():
            with self.subTest(name=name):
                data = json.loads(content)
                panels = data['panels']
                self.assertEqual(len(panels), len({p['id'] for p in panels}))
                for p in panels:
                    g = p['gridPos']
                    self.assertTrue(g['x'] >= 0 and g['y'] >= 0 and g['h'] > 0 and 0 < g['w'] <= 24 - g['x'])
                for a, b in itertools.combinations(panels, 2):
                    x, y = a['gridPos'], b['gridPos']
                    overlap = x['x'] < y['x'] + y['w'] and y['x'] < x['x'] + x['w'] and x['y'] < y['y'] + y['h'] and y['y'] < x['y'] + x['h']
                    self.assertFalse(overlap, (name, a['title'], b['title']))

    def test_role_scope_even_with_all_hosts(self):
        for role, clause in [('unraid','r.host =~ /^bocki-aio$/'), ('raspi','r.host =~ /^raspi/'), ('opnsense','r.host =~ /^opnsense$/')]:
            for p in dashboard(role)['panels']:
                for t in p.get('targets', []):
                    if 'query' in t:
                        self.assertIn(clause, t['query'])
                        self.assertIn('${host:regex}', t['query'])
                        self.assertIn('v.defaultBucket', t['query'])

    def test_firewall_contract(self):
        data = dashboard('opnsense')
        for p in data['panels']:
            for t in p.get('targets', []):
                self.assertNotIn('firewall_metrics', t.get('query', ''))
                if 'expr' in t:
                    self.assertIn('service="filterlog"', t['expr'])
                    if '[$__range]' in t['expr']:
                        self.assertEqual(t['queryType'], 'instant')
        self.assertIn('${action:regex}', next(p for p in data['panels'] if p['type']=='logs')['targets'][0]['expr'])

    def test_raspi_temperature_and_optional_kuma(self):
        self.assertIn('/ 1000.0', next(p for p in dashboard('raspi')['panels'] if 'SoC' in p['title'])['targets'][0]['query'])
        self.assertNotIn('monitor_status', json.dumps(dashboard('overview')))
        self.assertIn('monitor_status', json.dumps(dashboard('overview', True)))

    def test_aio_provisions_v3_without_overwriting_existing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manager = StackOrchestrator(root/'data', root/'host', test_app.ManagerTests.FakeDocker(''))
            cfg = {'bucket': 'test', 'organization': 'home', 'influx_admin_token': 'test', 'grafana_admin_user': 'admin', 'grafana_admin_password': 'test'}
            manager.provision_files(cfg)
            names = dashboard_files().keys()
            for name in names:
                self.assertTrue((root/'host'/'generated'/name).is_file())
                self.assertTrue((root/'data'/'generated'/name).is_file())
            spec = manager.container_spec('grafana', cfg)
            for name in names:
                self.assertTrue(any('/dashboards/'+name+':ro' in bind for bind in spec['HostConfig']['Binds']))
            existing = root/'host'/'generated'/'bocki-overview-v3.json'
            existing.write_text('{"title":"custom"}')
            manager.provision_files(cfg)
            self.assertEqual(json.loads(existing.read_text())['title'], 'custom')

    def test_compose_exports_match_generator(self):
        for name in ('bocki-overview-v3.json','bocki-raspi-v3.json'):
            path = Path(__file__).resolve().parents[1]/'grafana'/'dashboards'/name
            self.assertEqual(json.loads(path.read_text()), json.loads(dashboard_files()[name]))
