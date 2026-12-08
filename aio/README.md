# Bocki Grafana AIO Manager

The manager is the only container installed by the Unraid template. It stores its state below `/data`, exposes the setup UI on port 8800, and will manage only the five services listed in `aio/services.py`.

## Local smoke test

```powershell
python -m aio.app --bind 127.0.0.1 --port 8800 --data-dir .\aio-data
```

Open `http://127.0.0.1:8800`. The Docker socket is optional for the initial setup UI; service actions report a clear error until the manager runs with `/var/run/docker.sock` mounted.

## Manager aktualisieren

Der Manager aktualisiert sich nicht selbst. Nach einem neuen GHCR-Image in Unraid unter **Docker** beim Container `bocki-grafana-aio` **Force Update** ausfuehren. Die Konfiguration und Daten bleiben im Appdata-Mount erhalten. Danach die WebUI neu laden und die Dienststatus pruefen.

## Login

Die WebUI ist per HTTP Basic-Auth geschuetzt. Benutzername/Passwort koennen ueber die Container-Variablen `AIO_ADMIN_USER` / `AIO_ADMIN_PASSWORD` gesetzt werden. Ohne `AIO_ADMIN_PASSWORD` wird beim ersten Start ein zufaelliges Passwort erzeugt, unter `/data/admin_password.txt` gespeichert mit Dateirechten 0600 gespeichert. Das Passwort wird nicht mehr ins Container-Log geschrieben.

## Dienste-Aktionen

Start, Stopp, Neustart, Image laden und Logs. Der Download eines Images ersetzt keinen laufenden Container; auch ein einfacher Neustart nutzt weiterhin das alte Image. Die Übersicht prüft HTTP-Bereitschaft und CPU-Metriken im Bucket separat.

## Stack neu erstellen

In V5.0 sind Selbstupdate, Stack-Reinstall und Stack-Update in der HTTP-API bewusst gesperrt. Fehlende Dienste können weiterhin installiert werden. Änderungen am Setup konfigurieren vorhandene Container nicht automatisch neu. Produktive Updates nur über Unraid nach geprüftem Backup.

## Telegraf-Konfiguration

Im Bereich **Telegraf-Konfiguration** kann die aktive Konfiguration geladen und bearbeitet werden. Beim Speichern wird die TOML-Syntax geprüft, die vorherige benutzerdefinierte Datei unter `/data/backups/telegraf/` gesichert und der Inhalt persistent als `telegraf.custom.conf` unter `AIO_HOST_DATA_DIR` abgelegt. Anschliessend wird die generierte Konfiguration aktualisiert und der Telegraf-Container neu gestartet. Die benutzerdefinierte Datei hat auch nach einem Stack-Neuaufbau Vorrang vor der Standardkonfiguration.

## Dashboard V3 (alternativ zu bestehenden Dashboards)

Vier neue Dashboards mit eigenen UIDs, Host-Auswahl und einheitlichem Raster werden
bei der Erstellung des Grafana-Containers automatisch provisioniert. Für bestehende
Installationen empfiehlt sich zunächst der manuelle Import der JSON-Dateien:

```sh
python -m aio.dashboards.v3 ./dashboard-imports
```

Details, Import-Anleitung, Einschränkungen und priorisierter Stack-Review:
[Review und Dashboard V3](../docs/REVIEW-V3.md).

## Adaptive V4 (Preview)

Der Reiter Dashboard-Module steuert die adaptive Homelab-Übersicht. Die Automatik ist standardmäßig deaktiviert. Details zur lokalen Installation, USV und Datenerkennung: [V4-Dokumentation](../docs/ADAPTIVE-V4.md).
