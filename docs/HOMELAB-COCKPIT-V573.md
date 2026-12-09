# V5.7.3 – Homelab Cockpit

Design inspiration: TheGeekFreaks Unraid Dashboard 1.6 (Grafana catalog 13870,
https://grafana.com/grafana/dashboards/13870-thegeekfreaks-unraid-dashboard-1-6/).
Its catalog documents stat, bar gauge, graph, table, log and text panels.
The original screenshots were not accessible during implementation; this is
an independent approximation, not an exact reproduction or imported JSON.
No logos, third-party theme CSS, old plugins or external assets are copied.

In Dashboard-Module choose **Cockpit – große Anzeigen und dichte Diagramme**,
save, and enable adaptive synchronization if it is not already active.
Existing expanded/compact selections remain unchanged until the user chooses
the new layout. Grafana's own Dark Theme can be selected in user preferences.

The existing adaptive overview UID, folder, stable panel IDs, host variable,
queries, field mappings and thresholds are retained. The new layout adds a
static Bocki header, converts CPU and RAM current stats to native gauges,
uses full-colored status tiles for selected threshold-backed panels,
gradient horizontal bars and compact filled trend charts with last/max
legends. All existing modules, warnings and alert list remain visible
when selected; absent optional modules remain absent. Current KPI readings
still refer to the end of the selected Grafana time range, not necessarily
wall-clock now. Missing data are not interpreted as healthy.
No additional service, database migration or log collector changes.
Existing host/security dashboards retain their layout in this release.

Unit tests exercise all 256 module combinations and verify query/ID/semantic
preservation. Grafana 11.5.2 integration saves and reads the new dashboard,
switches back and republishes it. Actual browser rendering and comparison
with the original screenshot remain to be verified on a live installation.
