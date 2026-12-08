# V5.4.1 – Network & Security (0.5.4.1-preview)

## Installation und Upgrade

1. Vollständiges externes Appdata-Backup erstellen. Das AIO-Backup umfasst weiterhin keine vollständige Loki-/InfluxDB-Historie.
2. Manager aus dem Repository bauen:
   ```sh
   docker build -f aio/Dockerfile -t bockis-grafana-aio:0.5.4.1-preview .
   ```
3. In Unraid nur das Manager-Image ersetzen, vorhandene Mounts, Ports und Konfigurationen beibehalten. Keine Neuinstallation des Stacks nötig. Das Image wurde nicht publiziert.
4. AIO → Network & Security → Firewall-Bericht erstellen. Es müssen bereits OPNsense-Filterlogs in Loki mit `source=opnsense`, `service=filterlog` vorliegen.
5. Für neue Installationen und bewusstes erneutes Provisioning enthält der Generator den korrigierten Alloy-Parser. Eine reine Manager-Aktualisierung ändert die aktive Alloy-Konfiguration nicht. Für bestehende Installationen: aktive Alloy-Konfiguration und zugehörigen Bind-Mount identifizieren, sichern, nur nach Abgleich der eigenen Einstellungen die neue Vorlage anwenden und Alloy kontrolliert neu starten. `aio.alloy_firewall.config()` erzeugt die AIO-Variante mit festem internem Loki-Ziel. Die Dateien unter `docker/` verwenden dagegen `LOKI_URL`.

## Was ist neu?

- IPv4 und IPv6 werden anhand ihrer unterschiedlichen PF-CSV-Feldpositionen geparst. TCP/UDP-Ports nur bei entsprechendem Protokoll auslesen. Unbekannte Formate nicht erraten; fehlerhafte Zeilen werden in der Stichprobe gezählt.
- Syslog-Nachrichten mit `filterlog:`-Präfix und bereits extrahierte CSV-Bodies sind unterstützt. RFC3164/UDP bleibt die vorhandene Transportkonfiguration. Andere Syslog-Formate sind nicht getestet.
- In Alloy sind Quell-/Ziel-IP und Ports weiterhin strukturierte Metadaten, keine indexierten Loki-Labels. Niedrig-kardinale Attribute sind Aktion, Richtung, Interface, Protokoll und IP-Familie.
- Der adaptive V4-Generator verwendet nun Query-Time-Parsing für Firewall-Status, Ereignisrate, Interfaces, Richtung und Logs. Bei nicht erkanntem Modul bleibt die Sektion ausgeblendet. Bereits bekannte Module bleiben im Fehlerfall sichtbar. Erfordert aktivierte V4-Automatik bzw. Synchronisierung.
- Die neue AIO-Ansicht nutzt den persistenten Job-Manager. Kein automatischer Eingriff in Firewall oder Container.

## AIO-Berichte und Datenschutz

GET `/api/network-security` (authentifiziert) liefert den letzten Jobstatus und letzten erfolgreichen Bericht. POST `/api/jobs` mit `{"kind":"firewall-report","hours":1}` (auch 6 oder 24 Stunden; Authentifizierung und CSRF-Header erforderlich) startet die Auswertung. Es werden höchstens 1.000 **neueste** Logzeilen abgefragt. Ist das Limit erreicht, kann der Bericht unvollständig sein. Ein fehlgeschlagener Job wird nicht als Nullwert dargestellt. Die Auswertung zählt protokollierte Ereignisse, nicht eindeutige Verbindungen, Angriffe, Bytes oder Pakete aller Interfaces. Portstatistiken sind TCP/UDP; Toplisten sind auf zehn Werte pro Kategorie begrenzt. Keine Rohlogs im Bericht; die Top-Quell-IP-Adressen und aggregierte Daten werden allerdings im lokalen `jobs-v51.json` gespeichert (bis zu 100 Jobs). Geschützten Speicher und HTTPS/VPN verwenden. Der Stack-Doctor-Supportbericht bleibt davon getrennt. Es erfolgt kein externer IP-Lookup und kein automatischer Upload. Keine GeoIP-Daten bei privaten Quellen in der AIO-Auswertung.

## Grafana-Import

Unter `dashboard-imports/v541-preview/` befinden sich zwei native Grafana-JSON-Dateien mit separaten UIDs:

- `bocki-security-v541.json`: normale Firewall-Ansicht mit Ereigniszahlen, Rate, Interface/Richtung, IP-Version, Top-Quell-IP, Zielports und Logfilter.
- `bocki-security-geo-v541.json`: optionale Version mit zwei Geomap-Panels (erlaubte/blockierte Ereignisse nach Quellland) und Länder-Toplisten.

