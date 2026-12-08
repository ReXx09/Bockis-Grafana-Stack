# V5.6.10 – Adaptive alert proposals (preview)

Monitoring Plus -> Adaptive Alarm-Konfigurator -> Alarmvorschläge prüfen.
Reads recent fields (15 min) from the configured Influx bucket and verifies
the matching Grafana Flux datasource. Dashboard modules set to off are
excluded. CPU requires cpu-total. These are field-level observations, not
inventory or per-host coverage guarantees. Eight possible fixed templates:
CPU/RAM/disk >90%, SMART health_ok false, generic temperature/SoC >80 C,
APC/NUT battery <30%. Durations 1–5 min. Each uses the latest point in a
five-minute window per series with Grafana reduce and threshold expressions.
Thresholds are starting points, not universally safe hardware limits.
No data and evaluation errors use distinct Grafana states.

Creation is individual, explicit, create-only and paused. The preview
fingerprint, current metric presence, data source, organization, exact UID
and dedicated folder identity are checked again. Existing UIDs are never
updated. API provenance is disabled for these new rules so they can be
edited in Grafana. No contact point, policy, silence or routing modification.
After creation, inspect actual per-series results, thresholds and routing
in Grafana before enabling manually. Enabling may send notifications via
existing policy. No automated enable or delete. A failed response may still
have created a rule: refresh preview and inspect Grafana before retrying.

Host disappearance requires a persistent expected-host inventory and a
missing-series-aware query; not covered here. UPS on-battery state and
runtime are not inferred from charge. No alert delivery or nonempty real
evaluation claim. CI validates API creation of a paused rule using a
test datasource, not its evaluation against real InfluxDB.
