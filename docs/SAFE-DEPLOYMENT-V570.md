# V5.7.0 – Safe Deployment foundations (Preview)

Safe Operations: prepare an image for a service, then select Wartungsplan prüfen.
Requires an image preparation less than one hour old, running exact original
container, old and new local image IDs, unchanged candidate tag and matching
OS/architecture/variant. Displays mount destinations, network count and risks.
No raw inspect or secrets are returned in API output. Multiple networks,
privileged containers and writable or non-bind mounts are explicitly flagged.

Wartungsplan sichern creates a manual verified configuration/SQLite backup,
rechecks the same fingerprint and writes a private /data/deployment-plans JSON
including original Docker inspect and backup ID. This contains credentials;
keep local and protect it. The backup does NOT include InfluxDB or Loki data,
the container writable layer or volume contents. Plan snapshots are not an
executable restore specification and are not automatically reused or pruned.
No production container stop, rename, creation, deletion, self-update or
rollback is enabled. External edits can invalidate a previously saved plan.

The hosted CI rehearses replacing two disposable network-none Alpine
containers, detects an intentional exit 42 and restores the original stopped
container by ID. It also checks a successful candidate while retaining the
original. This is NOT a live Bocki service readiness, data migration, or
production rollback test. No production access. Future deployment must
handle network aliases, restart policy, host ports, custom mounts, app data
compatibility, service-specific readiness, interruption recovery and external
backups before enabling any actual replacements.

The Docker client now allows 60 seconds of socket inactivity for stop/restart
requests instead of 10 seconds, to accommodate the default graceful stop.
Custom stop periods longer than this still require separate handling. The
isolated test containers have a two-second stop grace period.