Grafana → Dashboards → New → Import → JSON laden. Datenquelle UID `Loki` prüfen. Alte Dashboards bleiben erhalten. Die Basisvariante hat keine leeren GeoIP-Panels. Die neue GeoIP-Variante ist ein **manueller, optionaler Import**, keine automatisch verwaltete V4-Sektion. Der AIO-Bericht blendet die Ländertabelle aus, wenn keine angereicherten Stichproben vorhanden sind.

Die Grafana-LogQL-Zählungen beziehen sich auf das gewählte Zeitfenster, nicht auf die AIO-Stichprobe. Top-IP-/Port-Abfragen sind rechenintensiver und können bei zu vielen Serien an Loki-Limits scheitern; kurzes Zeitfenster wählen. Die Abfragen parsen die vorhandenen Rohzeilen zur Abfragezeit, auch wenn alte Ingestion-Labels fehlen. Top-Zielport in Grafana kombiniert TCP und UDP nach Portnummer; AIO trennt sie. Bei abweichenden PF-Formaten kann es Unterschiede zur strengeren AIO-Validierung geben.

## Optionale GeoIP-Einrichtung

1. Eine rechtmäßig bezogene, aktuelle MaxMind GeoLite2-City-MMDB-Datei bereitstellen (nicht Bestandteil dieses Repositorys). Lizenzbedingungen und Updates beachten.
2. Datei schreibgeschützt als `/geoip/GeoLite2-City.mmdb` in Alloy einbinden. Der Manager installiert die Datei und den Mount nicht automatisch. Vor Änderung aktive Konfiguration und Mounts sichern.
3. `docker/unraid/logging/alloy-geoip-example.alloy` als Vorlage verwenden. AIO-Variante mit internem Ziel erzeugen: `python -c 'from aio.alloy_firewall import config; print(config(geoip=True), end="")'`. Die Vorlage mit `env("LOKI_URL")` erfordert korrekte Umgebungsvariable. Konfiguration auf einer Testinstanz prüfen, dann Alloy neu laden/starten. Reprovisioning durch den AIO kann manuell geänderte Alloy-Dateien überschreiben: GeoIP-Variante außerhalb des generierten Ordners sichern.
4. Neue Logs in Grafana Explore überprüfen: `{source="opnsense",service="filterlog",geoip_country_code=~"[A-Z]{2}"}`. Nur neue angereicherte Logs tragen Länderkennungen; alte Daten werden nicht rückwirkend angereichert.
5. Erst danach GeoIP-Dashboard importieren. Die Weltkarten verwenden Länderzentren, keine exakten Standorte. Markerfarbe unterscheidet blockiert/erlaubt. Bei abweichendem Grafana-Datenframe die Query-Legende auf `{{geoip_country_code}}`, Transformation Reduce / Series to rows / Last not null und Geomap Location Mode Lookup / Field / Countries einstellen. Geomap-Basiskarten können je nach Grafana-Konfiguration externe Kacheln laden; bei Bedarf interne Karten konfigurieren.

GeoIP ist keine Angriffs- oder Identitätsfeststellung. VPN, NAT, Proxy und interne Quellen beeinflussen die Zuordnung. Insbesondere bei ausgehenden Logs ist das Quellland häufig lokal bzw. nicht zuordenbar.

## Validierung und Grenzen

Lokal: 148 erfolgreiche Python-Tests, JavaScript-Syntax, Go/RE2-RegEx-Kompilierung und JSON/XML/YAML-Strukturprüfung. Chromium-Ansicht mit simulierten API-Antworten geprüft (auch GeoIP-Ausblendung und mobile Breite 390 px). Direkte Browsernavigation war in der Testumgebung blockiert, daher Offline-Test. Ein ResourceWarning aus einem SQLite-Test wurde beobachtet; alle Tests bestanden. Der neue Workflow `.github/workflows/test-firewall.yml` ist für einen isolierten Loki-3.4.2-/Alloy-v1.7.5-Test vorbereitet; er wurde hier nicht ausgeführt (kein Docker-Socket). Geomap-Transformation, MMDB, echte OPNsense-Logs und produktiver Unraid-Betrieb sind nicht live validiert. Kein automatischer GeoIP-Download, keine GeoIP-Map im V4-Hauptdashboard, keine neue WAN-/LAN-Byte-Zuordnung (bestehende Interface-Metriken bleiben), keine automatische Alarmprovisionierung und kein produktiver Update-/Rollback-Worker.

Referenzen: [PF-CSV-Feldformat](https://docs.netgate.com/pfsense/en/latest/monitoring/logs/raw-filter-format.html), [Alloy loki.process](https://grafana.com/docs/alloy/latest/reference/components/loki/loki.process/), [Grafana Loki Geomap Workshop](https://grafana.github.io/loki-workshop/lab2/create-dashboard/).
