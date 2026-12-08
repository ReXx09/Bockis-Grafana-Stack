"""Render Alloy 1.7-compatible filterlog processing configuration."""
import json
from .firewall_patterns import V4,V6,PORTS

def config(url='http://loki:3100/loki/api/v1/push', geoip=False):
    expressions='\n'.join('  stage.regex {\n    expression = '+json.dumps(x)+'\n  }' for x in (V4,V6,PORTS))
    geo='''
  stage.geoip {
    source = "source_ip"
    db = "/geoip/GeoLite2-City.mmdb"
    db_type = "city"
  }
  stage.labels {
    values = { geoip_country_code = "geoip_country_code" }
  }
''' if geoip else ''
    endpoint='env("LOKI_URL")' if url is None else json.dumps(url)
    return '''logging {
  level = "info"
}

loki.source.syslog "opnsense" {
  listener {
    address = "0.0.0.0:5514"
    protocol = "udp"
    syslog_format = "rfc3164"
    labels = { source = "opnsense", service = "filterlog" }
  }
  forward_to = [loki.process.filterlog.receiver]
}

loki.process "filterlog" {
'''+expressions+'''
  stage.labels {
    values = { action = "action", direction = "direction", interface = "interface", protocol = "protocol", family = "family" }
  }
  stage.structured_metadata {
    values = { source_ip = "source_ip", destination_ip = "destination_ip", source_port = "source_port", destination_port = "destination_port" }
  }
'''+geo+'''  forward_to = [loki.write.local.receiver]
}

loki.write "local" {
  endpoint {
    url = '''+endpoint+'''
  }
}
'''
