# Bocki AIO V5.1 – Safe Operations (0.5.1-preview)

## Umfang

V5.1 ergänzt die V5.0-Oberfläche und erhält die V4-Dashboard-Automatik. Die Fachcontainer-Versionen sind unverändert. Kein automatischer Containerersatz und kein produktives Datenbank-Rollback in dieser Preview.

### Wartung & Backup

- „Sicherung erstellen“ startet einen persistenten Wartungsjob. Voraussetzung: gespeicherte Manager-Konfiguration und korrekt eingebundener Host-Appdata-Pfad.
- `/data/safe-backups/<ID>/` enthält Manager-Konfiguration (inklusive vorhandener Zugangsdaten), gespeicherte adaptive Registry, vorhandene Telegraf-Custom-Konfiguration, unterstützte Dateien aus beiden `generated`-Verzeichnissen, optional die lokale Grafana-SQLite-Datenbank und `manifest.json`.
- Grafana-SQLite wird über die SQLite Backup API gesichert (inkl. committed WAL-Transaktionen), mit `quick_check` geprüft und in eine eigenständige Datenbank umgewandelt. Das Manifest enthält Dateigröße und SHA-256 für jede Datei. Die Prüfung kontrolliert Dateiliste und Hashes, nicht die Herkunft gegen einen Angreifer mit Schreibzugriff auf das Backup.
- Fehlt die Datenbank bei bekanntem Grafana-Container, schlägt der Job fehl. Ohne vorhandenen Grafana-Container ist eine Konfigurationssicherung möglich; die Liste kennzeichnet diesen Umfang ausdrücklich. Bei externen Grafana-Datenbanken ist das Verfahren nicht geeignet.
- Ein Fehler veröffentlicht kein fertiges Backup. Nach einem harten Abbruch können `.partial-*`-Ordner zurückbleiben; nur nach Prüfung und bei inaktiven Jobs manuell löschen.
- Sicherungen sind nicht verschlüsselt, enthalten möglicherweise Tokens, Passwörter und Grafana-Daten und haben restriktive Dateirechte (Ordner 0700, Dateien 0600). Nur auf vertrauenswürdigem Speicher nutzen; separat verschlüsselt/off-host sichern. Keine automatische Retention, kein Download-Endpunkt, keine InfluxDB-/Loki-Historie, keine vollständigen Docker-Inspect-Daten, keine externen Secret-Umgebungsvariablen oder Grafana-Plugin-Dateien. Speicherverbrauch regelmäßig prüfen.
- Die Konfigurationsdateien sind ein Snapshot während einer Manager-Wartungsaktion, keine transaktionsübergreifende Stack-Sicherung. Externe Änderungen außerhalb des Managers sind nicht gesperrt.

### Restore der Dashboard-Module

In Wartung & Backup „Module zurücksetzen“ für eine Sicherung wählen und bestätigen. Der Job prüft alle Hashes, validiert die gespeicherten Modi und erstellt eine aktuelle Vorsicherung. Nur `enabled` und `modes` werden zurückgesetzt. Aktuell bekannte Geräte, Messfelder und Erkennungsstatus bleiben bestehen. Bei eingeschalteter Automatik wird das Dashboard bei einem folgenden Scan aktualisiert. Ist die Automatik ausgeschaltet, wird es nicht sofort veröffentlicht. Ein bestehender Browser-Tab muss gegebenenfalls neu geladen werden.

Die alte Konfiguration kann durch denselben Restore-Vorgang aus der im Job genannten Vorsicherung wiederhergestellt werden. Andere gesicherte Dateien sind **nicht automatisch wiederherstellbar**. Für eine manuelle Grafana-Datenbank-Wiederherstellung: separate Sicherung des aktuellen vollständigen Appdata-Verzeichnisses, Grafana stoppen, Version/Schema/Secret-Key und Dateieigentümer prüfen, Datenbank offline wiederherstellen (keine alten WAL/SHM-Dateien mit neuem DB-Stand mischen), Grafana starten und Funktion prüfen. Kein Restore einer älteren DB in eine laufende Instanz. InfluxDB und Loki separat nach ihren jeweiligen Backupverfahren sichern. Manager-Konfiguration nur nach Prüfung der Hostpfade und aktuellen Zugangsdaten offline zurückspielen. Eine vollständige Wiederherstellungsprobe auf einem separaten Testsystem ist erforderlich.

