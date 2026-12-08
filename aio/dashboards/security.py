"""Opt-in security dashboard and query-time firewall summary for adaptive V4."""
import re
from . import v3, presentation
from ..firewall_patterns import COMMON, ADDRESSES, PORTS
SELECTOR = '{source="opnsense",service="filterlog"}'


def pipeline(pattern):
    # Prefix captures so older ingestion labels cannot collide with parsed fields.
    pattern = re.sub(r'\(\?P<([a-z_]+)>', r'(?P<fw_\1>', pattern)
    # LogQL raw string: patterns contain no backticks.
    return SELECTOR + ' | regexp `'+pattern+'` | fw_action!="" | __error__=""'


def metric(query, group=None, rate=False, top=None):
    window = '$__interval' if rate else '$__range'
    expr = ('rate' if rate else 'count_over_time')+'('+query+' ['+window+'])'
    expr = 'sum'+(' by ('+group+')' if group else '')+' ('+expr+')'
    return f'topk({top}, {expr})' if top else expr


def panels(full=False, *, adaptive=False):
    q = pipeline(COMMON)
    result=[]
    for action, title, color in [('pass','Firewall · erlaubt','green'),('block','Firewall · blockiert','red')]:
        p=v3.panel(title,metric(q+f' | fw_action="{action}"'),kind='stat',width=6,height=5,label='',datasource=v3.LOKI,instant=True,description='Protokollierte PF-Ereignisse; keine Anzahl eindeutiger Verbindungen. Keine Daten sind nicht gleich null.')
        p['fieldConfig']['defaults']['color']={'mode':'fixed','fixedColor':color}
        result.append(p)
    result.append(v3.panel('Firewall · Ereignisse/s',metric(q,'fw_action',rate=True),width=12,height=5,label='${__field.labels.fw_action}',unit='ops',datasource=v3.LOKI,min=0))
    if full or adaptive:
        for name,group,query in [('Blockierungen · Top-Interfaces','fw_interface',q+' | fw_action="block"'),('Blockierungen · Richtung','fw_direction',q+' | fw_action="block"'),('IP-Versionen','fw_family',q),('Blockierungen · Quell-IP','fw_source_ip',pipeline(ADDRESSES)+' | fw_action="block" | fw_source_ip!=""'),('Blockierungen · Zielport (TCP/UDP)','fw_destination_port',pipeline(PORTS)+' | fw_action="block" | fw_destination_port!=""')]:
            if adaptive and group not in ('fw_interface','fw_direction'):
                continue
            result.append(v3.panel(name,metric(query,group,top=10),kind='bargauge',width=12,height=7,label='${__field.labels.'+group+'}',datasource=v3.LOKI,instant=True,description='Nur protokollierte Ereignisse; Top 10. Bei sehr vielen Serien kürzeres Zeitfenster wählen.'))
        result.append(v3.panel('Firewall · Ereignisprotokoll',q if adaptive else q+' | fw_action=~"${action:regex}"',kind='logs',width=24,height=10,label='',datasource=v3.LOKI))
    return result


def dashboard(geoip=False):
    # GeoIP is a separate manual import; no map or empty optional section by default.
    sections=[('01 · Firewall-Übersicht',panels(False)),('02 · Analyse',panels(True)[3:])]
    if geoip:
        q='{source="opnsense",service="filterlog",geoip_country_code=~"[A-Z]{2}"}'
        maps=[]
        for action,title,color in [('block','Blockierte Ereignisse · Quellland','red'),('pass','Erlaubte Ereignisse · Quellland','green')]:
            p=v3.panel(title,metric(q+f' | action="{action}"','geoip_country_code'),kind='geomap',width=12,height=12,label='',datasource=v3.LOKI,instant=True,description='Nur Ereignisse mit GeoIP-Länderzuordnung. Länderzentren, keine exakten Standorte. Quell-IP kann Proxy/VPN sein.')
            p['targets'][0]['legendFormat']='{{geoip_country_code}}'
            p['transformations']=[{'id':'reduce','options':{'mode':'seriesToRows','reducers':['lastNotNull']}}]
            p['options']={'view':{'id':'zero','lat':0,'lon':0,'zoom':1},'basemap':{'type':'default','name':'Layer 0','config':{}},'controls':{'showZoom':True,'showAttribution':True,'showScale':False,'showMeasure':False,'showDebug':False},'layers':[{'type':'markers','name':title,'location':{'mode':'lookup','lookup':'Field','gazetteer':'public/gazetteer/countries.json'},'config':{'style':{'size':{'fixed':7,'min':3,'max':20},'color':{'fixed':color},'opacity':0.75,'symbol':{'fixed':'img/icons/marker/circle.svg','mode':'fixed'}}}}]}
            maps.append(p)
            maps.append(v3.panel(title+' · Anzahl',metric(q+f' | action="{action}"','geoip_country_code',top=10),kind='bargauge',width=12,height=7,label='${__field.labels.geoip_country_code}',datasource=v3.LOKI,instant=True))
        sections.insert(1,('GeoIP · optionale Länderkarte',[maps[0],maps[2],maps[1],maps[3]]))
    return {'uid':'bocki-security-geo-v541' if geoip else 'bocki-security-v541','title':'Bocki · Network & Security'+(' · GeoIP Preview' if geoip else ''),'tags':['bocki','security','v541'],'description':'PF-CSV aus Loki, IPv4/IPv6. Ereignisse, keine Verbindungszählung. GeoIP nur mit optionalem Alloy-Setup.','timezone':'browser','schemaVersion':39,'version':1,'editable':True,'refresh':'1m','time':{'from':'now-1h','to':'now'},'templating':{'list':[{'name':'action','type':'custom','label':'Logfilter','query':'pass,block,reject,match,nat,rdr','multi':True,'includeAll':True,'allValue':'pass|block|reject|match|nat|rdr','current':{'text':'All','value':'$__all'},'options':[]}]},'graphTooltip':1,'links':presentation.links(overview=True,hosts=True),'panels':presentation.modern_layout(sections)}
