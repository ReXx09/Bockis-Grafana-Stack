# V5.6.11 – Expected hosts and heartbeat monitoring

Smart Discovery must be enabled and scanning successfully. Devices with recent
system/uptime points can be explicitly added to the expected host list under
Geräte. Choose 15, 30 or 60 minutes. The list persists in host-watch-v5611.json,
scoped by organization and bucket, and is included in new local backups.
At most 64 total entries across scopes. The local status is as of the latest
successful inventory scan, not a ping or proof of physical availability. Other
measurements do not reset the uptime heartbeat. Failed, paused, old or
different-scope scans are unknown. Missing inventory history is unknown.
The browser refreshes the inventory view every minute; scans are every five
minutes, so detection may be delayed. No independent notification worker.

Create a separate paused Grafana heartbeat rule per selected host. The Flux
query seeds a zero even when that host's uptime series disappears; a recent
point yields one. Database errors remain errors. A healthy data pipeline with
an empty bucket also triggers missing heartbeat, not proof the host is off.
Stable UID is scoped by organization/bucket/host, no existing rule is updated.
Review actual evaluation, thresholds and existing routing in Grafana before
manually activating. Removing an expected host does not delete/pause an
existing Grafana rule; manage that separately. The UI creates rules only when
the latest inventory status is recent. No automatic enable or delete.
CI checks real Flux results and paused Grafana creation separately; end-to-end
evaluation and delivery still require testing. No stack reinstall.
