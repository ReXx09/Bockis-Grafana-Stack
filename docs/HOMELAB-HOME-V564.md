# V5.6.4 – Homelab Home

- Dashboard-Module: choose expanded or compact, save/sync. Existing installations
  default to expanded. Compact nests healthy temperature, Docker, network and
  Uptime Kuma rows; warnings, USV, SMART, storage and firewall stay expanded.
  Panel IDs, queries and UID are preserved. The layout setting is persisted in
  adaptive-v4.json, included in backups. Restore-modules intentionally preserves
  the current layout. Grafana users can expand rows in the dashboard.
- Dashboard-Verwaltung: filter catalog by active, legacy and custom dashboards.
  Set the managed overview as the organization home explicitly after checking
  its UID and the current preference. Only homeDashboardUID is patched. Prior
  home UID is backed up under /data/dashboard-home. To undo, use Grafana
  Organization preferences and select the previous home (or Grafana default).
  Personal/team preferences may override the organization default.
  This requires Grafana organization admin permissions.
- Wall monitor: direct kiosk link. No new public endpoints or anonymous access.
- Existing provisioned dashboards remain protected. Their migration needs
  an offline backup and exact review of Grafana provider files and Docker binds.
  No automated migration, removal, container restart or new dashboard copies.
  Native Grafana responsiveness is used; smartphone/tablet visual validation
  is still pending. Host and Security layouts remain as in V5.6.3.
