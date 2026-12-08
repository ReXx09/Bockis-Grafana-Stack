# Bocki AIO V5.5 – Multi-Host (0.5.5-preview)

## Umfang

Diese Version basiert auf V5.4.1. Die fünf Fachcontainer, ihre Images, Konfigurationen und die vorhandenen Dashboard-UIDs bleiben unverändert. Neu: individuell steuerbare optionale Host-Dashboard-Module und eine schreibgeschützte Installationsplanung. Keine automatische Agent-Installation oder neue InfluxDB-Token-Verwaltung.

## Host-Module

1. Geräteerkennung aktivieren und erfolgreich ausführen.
2. Ein Host-Dashboard aktivieren (maximal 16 verwaltete Dashboards wie bisher).
3. Unter Geräte beim jeweiligen Host **Module einstellen** öffnen.
4. Module speichern. Anschließend bei erfolgreicher Inventarabfrage auf **Synchronisieren** klicken oder die nächste automatische Erkennung abwarten (normalerweise fünf Minuten). Bereits geöffnete Grafana-Seiten neu laden.

| Modus | Bedeutung |
|---|---|
| Automatisch | Bekannte Messfelder werden angezeigt. Veraltete bekannte Metriken bleiben sichtbar. |
| An | Modul erscheint auch ohne bekannte Felder; dann ausschließlich ein Hinweis, keine fiktiven Messwerte. |
| Aus | Komplette Sektion wird aus dem individuellen Dashboard entfernt; das Raster wird neu berechnet. |

12 optionale Module: Speicher, Netzwerk, SMART, Docker, Temperaturen, USV, Uptime Kuma, NVIDIA GPU, ZFS, Unraid Array, Energie und Lüfter. Das Systemmodul ist nicht abschaltbar. Firewall-Logs sind nicht eindeutig an InfluxDB-Hosts gebunden und deshalb weiterhin separat/stackweit. Die übergeordnete V4-Übersicht, Geräteerkennung, Datenerfassung und Alarmregeln bleiben unverändert. Insbesondere bedeutet Aus nicht, dass Telegraf, USV oder Alarme ausgeschaltet werden. Ausgeblendete Fehler sind im Inventar bzw. Stack Doctor weiterhin prüfbar.

Die Einstellungen werden in der bisherigen `host-dashboards-v521.json` unter `modes` persistiert. Alte Dateien ohne `modes` werden mit Automatik als Standard eingelesen. Die Datei wird wie bisher von Safe Backup gesichert; der vorhandene Modul-Restore ist weiterhin auf die V4-Module beschränkt. V5.4.1 versteht den neuen Schlüssel nicht: vor einem Downgrade die ursprüngliche Registry aus einer Sicherung wiederherstellen (Manager gestoppt). Pausierte Host-Dashboards werden durch das Speichern nicht automatisch reaktiviert. Einstellungen gelten pro Organisation/Bucket/Host; die API prüft zusätzlich die UID, damit ein alter Browserdialog nicht versehentlich einen Host in einem anderen Bucket umkonfiguriert.

## Installationsprofile – nur Vorschau

Unter Einrichtung ein Profil wählen und Installationsplan prüfen. Minimal = InfluxDB, Grafana, Telegraf; Standard = zusätzlich Loki und Alloy; Ultimate = Standard mit Hinweisen auf separat einzurichtende optionale Integrationen (Uptime Kuma, GeoIP, Alerting, Energie); Benutzerdefiniert = Kernstack plus gewünschte Logging-Komponenten. Alloy erfordert Loki und nimmt es automatisch in den Plan auf. Der aktuelle Docker-Status wird soweit möglich angezeigt. Fehlende Container sind Installationskandidaten, keine Garantie über ihre tatsächliche Verfügbarkeit. Bei nicht erreichbarer Docker-API bleibt der Status unbekannt. Außerhalb des gewählten Profils befindliche Container bleiben unverändert. Es werden keine Images heruntergeladen, Container gestartet/gelöscht oder Einstellungen gespeichert.

**Achtung:** Der bestehende Button „Fehlende Dienste installieren“ nutzt weiterhin den vollständigen Standard-Stack, unabhängig von der Vorschau. Die eigentliche profilbasierte Provisionierung (inklusive Loki-freier Grafana-Datenquellen, Diagnose und Netzwerk), gespeicherte Profile und Migration bestehender Stacks folgen später. Keine zusätzlichen Pflichtcontainer.

## Installation

Vollständiges externes Appdata-Backup erstellen und ein Wartungsfenster wählen. Im entpackten Repository:

```sh
docker build -f aio/Dockerfile -t bockis-grafana-aio:0.5.5-preview .
```

Nur den bestehenden Manager mit diesem lokalen Image neu erstellen; vorhandene Mounts, Ports, Umgebungsvariablen und Netzwerkparameter beibehalten. Nicht den gesamten Stack neu installieren. Das Image wurde nicht gebaut oder veröffentlicht. Die GHCR-Referenz im Unraid-Template und der Publish-Workflow sind für die spätere Veröffentlichung aktualisiert. Nicht ungeprüft auf die nicht veröffentlichte GHCR-Version wechseln.

## API

- GET `/api/inventory`: zusätzlich `module_labels` und pro verwaltetem Host `modes`.
- POST `/api/inventory/host-modes`: JSON `{"host":"unraid-demo","uid":"<UID aus Inventar>","modes":{"ups":"off","gpu":"on"}}`. Ersetzt den vollständigen Satz manueller Modus-Einstellungen; fehlende Keys = auto. Speichert, veröffentlicht nicht unmittelbar.
- POST `/api/install-profile/preview`: JSON `{"profile":"custom","services":["alloy"]}` oder `{"profile":"minimal"}` / `standard` / `ultimate`. Rein lesender Plan.

Beide POST-Routen nutzen bestehende Authentifizierung, CSRF-Schutz (`X-Bocki-Action: 1`) und Verwaltungssperre. Keine neuen Netzwerkziele oder Geheimnisfelder.

## Prüfung und offene Punkte

159 Python-Tests bestanden (148 bisherige + 11 neue). Tests decken Host-Isolation, On/Off/Auto, ältere Registry-Dateien, UID/Scope-Schutz, Pausieren, Fingerprints, Raster, Installationsabhängigkeiten und HTTP-API ab. Eine bereits vorhandene SQLite-Ressourcenwarnung tritt sporadisch weiterhin auf. JavaScript-Syntax geprüft; Chromium-Formulare offline mit simulierten API-Antworten getestet, weil Navigation in der Umgebung blockiert wurde. Kein realer Docker-Socket, keine echte Grafana/InfluxDB-Integration oder Unraid-Hardware. Keine produktive Migration durchgeführt.

Offen: profilbasierte Installation, zentrale Remote-Agentenverwaltung, getrennte Token-Provisionierung/Migration, Host-Zuordnung für Loki, sichere Container-Updates und Rollback, vollständige Restore-Tests, Härtung der Docker-Rechte. Vor Produktionsfreigabe Integrationstests in einer isolierten Docker-/Unraid-Umgebung durchführen.
