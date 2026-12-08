import base64
import http.client
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from aio.app import Handler, Manager
from aio.health import check_service
from aio import test_app

class ControlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        p = Path(self.tmp.name)
        (p/'socket').touch()
        self.manager = Manager(p/'data', test_app.ManagerTests.FakeDocker(str(p/'socket')))
        handler = type('TestHandler',(Handler,),{'manager':self.manager})
        self.server = ThreadingHTTPServer(('127.0.0.1',0),handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval':0.01}, daemon=True)
        self.thread.start()
        self.auth = 'Basic '+base64.b64encode(f'{self.manager.admin_user}:{self.manager.admin_password}'.encode()).decode()
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(); self.tmp.cleanup()
    def call(self,path,body=None,headers=None,auth=True):
        c=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=3)
        h={'Authorization':self.auth} if auth else {}
        h.update(headers or {})
        try:
            c.request('GET' if body is None else 'POST',path,body=None if body is None else json.dumps(body),headers=h)
            r=c.getresponse(); result=r.status,dict(r.getheaders()),r.read()
            # The server releases the operation lock in finally, after writing the response.
            # Wait only for synchronous mutating calls, never jobs or intentional conflicts.
            if body is not None and r.status not in (202,409,403,401):
                deadline=time.monotonic()+1
                while self.manager.operation_lock.locked() and time.monotonic()<deadline:
                    time.sleep(.001)
            return result
        finally: c.close()
    def test_assets_authenticated_and_csp(self):
        self.assertEqual(self.call('/',auth=False)[0],401)
        status,h,body=self.call('/')
        self.assertEqual(status,200); self.assertIn(b'/assets/control.js',body); self.assertIn('script-src \'self\'',h['Content-Security-Policy'])
        self.assertEqual(self.call('/assets/control.js')[0],200)
        self.assertEqual(self.call('/assets/../app.py')[0],404)
    def test_mutation_requires_header_and_origin(self):
        self.assertEqual(self.call('/api/install',{})[0],403)
        self.assertEqual(self.call('/api/install',{}, {'X-Bocki-Action':'1','Origin':'https://other.invalid'})[0],403)
        self.assertEqual(self.call('/api/install',{}, {'X-Bocki-Action':'1','Sec-Fetch-Site':'cross-site'})[0],403)
    def test_unsafe_updates_disabled(self):
        for path in ('/api/manager/update','/api/stack/update','/api/reinstall'):
            self.assertEqual(self.call(path,{'confirm':True},{'X-Bocki-Action':'1'})[0],409)
        self.assertFalse(any(c[0] in ('remove','rename','pull') for c in self.manager.docker.calls))
    def test_mutation_lock_and_release(self):
        self.manager.operation_lock.acquire()
        try: self.assertEqual(self.call('/api/install',{}, {'X-Bocki-Action':'1'})[0],409)
        finally: self.manager.operation_lock.release()
        self.assertEqual(self.call('/api/install',{}, {'X-Bocki-Action':'1'})[0],400)
        self.assertFalse(self.manager.operation_lock.locked())
    def test_setup_unknown_key_rejected(self):
        self.assertEqual(self.call('/api/setup',{'host_data_dir':'/tmp/evil'}, {'X-Bocki-Action':'1'})[0],400)
    def test_overview_redacts_secrets(self):
        self.manager.config['influx_admin_token']='DO_NOT_RETURN'
        with patch('aio.health.request',return_value=(200,b'{"database":"ok"}')):
            status,_,body=self.call('/api/overview')
        self.assertEqual(status,200); self.assertNotIn(b'DO_NOT_RETURN',body)
        self.assertEqual(json.loads(body)['services']['grafana']['state'],'ready')
    def test_secret_permissions(self):
        path=self.manager.data_dir/'admin_password.txt'
        if path.exists(): self.assertEqual(path.stat().st_mode & 0o777,0o600)

class ReadinessTests(unittest.TestCase):
    def test_http_success_not_enough(self):
        with patch('aio.health.request',return_value=(200,b'{"database":"failed"}')):
            self.assertEqual(check_service('grafana',{'status':'Up 1h'},{},None)['state'],'warning')
    def test_docker_failure_not_inactive(self):
        self.assertEqual(check_service('grafana',{'status':'not-created'},{},'error')['state'],'unknown')
    def test_cpu_data_presence(self):
        cfg={'configured':True,'bucket':'home','organization':'home','influx_admin_token':'token'}
        with patch('aio.health.request',return_value=(200,b',result,table,_time,_value\n,,0,2026-01-01T00:00:00Z,10\n')):
            self.assertEqual(check_service('telegraf',{'status':'running'},cfg,None)['state'],'observed')
        with patch('aio.health.request',return_value=(200,b'')):
            self.assertEqual(check_service('telegraf',{'status':'running'},cfg,None)['state'],'warning')
