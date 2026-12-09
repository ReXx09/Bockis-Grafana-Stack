# V5.7.1 – Alloy candidate startup

After staging a different Alloy image and inspecting the maintenance plan, an
explicit job can start the exact candidate ID in an isolated container using
only the confirmed stock Alloy config bind, read-only. Custom configuration,
different mount, or stale plan blocks this check. No network, published ports,
production state, secret environment, Docker socket or host devices. Read-only
root, temporary storage, dropped capabilities, no-new-privileges and resource
limits. Three consecutive loopback readiness responses are required. No external
log delivery is tested in this check. The owned temporary container is removed
by ID and ownership label; interruption or uncertain Docker response can leave
a bocki-alloy-check-* container that requires manual inspection. No production
service is stopped or replaced. Original identity and configuration are
rechecked after validation.

CI uses the actual pinned Alloy image for the isolated startup test and a
same-image replacement/rollback rehearsal with real network alias, UDP and
HTTP port mappings and readiness endpoint. This is not a cross-version data
compatibility or end-to-end log-flow test for the replacement. The existing
firewall integration separately tests syslog delivery. No production rollback
or self-update enabled; further work must handle service-specific state,
external Docker changes, interruption and log loss during downtime.
