# Bocki AIO V5.6 – Security Hardening (0.5.6-preview)

## Umfang und Grenzen

Die Version baut auf V5.5 auf. Das Security Center zeigt die konfigurierten Token-Quellen, Docker-Inspect-Portbindungen, Host-Netzwerk, privilegierten Modus, Docker-Socket-Mounts und ausgewählte Dateirechte. Es ist eine lesende Konfigurationsprüfung, kein Netzwerkscan, kein Penetrationstest und kein Nachweis der wirksamen Token-Berechtigungen. Auch gestoppte Container können konfigurierte Portbindungen haben. Unbekannte Inspect-Ergebnisse werden nicht als sichere Konfiguration dargestellt. Ein ro-Mount des Docker-Sockets begrenzt die Docker-API nicht auf GET.

## Installation / Migration

1. Vollständige externe Appdata-Sicherung einschließlich InfluxDB, Loki und Grafana erstellen. AIO-Sicherungen allein reichen nicht. Aktuelles Manager-Image und Unraid-Template aufbewahren.
2. Repository entpacken und im Repository-Stamm ausführen:

```sh
docker build -f aio/Dockerfile -t bockis-grafana-aio:0.5.6-preview .
```

3. Den bestehenden Manager mit diesem lokalen Image neu erstellen, alle bisherigen Mounts, Ports, Container-Namen und Variablen erhalten. Keine anderen Container automatisch neu erstellen. Die GHCR-Version wurde hier nicht veröffentlicht.
4. Manager öffnen, Security Center > Jetzt prüfen. Stack Doctor ausführen, anschließend Datenfluss und Grafana-Dashboards kontrollieren.
5. Bei Problemen alten Manager mit seinen ursprünglichen Einstellungen wiederherstellen. Dateirechte und ggf. manuell migrierte Dienstkonfigurationen separat aus der externen Sicherung wiederherstellen.

## Optionale getrennte InfluxDB-Tokens

In InfluxDB 2.x über die Tokenverwaltung drei auf den jeweiligen Bucket begrenzte Tokens anlegen: Lesen für Grafana, Schreiben für Telegraf, Lesen für die AIO-Metrikabfragen. Den Admin-Token für notwendige Administrationsvorgänge geschützt aufbewahren. Nicht widerrufen, solange irgendein Dienst ihn benötigt. Keine echten Token-Werte in Git, öffentliche Issues oder Screenshots übernehmen.

Optionale Umgebungsvariablen am AIO-Manager (Unraid: zusätzliche Variable im Container-Template):

| Variable | Zweck |
|---|---|
| `AIO_ADAPTIVE_INFLUX_READ_TOKEN` | Lesender AIO-Metrikzugriff (bereits seit V4 vorhanden) |
| `AIO_GRAFANA_INFLUX_READ_TOKEN` | Token in neu generierter Grafana-Provisioning-Datei |
| `AIO_TELEGRAF_INFLUX_WRITE_TOKEN` | Token in neuer Standard-Telegraf-Konfiguration und neuem Container-Environment |
| `AIO_INTERNAL_LOG_PORTS=1` | Bei neu erstellten Loki-/Alloy-Containern keine HTTP-Portfreigaben 3100/tcp und 12345/tcp erzeugen |

Die optionale Konfiguration wird beim Generieren angewendet; ein Manager-Neustart allein migriert weder bestehende Grafana-Datenquellen noch aktive Telegraf-Container. Benutzerdefinierte `telegraf.custom.conf` bleibt erhalten und hat Vorrang. Alte Standardkonfigurationen können den Admin-Token weiter enthalten. Wenn kein separater Token gesetzt ist, bleibt der Admin-Token als kompatibler Rückfall erhalten. Das Security Center meldet die vorgesehenen Token-Werte nur anhand ihrer Gleichheit/Quelle, nicht anhand ihrer tatsächlichen InfluxDB-Rechte oder der im laufenden Dienst verwendeten Werte. Getrennte Werte sind daher kein Rechte-Nachweis.

Migration einzeln vornehmen: Grafana-Datenquelle mit einem lesenden Token konfigurieren (bei provisionierten Datenquellen die Provisioning-Datei kontrolliert aktualisieren), Abfragen prüfen; Telegraf-Konfiguration auf den Schreibtoken umstellen, Syntax prüfen, kontrolliert neu laden, neue Messwerte bestätigen; AIO-Lesetoken setzen und Inventar, Dashboard-Synchronisierung und Stack Doctor prüfen. Auch externe Agenten berücksichtigen. Vor einem Widerruf alte Abhängigkeiten inventarisieren. Token-Änderungen nicht mit einem Datenbank-Upgrade kombinieren. Die vorhandene Telegraf-Speichern-Funktion provisioniert Dateien erneut und startet Telegraf neu: daher nicht unbeabsichtigt als reine Vorschau verwenden.

