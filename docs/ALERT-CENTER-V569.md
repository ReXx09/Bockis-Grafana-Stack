# V5.6.9 – Alarm Center

The existing adaptive overview gains a native Grafana 11 alert list panel
under System · Status. It remains expanded in compact mode and shows up to
20 visible Grafana-managed firing, pending, no-data and error entries. The
panel is organization-wide (within viewer permissions), independent of the
host filter and dashboard time range. No rules are created automatically.
An empty list is not proof of a healthy system.

Monitoring Plus now has a read-only live rule status summary using Grafana
11's Prometheus-compatible Grafana rule endpoint, with limit_alerts=0.
The returned values count visible alerting rules, not instances or devices.
A rule may count in multiple columns (e.g. firing and evaluation error).
Unknown and empty are distinct. No raw rule definitions, labels, queries,
credentials, error payloads or contact settings are returned or persisted.
The existing contact point configuration report remains separate.
Manual refresh and 60-second polling while Monitoring Plus is visible.

No additional services or plugins, no new alert rules, no notification
test or routing changes. Use Grafana Alerting to configure rules and delivery.
Existing managed overview UID remains unchanged. Enable/sync adaptive
overview after updating the manager. Visual browser validation of the native
panel and non-empty real rule evaluation remain separate from API tests.
