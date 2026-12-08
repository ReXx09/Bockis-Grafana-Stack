# V5.6.1 – Runtime logs

Default INFO level. Optional AIO_LOG_LEVEL=DEBUG/INFO/WARNING/ERROR.
Timestamps are UTC with explicit offset. Logs include startup, network initialization,
Docker availability, service status transitions, readiness states, exit code if
available, accepted management operations and job outcomes. Every 60 seconds
a read-only status check runs; unchanged states are not repeated except for
a summary every 15 minutes. A failed check is not proof of hardware failure.
No raw Docker responses, process command lines, HTTP payloads, query strings,
passwords, tokens or job results are logged. Raw service logs are available
separately via the service UI or docker logs and may contain sensitive details.
No automatic start, reinstall, or configuration migration is triggered by logging.
