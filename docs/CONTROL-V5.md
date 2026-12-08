# Bocki AIO Control Center V5.0 Preview (0.5.0-preview)

## Was neu ist

- Eigenständige HTML-, CSS- und JavaScript-Dateien unter `aio/web/`, ausgeliefert über eine feste Asset-Liste. Keine externen Frontend-Abhängigkeiten.
- Responsive Navigation mit Übersicht, Diensten, Dashboard-Modulen, Telegraf, Einrichtung, Wartung und Aktionsprotokoll. Dark/Light Mode wird im Browser gespeichert. Das Aktionsprotokoll ist nur sitzungsbezogen und kein revisionssicheres Audit-Log.
- `/api/overview` prüft Grafana (inkl. Datenbankstatus), InfluxDB, Loki und Alloy über ihre Bereitschafts-Endpunkte. Telegraf: CPU-Metriken im konfigurierten Bucket in den letzten zwei Minuten. Das ist ein stackweiter Datenflussindikator, kein Nachweis für einen bestimmten Agenten; fehlende CPU-Metriken sind eine Warnung. Netzwerk-/Abfragefehler werden als unbekannt ausgewiesen. Automatischer Refresh alle 30 Sekunden, solange die Übersicht sichtbar ist.
- Adaptive V4, Registry, Dashboard-UIDs und Fachcontainer-Versionen unverändert. Module Auto/An/Aus weiterhin verfügbar.
- Setup-Speicherung getrennt von Installation fehlender Dienste. Bestehende Container übernehmen neue Konfiguration nicht automatisch.
- HTTP-Verwaltungsaktionen benötigen Basic Auth und `X-Bocki-Action: 1`. Fremde Browser-Ursprünge werden abgewiesen. API-POSTs auf 2 MB begrenzt, Setup-Felder explizit erlaubt. Verwaltungsmutationen werden innerhalb eines Manager-Prozesses serialisiert; kein persistenter Job-Manager. Der adaptive Hintergrundscan und weitergeleitete Dienst-APIs laufen separat. Assets haben CSP, no-store und Frame-Schutz. Config-Schreibvorgänge atomar; neu geschriebene Configs und Manager-Passwortdatei mit restriktiven Dateirechten. Keine Passwortausgabe im Startlog mehr.
- Riskante Selbstupdate-/Reinstall-/Stack-Update-Routen geben HTTP 409 zurück. Image-Download pro Dienst bleibt möglich und ersetzt keinen Container. Die alten Python-Methoden sind noch im Code, aber nicht mehr über die Manager-API aufrufbar. Kein automatischer Rollback.

## Installation: nur Manager austauschen

1. Bestehende Unraid-Konfiguration, Manager-Appdata und für den Stack erforderliche Daten sichern. Für konsistente Datenbanksicherungen geeignete Verfahren verwenden; die bisherige Grafana-Dateikopie allein reicht nicht aus. Altes Manager-Image und dessen Tag behalten.
2. ZIP entpacken und im Repository-Verzeichnis auf einem Docker-System bauen:

   ```sh
   docker build -f aio/Dockerfile -t bockis-grafana-aio:0.5.0-preview .
   ```

3. In Unraid nur den bestehenden AIO-Manager mit dem lokal gebauten Image neu erstellen. Containername, Port, Bind-Mounts (insbesondere `/data`), Netzwerk, Umgebungsvariablen und Hostpfad beibehalten. Das Image muss auf dem Unraid-Host vorhanden sein. **Nicht den gesamten Stack neu installieren.** Die GHCR-Version wurde noch nicht veröffentlicht. Das Template und der Publish-Workflow sind auf die Preview-Version vorbereitet; ein Push auf master kann auch `latest` veröffentlichen.
4. Manager öffnen. Bestehende Basic-Auth-Zugangsdaten bleiben gültig. Ohne gesetztes `AIO_ADMIN_PASSWORD` liegt das Passwort in `/data/admin_password.txt` (nur lokal als Administrator lesen). Prüfung der Dienste und Dashboard-Module durchführen. Reverse Proxy: Host und Origin müssen zusammenpassen; Manager nur im vertrauenswürdigen Netz oder über VPN/HTTPS betreiben.
5. Bei Problemen den vorherigen Manager aus dem erhaltenen Image und den vorherigen Einstellungen neu erstellen. Falls nötig die gesicherten Manager-Daten zurückspielen. V5 benutzt weiterhin `adaptive-v4.json`.

## Tests

```sh
python -m unittest discover -s aio -t . -q
node --check aio/web/control.js
```

65 Python-Tests (55 bisherige, 10 neue) mit Fake-Docker, HTTP-Handler und simulierten Backend-Antworten. Offline-Chromium-Smoke-Test für Übersicht, Navigation, Modul-Tabelle, Theme und 390px-Layout mit Beispielwerten. Direkte Browsernavigation zum lokalen Testserver wurde durch die Umgebung blockiert; daher kein durchgängiger Browser-HTTP-Test. HTTP-Routen separat über echte lokale Python-HTTP-Anfragen getestet. Keine Docker-Engine verfügbar; kein Image-Build oder Unraid-Live-Test, kein GitHub-Push.

## Offene Sicherheits- und Funktionspunkte

- Basic Auth ist ohne HTTPS nicht ausreichend geschützt; TLS, Login-Rate-Limit, Rollen, eingeschränkter Docker-Zugriff, Token-Trennung und Secrets-Verwaltung sind noch offen. Der Docker-Socket bleibt hochprivilegiert. Die CSP der Manager-Oberfläche gilt nicht automatisch für weitergeleitete Dienstseiten. Direkte Dienstports bleiben unverändert.
- Kein konsistentes vollständiges Backup/Restore und kein Update-Worker, keine Job-Warteschlange oder persistente Audit-Historie. Bestehende Grafana-Dateikopie ist ausdrücklich keine garantierte Datenbanksicherung.
- Keine neue Host-Inventarisierung oder Installationsprofile, keine neuen Grafana-Metriken, keine Alerting-Verwaltung. Nächster Schritt V5.1 Safe Operations: getrennte Update-Ausführung, vorab heruntergeladene Images, Healthchecks, Wiederherstellungsverfahren und Rollback-Tests.
