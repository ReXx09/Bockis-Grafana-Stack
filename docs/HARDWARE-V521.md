# Bocki AIO V5.2.1 – Adaptive Hardware Monitoring

Manager-Version `0.5.2.1-preview`, auf Basis V5.2. Vorhandene Fachcontainer, V3/V4-Dashboards und Wartungsfunktionen bleiben unverändert. Kein automatischer Container-Austausch.

## Installation

1. Vollständiges externes Appdata-Backup erstellen. Die internen AIO-Backups sind nicht verschlüsselt und enthalten nicht alle InfluxDB-/Loki-Daten.
2. ZIP entpacken, in den Repository-Ordner wechseln und `docker build -f aio/Dockerfile -t bockis-grafana-aio:0.5.2.1-preview .` ausführen.
3. Nur AIO-Manager nach Sicherung mit dem lokalen Image neu erstellen, vorhandene Ports, Mounts, Umgebungsvariablen und Datenpfade beibehalten. Nicht den gesamten Stack neu installieren. Image wurde nicht bei GHCR veröffentlicht.
4. In der Manager-WebUI **Geräte** öffnen, Erkennung aktivieren, speichern, **Jetzt erkennen** ausführen. Nach erfolgreichem Job zurück zur Geräteansicht.
5. Für einen Host **Host-Dashboard aktivieren** wählen, im Job-Verlauf Ergebnis prüfen, zurück zu Geräte und **Host öffnen** wählen. Bereits aktivierte Dashboards werden nach jeder Inventarabfrage (normal alle fünf Minuten) nur bei verändertem Layout/Status erneut veröffentlicht. Nach Änderung im offenen Grafana-Browser neu laden. **Pausieren** beendet die Synchronisierung, löscht aber kein Dashboard.

## Verhalten und Grenzen

- Eigenes Dashboard pro Host: deterministische UID aus Organisation, Bucket und Host; feste Flux-Filter (exakte Hostgleichheit, expliziter Bucket). Maximal 16 Einträge insgesamt, einschließlich pausierter und früherer Scopes. Hostname 1–128 Zeichen aus Buchstaben, Ziffern, Punkt, Bindestrich, Unterstrich; sonst bleibt die Inventaransicht nutzbar, aber kein Host-Dashboard. Buckets mit `$` oder Kontrollzeichen werden nicht unterstützt.
- Opt-in, keine automatische Dashboard-Flut. Die V4-Gesamtübersicht bleibt stackweit und behält ihre eigene Modulsteuerung. Host-Dashboards folgen den beobachteten Feldern; globale An/Aus-Modi gelten hier nicht. Keine manuelle Modulabschaltung je Host in diesem Schritt. Bereits gesehene Felder bleiben gespeichert; stillgelegte Hardware lässt sich noch nicht gezielt aus dem Inventar entfernen.
- Keine noch nie empfangenen Felder, keine Platzhalter für nicht erkannte Hardware. Bei ausbleibenden Daten bleiben bekannte Panels mit Statuswarnung erhalten. Bei pausiertem/defektem Inventar keine automatische Veröffentlichung. Die Anzeige kann bis zur nächsten Inventarabfrage bzw. bei Grafana-Fehlern veraltet sein. Status der Datenerfassung ist keine physische Ausfallbestätigung. Stat-Panels beziehen sich auf das Ende des Grafana-Zeitraums.
- Der Publisher verwendet die vorhandene InfluxDB-Datenquelle UID `InfluxDB` und deren Organisation. Bei Scope-Wechsel werden alte Einträge nicht synchronisiert oder gelöscht; alte Dashboards manuell prüfen/archivieren, insbesondere wenn die Datenquelle auf eine andere Organisation umgestellt wird. Hostfilter sind keine Zugriffsberechtigungen. Keine Zuordnung von Loki-Firewall-Logs zu Hosts.
- Registry `host-dashboards-v521.json` im Manager-Datenpfad, Bestandteil neuer AIO-Backups. Unverwandte und provisionierte Dashboard-UIDs werden nicht überschrieben; Kopien eigener Dashboards separat verwalten. Keine automatische Löschung. Ein wiederholtes manuelles Synchronisieren erzwingt Veröffentlichung (z.B. nach manuellem Löschen); unveränderter automatischer Lauf erkennt manuell gelöschte Dashboards nicht.

## Hardware-Metriken

| Modul | Quelle | Voraussetzung |
|---|---|---|
| NVIDIA GPU | `nvidia_smi`: utilization_gpu, memory_used, memory_total, temperature_gpu, fan_speed, power_draw | Treiber und nvidia-smi für den Telegraf-Prozess verfügbar |
| ZFS ARC | `zfs`: arcstats_size, arcstats_c | inputs.zfs, Zugriff auf ZFS-Statistiken |
| ZFS-Pools | `bocki_zpool`: used_percent, health_code | optionaler Collector, zpool list |
| Unraid Array | `bocki_unraid`: array_started, parity_progress_percent, parity_errors | optionaler Collector, lesbares var.ini |
| Lüfter | `bocki_fan`: rpm | optionaler Collector, Linux hwmon |
| Energie | `upsd/real_power`, optional `bocki_energy/power_w`, `bocki_energy/energy_kwh_total` | NUT-Gerät mit Wirkleistung bzw. externer Smart-Meter-Collector |

