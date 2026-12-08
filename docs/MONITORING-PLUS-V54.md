# V5.4 – Monitoring Plus (0.5.4-preview)

Auf Basis von V5.3. Keine Änderungen der Fachcontainer, bestehenden Dashboard-UIDs, Hardware-Collector oder Installationsprofile. Kein automatischer Versand von Benachrichtigungen. Keine neuen Python- oder JavaScript-Abhängigkeiten.

## Installation

1. Vollständiges externes Appdata-Backup anfertigen; die AIO-Sicherungen enthalten weiterhin keine vollständigen InfluxDB- und Loki-Daten.
2. Repository entpacken und im Repository-Root ausführen:

   ```bash
   docker build -f aio/Dockerfile -t bockis-grafana-aio:0.5.4-preview .
   ```

3. Nur den AIO-Manager in Unraid mit diesem lokalen Image neu erstellen. Alle vorhandenen Mounts, Ports und Umgebungsvariablen beibehalten. Nicht den gesamten Stack neu installieren.
4. In der Weboberfläche **Monitoring Plus** öffnen. Tarifeingabe optional; Bericht erstellen.

## Energie-Messdaten

Die bisherige V5.2.1 unterstützt bereits `bocki_energy/power_w` und `bocki_energy/energy_kwh_total` in Host-Dashboards. V5.4 wertet ausschließlich kumulative kWh-Zähler aus. Eine USV-Last in Prozent ist keine Leistungsmessung; auch Leistung in Watt wird nicht zur Verbrauchsberechnung integriert. Für Verbrauch ist ein echter Zähler nötig, den ein externer Agent an InfluxDB sendet. Keine Hardware wird automatisch installiert.

Beispiel für **fiktive** Influx Line Protocol-Messpunkte (nicht auf das Produktivsystem schreiben):

```text
bocki_energy,host=unraid-demo,meter=main energy_kwh_total=1234.50,power_w=142.0
bocki_energy,host=unraid-demo,meter=main energy_kwh_total=1234.52,power_w=145.0
```

Jede Zählerserie braucht eindeutige `host`- und `meter`-Tags und genau eine Influx-Serie pro Paar. Einheit kWh, monoton kumulativ, außer bei Reset. Für verlässliche Abdeckung spätestens alle 10 Minuten messen. Die beiden Beispielzeilen sind bei unterschiedlichen Zeitpunkten zu schreiben.

### Berechnung

- Rollierende Zeitfenster 1, 6 und 24 Stunden, UTC gespeichert, lokale Zeitzone im Browser angezeigt. Keine Kalender-Tages-/Monatsabrechnung.
- Differenzen zwischen benachbarten Messpunkten derselben Serie. Nur nichtnegative Differenzen mit Abstand maximal 600 Sekunden werden addiert. Abfall des Zählerstands zählt als Reset; die betroffene Differenz entfällt. Auch längere Lücken werden ausgelassen. Ein unerkannter Reset zwischen Messpunkten bleibt möglich.
- Keine Extrapolation an Fenstergrenzen, kein Schätzwert bei fehlenden Daten. Bei nur einem Messpunkt ist der Verbrauch unbekannt, nicht null. Eine tatsächlich unveränderte Zählerserie darf 0 ergeben.
- Messabdeckung = Dauer der akzeptierten Intervalle / gewähltes Fenster. `observed` ab 99 % Abdeckung, `partial` darunter; auch 99 % sind keine vollständige Abrechnung. Doppelte Zeitpunkte oder mehrere Serien mit demselben Host/Zähler ergeben `ambiguous`, ohne Kosten/Verbrauch.
- Kosten = beobachtete kWh × im Bericht gespeicherter, optionaler Tarif in EUR/kWh (0–10, bis zu vier Nachkommastellen). Leer = keine Kosten; 0 = kostenlos. Kein Grundpreis, keine Tarifhistorie, keine Prognose. Tarifänderungen gelten erst für einen neuen Bericht.
- Berichte pro Zähler, keine automatische Summe: Haupt- und Unterzähler können sich überschneiden. Zeitfenster und Tarif sind im historischen Bericht sichtbar.
- Abfragegröße begrenzt (4 MiB durch bestehende HTTP-Hilfsfunktion, 50.000 Punkte, 128 Zähler). Bei Überschreitung kürzeres Fenster verwenden. Fehlgeschlagene Jobs behalten den vorherigen erfolgreichen Bericht sichtbar und kennzeichnen den neuesten Job als Fehler.
- Dieselbe bestehende InfluxDB-Leseautorisierung wie Discovery; `AIO_ADAPTIVE_INFLUX_READ_TOKEN` bevorzugt. Bestehender Admin-Token-Fallback bleibt erhalten, separate eingeschränkte Tokens empfohlen.