Umgebungsvariablen sind keine verschlüsselten Secrets und können für Docker-Administratoren sichtbar sein. Zugriff auf Unraid, Docker und Backups beschränken. Für nicht-root gestartete Fachcontainer Dateieigentümer bzw. Leserechte vor der Verwendung der neuen Provisioning-Dateien prüfen; die aktuellen vom AIO erzeugten Grafana- und Telegraf-Spezifikationen starten als root.

## Netzwerk

`AIO_INTERNAL_LOG_PORTS=1` ist opt-in und beeinflusst ausschließlich neue Container-Spezifikationen; bestehende Freigaben bleiben unverändert. UDP-Syslog 5514 bleibt erhalten. Grafana und AIO kommunizieren intern über `bocki-monitoring`. Externe Zugriffe auf Loki und Alloy-HTTP entfallen bei dieser Option; insbesondere Unraid-Direkt-WebUI-Links können dann nicht mehr funktionieren. Bei bestehenden Installationen erst alle Abhängigkeiten prüfen, später kontrolliert umstellen. InfluxDB-HTTP und Grafana-HTTP bleiben unverändert, ebenso der Manager-Port. Remote-Telegraf-Agenten benötigen weiterhin eine sichere InfluxDB-Verbindung. Keine öffentliche Freigabe von Loki, Alloy, InfluxDB oder AIO ohne geeignete Absicherung. Lokale Firewall, VPN und HTTPS-Reverse-Proxy verwenden; V5.6 implementiert selbst keine TLS-Terminierung und keine Zertifikatsverwaltung.

## Dateien und Audit

- Bestehende Manager-Konfiguration und das dateibasierte Manager-Passwort werden beim Laden auf 0600 gesetzt. Symlinks werden zurückgewiesen. Neu generierte Telegraf- und Grafana-Datenquellen-Dateien sowie neu gespeicherte benutzerdefinierte Telegraf-Konfigurationen und deren Sicherungen erhalten 0600; das Telegraf-Backupverzeichnis erhält 0700. Bei der Provisionierung wird der Inode generierter Geheimnisdateien für bestehende Datei-Bind-Mounts beibehalten; dies ist keine atomare Aktualisierung der generierten Dateien. Alte Dateien und Verzeichnisse außerhalb dieser Pfade werden nicht pauschal umgestellt. Backups bleiben unverschlüsselt. Die Docker-Volumes behalten ihre bisherigen Berechtigungen (u.a. 0777 aus der bisherigen Provisionierung); dies ist weiterhin ein Härtungspunkt.
- `audit-v56.json`: letzte 500 bekannte authentifizierte Manager-POST-Antworten, Zeit (Unix-Sekunden), feste API-Route und HTTP-Status. Keine Anfragewerte, Benutzer/IP-Identitäten, Rohlogs oder Token-Werte. HTTP 202 bedeutet Annahme eines Jobs, nicht dessen Erfolg. Der Job-Verlauf ist separat. Nicht enthalten: fehlgeschlagene Anmeldungen, direkte Docker-/Grafana-Aktionen, Proxy-Verwaltungsaktionen, automatische Jobs, unbekannte Routen und abgebrochene Requests ohne Antwort. Das Audit ist kein manipulationssicheres oder vollständiges Compliance-Protokoll. Wird die Datei beschädigt oder kann sie nicht geschrieben werden, bleibt sie erhalten; neue Einträge werden ausgesetzt und der Zustand angezeigt. Nach manueller Sicherung und Behebung des Fehlers Manager neu starten. Neue AIO-Sicherungen nehmen die Audit-Datei auf, der Modul-Restore überschreibt sie nicht.
- API: `GET /api/security-center`, `GET /api/audit`, beide über die bestehende Manager-Authentifizierung. Zusätzlich werden ungültige Origin-Header und übergroße/mehrdeutige Proxy-Request-Bodies abgewiesen. Proxy-Anfragen sind auf 16 MB begrenzt. Dies kann sehr große Grafana-Importe über den Manager-Proxy einschränken.

## Verifikation und offene Punkte

`python -m unittest discover -s aio -t . -q` : 170 Tests erfolgreich (159 bestehende, 11 neu). `node --check aio/web/control.js`, XML/YAML-Parsing, Chromium-Offline-Test der Security-Center- und Audit-Ansichten bei Desktop und 390 px Breite mit simulierten API-Antworten erfolgreich. Die Browser-Netzwerk-Navigation war in der Umgebung blockiert. Kein Docker-Socket vorhanden: kein Image-Build, kein Live-Test der Tokens, Portfreigaben oder Dateirechte in den Fachcontainern. Keine Veröffentlichung und kein Eingriff in das laufende System.

Offen: tatsächliche Token-Erstellung/Rotation und Berechtigungsprüfung, TLS, Login-Schutz und Rollen, eingeschränkter Docker-Zugriff, verschlüsselte Sicherungen, konsistente Datenbank-Restores, echte Profilinstallation und sicherer Update-Worker inklusive Rollback. V5.6 bleibt eine Preview. Vor Stable zunächst isolierte Docker-Integrationstests und kontrollierte Migrationen durchführen.
