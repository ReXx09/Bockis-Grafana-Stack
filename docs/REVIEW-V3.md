# Bocki Grafana Stack – Review und Dashboard V3

Basis: hochgeladener Repository-Snapshot `d1afb91d6076d2ef30c50fa7740491663306f15d`, AIO 0.3.51. V3 ist ein neuer Dashboard-Entwurf, kein veröffentlichtes AIO-Release. Die vorhandenen Dashboards bleiben absichtlich unverändert.

## Schnellstart (empfohlen: zuerst manueller Import)

1. In Grafana die vorhandenen Dashboards exportieren bzw. sichern.
2. Unter Dashboards > New > Import die vier JSON-Dateien aus dem separaten Importpaket importieren. Jede hat eine eigene UID (`bocki-*-v3`), damit die bisherigen Dashboards erhalten bleiben.
3. Unter Connections > Data sources prüfen: InfluxDB (UID `InfluxDB`, Flux, korrekte Organisation und Default Bucket) und Loki (UID `Loki`). Bei abweichenden UIDs die JSON-Dateien vor dem Import anpassen. Die Datenquelle und ihr Default Bucket müssen funktionieren.
4. Zunächst `Bocki V3 · Homelab` öffnen, Zeitbereich z. B. letzte 6 Stunden wählen, Host-Auswahl und Datenquellen prüfen. Die Navigation führt zu den drei Detail-Dashboards, sofern importiert.
5. Prüfen, ob `bocki-aio`, `opnsense` und Raspberry-Hosts mit Präfix `raspi` tatsächlich im Bucket vorhanden sind. Abweichende Namen in `aio/dashboards/v3.py` (roles) anpassen und neu exportieren.

Die Grafana-Datenquellen werden durch einen manuellen JSON-Import **nicht** angelegt oder geändert. Keine Container werden dabei neugestartet. Der Import ist unabhängig vom AIO-Image. Ohne Live-Messdaten sind Datenabfragen und tatsächliches Rendering nicht bestätigt.

## Inhalt der V3-Dashboards

| Dashboard | Inhalt |
| --- | --- |
| Homelab | Hostfilter, CPU/RAM/Uptime/Lebenszeichen, Verläufe, Firewall-KPIs, Dateisysteme, Netzwerk, SMART und Docker-Übersicht |
| Unraid | CPU-Threads und Sensoren, Dateisysteme, Netzwerk, SMART-Gesundheit und Temperaturen, Docker CPU/RAM und Anzahl laufender/gestoppter Container |
| Raspberry Pi | Hostfilter für raspi-Präfix, Systemverläufe, CPU-Threads, SoC-Temperatur in °C, Dateisysteme, Netzwerk |
| OPNsense | Hostmetriken, Pass/Block-Statistiken, Ereignisrate, Blockierungen nach Interface/Richtung, filterbares Logpanel |

Aktuelle Werte verwenden einen 5-Minuten-Lookback zum Ende des ausgewählten Zeitbereichs. Lebenszeichen: 24 Stunden Lookback, Alter relativ zum Ende des Zeitbereichs; Hosts ohne Daten innerhalb des Lookbacks werden nicht angezeigt, das ist keine vollständige Inventar- oder Offline-Erkennung. Warnschwellen sind Vorschläge, keine gerätespezifischen Garantien. CPU/RAM in Prozent, Netzwerk in bit/s mit Grafana-Autoskalierung, Speichertemperatur in °C, Container-RAM in Bytes. Die Raspberry-SoC-Quelle `cpu_temperature.value` liefert im nativen Agenten Milligrad; der eigenständige Docker-Raspi-Stack sammelt diesen Sensor standardmäßig nicht. Fehlende Sensoren bleiben ohne Daten, statt erfundene Werte zu zeigen.

Der Hostfilter steuert InfluxDB-Metriken, nicht die zentrale Loki-Firewall oder optionales Kuma. Die Detail-Dashboards haben eine zusätzliche feste Rollenbeschränkung, auch bei Auswahl „All“. Bei Firewall gilt: Logereignisse sind nicht eindeutige Verbindungen, und blockierte Ereignisse sind nicht automatisch ein Angriff. Die Firewall-KPIs verwenden Instant-Queries über den ausgewählten Zeitbereich. Die Labels `action`, `interface`, `direction` müssen in Loki tatsächlich vorhanden sein. Die Geomap entfällt bewusst: keine GeoIP-Datenerfassung im Repository nachgewiesen. Fehlende Logs sind nicht automatisch null Ereignisse.

