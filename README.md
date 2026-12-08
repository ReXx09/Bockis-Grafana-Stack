# Bockis Grafana Stack – AIO Control Center V5.5 Preview

Neue responsive Manager-Oberfläche, Dienstebereitschaft, erste Absicherung und adaptive V4-Dashboards. Die bestehenden Fachcontainer und Dashboard-UIDs bleiben unverändert. Keine automatische produktive Migration.

- [V5.0: Installation, Änderungen, Grenzen](docs/CONTROL-V5.md)
- [Adaptive V4: Module und Datenerkennung](docs/ADAPTIVE-V4.md)
- [V3 Review und Import](docs/REVIEW-V3.md)
- [AIO-Manager](aio/README.md)

```sh
python -m unittest discover -s aio -t . -q
node --check aio/web/control.js
```

## V5.1 Safe Operations Preview

[Einrichtung und Grenzen der Wartungsfunktionen](docs/SAFE-OPERATIONS-V51.md).

## V5.1.1 – Wartungsautomatik

[Backup-Zeitpläne, Aufbewahrung und Update-Preflight](docs/MAINTENANCE-V511.md). Container-Austausch bleibt gesperrt.

## V5.2.1 – Adaptive Hardware Monitoring

- Eigene adaptive Dashboards pro erkanntem Host mit festem Host- und Bucketfilter.
- Optional NVIDIA, ZFS, Unraid-Array, Lüfter und gemessene Energie.
- Native Collector-Vorlagen; keine automatische Installation oder Hardware-Steuerung.
- [Installation und Grenzen](docs/HARDWARE-V521.md).

## V5.2 – Smart Discovery

[Geräteinventar, Host-Metriken, Agent-Vorlagen und Grenzen](docs/SMART-DISCOVERY-V52.md).

## V5.4 – Monitoring Plus

Optionales Energie- und Stromkosten-Reporting pro Host/Zähler mit Messabdeckung und Reset-Erkennung. Lesende Grafana-Alerting-Übersicht, ohne automatische Änderungen an Regeln oder Kontaktpunkten. Siehe [Monitoring Plus](docs/MONITORING-PLUS-V54.md).

## V5.3 – Stack Doctor

[Diagnose, Support-Bericht, Installation und Grenzen](docs/STACK-DOCTOR-V53.md).

## V5.4.1 – Network & Security

[Firewall-Analyse, IPv4/IPv6, optionales GeoIP und Grafana-Import](docs/NETWORK-SECURITY-V541.md). Keine zusätzliche Pflichtkomponente; GeoIP erfordert eine lokale MMDB-Datei und manuelle Einrichtung.

## V5.5 – Multi-Host

[Host-Modulsteuerung und schreibgeschützte Installationsplanung](docs/MULTI-HOST-V55.md). Bestehende Dashboards bleiben erhalten; die Profilinstallation selbst ist noch nicht implementiert.

### V5.6 Security Hardening (Preview)

Neues Security Center, lokales Audit-Protokoll, optionale separate InfluxDB-Tokens und interne Loki-/Alloy-HTTP-Ports bei neuen Containern. Siehe [Security Hardening V5.6](docs/SECURITY-HARDENING-V56.md) für Installation, manuelle Migration und Einschränkungen. Keine automatische Token-Rotation oder Änderung bestehender Container-Freigaben.
