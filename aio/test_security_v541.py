import itertools
import json
import re
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs,urlsplit
from aio.filterlog import parse_filterlog,FilterlogParseError
from aio.firewall_patterns import V4,V6,PORTS,ADDRESSES
from aio.alloy_firewall import config
from aio import network_security as n
from aio.dashboards import security,v4
from aio import test_control_v5

IP4='1,,,tracker,igb0,match,block,in,4,0x0,,64,0,0,none,17,udp,60,8.8.8.8,192.0.2.20,4444,443'
IP6='1,,,tracker,igb1,match,pass,out,6,0x00,0x00000,64,TCP,6,60,2606:4700::1111,2001:db8::2,443,54321'
ICMP=IP4.replace('17,udp','1,icmp').replace(',4444,443',',8,0')
START=1000; END=4600

def data(*entries):
    return {'status':'success','data':{'resultType':'streams','result':[{'stream':{'geoip_country_code':'US'},'values':[[str((START+i)*10**9),line] for i,line in enumerate(entries)]}]}}

class FirewallTests(unittest.TestCase):
    def test_ipv4_and_prefix(self):
        for x in (IP4,'<134>Aug 25 12:00:00 firewall filterlog: '+IP4):
            e=parse_filterlog(x);self.assertEqual((e.family,e.protocol,e.destination_port),('ipv4','udp',443));self.assertEqual(re.search(V4,x)['source_ip'],e.source_ip)
    def test_ipv6_and_uppercase_protocol(self):
        e=parse_filterlog(IP6);self.assertEqual((e.family,e.protocol,e.destination_port),('ipv6','tcp',54321));self.assertEqual(re.search(V6,IP6)['source_ip'],e.source_ip);self.assertEqual(re.search(PORTS,IP6)['destination_port'],'54321')
    def test_icmp_not_ports(self):
        self.assertIsNone(parse_filterlog(ICMP).destination_port);self.assertIsNone(re.search(PORTS,ICMP));self.assertIsNotNone(re.search(ADDRESSES,ICMP))
    def test_bad_family_ip_port_or_unrelated(self):
        for x in (IP4.replace('8.8.8.8','2001:db8::1'),IP4.replace('8.8.8.8','INVALID'),IP4.replace(',443',',65536'),IP4.replace(',4,',',7,'), 'arbitrary log',IP4+'\n'+IP4):
            with self.assertRaises(FilterlogParseError):parse_filterlog(x)
    def test_report_and_redaction(self):
        r=n.summarize(data(IP4,IP6,ICMP,'SECRET RAW LINE'),START,END)
        self.assertEqual((r['received'],r['parsed'],r['unparsed']),(4,3,1));self.assertFalse(r['limit_reached']);self.assertEqual(r['counts']['blocked_sources'],[{'name':'8.8.8.8','count':2}]);self.assertEqual(r['counts']['blocked_ports'],[{'name':'udp/443','count':1}]);self.assertEqual(r['counts']['countries_pass'],[{'name':'US','count':1}]);self.assertNotIn('SECRET',json.dumps(r));self.assertNotIn('192.0.2.20',json.dumps(r))
    def test_private_geo_excluded(self):
        r=n.summarize(data(IP4.replace('8.8.8.8','192.168.1.1')),START,END);self.assertEqual(r['counts']['countries_block'],[])
    def test_limit_empty_and_invalid_loki(self):
        self.assertEqual(n.summarize(data(),START,END)['parsed'],0)
        self.assertTrue(n.summarize(data(*([IP4]*n.LIMIT)),START,END)['limit_reached'])
        with self.assertRaises(ValueError):n.summarize(data(*([IP4]*(n.LIMIT+1))),START,END)
        with self.assertRaises(ValueError):n.summarize({'status':'error'},START,END)
    def test_fixed_query_and_http_failure(self):
        with patch.object(n.time,'time',return_value=END),patch.object(n,'request',return_value=(200,json.dumps(data(IP4)).encode())) as req:
            self.assertEqual(n.firewall_report({'configured':True},1)['parsed'],1)
            args=req.call_args.args;self.assertEqual(args[:2],('loki',3100));self.assertEqual(parse_qs(urlsplit(args[2]).query)['limit'],['1000']);self.assertEqual(parse_qs(urlsplit(args[2]).query)['query'],[n.SELECTOR])
        with patch.object(n,'request',return_value=(503,b'secret')):
            with self.assertRaises(ValueError):n.firewall_report({'configured':True},1)
    def test_alloy_optional_geo_no_ip_labels(self):
        self.assertNotIn('stage.geoip',config());self.assertIn('stage.geoip',config(geoip=True));self.assertIn('geoip_country_code',config(geoip=True));self.assertNotIn('source_ip =',config().split('stage.labels')[1].split('stage.structured_metadata')[0]);self.assertIn('source_ip =',config().split('stage.structured_metadata')[1])
    def test_dashboard_layout_and_geo_opt_in(self):
        for geo in (False,True):
            d=security.dashboard(geo);p=d['panels'];self.assertEqual(sum(x['type']=='geomap' for x in p),2 if geo else 0);self.assertEqual(len({x['id'] for x in p}),len(p))
            for a,b in itertools.combinations(p,2):
                x,y=a['gridPos'],b['gridPos'];self.assertFalse(x['x']<y['x']+y['w'] and y['x']<x['x']+x['w'] and x['y']<y['y']+y['h'] and y['y']<x['y']+x['h'])
        self.assertNotEqual(security.dashboard()['uid'],security.dashboard(True)['uid']);self.assertNotIn('Firewall · erlaubt', [x['title'] for x in v4.dashboard()['panels']]);self.assertIn('Firewall · erlaubt',[x['title'] for x in v4.dashboard(seen={'loki/filterlog'},fresh={'loki/filterlog'})['panels']]);self.assertNotIn('${action:regex}',json.dumps(v4.dashboard(seen={'loki/filterlog'})))

class SecurityAPI(unittest.TestCase):
    setUp=test_control_v5.ControlTests.setUp
    tearDown=test_control_v5.ControlTests.tearDown
    call=test_control_v5.ControlTests.call
    def test_auth_csrf_and_job(self):
        h={'X-Bocki-Action':'1'};self.assertEqual(self.call('/api/network-security',auth=False)[0],401);self.assertEqual(self.call('/api/jobs',{'kind':'firewall-report','hours':1})[0],403);self.assertEqual(self.call('/api/jobs',{'kind':'firewall-report','hours':True},h)[0],400)
        with patch('aio.app.firewall_report',return_value=n.summarize(data(IP4),START,END)):
            self.assertEqual(self.call('/api/jobs',{'kind':'firewall-report','hours':1},h)[0],202)
            deadline=time.monotonic()+2
            while self.manager.operation_lock.locked() and time.monotonic()<deadline:time.sleep(.01)
        r=json.loads(self.call('/api/network-security')[2]);self.assertEqual(r['status'],'succeeded');self.assertEqual(r['report']['parsed'],1)