## Generator und AIO-Integration

`aio/dashboards/v3.py` ist die Quelle der neuen Dashboards. Export aus dem Repository:

```sh
python -m aio.dashboards.v3 ./dashboard-imports
# Optional bei aktivierter Kuma-Integration:
python -m aio.dashboards.v3 ./dashboard-imports --uptime-kuma
```

Kuma ist standardmäßig nicht in den manuellen Exporten enthalten. Bei `--uptime-kuma` bzw. konfigurierter `uptime_kuma_url` wird es ergänzt. Die V3-Abfrage berücksichtigt `metric_version=2` (Measurement `prometheus`, Feld `monitor_status` bzw. `monitor_response_time`); Labels und Statuscodes im tatsächlichen Export kontrollieren. Die bestehenden V2-Abfragen bleiben unangetastet.

`aio/orchestrator.py` erzeugt die neuen Dateien und mountet sie bei Erstellung des Grafana-Containers. Ein Update nur des Manager-Containers ergänzt keine Bind-Mounts eines bereits laufenden Grafana-Containers. Deshalb ist für Bestandsinstallationen der manuelle Import die schonendste Methode. Für automatische Bereitstellung aus einem eigenen Build ist eine geplante Neuerstellung des Grafana-Containers mit den neuen Mounts notwendig (mit Backup). Kein komplettes Stack-Reinstall nur für ein Dashboard erzwingen. Wenn die neuen JSON-Dateien schon vorhanden sind, werden sie entsprechend der bisherigen AIO-Policy nicht überschrieben; für neue Revisionen eine explizite Backup-/Upgrade-Funktion planen. Optionales Kuma wird bei bereits vorhandener V3-Datei nicht automatisch nachgetragen.

Der Raspberry-Docker-Fallback erhält die beiden JSON-Dateien in `grafana/dashboards/` und feste Datenquellen-UIDs in der Provisioning-Datei. Bei bereits existierenden Datenquellen vorher die aktuellen UIDs und Provisioning-Auswirkungen prüfen. Bei einem eigenen Build Versions-/Release-Tags prüfen; der Snapshot behält bewusst die ursprüngliche Versionsnummer, es wurde kein Containerimage veröffentlicht.

## Technischer Review / priorisierte Maßnahmen (nicht automatisch ausgerollt)

