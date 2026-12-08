# V5.6.3 – Dashboard Redesign

Active adaptive overview, fixed-host dashboards and optional Security imports use
a consistent native Grafana 11 layout. Four compact KPI tiles per line, two trend
or bar-gauge panels per line, full-width notices and logs, filled partial lines.
The overview prioritizes power/storage/SMART before secondary details.
The existing adaptive UID, host UIDs, panel titles, ID calculation, query targets,
thresholds and automatic visibility rules remain unchanged. No metrics are
invented. Shared crosshair and tag-filtered dashboard navigation are enabled.
The unused adaptive firewall action variable was removed; the full Security
dashboard retains the log filter. Logs hide repeated labels by default;
details remain available.

Existing managed dashboards refresh on the next enabled adaptive/inventory
synchronization. Paused dashboards and manual copies are unchanged. Existing
manually imported Security dashboards must be re-imported deliberately using
the same UID (export a backup first). Existing provisioned classic templates
are not rewritten or removed. Dashboard catalog/archiving from V5.6.2 remains
available; a safe migration of existing individual bind mounts is still pending.
No Grafana restart or stack reinstall is needed for managed dashboards.