## Alerting Center

Manueller lesender Job nutzt Grafana 11-kompatible Provisioning-API (`/api/v1/provisioning/alert-rules`, `/api/v1/provisioning/contact-points`). Nur Anzahl der Grafana-verwalteten Regeln, pausierten Regeln, Kontaktintegrationseinträge und feste Typkategorien werden persistiert. Keine Kontaktnamen, Empfänger, Tokens oder Rohantworten. Keine Datenquellen-verwalteten Regeln und keine Aussage über Zustellbarkeit oder aktives Routing. Nicht erreichbare oder nicht autorisierte Endpunkte werden als unbekannt angezeigt, nicht als null Regeln. Authentifizierung über `AIO_ADAPTIVE_GRAFANA_TOKEN` oder bestehende Grafana-Admin-Konfiguration. Der Token muss die erforderlichen Leserechte haben.

Die Grafana-Weboberfläche übernimmt Erstellung von Regeln, Kontaktpunkten (z.B. Telegram, Discord, E-Mail, Webhook) und Benachrichtigungsrichtlinien. ntfy/Gotify gegebenenfalls per Webhook konfigurieren. Testbenachrichtigung und No-Data-Verhalten in Grafana prüfen. Im Manager werden Empfehlungen angezeigt, aber keine Regeln erstellt und kein Versand ausgelöst. Es gibt keine automatische periodische Alerting-Prüfung.

## API und Persistenz

Authentifizierte GET `/api/monitoring-plus` liefert Tarif und letzten Jobstatus/erfolgreichen Bericht pro Funktion. POST `/api/energy-settings` mit `{"tariff":"0.30"}` (leer = deaktiviert). POST `/api/jobs` mit `{"kind":"energy-report","hours":6}` oder `{"kind":"alert-inventory"}`. Alle POST-Anfragen nutzen bestehenden CSRF-Schutz und die Verwaltungssperre. Energieeinstellungen werden atomar in `energy-v54.json` gespeichert und von neuen Sicherungen erfasst; Wiederherstellung weiterhin manuell. Historische Berichte liegen in der begrenzten Job-Historie, enthalten Host- und Zählernamen und sind nicht als anonymer Support-Export geeignet.

## Tests und Grenzen

137 Python-Tests lokal bestanden (126 bestehende + 11 neue), einschließlich Reset, Lücken, Duplikaten, Tarif-Persistenz, API-Schutz und Alerting-Datenminimierung. JavaScript-Syntax, XML und YAML geprüft. Chromium-Test der Oberfläche mit offline simulierten API-Antworten: Berichtsdarstellung, Tarifspeicherung, beide Job-Anfragen sowie mobile Darstellung bei 390 Pixeln erfolgreich. Direkter Browser-Netzwerkzugriff war in der Testumgebung blockiert. Ein zusätzlicher echter InfluxDB-Test wurde im bestehenden CI-Workflow vorbereitet, jedoch mangels Docker nicht ausgeführt. Kein produktiver Grafana-/Unraid-Test, kein Image veröffentlicht. GeoIP, Intel-/AMD-GPU, automatische Alerting-Provisionierung, Langzeit-/Kalender-Energiebilanz und Rollback bleiben offen.
