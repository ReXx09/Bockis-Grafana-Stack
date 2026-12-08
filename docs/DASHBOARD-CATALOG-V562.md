# V5.6.2 – Dashboard-Verwaltung

Die adaptive Übersicht behält ihre UID bocki-adaptive-v4; bei aktivierter
Synchronisierung wird der Titel aktualisiert. Der Katalog liest die Grafana-Suche
(maximal 1000 sichtbare Dashboards) und prüft bekannte historische UIDs einzeln.
Eigene Dashboards und dateibasierte Provisionierung sind geschützt. Nur bekannte,
mit bocki getaggte, nicht provisionierte und speicherbare Altbestände lassen sich
nach ausdrücklicher Bestätigung einzeln verschieben. Versionskonflikte werden
nicht überschrieben. Vor dem Verschieben wird das ursprüngliche JSON inklusive
Metadaten in /data/dashboard-archive gespeichert (private Dateirechte).
Der Archivordner muss unter der vorgesehenen UID und Titel existieren bzw. angelegt
werden können; keine Ordner oder Dashboards werden gelöscht. Titel erhalten einen
UID-Zusatz, um gleichnamige Einträge zu vermeiden. Grafana-Ordnerberechtigungen
vor und nach dem Verschieben kontrollieren. Zur Rückkehr das Dashboard in Grafana
in den ursprünglichen Ordner verschieben und ggf. den Titel wiederherstellen.
Das JSON ist keine vollständige Datenbank- oder Berechtigungssicherung.

Neue Provider-Dateien gruppieren die klassischen Vorlagen im Ordner
Bocki - Vorlagen. Bestehende Provider-Dateien bleiben unverändert; die bestehenden
einzelnen Bind-Mounts der alten Dashboards erfordern eine separate, geprüfte
Provisionierungs-Migration. Nicht manuell löschen, da Grafana sie wieder erzeugen
oder bei geänderten Dateien löschen kann. Für bestehende Installationen zunächst
die Liste prüfen, keine Neuinstallation. Die alten Vorlagen bleiben aus
Kompatibilitätsgründen im Repository.
