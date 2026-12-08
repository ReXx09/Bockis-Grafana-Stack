# V5.6.6 – Safe dashboard provider detachment (preview)

Before starting: make an external backup of all appdata. Do not edit Grafana,
restart it or change its mounts during this maintenance operation.
Only the stock single Bocki provider, default SQLite database, matching host
bind mounts, Grafana server admin Basic credentials, organization 1, a published
adaptive overview and a small unambiguous set of known provisioned dashboards
are accepted. Custom providers, unknown files, symlinks, external DB, nonstandard
paths and stale previews are rejected. No automatic action on startup.

Dashboard-Verwaltung -> Migration vorbereiten -> inspect affected UIDs ->
Dateiprovisionierung lösen. A persistent job verifies the existing inventory,
creates and verifies a private SQLite/config backup, rechecks the inventory,
writes a private journal with original dashboard models and provider config,
creates an empty directory in Grafana appdata, modifies the existing provider
file in place (preserving the bind mount inode), sets disableDeletion:true and
points at the empty directory. Grafana's admin reload API detaches the existing
dashboard records without deleting their JSON or database entries. Every original
dashboard model is checked after reload. No restart is requested.
After success, reload the catalog and archive the individual legacy dashboards
after confirming the replacement covers their use. No automatic folder move.

If interrupted or failed after changing the provider, do not repeat or reinstall
blindly. Check /data/dashboard-detach/<backup_id>.json (phase and original
models), the verified backup in the backup center, current provider file and
Grafana dashboard list. A failed job may have applied the provider change.
Do not simply reload the old provider: that could overwrite UI-edited models.
For full recovery use an offline verified Grafana database/config restore
during maintenance, with a current additional backup. No automatic rollback.
The journal and backup may contain confidential dashboard data; protect them.
Fresh installs still group classic templates in Bocki - Vorlagen; the new
migration is opt-in. Nonstandard installations need individual review.
