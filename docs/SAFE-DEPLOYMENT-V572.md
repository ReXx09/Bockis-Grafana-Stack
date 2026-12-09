# V5.7.2 – Experimental one-shot Alloy exchange

Disabled by default. Only opt in after external backup, a maintenance window,
and exclusive control of Docker (no Unraid updates, restarts or other tools).
Set AIO_EXPERIMENTAL_ALLOY_EXCHANGE=1 only if testing this preview deliberately.
The manager offers the explicit exchange action after a fresh Alloy plan.
No other service can use it. Standard configuration, one read-only config
mount, one expected network, exact ports, no custom hostname, restart policy
and full effective configuration comparison are required. Candidate changes
to default environment, command or labels may intentionally block the update.
No copying production writable layers. UDP logs can be lost during downtime.

The exact image is checked in isolation, a private verified backup/inspect
plan is saved, and a stopped candidate is created and compared before the
original is stopped. Original restart policy is disabled before stopping.
The original remains intact under bocki-alloy-previous-<token>. The candidate
takes the original name, is checked for readiness and alias, and receives the
original restart policy. If a candidate fails, only its verified owned ID is
removed, and the original ID is renamed, started, and its policy restored.
No automatic deletion of originals, data rollback, or continuous delivery
guarantee. Readiness is not a log delivery test.

Private /data/alloy-exchange journal records transitions. Any journal blocks
another exchange until manually reviewed. After interruption or uncertain
Docker response, inspect the recorded IDs and phases manually; no automatic
retry or startup recovery. Never remove an unknown container by name. Disable
the experimental flag after testing. No automatic cleanup of original or
journal. CI tests actual engine with two distinct image IDs based on the same
Alloy release and injected readiness failure; does not prove cross-version
compatibility or production backup restoration.
