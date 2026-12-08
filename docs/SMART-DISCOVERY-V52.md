# Bocki AIO V5.2 – Smart Discovery (Preview)

Manager-Version: `0.5.2-preview`. Basis ist V5.1.1 (`0.5.1-preview.2`). Keine Änderung an den Fachcontainer-Images oder bestehenden Dashboard-UIDs. Alle Wartungsfunktionen bleiben erhalten.

## Installation auf Unraid

1. Externe, vollständige Appdata-Sicherung erstellen. Die internen AIO-Backups sind nicht verschlüsselt und enthalten weiterhin keine vollständigen InfluxDB-/Loki-Daten.
2. Repository entpacken und im Repository-Verzeichnis ausführen:

   ```sh
   docker build -f aio/Dockerfile -t bockis-grafana-aio:0.5.2-preview .
   ```

3. Den bisherigen Manager mit dem neuen lokalen Image neu erstellen, alle Mounts, Ports, Umgebungsvariablen und die persistente `/data` beibehalten. Nicht den gesamten Stack neu installieren. Image und Update nicht auf GHCR veröffentlicht. Die Unraid-XML verweist auf den vorgesehenen künftigen GHCR-Tag; für den lokalen Test das oben gebaute Image auswählen.
4. AIO öffnen → **Geräte** → automatische Erkennung aktivieren und speichern → **Jetzt erkennen**. Im Job-Verlauf den erfolgreichen Abschluss prüfen, anschließend Geräteansicht öffnen.
5. Falls keine Hosts erscheinen, InfluxDB-Bucket, Organisation, Token und Telegraf-Metriken überprüfen. Vorzugsweise `AIO_ADAPTIVE_INFLUX_READ_TOKEN` mit reinen Leserechten verwenden. Die bestehende Admin-Token-Rückfalllogik wurde für Kompatibilität beibehalten.

## Funktionsweise

- Opt-in. Nach Aktivierung Abfrage alle 300 Sekunden; bei belegter Verwaltungssperre erneuter Versuch nach 10 Sekunden. Manueller Scan ist ein persistenter Wartungsjob.
- Das Inventar liest die jeweils letzte Messzeit für bekannte Feldverträge pro `host` aus dem konfigurierten InfluxDB-2.x-Bucket (15-Minuten-Fenster). Es scannt keine IP-Adressen und installiert keine Agenten.
- `inventory-v52.json` speichert Hostnamen und bekannte Felder mit letztem Zeitstempel atomar. Die Datei wird in neue geprüfte AIO-Backups aufgenommen; automatische Inventar-Wiederherstellung ist nicht implementiert.
- Aktuelle Metriken: mindestens ein bekanntes Feld in den letzten 15 Minuten. Veraltet: kein bekanntes Feld in diesem Zeitfenster. Teilweise veraltet (Modul): ein Teil zuvor bekannter Felder fehlt. Nicht prüfbar: Quelle nicht erreichbar, Erkennung pausiert oder letzte erfolgreiche Abfrage älter als zehn Minuten. Ein veralteter Messwert beweist keinen physischen Geräteausfall.
- Bei einer fehlgeschlagenen Abfrage bleiben alle bekannten Geräte erhalten. Ein erfolgreiches leeres Ergebnis entfernt sie ebenfalls nicht. Bei einer Änderung von Organisation/Bucket wird das alte Inventar ausgeblendet und erst nach einer erfolgreichen Abfrage der neuen Quelle ersetzt. Vor einem solchen Wechsel Sicherung erstellen. Eine beschädigte Inventardatei wird nicht automatisch überschrieben.
- Maximal 512 bekannte Hostnamen; Überschreitung führt zu einem Fehler statt einer unvollständigen Inventar-Aktualisierung. Hostnamen müssen eindeutig sein; gleiche `host`-Tags werden zusammengefasst. Rollenhinweise basieren nur auf Namenskonventionen, nicht auf erkannter physischer Hardware.
- Module: System (CPU/RAM/Uptime), Speicher, Netzwerk, SMART, Docker, Temperatur, USV (APC/NUT) und Uptime Kuma, sofern die bestehenden V4-Metrikfelder mit Host-Tag vorliegen. Die Module bezeichnen Messquellen, nicht unbedingt einzelne physische Geräte. Insbesondere können USV- oder Kuma-Metriken von einem sammelnden Host stammen.
- Loki-Filterlogs besitzen im bisherigen Stack keine zuverlässige Host-Zuordnung. Firewall-Logs bleiben stackweit. Die Grafana-Verknüpfung erscheint bei veröffentlichtem V4 und bekanntem Uptime-Feld; sie setzt den vorhandenen Hostfilter. Das adaptive V4-Layout bleibt **stackweit**, nicht pro Host. Die Linkfunktion ist kein Live-Nachweis, dass das Dashboard in Grafana noch existiert.

