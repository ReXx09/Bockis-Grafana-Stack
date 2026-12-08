# Bocki Adaptive V4 – Preview (AIO 0.4.0-preview)

## Umfang

Eine adaptive, AIO-verwaltete Homelab-Übersicht neben V1–V3. Kein Upgrade von Grafana 11.5.2, keine neuen Pflichtcontainer, keine Änderung der Datenbank oder der alten Dashboard-UIDs. Verwendet die klassische Grafana-HTTP-API und das native JSON-Raster, nicht das Grafana-12/13-Dynamic-Layout. Änderungen werden serverseitig publiziert; ein geöffnetes Dashboard muss bei Layoutänderungen neu geladen werden.

| Modul | Erkennung |
|---|---|
| Speicher | `disk/used_percent` |
| Netzwerk | `net/bytes_recv`, `net/bytes_sent` |
| SMART | `smart_device/health_ok`, `smart_device/temp_c` |
| Docker | `docker/n_containers_running`, `docker/n_containers_stopped`, Container-CPU/RAM |
| Temperaturen | `temp/temp`, `cpu_temperature/value` |
| USV | `apcupsd` oder `upsd`: Batterie, Last, Restlaufzeit, Eingangsspannung; NUT optional `real_power` |
| Uptime Kuma | `prometheus/monitor_status`, `prometheus/monitor_response_time` |
| Firewall | Loki: `source="opnsense",service="filterlog"` |

CPU, RAM, Uptime und Lebenszeichen bleiben Basis-Panels. Die Erkennung erfolgt anhand tatsächlich empfangener Metrikfelder über alle Hosts. Sie erkennt keine physisch angeschlossene Hardware ohne Datenerfassung und kennt keine einzelnen Geräteinventare. Die Hostvariable filtert Messwerte, nicht die Modulsichtbarkeit. Loki-Logs sind nicht nach der Influx-Hostvariable gefiltert.

## Aktivierung auf Unraid

1. AIO-Appdata und Grafana-Daten sichern (für konsistente SQLite-Backups Grafana kurz stoppen oder SQLite-Backup verwenden). Bestehende Containerkonfiguration sichern.
2. Im entpackten Repository ein lokales Manager-Image bauen, falls Docker auf dem Build-Host verfügbar ist:

   ```sh
   docker build -f aio/Dockerfile -t bockis-grafana-aio:0.4.0-preview .
   ```

3. Nur den AIO-Manager über die bestehende Unraid-Containerkonfiguration mit diesem lokalen Image neu erstellen. Bind-Mounts, Umgebungsvariablen, Port und Containername beibehalten. Das Image muss auf dem Unraid-Host verfügbar sein (ggf. docker save/load). Nicht den gesamten Stack neu installieren. Die GHCR-Version 0.4.0-preview wurde noch nicht veröffentlicht. Der Workflow würde sie bei einem entsprechenden Push bauen; nicht ungeprüft auf master pushen.
4. AIO-WebUI auf Port 8800 öffnen → **Dashboard V4** → Automatische Aktualisierung aktivieren → Speichern / jetzt synchronisieren.
5. Status und mögliche Fehlermeldungen prüfen, dann V4 in Grafana öffnen. Datenquellen müssen `InfluxDB` und `Loki` heißen bzw. diese UIDs besitzen. Das Dashboard hat die UID `bocki-adaptive-v4`.
6. Zum Abschalten die Automatik deaktivieren und speichern. Der zuletzt veröffentlichte Stand bleibt in Grafana bestehen. Alternativ den Manager auf das vorige Image zurückstellen; die älteren Dashboards bleiben verfügbar. Manuell das V4-Dashboard löschen, falls nicht mehr gewünscht (zuerst Automatik deaktivieren).

## USV – APC oder NUT

Die neuen Panels erfordern eine erreichbare Datenerfassung. Kein automatischer Netzwerk-Scan, keine ungefragte Änderung laufender Agenten. Im Telegraf-Reiter die bestehende Konfiguration sichern und **einen** passenden optionalen Block ergänzen, falls nicht schon eingerichtet:

```toml
# APC – Beispieladresse ersetzen
[[inputs.apcupsd]]
  servers = ["tcp://192.168.1.10:3551"]
  timeout = "5s"
```

oder:

```toml
# NUT – Beispieladresse ersetzen
[[inputs.upsd]]
  server = "192.168.1.10"
  port = 3493
  force_float = true
```

