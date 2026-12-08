# Bocki AIO V5.1.1 – Wartungsautomatik

Manager-Image: `0.5.1-preview.2` (zweite Preview der Safe-Operations-Reihe; nicht die geplante Smart-Discovery-Version V5.2).

## Neu gegenüber V5.1

- Opt-in Backup-Zeitplan im Wartungsbereich, persistent in `/data/backup-schedule.json`.
- Intervall 1–168 Stunden; Standard 24 Stunden, Aufbewahrung 7 automatische Sicherungen, Zeitplan zunächst **aus**. Erste Sicherung nach dem eingestellten Intervall; manuelle Sicherungen jederzeit über den vorhandenen Backup-Button.
- Prüfung alle 30 Sekunden, gemeinsamer Wartungs-Lock mit API-Aktionen und adaptiver Dashboard-Synchronisierung. Bei belegtem Lock wird beim nächsten Tick erneut geprüft. Bei Fehlern erneuter Versuch nach 15 Minuten. Nach einem Neustart wird ein überfälliger Lauf einmal nachgeholt, nicht jede verpasste Sicherung. Ein beim Start bereits laufender Job wird als unterbrochen markiert; die nächste Fälligkeit wurde vor dem Start gespeichert, der Job wird nicht blind erneut ausgeführt.
- Automatische, manuelle und Restore-Vorsicherungen werden im Manifest als `origin` gekennzeichnet. Ältere Manifeste ohne Kennzeichnung gelten als manuell. Retention nur nach einer erfolgreich neu erzeugten und nochmals geprüften automatischen Sicherung. Gelöscht werden ausschließlich ältere, prüfsummengültige automatische Sicherungen mit gleichem SQLite-Umfang. Beschädigte/andersartige Sicherungen, manuelle und Restore-Sicherungen bleiben unangetastet. Das Limit ist daher kein absolutes Speicherlimit. Die neue Kopie bleibt immer erhalten; mindestens eine automatische Sicherung bleibt in dieser Gruppe erhalten.
- Zeitplan selbst wird mitgesichert; eine automatische Wiederherstellung des Zeitplans ist nicht Teil dieser Version. Restore der Modulmodi bleibt wie zuvor.
- Image-Vorbereitung in eigenem Python-Prozess (`aio.update_worker`), persistenter Bericht unter `/data/update-preflight/<dienst>.json`. Alter Container und seine Image-ID werden vor/nach Download verglichen; Kandidaten-ID und lokale Verfügbarkeit der alten ID werden dokumentiert. Keine Änderung an laufenden Containern, keine Löschung, kein Austausch. Ein fehlgeschlagener erneuter Lauf ersetzt den alten Bericht durch einen Fehlerstatus. Bei Prozessabbruch kann ein Bericht `preparing` bleiben; der Job-Verlauf ist maßgeblich. Berichte sind historische Momentaufnahmen, keine Garantie, dass alte Images später noch lokal vorhanden sind.
- Service-Aktion „Image laden“ verwendet ebenfalls den Job-Manager. Der bisherige HTTP-Endpunkt `/api/services/<dienst>/update` liefert jetzt HTTP 202 mit Job-ID, nicht den synchronen Downloadstatus.

## Installation und Nutzung

1. Vollständiges externes Appdata-Backup erstellen. Diese Preview nicht ungeprüft produktiv einsetzen.
2. ZIP entpacken und im Repository-Verzeichnis ausführen:

   ```sh
   docker build -f aio/Dockerfile -t bockis-grafana-aio:0.5.1-preview.2 .
   ```

3. In Unraid nur den AIO-Manager mit dem lokalen Image neu erstellen; bisherige Mounts, Ports, Umgebungsvariablen und Container-Namen beibehalten. Die Fachcontainer bleiben unverändert. Kein Reinstall des Stacks.
4. Im AIO-Manager „Wartung & Backup“ öffnen. Zunächst eine manuelle Sicherung erzeugen und prüfen. Erst dann Zeitplan aktivieren, Intervall und Aufbewahrung speichern. Die UI zeigt nächste Fälligkeit, letzten Erfolg und letzten Fehler; Zeitangaben werden im Browser lokal dargestellt, intern UTC.
5. Unter „Update-Vorbereitung“ Dienst auswählen und Image vorbereiten. Im Job-Verlauf den Abschluss kontrollieren, anschließend Wartungsansicht öffnen bzw. Berichte aktualisieren. Ein positiver Bericht bedeutet nur, dass der Download und die Identitätsprüfung erfolgreich waren, nicht dass ein Update sicher installierbar ist.

## Schnittstellen (Basic Auth und CSRF-Header für POST)

| Route | Methode | Inhalt |
|---|---|---|
| `/api/backup-schedule` | GET | Zeitplan und Status |
| `/api/backup-schedule` | POST | `{"enabled":true,"interval_hours":24,"keep":7}` |
| `/api/jobs` | POST | `{"kind":"stage-image","service":"grafana"}` |
| `/api/update-preflight` | GET | Historische Update-Berichte |

## Sicherheitsgrenzen / ausdrücklich offen

- Der Worker ist ein separater Prozess **im Manager-Container**, kein unabhängiger Update-Container. Er kann den Manager nicht selbst ersetzen. Der eigentliche Container-Austausch, produktive Rollbacks, Selbstupdate und Stack-Reinstall bleiben gesperrt.
- Download verwendet die bereits definierten Tags; keine automatische Suche neuer Hauptversionen. Eine alte Image-ID ist keine Datenbanksicherung und kann durch Docker-Prune verloren gehen. Keine Kompatibilitäts- oder Migrationsgarantie.
- Backups weiterhin unverschlüsselt, können Zugangsdaten enthalten. Nur auf geschütztem Speicher verwenden, zusätzliche externe Sicherung einplanen. Prüfsummen erkennen versehentliche Beschädigung, sind keine Signatur gegen absichtliche Manipulation. InfluxDB und Loki-Daten nicht enthalten. Vollständiger Offline-Restore bleibt manuell.
- Zeitplan nur bei laufendem Manager aktiv. Keine externe Überwachung oder automatische Alarmierung. Bei Stromausfall oder Container-Neustart können Teilverzeichnisse übrig bleiben; sie werden nicht automatisch gelöscht. Speicherverbrauch und Job-Verlauf regelmäßig prüfen.
- Die vorhandene API-Sicherheit, Docker-Socket-Risiken und fehlendes HTTPS bleiben wie V5.0 dokumentiert.

## Tests

```sh
python -m unittest discover -s aio -t . -q
node --check aio/web/control.js
```

92 Python-Tests lokal erfolgreich (78 bestehende, 14 neue). Der Workflow `.github/workflows/test-update-preflight.yml` führt zusätzlich einen echten Docker-Preflight auf einem isolierten GitHub-Hosted Runner aus, wurde in dieser Umgebung jedoch nicht ausgeführt. Kein Docker-Socket verfügbar, kein produktiver Live-Test, kein veröffentlichtes Image.

Die Wartungsoberfläche wurde in Chromium mit lokal eingebundenen HTML/CSS/JS-Dateien und simulierten API-Antworten geprüft (Zeitplan ändern/speichern und Berichte anzeigen, keine JavaScript-Laufzeitfehler). Netzwerk-Navigation war durch die Testumgebung blockiert.
