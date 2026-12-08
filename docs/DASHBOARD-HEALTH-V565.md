# V5.6.5 – Health overview and safe cleanup preflight

The main dashboard shows a stack-wide data collection status for enabled/visible
modules. This counts observed field freshness, not physical health, and is
independent of Grafana's host filter. Hardware summary stats show worst reported
SMART state, highest filesystem usage and lowest UPS battery per host where
supported fields were detected and enabled. They query the last five minutes
relative to the dashboard's selected end time. Missing series are not healthy.
Detailed panels remain available and their IDs are unchanged. These are visual
indicators, not alert rules or notifications.

Dashboard-Verwaltung -> Provisionierung prüfen lists current Docker mounts and
counts active, archivable, provisioned and other dashboards. This is read-only.
Archive non-provisioned known legacy dashboards individually via the existing
archive action after checking their replacement. Existing provider config and
mounts are never altered by this feature. A complete move of provisioned
dashboards still requires actual inspection, backup, and a tested migration;
do not delete source files manually.

Removed old implicit dashboard unlink/replacement during provision_files.
New provider files set disableDeletion:true; existing providers remain unchanged.
Previously customized files are preserved even when their UID/row names match
legacy templates. No service recreation or restart is required for this release.
