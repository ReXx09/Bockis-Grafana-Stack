# V5.6.8 – Dashboard-Ordner und Archiv-Rückkehr

Based on V5.6.7, without the unvalidated V5.6.6 provider migration.
The catalog suggests the designated Bocki - Geräte and Bocki - Network &
Security folder for recognized, non-provisioned active dashboards in the root.
Click Einsortieren to move an individual dashboard. The manager validates UID,
tags, version, save rights and destination folder identity; creates the target
folder if absent; saves the full original model and metadata before the move.
The adaptive overview and custom folders are left untouched. Existing managed
dashboard synchronization preserves the chosen folder. New dashboards are not
automatically moved at creation.

Archived known legacy dashboards with a matching local archive JSON can be
returned to their original title and folder using the explicit restore action.
This is a move of the current dashboard, NOT a restoration of old panel data.
The current model is backed up in /data/dashboard-folder-history. UID, database
ID and panels are retained. The matching original archive snapshot must have
the same dashboard ID and an older version; the archived title must match.
Missing original folders, title conflicts or changed versions stop the move.
The original archive file stays intact. A failed HTTP response can mean a move
was applied: reload the catalog before retrying.

Folder moves may change effective Grafana permissions and alert references.
Check these and take a full external backup before moving dashboards.
No automatic migration, deletion, restart or folder permission changes.
Existing file mounts may still reprovision old dashboards.
