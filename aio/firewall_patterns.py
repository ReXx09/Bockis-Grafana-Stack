"""Shared RE2 patterns for query-time and Alloy extraction of PF CSV bodies."""
PREFIX = r'^(?:[^\n]*filterlog:[ ]*)?-?[0-9]+,[^,]*,[^,]*,[^,]*,'
HEADER = PREFIX + r'(?P<interface>[^,]+),[^,]*,(?P<action>pass|block|reject|match|nat|rdr),(?P<direction>in|out),'
# IPv4: protocol number before text; IPv6: text before number.
V4 = HEADER + r'(?P<family>4),(?:[^,]*,){7}(?P<protocol>[^,]+),[^,]*,(?P<source_ip>[^,]+),(?P<destination_ip>[^,]+)(?:,|$)'
# Seven fields before protocol text: tos,ecn,ttl,id,offset,flags,protocol-id.
V6 = HEADER + r'(?P<family>6),(?:[^,]*,){3}(?P<protocol>[^,]+),[^,]*,[^,]*,(?P<source_ip>[^,]+),(?P<destination_ip>[^,]+)(?:,|$)'
PORTS = HEADER + r'(?:4,(?:[^,]*,){7}(?i:tcp|udp),[^,]*,|6,(?:[^,]*,){3}(?i:tcp|udp),[^,]*,[^,]*,)[^,]+,[^,]+,(?P<source_port>[0-9]+),(?P<destination_port>[0-9]+)(?:,|$)'
COMMON = HEADER + r'(?P<family>[46]),'
ADDRESSES = HEADER + r'(?:4,(?:[^,]*,){9}|6,(?:[^,]*,){6})(?P<source_ip>[^,]+),(?P<destination_ip>[^,]+)(?:,|$)'