NVIDIA- und ZFS-ARC-Vorlagen im Agent-Konfigurator sind eigenständige **native** Telegraf-Konfigurationen. Für einen bereits installierten Agenten nur die benötigten Input-Blöcke ergänzen, nicht den Output doppelt einrichten. Für Container sind Hardware-Geräte, Programme, Bibliotheken und Mounts separat zu konfigurieren. Die bestehenden Telegraf-Images wurden nicht verändert. Intel-/AMD-GPU-Telemetrie ist noch nicht implementiert.

### Optionaler Collector

`telegraf/collectors/bocki_hardware.py` ist ein Python-3-Skript ohne Drittanbieter-Abhängigkeiten; es läuft auf dem Host, nicht automatisch im AIO-Manager. Installiere es auf dem gewünschten Host, z.B. unter `/opt/bocki/bocki_hardware.py`, und teste die passende Auswahl:

```sh
python3 /opt/bocki/bocki_hardware.py --unraid --zpool --fans
```

Nur passende Schalter nutzen. `hardware-example.conf` zeigt die Integration über `inputs.exec` im nativen Telegraf. Python3 muss separat vorhanden sein. Die Skriptausgabe enthält ausschließlich numerische allowlist-Metriken, keine Inhalte von var.ini, keine Tokens. Telegraf ergänzt seinen Host-Tag. Keine Schreibzugriffe auf Hardware, keine Root-Eskalation. Keine automatischen Änderungen an Unraid oder ZFS. `zpool list -Hp -o name,size,alloc,health` liefert Belegung und groben Gesundheitsstatus: 1 = ONLINE, 0 = bekannter anderer Zustand; keine Aussage über Datenintegrität. `mdState` STARTED/STOPPED ergibt Array-Zustand, nicht Paritätsgültigkeit. `mdResyncPos/mdResyncSize` zeigt den gemeldeten Synchronisationsfortschritt (auch Rebuild), `sbSyncErrs` die letzten gemeldeten Sync-Fehler. Bei unbekannten Feldern werden sie ausgelassen. Unraid-interne Feldsemantik kann versionsabhängig sein; Live-Abgleich erforderlich. Lüfterwerte stammen aus `fan*_input` in hwmon; stabile Chip-Zuordnung ist nicht auf jedem Host garantiert.

### Externer Energiezähler

Optionaler, expliziter Line-Protocol-Vertrag (Beispieldaten, **nicht** in produktive Buckets schreiben):

```text
bocki_energy,host=unraid-01,meter=main power_w=142.0,energy_kwh_total=1234.5
```

Leistungswerte sind Watt; Zählerstand ist kumulativ in kWh. Kein automatischer Smart-Meter-Connector, keine Hochrechnung aus USV-Last in Prozent, noch keine kWh-Differenz oder Tarif-/Kostenberechnung. Keine Doppelzählung unterschiedlicher Zähler.

## Beispiel-Dashboards

`dashboard-imports/v521-preview/` enthält zwei generierte JSON-Beispiele für fiktive Hosts in Bucket `homelab`. Sie sind keine Live-Exporte. Feste Host-/Bucketfilter müssen passen; für echte Geräte bevorzugt den Manager nutzen. Beispiele tragen bewusst keine Manager-Eigentums-Tags und eigene Demo-UIDs. Sie werden bei Import nicht automatisch verwaltet. Das Beispiel enthält keine simulierten Daten als Datenquelle.

## Tests und Produktionsgrenzen

Python-Regressionstests, lokale HTTP-API mit gemockter Grafana-Veröffentlichung, Collector-Parser mit Fixtures, JSON-Raster, TOML, JS-Syntax und XML geprüft. Der bestehende GitHub-Actions-InfluxDB-Test wurde um Hardware-Metriken und generierte Flux-Abfragen erweitert. Hier steht kein Docker zur Verfügung; die CI wurde nicht ausgeführt, keine echten Hardware-/Grafana-/InfluxDB-End-to-End-Tests, keine Veröffentlichung. Vor produktivem Einsatz auf einem Testsystem validieren. Update-Worker bleibt auf Vorbereitung beschränkt, vollständiger Restore und Rollback offen.

## Referenzen

- Telegraf 1.34.0 NVIDIA: https://github.com/influxdata/telegraf/blob/v1.34.0/plugins/inputs/nvidia_smi/README.md
- Telegraf 1.34.0 ZFS: https://github.com/influxdata/telegraf/blob/v1.34.0/plugins/inputs/zfs/README.md
- Telegraf 1.34.0 NUT: https://github.com/influxdata/telegraf/blob/v1.34.0/plugins/inputs/upsd/upsd.go
- Unraid API schema: https://github.com/unraid/api/blob/main/api/generated-schema.graphql
- Unraid Dynamix Monitor: https://github.com/limetech/dynamix/blob/master/plugins/dynamix/scripts/monitor
