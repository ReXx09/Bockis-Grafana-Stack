import json
import time
import unittest
from unittest.mock import Mock, patch
from aio import doctor, test_control_v5


def manager_fixture():
    m=Mock()
    m.config={'configured':True,'grafana_admin_user':'private-user','grafana_admin_password':'secret-password','influx_admin_token':'secret-token','bucket':'private-bucket'}
    m.docker.request.return_value={'Name':'bocki-monitoring','Containers':{str(i):{'Name':'bocki-aio-'+s} for i,s in enumerate(doctor.SERVICE_DEFINITIONS)}}
    m.inventory.snapshot.return_value={'status':'ok','hosts':[{'host':'private-host.example','state':'recent','modules':[{'state':'recent'}]}]}
    m.adaptive.invalid=False
    m.adaptive.snapshot.return_value={'errors':{},'publish_error':'','enabled':True,'published':True}
    m.host_dashboards.snapshot.return_value={'invalid':False,'entries':{'private-host.example':{'enabled':True,'published':True,'error':''}}}
    m.telegraf_config.return_value='[agent]\nhostname="private-host.example"\n'
    m.backups.list.return_value=[{'id':'private-backup-id','created':'2020-01-01T00:00:00+00:00'}]
    m.backup_schedule.snapshot.return_value={'enabled':True,'last_error':None,'invalid':False}
    return m


def health_fixture():
    return {'docker_available':True,'services':{s:{'state':'observed' if s=='telegraf' else 'ready','detail':'private-ip 192.168.22.11'} for s in doctor.SERVICE_DEFINITIONS}}


def datasource(host,port,path,**kwargs):
    if path.endswith('/health'): return 200,b'{"status":"OK","message":"secret-token"}'
    uid=path.rsplit('/',1)[1]
    return 200,json.dumps({'uid':uid,'type':uid.lower(),'url':'http://private-host.example','secureJsonData':{'token':'secret-token'}}).encode()


