"""Bounded, secret-free operational logging to stdout."""
import logging
import os
import re
import time
from datetime import datetime, timezone

from .services import SERVICE_DEFINITIONS

LOG = logging.getLogger("bocki")
KINDS = frozenset(("backup", "verify", "restore-modules", "stage-image",
                   "doctor", "inventory-scan", "host-dashboard", "energy-report",
                   "firewall-report", "alert-inventory", "dashboard-archive-batch", "deployment-plan", "alloy-candidate", "alloy-exchange"))
ROUTES = frozenset(("/api/setup", "/api/install", "/api/jobs", "/api/dashboard-catalog/archive", "/api/dashboard-catalog/organize", "/api/dashboard-catalog/restore", "/api/dashboard-home", "/api/alert-rules/create", "/api/host-watch", "/api/host-watch/rule",
    "/api/backup-schedule", "/api/dashboard/v4", "/api/inventory",
    "/api/inventory/host-modes", "/api/inventory/host-dashboard",
    "/api/inventory/agent-template", "/api/install-profile/preview",
    "/api/config/telegraf", "/api/energy-settings", "/api/backup/dashboards",
    "/api/manager/update", "/api/reinstall", "/api/stack/update"))
LEVELS = {"DEBUG": logging.DEBUG, "INFO": logging.INFO,
          "WARNING": logging.WARNING, "ERROR": logging.ERROR}
STATES = frozenset(("ready", "observed", "warning", "unknown", "inactive"))

class UTCFormatter(logging.Formatter):
    def formatTime(self, record, datefmt=None):
        return datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="seconds")

def configure():
    level = os.getenv("AIO_LOG_LEVEL", "INFO").upper()
    handler = logging.StreamHandler(__import__("sys").stdout)
    handler.setFormatter(UTCFormatter("%(asctime)s [%(levelname)s] %(message)s"))
    LOG.handlers[:] = [handler]
    LOG.propagate = False
    LOG.setLevel(LEVELS.get(level, logging.INFO))

def job_kind(kind):
    return kind if isinstance(kind, str) and kind in KINDS else "unknown"

def route_name(path):
    if path in ROUTES:
        return path
    if path in {"/api/stack/" + a for a in ("start", "stop", "restart")}:
        return path
    if path in {f"/api/services/{s}/{a}" for s in SERVICE_DEFINITIONS
                for a in ("start", "stop", "restart", "update")}:
        return path
    return "other"

def post_result(path, status):
    if route_name(path) == "other":
        return
    LOG.log(logging.WARNING if status >= 400 else logging.INFO,
            "API POST %s HTTP=%d", route_name(path), status)

def container_status(raw):
    """Do not print arbitrary Docker status strings."""
    raw = str(raw).lower()
    match = re.match(r"^exited(?: \(([0-9]{1,3})\))?(?: |$)", raw)
    if match:
        return "exited" + (" exit_code=" + match[1] if match[1] else "")
    if raw == "running" or raw.startswith("up "):
        return "running"
    for state in ("restarting", "paused", "created", "dead", "removing", "not-created"):
        if raw == state or raw.startswith(state + " ") or raw.startswith(state + " ("):
            return state
    return "unknown"

class StatusMonitor:
    def __init__(self):
        self.previous = None
        self.last_summary = 0

    def sample(self, manager, check):
        snapshot = check(manager)
        available = snapshot.get("docker_available") is True
        current = {}
        for service in SERVICE_DEFINITIONS:
            item = snapshot.get("services", {}).get(service, {})
            state = item.get("state")
            state = state if isinstance(state, str) and state in STATES else "unknown"
            status = container_status(item.get("status", "unknown")) if available else "unknown"
            current[service] = (status, state)
        before = self.previous
        if before is None or before[0] != available:
            LOG.log(logging.INFO if available else logging.WARNING,
                    "Docker API %s", "available" if available else "unavailable")
        for service, (status, state) in current.items():
            if before is None or before[1].get(service) != (status, state):
                level = logging.INFO if state in ("ready", "observed") else logging.WARNING
                LOG.log(level, "Service %s container=%s check=%s", service, status, state)
        self.previous = (available, current)
        if time.monotonic() - self.last_summary >= 900 or before is None:
            LOG.info("Status summary: %d/%d running, %d/%d readiness or data confirmed",
                     sum(s == "running" for s, _ in current.values()), len(current),
                     sum(s in ("ready", "observed") for _, s in current.values()), len(current))
            self.last_summary = time.monotonic()

    def run(self, manager, stop, check):
        while not stop.is_set():
            try:
                self.sample(manager, check)
            except Exception:
                # Exceptions and response payloads may contain credentials.
                LOG.warning("Status check failed; details omitted")
            if stop.wait(60):
                return