| Priorität | Befund | Vorschlag |
| --- | --- | --- |
| P0 | AIO-Manager besitzt Docker-Socket und Basic-Auth über HTTP; `aio/app.py` protokolliert beim Start das Passwort | Nur Management-Netz/VPN, HTTPS-Reverse-Proxy, Passwort nicht loggen, Schutz vor CSRF und restriktive API-Zugriffe prüfen |
| P0 | `aio/orchestrator.py`: `chmod(0o777)`, mehrere Container laufen als Root, Telegraf privilegiert; Socket-Mount `:ro` begrenzt Docker-API-Aufrufe nicht | Dateirechte/UID/GID je Image, minimal nötige Devices/Capabilities, Socket-Proxy für reine Metrikerfassung, Manager isolieren |
| P0 | Telegraf und Grafana erhalten denselben Influx-Admin-Token; Konfigurationsdateien enthalten Geheimnisse | Admin nur Setup; getrennte Bucket-Read-/Write-Tokens, Rechte 0600 für Geheimnisse, restriktive und verschlüsselte Backups; vorhandene Tokens kontrolliert rotieren |
| P0 | Loki ohne Auth und über Port 3100 veröffentlicht; Alloy-Verwaltungsport ebenfalls veröffentlicht | Nur internes Docker-Netz bzw. gezielte LAN/VLAN-Freigaben; Syslog-UDP auf OPNsense-Quelle begrenzen, TCP/TLS prüfen |
| P1 | `aio/dashboard.py`: `flatten_dashboard_sections` addiert nur max(h), nicht max(y+h); OPNsense mischt zwei Layouts ab y=0 | V3 benutzt gemeinsamen zeilenweisen Rastergenerator; die alten Dateien bleiben aus Kompatibilitätsgründen bestehen |
| P1 | OPNsense-V2 nutzt `firewall_metrics`, `firewall_events` und Geokoordinaten; der laufende Alloy-Pfad schreibt ausschließlich in Loki | V3 nutzt Loki; GeoIP erst nach implementiertem und getestetem Enrichment |
| P1 | Alloy-RegEx erwartet `filterlog: ` und feste Feldpositionen; syslog kann den App-Namen separat liefern; IPv4/IPv6 und TCP/UDP/ICMP unterscheiden sich | Parser anhand realer anonymisierter Logs testen; `__syslog_message_app_name` per Relabeling übernehmen, getrennte Formatvarianten; IPs/Ports in Structured Metadata statt Labels belassen |
| P1 | SMART-Geräte fest kodiert, `nocheck="never"`; AIO-Telegraf hat kein explizites HOST_PROC/HOST_MOUNT_PREFIX, kein Host-Netzwerk | Host-Metriken gegen Unraid vergleichen, korrekte Host-FS-Mounts und Netzwerk-Namespace, Geräte konfigurierbar machen, Standby-schonende SMART-Abfrage testen |
| P1 | `reinstall()` entfernt Container vor Pull/Start, keine Readiness-Schranke | Images vorab ziehen, gestaffelte Neuerstellung, Health-Checks abwarten, vorherige Konfiguration/Image-ID und Rollback |
| P1 | Kopie einer laufenden Grafana-SQLite-Datei kann inkonsistent sein; kein vollständiger InfluxDB/Loki-Restore | SQLite-Backup-API bzw. kontrollierter Stopp, InfluxDB-Backup, Loki-Daten/Config sichern; Restore praktisch testen |
| P2 | Generierte JSON-Dateien werden nicht überschrieben, Grafana-UI-Änderungen werden bei geänderter Provisioning-Datei ggf. überschrieben | Versionierte Standard-Dashboards und separat editierbare Benutzerkopien; explizite Migration statt stiller Überschreibung |
| P2 | Alerting, Collector-Freshness und Ressourcenüberwachung des Stacks sind nicht umfassend provisioniert | Alerts für fehlende erwartete Hosts, Disk > 90%, SMART-Fehler, anhaltende CPU/RAM-Last, wichtige Container, fehlende Firewall-Logs; NoData/Error bewusst konfigurieren |
| P2 | Mehrere Image-Versionen und Mutable Tags; AIO und Fallback-Konfigurationen driften auseinander | Versionsmatrix, aktuelle Sicherheits-/Kompatibilitätsprüfung, reproduzierbare Builds, CI-Smoke-Test für Compose/Alloy/Grafana/Influx, Release-Workflow |

Weitere Ausbaustufe: echte Unraid-Array-/Parity-/Mover-Informationen, Pool/ZFS, USV, VM-Status. Diese benötigen zusätzliche verlässliche Metrikquellen; nicht aus gewöhnlichen `disk`- oder Docker-Metriken ableiten. Unraid-spezifische Mounts gezielt auswählen, um User-Shares und physische Disks nicht doppelt zu zählen. InfluxDB-Retention (derzeit Setup-Default 30d) und Loki (7d) an Speicherbudget anpassen, bei Bedarf Downsampling für Langzeittrends. Flux/InfluxDB 2.x beibehalten, bis eine spätere Datenbankmigration separat geplant und getestet wurde.

## Prüfung und Grenzen

```sh
python -m unittest discover -s aio -t . -q
```

43 Tests erfolgreich (37 ursprünglich, 6 neu). Geprüft: JSON-Generierung, eindeutige IDs, keine überlappenden V3-Panels, Rollenfilter, Loki-Abfrageart, Temperaturumrechnung, optionales Kuma, Provisioning und Schutz vorhandener JSON-Dateien, Gleichheit der Raspberry-Exporte. CI führt jetzt alle Tests aus. Docker, Grafana, InfluxDB, Loki und Alloy konnten im Arbeitscontainer nicht gestartet werden; keine Live-Abfragen, keine visuelle Grafana-Validierung und kein produktiver Deployment-Test. Die ursprünglichen V1/V2-Layouts und Sicherheits-/Collector-Konfigurationen wurden bewusst nicht umgebaut. Kein Zugriff auf produktives System oder Remote-Git, keine Veröffentlichung.

Referenzdokumentation:
- https://grafana.com/docs/grafana/latest/administration/provisioning/
- https://grafana.com/docs/grafana/latest/datasources/influxdb/template-variables/
- https://grafana.com/docs/grafana/latest/datasources/loki/query-editor/
- https://grafana.com/docs/alloy/latest/reference/components/loki/loki.source.syslog/
- https://docs.influxdata.com/telegraf/v1/input-plugins/disk/
- https://docs.influxdata.com/telegraf/v1/input-plugins/prometheus/
- https://github.com/influxdata/telegraf/blob/master/plugins/inputs/smart/README.md