## Agent-Vorlagen

Unter Geräte → Neuen Telegraf-Agent vorbereiten. Drei native Linux-Profile: System/Netzwerk, zusätzlich Speicher, zusätzlich Docker. Keine automatische Installation, keine Änderung bestehender Agenten. Bei Docker ist Socket-Zugriff sicherheitskritisch; nur auf vertrauenswürdigen Hosts verwenden. Native Installation empfohlen; Container benötigen für korrekte Host-Metriken weitere Mounts.

1. Eindeutigen Hostnamen wählen und `telegraf.conf` herunterladen.
2. Auf dem Zielgerät Telegraf installieren und die vorhandene Konfiguration sichern. Vorlage prüfen und bei Bedarf anpassen.
3. In der Umgebung des Telegraf-Dienstes `INFLUX_URL` (erreichbare HTTPS-Adresse), `INFLUX_WRITE_TOKEN` (separater Token mit Schreibrechten auf den Ziel-Bucket), `INFLUX_ORG` und `INFLUX_BUCKET` bereitstellen. Keine Admin-Tokens auf Remote-Geräte verteilen. TLS und sichere Netzfreigabe selbst konfigurieren; keine ungeschützten Datenbankports ins Internet öffnen.
4. Telegraf-Konfiguration testen und Dienst starten. Im AIO einen neuen Scan auslösen, sobald Daten in InfluxDB angekommen sind.

Die Vorlagen enthalten ausschließlich Platzhalter, keine echten Zugangsdaten. Sie enthalten keine SMART-, NUT- oder GPU-Konfiguration, da diese von der Hardware/Installation abhängen.

## API

Authentifizierte GET `/api/inventory`; POST `/api/inventory` mit `{"enabled":true}`; POST `/api/jobs` mit `{"kind":"inventory-scan"}`; POST `/api/inventory/agent-template` mit `{"host":"raspi-01","profile":"basic"}`. Schreibende Requests benötigen wie bisher `X-Bocki-Action: 1` und unterliegen der Verwaltungssperre. Keine Remote-Aktionen durch Discovery.

## Prüfung / offene Punkte

`python -m unittest discover -s aio -t . -q` (104 Tests), `node --check aio/web/control.js`. Der bestehende HTTP-Testhelfer wartet bei synchronen Aktionen auf die Freigabe der Verwaltungssperre, um sporadische Konflikte bei unmittelbar folgenden Testrequests zu vermeiden. Die produktive Sperre bleibt unverändert.

Der Workflow `test-discovery.yml` ist für einen echten Test gegen einen temporären InfluxDB-2.7-Container vorbereitet, hier jedoch nicht ausgeführt. Lokale Tests verwenden simulierte Antworten und echte temporäre Inventardateien. Kein Docker-Socket, kein Live-Test mit Nutzerhardware, keine Veröffentlichung. Die Weboberfläche wird in Chromium mit simulierten API-Antworten geprüft. Nächste Schritte: Gerätealias und Inventarbereinigung, eigene dynamische Dashboards pro Host, Unraid-Array/Parität/ZFS/GPU-Erfassung, Stack-Installationsprofile und Stack Doctor. Automatisches Container-Rollback bleibt gesperrt.