### Job-Verlauf

Letzte 100 Wartungsjobs in `/data/jobs-v51.json`, atomar gespeichert; Status queued/running/succeeded/failed/interrupted, Zeitpunkte, Phase und begrenzte Ergebnisdaten. Bei Manager-Neustart werden noch offene Jobs als unterbrochen markiert, nicht erneut gestartet. Keine Roh-Fehlermeldungen mit möglichen Secrets. API liefert HTTP 202 bei Annahme, nicht bei Erfolg. Die UI aktualisiert den Job-Verlauf alle 2,5 Sekunden, solange er sichtbar ist. Alte Start/Stopp/Installations-APIs bleiben synchron und erscheinen nicht als persistente Wartungsjobs. Die gemeinsame Sperre verhindert parallele Manager-Mutationen und adaptive Scans; externe Docker-Aufrufe bleiben möglich.

### Update-Vorbereitung

Unter Wartung Dienst wählen und Image vorbereiten. Nur das vordefinierte Image wird geladen und dessen ID geprüft. Der laufende Container bleibt unverändert. Docker-Registry-Fehler in JSON-Progressmeldungen werden auch bei HTTP 200 erkannt. Der bestehende Docker-Client hat ein Inaktivitäts-Timeout; langsame Downloads können fehlschlagen. Manager-Selbstupdate, Stack-Update, Reinstall und die alte unsichere Dateikopie-API bleiben gesperrt. Kein automatischer Update-Worker, kein Container-Rollback, keine automatische Datenbankmigration. Manuelle Updates erst nach separatem vollständigem Backup.

## Installation (Testsystem empfohlen)

1. Vollständiges externes Appdata-Backup erstellen; bisherige Manager-Image-ID und Unraid-Template dokumentieren.
2. ZIP entpacken und im Repository-Verzeichnis ausführen:

```sh
docker build -f aio/Dockerfile -t bockis-grafana-aio:0.5.1-preview .
```

3. Nur den AIO-Manager über Unraid mit dem lokalen Image neu erstellen. Alle vorhandenen Mounts, Ports, Umgebungsvariablen und Namen beibehalten; nicht gleichzeitig den Stack neu installieren. Nicht zwei Manager auf derselben Appdata starten.
4. Anmelden, Wartung & Backup öffnen, Testbackup erstellen, Job-Erfolg und Umfang prüfen; Prüfsummen erneut prüfen. Modul-Einstellungen testweise mit Vorsicherung zurücksetzen. Bestehende Grafana-Dashboards und Datenfluss prüfen.
5. Falls der Manager nicht funktioniert, den bisherigen Manager mit seinen bisherigen Einstellungen und ggf. der externen Appdata-Sicherung wiederherstellen. Keine neuen Fachcontainer-Versionen notwendig.

## API

Authentifizierte GET `/api/jobs`, `/api/backups`; POST `/api/jobs` mit `X-Bocki-Action: 1` und JSON:

- `{"kind":"backup"}`
- `{"kind":"verify","backup_id":"<ID>"}`
- `{"kind":"restore-modules","backup_id":"<ID>","confirm":true}`
- `{"kind":"stage-image","service":"grafana"}` (nur bekannte Dienste)

Bei paralleler Verwaltungsaktion HTTP 409. Bestehende Basic Auth und CSRF-Prüfungen gelten weiterhin. HTTPS und eingeschränkter Docker-Zugriff bleiben offene Aufgaben.

## Prüfungen

`python -m unittest discover -s aio -t . -q` (78 Tests, davon 13 neu); JavaScript-Syntax und XML geprüft. SQLite-WAL-Sicherung und Hashprüfung mit echten lokalen Dateien; Docker-Interaktionen in den Tests simuliert. Kein Docker-Daemon bzw. Unraid-Live-System verfügbar. Browser-Screenshot mit simulierten API-Antworten, kein Produktionsnachweis. Kein Build/Push nach GHCR.