class DoctorTests(unittest.TestCase):
    def run_report(self,m=None,health=None,ds=datasource,loki=None):
        m=m or manager_fixture()
        with patch('aio.doctor.overview',return_value=health or health_fixture()), patch('aio.doctor.request',side_effect=ds) as req, patch('aio.doctor.loki_fields',return_value=loki or set()):
            report=doctor.diagnose(m)
            self.assertTrue(all(c.args[0]=='grafana' and c.args[1]==3000 and c.kwargs.get('method','GET')=='GET' for c in req.call_args_list))
        self.assertEqual(len(report['checks']),sum(report['summary'].values()))
        self.assertEqual(len(report['checks']),len({c['id'] for c in report['checks']}))
        return report,{c['id']:c for c in report['checks']}
    def test_healthy_services_and_no_firewall_optional(self):
        report,c=self.run_report()
        for k in ['docker','network','service-grafana','service-telegraf','datasource-influxdb','datasource-loki','inventory','adaptive','host-dashboards','telegraf-config']:
            self.assertEqual(c[k]['state'],'ok',k)
        self.assertEqual(c['firewall']['state'],'info')
        self.assertEqual(c['backups']['state'],'warning')
    def test_redaction_by_construction(self):
        m=manager_fixture(); m.adaptive.snapshot.return_value.update(errors={'influx':'secret-token'},publish_error='private-host.example')
        m.backup_schedule.snapshot.return_value['last_error']='private-user secret-password'
        report,c=self.run_report(m)
        raw=json.dumps(report)
        for secret in ['private-user','secret-token','secret-password','private-host.example','private-backup-id','192.168.22.11','private-bucket']:
            self.assertNotIn(secret,raw)
        self.assertEqual(c['adaptive']['state'],'warning')
        self.assertEqual(c['schedule']['state'],'warning')
    def test_docker_unreachable_not_inactive(self):
        m=manager_fixture(); _,c=self.run_report(m,{'docker_available':False,'services':{}})
        self.assertEqual(c['docker']['state'],'unknown')
        self.assertEqual(c['service-telegraf']['state'],'unknown')
        m.docker.request.assert_not_called()
    def test_inactive_and_network(self):
        m=manager_fixture(); m.docker.request.return_value={'Name':'bocki-monitoring','Containers':{}}
        h=health_fixture();h['services']['grafana']['state']='inactive'
        _,c=self.run_report(m,h)
        self.assertEqual(c['service-grafana']['state'],'error')
        self.assertEqual(c['network']['state'],'warning')
    def test_datasource_missing_and_unsupported(self):
        def ds(h,p,path,**kwargs):
            if 'InfluxDB' in path:return 404,b''
            if path.endswith('/health'):return 501,b'secret-token'
            return datasource(h,p,path,**kwargs)
        _,c=self.run_report(ds=ds)
        self.assertEqual(c['datasource-influxdb']['state'],'error')
        self.assertEqual(c['datasource-loki']['state'],'unknown')
    def test_malformed_and_exception_no_secret(self):
        def ds(*args,**kwargs): raise RuntimeError('secret-token')
        m=manager_fixture();m.telegraf_config.side_effect=ValueError('secret-token');m.inventory.snapshot.side_effect=OSError('secret-token')
        r,c=self.run_report(m,ds=ds)
        self.assertEqual(c['datasource-loki']['state'],'unknown')
        self.assertEqual(c['inventory']['state'],'unknown')
        self.assertEqual(c['telegraf-config']['state'],'warning')
        self.assertNotIn('secret-token',json.dumps(r))
    def test_inventory_stale_not_device_failure(self):
        m=manager_fixture();m.inventory.snapshot.return_value['hosts'][0].update(state='stale',modules=[{'state':'partial'}])
        _,c=self.run_report(m,loki={'loki/filterlog'})
        self.assertEqual(c['inventory']['state'],'warning');self.assertEqual(c['firewall']['state'],'ok')
    def test_unconfigured_skip(self):
        m=manager_fixture();m.config['configured']=False
        _,c=self.run_report(m)
        for k in ('setup','datasource-influxdb','firewall','telegraf-config'):self.assertEqual(c[k]['state'],'skipped')
    def test_latest_preserves_previous_success(self):
        jobs=Mock(); jobs.snapshot.return_value=[{'kind':'doctor','status':'interrupted'},{'kind':'backup','status':'succeeded','result':{'secret':'never'}},{'kind':'doctor','status':'succeeded','result':{'schema':1}}]
        self.assertEqual(doctor.latest(jobs),{'status':'interrupted','report':{'schema':1}})


class DoctorApiTests(test_control_v5.ControlTests):
    def test_doctor_job_auth_and_persistence(self):
        headers={'X-Bocki-Action':'1'}
        self.assertEqual(self.call('/api/doctor',auth=False)[0],401)
        self.assertEqual(self.call('/api/jobs',{'kind':'doctor'})[0],403)
        self.assertEqual(self.call('/api/jobs',{'kind':'doctor','host':'evil'},headers)[0],400)
        self.assertEqual(json.loads(self.call('/api/doctor')[2]),{'status':'none','report':None})
        with patch('aio.app.diagnose',return_value={'schema':1,'checks':[],'summary':{}}):
            self.assertEqual(self.call('/api/jobs',{'kind':'doctor'},headers)[0],202)
            for _ in range(100):
                if not self.manager.operation_lock.locked():break
                time.sleep(.02)
        data=json.loads(self.call('/api/doctor')[2]);self.assertEqual(data['status'],'succeeded')
        from aio.jobs import Jobs
        self.assertEqual(doctor.latest(Jobs(self.manager.jobs.path)),data)
    def test_doctor_locked(self):
        self.manager.operation_lock.acquire()
        try:self.assertEqual(self.call('/api/jobs',{'kind':'doctor'},{'X-Bocki-Action':'1'})[0],409)
        finally:self.manager.operation_lock.release()

for name in dir(test_control_v5.ControlTests):
    if name.startswith('test_'):setattr(DoctorApiTests,name,None)