NUT-Benutzer/Passwort nur bei Bedarf aus der eigenen Konfiguration ergänzen. Ports nicht ins Internet freigeben. `127.0.0.1` bezeichnet bei Bridge-Netzwerk den Telegraf-Container, nicht den Unraid-Host. Nach dem Speichern startet der vorhandene Telegraf-Manager den Agenten neu; Logs auf Fehler prüfen. Sobald die Daten ankommen, im V4-Reiter synchronisieren. Das USV-Modul benötigt keine zusätzlichen Grafana-Plugins. `time_left_ns` wird in Sekunden umgerechnet; Last in Prozent ist keine Leistung in Watt. `upsd/real_power` wird nur bei tatsächlich vorhandenem Feld dargestellt; keine geschätzten Stromkosten.

## Zustände und Betrieb

- Automatisch: einmal erkannte Felder und Module werden dauerhaft gespeichert. Nie erkannte Module sind ausgeblendet (nicht gleichbedeutend mit physisch nicht vorhanden).
- An: Modul bleibt auch ohne bekannte Felder sichtbar, mit Hinweis statt erfundener Daten.
- Aus: Modul und zugehörige Panels werden beim Synchronisieren aus dem Raster entfernt, Daten bleiben erhalten.
- InfluxDB-Fenster für Erkennung: 15 Minuten, Loki-Fenster: 24 Stunden. Neue Abfrage alle 5 Minuten; manuell sofort möglich. Keine neuen Logs sind kein Beweis für einen Firewall-Ausfall. Bei nicht erreichbarer Datenquelle werden bekannte Module nicht vergessen.
- Registry `/data/adaptive-v4.json` (atomar geschrieben, Zugriffsrechte 0600 beim Erzeugen), auch im Konfigurationsbackup. Eine beschädigte Registry wird nicht automatisch zurückgesetzt. Ausgebaute Hardware bleibt bekannt, bis das Modul explizit ausgeschaltet wird. Kein automatisches Vergessen nach Zeitablauf.
- Standardmäßig deaktiviert. Aktivierung/Modusänderung über authentifizierte AIO-API GET/POST `/api/dashboard/v4`. Bei pausierter Automatik werden Einstellungen gespeichert, aber nicht publiziert. Bei regulären Scans wird nur bei Layout-/Statusänderung publiziert. Manuelles Synchronisieren erzwingt Veröffentlichung. Bei API-Fehlern wird erneut versucht; keine Löschung fremder Dashboards. Version und Management-Tag werden vor dem Update geprüft. Eigene Anpassungen an einer Kopie mit anderer UID speichern. Wenn V4 manuell gelöscht wurde, manuell synchronisieren, um es wiederherzustellen.
- Für die Abfragen werden die vorhandenen internen Docker-Aliasse `influxdb`, `loki` und `grafana` verwendet. Grafana nutzt `/grafana` wie im AIO-Stack konfiguriert. Optional `AIO_ADAPTIVE_INFLUX_READ_TOKEN` (nur Leserecht auf dem Bucket) und `AIO_ADAPTIVE_GRAFANA_TOKEN` (Service-Account mit benötigtem Dashboard-Schreibrecht) am Manager setzen; sonst werden die bestehenden Admin-Zugangsdaten genutzt. Alte Stack-Sicherheitsprobleme bleiben bestehen. Keine neuen Ports oder privilegierten Mounts.

## Teststatus / Grenzen

`python -m unittest discover -s aio -t . -q` prüft die alte und neue Logik, alle 256 Kombinationen der acht Module, Persistenz, Status bei Ausfall, stabile IDs, API-Payload und CSV-/JSON-Erkennung mit Mocks. Kein echter Docker-Daemon/Grafana/Influx/Loki verfügbar; daher noch kein Live-Abnahmetest. Die zwei Beispiel-Dashboards unter `dashboard-imports/v4-preview/` sind statische Layouts mit eigenen UIDs, nicht mit dem AIO verbunden. Daten stammen bei Import aus der eigenen Grafana-Instanz; keine Demo-Messwerte eingebettet.

Noch nicht umgesetzt: pro-Host-Erkennung, individuelles Geräteinventar, automatisch konfigurierter USV-Agent, Ausfallerkennung pro Gerät, dedizierte Alarmregeln, Array/Parity, GPU, ZFS, GeoIP, Energieintegration und Stromkosten, Grafana-Upgrade. V4 ist eine erste adaptive Ausbaustufe, keine produktiv abgenommene Komplettversion.

## Referenzen

- https://raw.githubusercontent.com/influxdata/telegraf/v1.34.0/plugins/inputs/apcupsd/apcupsd.go
- https://raw.githubusercontent.com/influxdata/telegraf/v1.34.0/plugins/inputs/upsd/upsd.go
- https://grafana.com/docs/grafana/latest/developer-resources/api-reference/http-api/examples/legacy/create-api-tokens-for-org/
