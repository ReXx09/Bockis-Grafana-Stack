# V5.6.7 – Mehrfacharchivierung (Preview)

This release branches from published V5.6.5, intentionally excluding the
unvalidated provider detachment experiment in PR #7. It addresses existing
non-provisioned dashboards, not the underlying provider configuration.

Dashboard-Verwaltung -> Liste prüfen -> select individual eligible dashboards
or use "Alte Gesamtübersichten auswählen" (only the two exact legacy overview
UIDs). No selection is made automatically. Review replacements, existing
alert references, folder permissions and make an external backup first.
Click "Auswahl archivieren" and confirm. The persistent job checks every
selected UID, Bocki tag, version, save permission and provisioning status before
the first move. Each individual move rechecks these conditions and saves the
original model and metadata in /data/dashboard-archive. The new legacy
bocki-unraid UID is eligible only with the Bocki tag and the same checks.
No deletion, restart, provider mutation or automatic rollback.

A partial/unconfirmed result is marked failed in the job history. Earlier
confirmed moves remain; the remaining items are not attempted. Refresh the
catalog before retrying. A lost API response may mean a move was applied.
After successful moves, refresh Grafana. Existing mounted JSON files are
unchanged and may cause the old dashboards to reappear on future provisioning.
Check again after the next planned Grafana restart. This is not a permanent
provider migration. Archived data is not deleted. A Grafana folder move can
change effective permissions; the JSON backup alone is not a permission or
database backup. The full V5.6.6 provider migration remains unmerged.
