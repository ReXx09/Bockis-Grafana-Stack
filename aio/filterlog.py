"""Parser for the comma-separated OPNsense/PF filterlog payload."""

from __future__ import annotations

import csv
import io
import ipaddress
import re
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class FirewallEvent:
    action: str
    direction: str
    interface: str
    family: str
    protocol: str
    source_ip: str
    destination_ip: str
    source_port: int | None = None
    destination_port: int | None = None
    source_country: str | None = None
    source_latitude: float | None = None
    source_longitude: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class FilterlogParseError(ValueError):
    pass


def parse_filterlog(message: str) -> FirewallEvent:
    if not isinstance(message, str) or len(message) > 65536 or "\n" in message or "\r" in message:
        raise FilterlogParseError("Ungültige Logzeile")
    payload = message.split("filterlog:", 1)[-1].strip()
    try:
        fields = next(csv.reader(io.StringIO(payload), strict=True))
        if len(fields) < 9 or not fields[0].lstrip('-').isdigit():
            raise ValueError()
        action = fields[6].strip().lower()
        direction = fields[7].strip().lower()
        if action not in {"pass", "block", "reject", "match", "nat", "rdr"} or direction not in {"in", "out"}:
            raise ValueError()
        family = {"4": "ipv4", "6": "ipv6"}[fields[8].strip()]
        proto_idx, src_idx = (16, 18) if family == "ipv4" else (12, 15)
        protocol = fields[proto_idx].strip().lower()
        if not re.fullmatch(r"[a-z0-9_.-]{1,32}", protocol) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", fields[4].strip()):
            raise ValueError()
        src = ipaddress.ip_address(fields[src_idx].strip())
        dst = ipaddress.ip_address(fields[src_idx+1].strip())
        if src.version != int(fields[8]) or dst.version != src.version or '%' in str(src) or '%' in str(dst):
            raise ValueError()
        source_ip, destination_ip = str(src), str(dst)
        source_port = destination_port = None
        if protocol in {"tcp", "udp"} and len(fields) > src_idx+3:
            source_port = parse_port(fields[src_idx+2])
            destination_port = parse_port(fields[src_idx+3])
    except (ValueError, KeyError, IndexError, StopIteration, csv.Error):
        raise FilterlogParseError("Ungültiges PF-CSV-Ereignis") from None
    return FirewallEvent(
        action=action,
        direction=fields[7].strip().lower() or "unknown",
        interface=fields[4].strip() or "unknown",
        family=family,
        protocol=protocol,
        source_ip=source_ip,
        destination_ip=destination_ip,
        source_port=source_port,
        destination_port=destination_port,
    )


def validate_ip(value: str) -> None:
    try:
        ipaddress.ip_address(value)
    except ValueError as error:
        raise FilterlogParseError(f"Ungueltige IP-Adresse: {value or '<leer>'}") from error


def parse_port(value: str) -> int | None:
    value = value.strip()
    if not value or value == "-":
        return None
    try:
        port = int(value)
    except ValueError as error:
        raise FilterlogParseError(f"Ungueltiger Port: {value}") from error
    if not 0 <= port <= 65535:
        raise FilterlogParseError(f"Port ausserhalb des Bereichs: {port}")
    return port
