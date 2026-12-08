# V5.3 Stack Doctor – Preview

Manager-Version `0.5.3-preview`, auf Basis V5.2.1. Fachcontainer, V3/V4-Dashboards, Host-Dashboards und bestehende Appdata bleiben unverändert. Keine automatische Reparatur oder produktive Migration.

## Installation

1. Vollständiges externes Appdata-Backup erstellen. Die bisherigen Manager-Backups sind unverschlüsselt und enthalten weder sämtliche InfluxDB-Daten noch die gesamte Loki-Historie.
2. Repository entpacken und im Repository-Ordner ausführen:

   ```sh
   docker build -f aio/Dockerfile -t bockis-grafana-aio:0.5.3-preview .
   ```

3. Den AIO-Manager in Unraid mit dem lokalen Image neu erstellen. Alle bisherigen Mounts, Ports, Umgebungsvariablen und Container-Einstellungen beibehalten; nicht parallel zwei Manager gegen dieselbe Appdata betreiben. Die Fachcontainer müssen nicht neu installiert werden. GHCR-Tag ist im Template und Build-Workflow vorbereitet, wurde aber nicht veröffentlicht.
4. Anmelden, **Stack Doctor → Jetzt prüfen** wählen. Der Manager startet einen Job unter der bestehenden Verwaltungssperre. Bei einem Konflikt den anderen Job abschließen lassen und die Diagnose erneut starten. Die Seite fragt den Bericht alle 2,5 Sekunden ab, solange sie geöffnet ist.
5. Ergebnisse ansehen und bei Bedarf **Support-Bericht herunterladen** wählen. Ein früherer erfolgreich abgeschlossener Bericht bleibt sichtbar, wenn eine neuere Diagnose unterbrochen wurde. Prüfe deshalb Zeitstempel und Jobstatus.

## Diagnoseumfang und Status

- Einrichtung, Docker-API, Mitgliedschaft aktiver Fachcontainer im Monitoring-Netzwerk, HTTP-Bereitschaft von Grafana/InfluxDB/Loki/Alloy, stackweiter CPU-Datenfluss (2 Minuten).
- Grafana-Datenquellen: erwartete UIDs InfluxDB/Loki und deren Typ, anschließend Health-API. Fehlende UID ist ein Fehler; fehlende Berechtigung bzw. nicht unterstützte Health-API bedeutet nicht prüfbar. Grafana-Health-API-Unterstützung muss in der echten Installation getestet werden.
- OPNsense: beobachtete passende Loki-Logs im Zeitraum von 24 Stunden. Keine Logs sind ein Hinweis, kein sicherer Ausfallnachweis; Firewall-Monitoring ist optional.
- Geräteinventar: gespeicherter letzter Abfragestatus, Anzahl bekannter Hosts mit veralteten Messwerten und Module mit veralteten oder teilweise veralteten Messwerten. Kein physischer Ausfallnachweis, keine neue Inventarabfrage.
- Adaptive und Host-Dashboards: gespeicherte Registry-/Publikationszustände, kein Live-Abruf des jeweiligen Dashboards.
- Telegraf: TOML-Syntax, keine Plugin- oder Laufzeitvalidierung.
- Backup: Alter und Lesbarkeit der Manifeste (Warnung bei mehr als 7 Tagen ohne lesbares Backup), keine erneute SHA-256-Prüfung. Dafür die vorhandene Funktion Wartung → Prüfen nutzen. Backup-Zeitplan: Zustand und letzte Fehlermeldung als Status, nicht als Rohtext.

Statuswerte: `ok` (bestätigt), `warning` (Abweichung oder Handlungsbedarf), `error` (konkrete Abweichung), `unknown` (nicht prüfbar), `info` (Hinweis), `skipped` (übersprungen). Kein Gesamt-"alles gesund"-Signal aus unbekannten Zuständen ableiten.

## Support-Export und Datenschutz

Der JSON-Bericht wird ausschließlich aus fest definierten Texten, Statuswerten, Anzahlen und einem UTC-Zeitstempel sowie der Berichtsversion aufgebaut. Er enthält keine Rohlogs, API-Antworten, Fehlermeldungstexte, Hostnamen, IP-Adressen, Backup-IDs, Konfigurationen, Passwörter oder Tokens. Auch ein Datenquellen-Healthcheck mit sensitiven Antworttexten gibt diese nicht weiter. Anzahlen und Prüfzeitpunkte bleiben Betriebsdaten; Bericht vor dem Teilen kontrollieren. Kein automatischer Upload und keine Garantie vollständiger Anonymität.

Der Bericht ist im persistenten, auf 100 Einträge begrenzten Job-Verlauf gespeichert. Wenn ältere Jobs herausfallen, kann auch der letzte Diagnosebericht entfallen. Export bei Bedarf lokal sichern. Authentifizierung über die bestehende Manager-Anmeldung. Keine neue frei adressierbare Netzwerkabfrage, kein Scan, keine automatische Reparatur. HTTP Basic Auth/Docker-Socket-Risiken aus früheren Versionen bleiben bestehen.

## API

- `GET /api/doctor`: letzter Diagnosejobstatus und jüngster erfolgreicher Diagnosebericht (oder null).
- `POST /api/jobs`, JSON `{"kind":"doctor"}`, Header `X-Bocki-Action: 1`: Diagnose starten (202). Bestehende Authentifizierung und CSRF-Schutz gelten. Zusätzliche Payload-Felder werden abgelehnt. Konflikt mit einer laufenden Verwaltungsaktion: 409.

## Lokale Prüfungen

```sh
python -m unittest discover -s aio -t .
node --check aio/web/control.js
```

126 Python-Tests erfolgreich, einschließlich 11 neuer Tests für Diagnose, Fehlerklassen, Datenschutz, Job-API und Persistenz. Chromium-Oberfläche offline mit simulierten API-Antworten geprüft (Navigation, Diagnose, Tabellen, JSON-Download und mobile Breite). Browser-Netzwerkzugriff war in der Testumgebung blockiert; HTTP-API-Tests wurden separat durchgeführt. Keine echte Docker-/Grafana-/InfluxDB-/Unraid-Integration; kein Image gebaut oder veröffentlicht. Automatische Reparatur, echter Container-Austausch, Rollback, verschlüsselte Komplettsicherung, und regelmäßige automatische Diagnose bleiben offen.
