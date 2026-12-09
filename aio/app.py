"""Small dependency-free HTTP manager for the Unraid AIO container."""

from __future__ import annotations

import argparse
import base64
import http.client
import json
import os
import secrets
import shutil
import tomllib
import threading
from .adaptive import AdaptiveManager, atomic_json
from .health import overview
from .monitoring_plus import EnergySettings, energy_report, alert_inventory, latest as latest_monitoring, WINDOWS
from .network_security import firewall_report, WINDOWS as FIREWALL_WINDOWS
from .doctor import diagnose, latest as latest_doctor
from .webui import asset
from .security_center import Audit, private_file, report as security_report
from .jobs import Jobs
from .dashboard_catalog import (catalog as dashboard_catalog, archive as archive_dashboard,
                                archive_batch, validate_batch)
from . import dashboard_home, dashboard_migration, dashboard_folders, alert_center, alert_rules, host_watch
from .runtime_log import LOG, configure as configure_logging, post_result, StatusMonitor
from .safe_backup import BackupStore
from .backup_schedule import BackupSchedule
from .discovery import Inventory, agent_template
from .host_dashboards import HostDashboards
from .dashboards.host import MODULE_LABELS as HOST_MODULE_LABELS
from .install_profiles import preview as profile_preview
from .update_worker import run_worker, reports
from . import deployment_plan, alloy_candidate, alloy_exchange, alloy_recovery
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .docker_api import DockerApiError, DockerClient
from .orchestrator import StackOrchestrator, telegraf_config
from .services import ALLOWED_ACTIONS, SERVICE_DEFINITIONS

MONITORING_NETWORK = "bocki-monitoring"

DEFAULT_CONFIG = {
    "configured": False,
    "public_host": os.getenv("AIO_PUBLIC_HOST", ""),
    "organization": "home",
    "bucket": "homelab",
    "retention": "30d",
    "grafana_admin_user": "admin",
    "influx_admin_user": "admin",
    "host_data_dir": os.getenv("AIO_HOST_DATA_DIR", "/mnt/user/appdata/bocki-grafana-aio"),
    "grafana_port": int(os.getenv("AIO_GRAFANA_PORT", "3000")),
    "influxdb_port": int(os.getenv("AIO_INFLUXDB_PORT", "8086")),
    "loki_port": int(os.getenv("AIO_LOKI_PORT", "3100")),
    "alloy_port": int(os.getenv("AIO_ALLOY_PORT", "12345")),
    "proxy_host": os.getenv("AIO_PROXY_HOST", "172.17.0.1"),
    "syslog_port": int(os.getenv("AIO_SYSLOG_PORT", "5514")),
    "uptime_kuma_url": os.getenv("AIO_UPTIME_KUMA_URL", ""),
}


def read_json(path: Path, fallback: dict[str, Any]) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return dict(fallback)


class DockerUnavailable(RuntimeError):
    pass


class Manager:
    def __init__(self, data_dir: Path, docker: DockerClient | None = None) -> None:
        self.operation_lock = threading.Lock()
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = data_dir / "config.json"
        private_file(self.config_path)
        self.config = read_json(self.config_path, DEFAULT_CONFIG)
        self.audit = Audit(data_dir / "audit-v56.json")
        self.adaptive = AdaptiveManager(data_dir / "adaptive-v4.json")
        self.inventory = Inventory(data_dir / "inventory-v52.json")
        self.host_watch = host_watch.HostWatch(data_dir / "host-watch-v5611.json")
        self.host_dashboards = HostDashboards(data_dir / "host-dashboards-v521.json")
        self.docker = docker or DockerClient()
        self.docker_error: str | None = None
        self.admin_user = os.getenv("AIO_ADMIN_USER", "admin")
        self.admin_password = self._load_admin_password()
        self.energy = EnergySettings(data_dir / "energy-v54.json")
        self.jobs = Jobs(data_dir / "jobs-v51.json")
        self.backups = BackupStore(self)
        self.backup_schedule = BackupSchedule(self)
        self.update_reports = data_dir / "update-preflight"
        self._connect_monitoring_network()

    def _load_admin_password(self) -> str:
        env_password = os.getenv("AIO_ADMIN_PASSWORD", "").strip()
        if env_password:
            return env_password
        secret_path = self.data_dir / "admin_password.txt"
        private_file(secret_path)
        if secret_path.exists():
            return secret_path.read_text(encoding="utf-8").strip()
        password = secrets.token_urlsafe(18)
        fd = os.open(secret_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(password)
        return password

    def _connect_monitoring_network(self) -> None:
        if not Path(self.docker.socket_path).exists():
            self.docker_error = "Docker-Socket nicht gefunden: /var/run/docker.sock"
            return
        try:
            if not hasattr(self.docker, "connect_network"):
                return
            self.docker.ensure_network(MONITORING_NETWORK)
            self.docker.connect_network(MONITORING_NETWORK, "bocki-grafana-aio")
            for service in SERVICE_DEFINITIONS:
                container_name = f"bocki-aio-{service}"
                try:
                    self.docker.connect_network(MONITORING_NETWORK, container_name)
                except DockerApiError as error:
                    if "no such container" not in str(error).lower():
                        raise
        except (OSError, DockerApiError, ValueError) as error:
            self.docker_error = str(error)

    def save_config(self, values: dict[str, Any]) -> dict[str, Any]:
        config = dict(DEFAULT_CONFIG)
        config.update(self.config)
        secret_fields = {"grafana_admin_password", "influx_admin_password"}
        changed_fields = []
        for key, value in values.items():
            if key in secret_fields:
                if not str(value).strip():
                    continue
                changed_fields.append(key)
                config[key] = value
                continue
            if config.get(key) != value:
                changed_fields.append(key)
            config[key] = value
        config["configured"] = True
        config.setdefault("influx_admin_token", secrets.token_urlsafe(32))
        atomic_json(self.config_path, config)
        self.config = config
        result: dict[str, Any] = {"changed_fields": changed_fields}
        new_grafana_password = str(values.get("grafana_admin_password", "")).strip()
        if new_grafana_password:
            result["grafana_password_synced"] = self._sync_grafana_admin_password(new_grafana_password)
        new_influx_password = str(values.get("influx_admin_password", "")).strip()
        if new_influx_password:
            result["influx_password_synced"] = self._sync_influx_admin_password(new_influx_password)
        return result

    def _sync_grafana_admin_password(self, password: str) -> bool:
        if not Path(self.docker.socket_path).exists():
            return False
        try:
            self.docker.exec_run("bocki-aio-grafana", ["grafana-cli", "admin", "reset-admin-password", password])
            return True
        except (OSError, DockerApiError, ValueError, AttributeError):
            return False

    def _sync_influx_admin_password(self, password: str) -> bool:
        if not Path(self.docker.socket_path).exists():
            return False
        username = self.config.get("influx_admin_user", "admin")
        token = self.config.get("influx_admin_token", "")
        try:
            self.docker.exec_run(
                "bocki-aio-influxdb",
                ["influx", "user", "password", "--name", username, "--password", password, "--token", token, "--host", "http://localhost:8086"],
            )
            return True
        except (OSError, DockerApiError, ValueError, AttributeError):
            return False

    def install_stack(self) -> dict[str, Any]:
        if not self.config.get("configured"):
            raise ValueError("Bitte zuerst das Setup speichern")
        host_data_dir = Path(self.config.get("host_data_dir", os.getenv("AIO_HOST_DATA_DIR", "/mnt/user/appdata/bocki-grafana-aio")))
        try:
            created = StackOrchestrator(self.data_dir, host_data_dir, self.docker).install(self.config)
        except (DockerApiError, OSError, ValueError) as error:
            self.config["last_error"] = str(error)
            atomic_json(self.config_path, self.config)
            raise
        self.config.pop("last_error", None)
        atomic_json(self.config_path, self.config)
        return {"status": "installed", "created": created}

    def reinstall_stack(self) -> dict[str, Any]:
        if not self.config.get("configured"):
            raise ValueError("Bitte zuerst das Setup speichern")
        backup_dir = self.backup_grafana_dashboards(include_config=True)
        removed_dashboards = self.remove_legacy_grafana_dashboards()
        host_data_dir = Path(self.config.get("host_data_dir", os.getenv("AIO_HOST_DATA_DIR", "/mnt/user/appdata/bocki-grafana-aio")))
        try:
            recreated = StackOrchestrator(self.data_dir, host_data_dir, self.docker).reinstall(self.config)
        except (DockerApiError, OSError, ValueError) as error:
            self.config["last_error"] = str(error)
            atomic_json(self.config_path, self.config)
            raise
        self.config.pop("last_error", None)
        atomic_json(self.config_path, self.config)
        return {"status": "reinstalled", "recreated": recreated, "backup": str(backup_dir), "removed_dashboards": removed_dashboards}

    def remove_legacy_grafana_dashboards(self) -> list[str]:
        if not self.docker.container_exists("bocki-aio-grafana"):
            return []
        target = self.proxy_target("/grafana/api")
        if not target:
            return []
        hostname, port, _ = target
        username = str(self.config.get("grafana_admin_user", "admin"))
        password = str(self.config.get("grafana_admin_password", ""))
        credentials = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        removed = []
        connection = http.client.HTTPConnection(hostname, port, timeout=5)
        try:
            for uid in ("bocki-all-in-one", "bocki-opnsense-firewall"):
                connection.request("DELETE", f"/grafana/api/dashboards/uid/{uid}", headers={"Authorization": f"Basic {credentials}"})
                response = connection.getresponse()
                response.read()
                if response.status in {HTTPStatus.OK, HTTPStatus.NOT_FOUND}:
                    removed.append(uid)
        except (OSError, http.client.HTTPException):
            return removed
        finally:
            connection.close()
        return removed

    def backup_grafana_dashboards(self, include_config: bool = False) -> Path:
        backup_dir = self.data_dir / "backups" / secrets.token_hex(6)
        backup_dir.mkdir(parents=True, exist_ok=False)
        host_data_dir = Path(self.config.get("host_data_dir", DEFAULT_CONFIG["host_data_dir"]))
        dashboard_dir = backup_dir / "dashboards"
        dashboard_dir.mkdir()
        sources = [self.data_dir / "generated", host_data_dir / "generated"]
        copied: set[str] = set()
        for source in sources:
            if not source.exists():
                continue
            for path in source.glob("*.json"):
                if path.name in copied:
                    continue
                shutil.copy2(path, dashboard_dir / path.name)
                copied.add(path.name)
        grafana_db = host_data_dir / "grafana" / "grafana.db"
        if grafana_db.exists():
            shutil.copy2(grafana_db, backup_dir / "grafana.db")
        if include_config:
            for path in (self.config_path, self.data_dir / "admin_password.txt", self.data_dir / "adaptive-v4.json"):
                if path.exists():
                    shutil.copy2(path, backup_dir / path.name)
            generated_dir = self.data_dir / "generated"
            if generated_dir.exists():
                shutil.copytree(generated_dir, backup_dir / "manager-generated")
        return backup_dir

    def proxy_target(self, route: str) -> tuple[str, int, str] | None:
        ports = {
            "grafana": 3000,
            "influxdb": 8086,
            "loki": 3100,
            "alloy": 12345,
        }
        parts = route.strip("/").split("/", 1)
        service = parts[0]
        if service not in ports:
            return None
        container_name = f"bocki-aio-{service}"
        address = container_name
        try:
            if hasattr(self.docker, "connect_network"):
                self.docker.connect_network(MONITORING_NETWORK, "bocki-grafana-aio")
                self.docker.connect_network(MONITORING_NETWORK, container_name)
            details = self.docker.inspect(container_name)
            networks = details.get("NetworkSettings", {}).get("Networks", {})
            network = networks.get(MONITORING_NETWORK, {})
            inspected_address = network.get("IPAddress", "")
            if not inspected_address:
                inspected_address = next((item.get("IPAddress", "") for item in networks.values() if item.get("IPAddress")), "")
            if inspected_address:
                address = inspected_address
        except (OSError, DockerApiError, ValueError, AttributeError):
            pass
        remainder = parts[1] if len(parts) == 2 else ""
        # Grafana serves from the /grafana sub path itself, so the prefix must reach the container unchanged.
        path = f"/{service}/{remainder}" if service == "grafana" else "/" + remainder
        return address, ports[service], path

    def state(self) -> dict[str, Any]:
        containers = self._containers_by_service()
        return {
            "configured": bool(self.config.get("configured")),
            "config": {key: value for key, value in self.config.items() if "token" not in key and "password" not in key},
            "last_error": self.config.get("last_error"),
            "docker_error": self.docker_error,
            "services": {
                name: {"container": f"bocki-aio-{name}", "image": definition["image"], "status": containers.get(name, {}).get("status", "not-created")}
                for name, definition in SERVICE_DEFINITIONS.items()
            },
        }

    def _containers_by_service(self) -> dict[str, dict[str, Any]]:
        if not Path(self.docker.socket_path).exists():
            self.docker_error = "Docker-Socket nicht gefunden: /var/run/docker.sock"
            return {}
        try:
            containers = self.docker.containers()
        except (OSError, DockerApiError, ValueError) as error:
            self.docker_error = str(error)
            return {}
        self.docker_error = None
        result = {}
        for container in containers:
            names = container.get("Names", [])
            if not isinstance(names, list):
                continue
            name = next((str(item).lstrip("/") for item in names if str(item).lstrip("/").startswith("bocki-aio-")), "")
            service = name.removeprefix("bocki-aio-")
            if service in SERVICE_DEFINITIONS:
                result[service] = {"status": container.get("Status", "unknown"), "id": container.get("Id", "")}
        for service in SERVICE_DEFINITIONS:
            if service in result:
                continue
            try:
                details = self.docker.inspect(f"bocki-aio-{service}")
                state = details.get("State", {})
                if isinstance(state, dict) and state.get("Status"):
                    result[service] = {"status": state["Status"], "id": details.get("Id", "")}
            except (OSError, DockerApiError, ValueError, AttributeError):
                continue
        return result

    def service_action(self, service: str, action: str) -> dict[str, Any]:
        if service not in SERVICE_DEFINITIONS:
            raise ValueError("Unbekannter Dienst")
        if action not in ALLOWED_ACTIONS:
            raise ValueError("Nicht erlaubte Aktion")
        if not Path(self.docker.socket_path).exists():
            raise DockerUnavailable("Docker-Socket nicht gefunden; Manager mit /var/run/docker.sock starten")
        container_name = f"bocki-aio-{service}"
        if action == "update":
            image = SERVICE_DEFINITIONS[service]["image"]
            old_image_id = ""
            try:
                old_image_id = str(self.docker.inspect(container_name).get("Image", ""))
            except (OSError, DockerApiError, ValueError):
                pass
            self.docker.pull(image)
            new_image_id = self.docker.image_id(image)
            if not new_image_id:
                raise DockerApiError("Image nach Download nicht nachweisbar")
            update_available = bool(old_image_id) and bool(new_image_id) and old_image_id != new_image_id
            return {"service": service, "action": action, "status": "image-pulled", "update_available": update_available}
        LOG.info("Service %s action=%s requested", service, action)
        self.docker.action(container_name, action)
        LOG.info("Service %s action=%s accepted by Docker", service, action)
        return {"service": service, "action": action, "status": "requested"}

    def update_manager(self) -> dict[str, Any]:
        """Pull and replace this container while retaining its Docker configuration."""
        if not Path(self.docker.socket_path).exists():
            raise DockerUnavailable("Docker-Socket nicht gefunden; Manager mit /var/run/docker.sock starten")
        container_name = os.getenv("AIO_CONTAINER_NAME", "bocki-grafana-aio")
        image = os.getenv("AIO_IMAGE", "ghcr.io/rexx09/bockis-grafana-aio:latest")
        details = self.docker.inspect(container_name)
        old_image_id = str(details.get("Image", ""))
        self.docker.pull(image)
        new_image_id = self.docker.image_id(image)
        if old_image_id and new_image_id and old_image_id == new_image_id:
            return {"action": "update-manager", "status": "already-current", "image": image}

        replacement_name = f"{container_name}-old"
        if self.docker.container_exists(replacement_name):
            raise DockerApiError(f"Zwischencontainer existiert bereits: {replacement_name}")
        config = details.get("Config", {})
        host_config = details.get("HostConfig", {})
        networks = details.get("NetworkSettings", {}).get("Networks", {})
        spec = {key: config[key] for key in (
            "Hostname", "Domainname", "User", "AttachStdin", "AttachStdout", "AttachStderr",
            "Tty", "OpenStdin", "StdinOnce", "Env", "Cmd", "Volumes", "WorkingDir", "Entrypoint",
            "OnBuild", "Labels", "StopSignal", "StopTimeout", "Shell", "Healthcheck", "ExposedPorts",
        ) if key in config and config[key] is not None}
        spec["Image"] = image
        spec["HostConfig"] = {key: host_config[key] for key in (
            "Binds", "Links", "RestartPolicy", "AutoRemove", "NetworkMode", "PortBindings", "Devices",
            "CapAdd", "CapDrop", "Dns", "DnsOptions", "DnsSearch", "ExtraHosts", "Privileged",
            "ReadonlyRootfs", "SecurityOpt", "Tmpfs", "ShmSize", "PidMode", "IpcMode", "UTSMode", "LogConfig",
        ) if key in host_config and host_config[key] is not None}
        spec["NetworkingConfig"] = {"EndpointsConfig": {
            network: {key: settings[key] for key in ("Aliases", "Links", "IPAMConfig") if key in settings and settings[key] is not None}
            for network, settings in networks.items()
        }}

        self.docker.action(container_name, "stop")
        self.docker.rename(container_name, replacement_name)
        try:
            self.docker.create_container(container_name, spec)
            self.docker.start(container_name)
        except Exception:
            try:
                self.docker.rename(replacement_name, container_name)
                self.docker.start(container_name)
            except Exception:
                pass
            raise
        self.docker.remove(replacement_name)
        return {"action": "update-manager", "status": "recreated", "image": image}

    def stack_action(self, action: str) -> dict[str, Any]:
        if action not in {"start", "stop", "restart"}:
            raise ValueError("Nicht erlaubte Stack-Aktion")
        services = list(SERVICE_DEFINITIONS)
        if action == "stop":
            services.reverse()
        completed = []
        for service in services:
            self.service_action(service, action)
            completed.append(service)
        return {"action": action, "services": completed, "status": "requested"}

    def service_logs(self, service: str, tail: int = 200) -> str:
        if service not in SERVICE_DEFINITIONS:
            raise ValueError("Unbekannter Dienst")
        if not Path(self.docker.socket_path).exists():
            raise DockerUnavailable("Docker-Socket nicht gefunden; Manager mit /var/run/docker.sock starten")
        return self.docker.logs(f"bocki-aio-{service}", tail=tail)

    def webui_check(self, service: str) -> dict[str, Any]:
        if service not in {"grafana", "influxdb", "loki", "alloy"}:
            raise ValueError("Dieser Dienst hat keine WebUI")
        check_path = f"/{service}/ready" if service == "loki" else f"/{service}/"
        target = self.proxy_target(check_path)
        if not target:
            raise ValueError("WebUI-Ziel konnte nicht bestimmt werden")
        hostname, port, path = target
        connection = http.client.HTTPConnection(hostname, port, timeout=5)
        try:
            connection.request("GET", path or "/")
            response = connection.getresponse()
            return {"service": service, "reachable": response.status < 500, "status": response.status, "reason": response.reason}
        except (OSError, http.client.HTTPException) as error:
            return {"service": service, "reachable": False, "error": str(error)}
        finally:
            connection.close()

    def telegraf_config(self) -> str:
        path = Path(self.config.get("host_data_dir", DEFAULT_CONFIG["host_data_dir"])) / "telegraf.custom.conf"
        if path.exists():
            return path.read_text(encoding="utf-8")
        return telegraf_config(self.config)

    def save_telegraf_config(self, content: str) -> str:
        if not content.strip():
            raise ValueError("Telegraf-Konfiguration darf nicht leer sein")
        if len(content.encode("utf-8")) > 512_000:
            raise ValueError("Telegraf-Konfiguration ist zu gross")
        try:
            tomllib.loads(content)
        except tomllib.TOMLDecodeError as error:
            raise ValueError(f"Ungueltige Telegraf-TOML: {error}") from error
        host_data_dir = Path(self.config.get("host_data_dir", DEFAULT_CONFIG["host_data_dir"]))
        host_data_dir.mkdir(parents=True, exist_ok=True)
        custom_path = host_data_dir / "telegraf.custom.conf"
        backup_dir = self.data_dir / "backups" / "telegraf"
        backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        if backup_dir.is_symlink():
            raise ValueError("Backup-Verzeichnis darf kein Symlink sein")
        backup_dir.chmod(0o700)
        private_file(custom_path)
        if custom_path.exists():
            backup_path = backup_dir / f"telegraf-{secrets.token_hex(6)}.conf"
            private_file(custom_path)
            shutil.copy2(custom_path, backup_path)
            backup_path.chmod(0o600)
        temporary_path = custom_path.with_name(f".{custom_path.name}.{secrets.token_hex(6)}.tmp")
        try:
            fd = os.open(temporary_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(content)
            os.replace(temporary_path, custom_path)
        finally:
            temporary_path.unlink(missing_ok=True)
        StackOrchestrator(self.data_dir, host_data_dir, self.docker).provision_files(self.config)
        if self.docker.container_exists("bocki-aio-telegraf"):
            self.docker.action("bocki-aio-telegraf", "restart")
        return str(custom_path)


class Handler(BaseHTTPRequestHandler):
    manager: Manager

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        if getattr(self, "audit_post", False):
            self.manager.audit.record(self.path, status)
            post_result(self.path, status)
            self.audit_post = False
        body = json.dumps(payload, ensure_ascii=True).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            return

    def _authenticated(self) -> bool:
        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        try:
            user, _, password = base64.b64decode(header[6:], validate=True).decode("utf-8").partition(":")
        except (ValueError, UnicodeDecodeError):
            return False
        return secrets.compare_digest(user.encode(), self.manager.admin_user.encode()) and secrets.compare_digest(password.encode(), self.manager.admin_password.encode())

    def _require_auth(self) -> bool:
        if self._authenticated():
            return True
        self._send_unauthorized()
        return False

    def _send_unauthorized(self) -> None:
        body = json.dumps({"error": "Nicht autorisiert"}).encode("utf-8")
        try:
            self.send_response(HTTPStatus.UNAUTHORIZED)
            self.send_header("WWW-Authenticate", 'Basic realm="Bocki Grafana AIO"')
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            return

    def do_GET(self) -> None:  # noqa: N802
        if not self._require_auth():
            return
        if self.path == "/api/security-center":
            self._send(HTTPStatus.OK, security_report(self.manager))
            return
        if self.path == "/api/audit":
            self._send(HTTPStatus.OK, self.manager.audit.snapshot())
            return
        if self.path == "/api/network-security":
            self._send(HTTPStatus.OK, latest_monitoring(self.manager.jobs, "firewall-report"))
            return
        if self.path == "/api/alert-rules/preview":
            try:
                self._send(HTTPStatus.OK, alert_rules.preview(self.manager))
            except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
                self._send(HTTPStatus.BAD_GATEWAY, {"error":"Alarmvorschläge nicht prüfbar. InfluxDB, Grafana-Datenquelle und Berechtigungen prüfen."})
            return
        if self.path == "/api/alert-center":
            self._send(HTTPStatus.OK, alert_center.live(dict(self.manager.config)))
            return
        if self.path == "/api/monitoring-plus":
            self._send(HTTPStatus.OK, {"settings": self.manager.energy.snapshot(), "energy": latest_monitoring(self.manager.jobs, "energy-report"), "alerting": latest_monitoring(self.manager.jobs, "alert-inventory")})
            return
        if self.path == "/api/doctor":
            self._send(HTTPStatus.OK, latest_doctor(self.manager.jobs))
            return
        if self.path == "/api/inventory":
            result = self.manager.inventory.snapshot(self.manager.config)
            result["dashboard_published"] = self.manager.adaptive.snapshot()["published"]
            result["host_dashboards"] = self.manager.host_dashboards.snapshot(self.manager.config)
            result["module_labels"] = HOST_MODULE_LABELS
            result["host_watch"] = self.manager.host_watch.snapshot(self.manager.config,self.manager.inventory)
            self._send(HTTPStatus.OK, result)
            return
        if self.path == "/api/jobs":
            self._send(HTTPStatus.OK, {"jobs": self.manager.jobs.snapshot()})
            return
        if self.path == "/api/backups":
            self._send(HTTPStatus.OK, {"backups": self.manager.backups.list()})
            return
        if self.path == "/api/backup-schedule":
            self._send(HTTPStatus.OK, self.manager.backup_schedule.snapshot())
            return
        if self.path == "/api/alloy-recovery":
            self._send(HTTPStatus.OK,alloy_recovery.overview(self.manager))
            return
        if self.path.startswith("/api/deployment-plan/"):
            service=self.path.removeprefix("/api/deployment-plan/")
            try:
                result=deployment_plan.preview(self.manager,service)
                result['experimental_exchange']=service=='alloy' and alloy_exchange.enabled() and not alloy_recovery.overview(self.manager)['blocked']
                self._send(HTTPStatus.OK,result)
            except (OSError,ValueError,TypeError,KeyError,DockerApiError,http.client.HTTPException):
                self._send(HTTPStatus.BAD_REQUEST,{"error":"Wartungsplan nicht bestätigt. Aktuellen Image-Kandidaten, Container und Plattform prüfen."})
            return
        if self.path == "/api/update-preflight":
            self._send(HTTPStatus.OK, {"reports": reports(self.manager.update_reports)})
            return
        if self.path == "/api/overview":
            self._send(HTTPStatus.OK, overview(self.manager))
            return
        if self.path == "/api/state":
            self._send(HTTPStatus.OK, self.manager.state())
            return
        if self.path == "/api/dashboard-migration":
            try:
                self._send(HTTPStatus.OK, dashboard_migration.assess(dict(self.manager.config), self.manager.docker))
            except (OSError, ValueError, KeyError, TypeError, AttributeError, DockerApiError, http.client.HTTPException):
                self._send(HTTPStatus.BAD_GATEWAY, {"error": "Grafana-Provisionierung nicht prüfbar"})
            return
        if self.path == "/api/dashboard-home":
            try:
                self._send(HTTPStatus.OK, dashboard_home.status(dict(self.manager.config)))
            except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
                self._send(HTTPStatus.BAD_GATEWAY, {"error": "Grafana-Startseite nicht prüfbar"})
            return
        if self.path == "/api/dashboard-catalog":
            try:
                config = dict(self.manager.config)
                result = dashboard_catalog(config)
                dashboard_folders.enrich(config, self.manager.data_dir, result['dashboards'])
                self._send(HTTPStatus.OK, result)
            except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
                self._send(HTTPStatus.BAD_GATEWAY, {"error": "Grafana-Dashboardliste nicht prüfbar"})
            return
        if self.path == "/api/dashboard/v4":
            self._send(HTTPStatus.OK, self.manager.adaptive.snapshot())
            return
        if self.path == "/api/config/telegraf":
            self._send(HTTPStatus.OK, {"config": self.manager.telegraf_config()})
            return
        resource = asset(self.path)
        if resource:
            body, content_type = resource
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        prefix = "/api/services/"
        if self.path.startswith(prefix) and self.path.endswith("/logs"):
            service = self.path[len(prefix):-len("/logs")]
            try:
                logs = self.manager.service_logs(service)
                self._send(HTTPStatus.OK, {"service": service, "logs": logs})
            except (ValueError, DockerUnavailable, DockerApiError, OSError) as error:
                self._send(HTTPStatus.BAD_REQUEST, {"error": str(error)})
            return
        if self.path.startswith(prefix) and self.path.endswith("/webui-check"):
            service = self.path[len(prefix):-len("/webui-check")]
            try:
                self._send(HTTPStatus.OK, self.manager.webui_check(service))
            except (ValueError, DockerApiError, OSError) as error:
                self._send(HTTPStatus.BAD_REQUEST, {"error": str(error)})
            return
        if self.path.startswith(("/grafana", "/influxdb", "/loki", "/alloy")):
            self._proxy("GET")
            return
        self._send(HTTPStatus.NOT_FOUND, {"error": "Nicht gefunden"})

    def _mutation_allowed(self, api: bool = False) -> bool:
        # Browser cross-origin forms cannot send this custom header without CORS.
        if self.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"}:
            self._send(HTTPStatus.FORBIDDEN, {"error": "Fremder Ursprung nicht erlaubt"})
            return False
        origin = self.headers.get("Origin")
        if origin:
            try:
                parsed = urlsplit(origin)
            except ValueError:
                self._send(HTTPStatus.FORBIDDEN, {"error": "Ungültiger Ursprung"})
                return False
            if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() != self.headers.get("Host", "").lower():
                self._send(HTTPStatus.FORBIDDEN, {"error": "Fremder Ursprung nicht erlaubt"})
                return False
        if api and self.headers.get("X-Bocki-Action") != "1":
            self._send(HTTPStatus.FORBIDDEN, {"error": "Verwaltungsheader fehlt"})
            return False
        return True

    def do_POST(self) -> None:
        if not self._require_auth():
            return
        if self.path.startswith(("/grafana/", "/influxdb/", "/loki/", "/alloy/")):
            if self._mutation_allowed():
                self._proxy("POST")
            return
        self.audit_post = True
        if not self._mutation_allowed(api=True):
            return
        if not self.manager.operation_lock.acquire(blocking=False):
            self._send(HTTPStatus.CONFLICT, {"error": "Eine Verwaltungsaktion läuft bereits"})
            return
        transferred = False
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 2_000_000 or self.headers.get("Transfer-Encoding"):
                raise ValueError("Ungültige oder zu große Anfrage")
            payload = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(payload, dict):
                raise ValueError("JSON-Objekt erwartet")
            if self.path == "/api/host-watch":
                self.manager.host_watch.configure(dict(self.manager.config),self.manager.inventory,payload)
                self._send(HTTPStatus.OK,self.manager.host_watch.snapshot(self.manager.config,self.manager.inventory))
                return
            if self.path == "/api/host-watch/rule":
                try:
                    result=host_watch.create_rule(self.manager,payload)
                except (OSError,ValueError,KeyError,TypeError,http.client.HTTPException):
                    self._send(HTTPStatus.BAD_REQUEST,{"error":"Heartbeat-Regel nicht bestätigt. Auswahl, Grafana und vorhandene UID prüfen."})
                    return
                self._send(HTTPStatus.OK,result)
                return
            if self.path == "/api/alert-rules/create":
                try:
                    result = alert_rules.create(self.manager, payload)
                except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
                    self._send(HTTPStatus.BAD_REQUEST, {"error":"Regelerstellung nicht bestätigt. Grafana prüfen und Vorschau neu laden; keine blinde Wiederholung."})
                    return
                self._send(HTTPStatus.OK, result)
                return
            if self.path == "/api/dashboard-home":
                try:
                    result = dashboard_home.set_home(dict(self.manager.config), self.manager.data_dir, payload)
                except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
                    self._send(HTTPStatus.BAD_REQUEST, {"error": "Startseitenänderung nicht bestätigt. Hauptdashboard und Berechtigungen prüfen; Status neu laden."})
                    return
                self._send(HTTPStatus.OK, result)
                return
            if self.path in ("/api/dashboard-catalog/organize", "/api/dashboard-catalog/restore"):
                action = dashboard_folders.organize if self.path.endswith("/organize") else dashboard_folders.restore
                try:
                    result = action(dict(self.manager.config), self.manager.data_dir, payload)
                except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
                    self._send(HTTPStatus.BAD_REQUEST, {"error":"Verschiebung nicht bestätigt. Zielordner, Namenskonflikte, Version und Sicherung prüfen; Liste neu laden."})
                    return
                self._send(HTTPStatus.OK, result)
                return
            if self.path == "/api/dashboard-catalog/archive":
                try:
                    result = archive_dashboard(dict(self.manager.config), self.manager.data_dir, payload)
                except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
                    self._send(HTTPStatus.BAD_REQUEST, {"error": "Archivierung nicht bestätigt; Liste neu laden und Sicherungen prüfen."})
                    return
                self._send(HTTPStatus.OK, result)
                return
            if self.path == "/api/energy-settings":
                self._send(HTTPStatus.OK, self.manager.energy.configure(payload))
                return
            if self.path == "/api/inventory":
                self.manager.inventory.configure(payload)
                self._send(HTTPStatus.OK, self.manager.inventory.snapshot(self.manager.config))
                return
            if self.path == "/api/install-profile/preview":
                self._send(HTTPStatus.OK, profile_preview(payload, self.manager.state()))
                return
            if self.path == "/api/inventory/host-modes":
                if set(payload) != {"host", "uid", "modes"}:
                    raise ValueError("Host und Modulkonfiguration erwartet")
                self._send(HTTPStatus.OK, self.manager.host_dashboards.configure_modes(self.manager.config, payload["host"], payload["modes"], payload["uid"]))
                return
            if self.path == "/api/inventory/host-dashboard":
                if set(payload) != {"host", "enabled"} or payload["enabled"] is not False:
                    raise ValueError("Nur Pausieren hier erlaubt; Veröffentlichung über Job")
                self.manager.host_dashboards.configure(self.manager.config, self.manager.inventory.snapshot(self.manager.config), payload["host"], False)
                self._send(HTTPStatus.OK, self.manager.host_dashboards.snapshot(self.manager.config))
                return
            if self.path == "/api/inventory/agent-template":
                self._send(HTTPStatus.OK, {"config": agent_template(payload)})
                return
            if self.path == "/api/backup-schedule":
                self._send(HTTPStatus.OK, self.manager.backup_schedule.configure(payload))
                return
            if self.path == "/api/jobs":
                kind = payload.get("kind")
                backups = self.manager.backups
                if kind == "dashboard-archive-batch" and set(payload) == {"kind", "items", "confirm"} and payload["confirm"] is True:
                    validate_batch(payload["items"])
                    work = lambda stage: archive_batch(dict(self.manager.config), self.manager.data_dir, payload["items"], stage)
                elif kind == "energy-report" and set(payload) == {"kind", "hours"} and type(payload["hours"]) is int and payload["hours"] in WINDOWS:
                    work = lambda stage: energy_report(dict(self.manager.config), self.manager.energy, payload["hours"], stage)
                elif kind == "firewall-report" and set(payload) == {"kind", "hours"} and type(payload["hours"]) is int and payload["hours"] in FIREWALL_WINDOWS:
                    work = lambda stage: firewall_report(dict(self.manager.config), payload["hours"], stage)
                elif kind == "alert-inventory" and set(payload) == {"kind"}:
                    def work(stage):
                        stage("Grafana Alerting prüfen")
                        return alert_inventory(dict(self.manager.config))
                elif kind == "doctor" and set(payload) == {"kind"}:
                    work = lambda stage: diagnose(self.manager, stage)
                elif kind == "inventory-scan" and set(payload) == {"kind"}:
                    if not self.manager.config.get("configured") or not self.manager.inventory.state["enabled"] or self.manager.inventory.invalid:
                        raise ValueError("Inventar zuerst aktivieren und Stack konfigurieren")
                    def work(stage):
                        stage("Host-Metriken abfragen")
                        result = self.manager.inventory.scan(dict(self.manager.config))
                        self.manager.host_dashboards.sync(self.manager.config, result)
                        if result["status"] != "ok":
                            raise ValueError("Inventar-Abfrage nicht bestätigt")
                        return {"hosts": len(result["hosts"])}
                elif kind == "host-dashboard" and set(payload) == {"kind", "host"}:
                    config = dict(self.manager.config)
                    snapshot = self.manager.inventory.snapshot(config)
                    name = payload["host"]
                    if not isinstance(name, str) or not any(h["host"] == name for h in snapshot["hosts"]) or snapshot["status"] != "ok":
                        raise ValueError("Zuerst Host erfolgreich erkennen")
                    def work(stage):
                        stage("Host-Dashboard veröffentlichen")
                        ident = self.manager.host_dashboards.configure(config, snapshot, name, True)
                        self.manager.host_dashboards.sync(config, snapshot, only=ident, force=True)
                        result = self.manager.host_dashboards.snapshot(config)["entries"][name]
                        if result["error"] or not result["published"]:
                            raise ValueError("Grafana-Veröffentlichung nicht bestätigt")
                        return {"dashboard_uid": ident}
                elif kind == "backup" and set(payload) == {"kind"}:
                    work = backups.create
                elif kind in ("verify", "restore-modules") and set(payload) == ({"kind", "backup_id"} if kind == "verify" else {"kind", "backup_id", "confirm"}):
                    ident = payload["backup_id"]
                    backups._directory(ident)
                    if kind == "restore-modules" and payload.get("confirm") is not True:
                        raise ValueError("Wiederherstellung bestätigen")
                    work = lambda stage: (backups.verify if kind == "verify" else backups.restore_modules)(ident, stage)
                elif kind == "alloy-exchange" and set(payload)=={"kind","service","fingerprint","confirm"} and payload["service"]=="alloy" and payload["confirm"] is True and alloy_exchange.enabled():
                    work=lambda stage: alloy_exchange.exchange(self.manager,payload,stage)
                elif kind == "alloy-candidate" and set(payload)=={"kind","service","fingerprint","confirm"} and payload["service"]=="alloy" and payload["confirm"] is True:
                    work=lambda stage: alloy_candidate.check(self.manager,payload,stage)
                elif kind == "deployment-plan" and set(payload)=={"kind","service","fingerprint","confirm"} and payload["confirm"] is True:
                    if not isinstance(payload["service"],str) or payload["service"] not in SERVICE_DEFINITIONS or not isinstance(payload["fingerprint"],str):
                        raise ValueError("Ungültiger Wartungsplan")
                    work=lambda stage: deployment_plan.prepare_recovery(self.manager,payload,stage)
                elif kind == "stage-image" and set(payload) == {"kind", "service"} and isinstance(payload.get("service"), str) and payload["service"] in SERVICE_DEFINITIONS:
                    service = payload["service"]
                    def work(stage):
                        stage("Image laden: " + service)
                        return run_worker(self.manager.docker, service, self.manager.update_reports)
                else:
                    raise ValueError("Unbekannte oder ungültige Job-Aktion")
                job = self.manager.jobs.start_locked(kind, work, self.manager.operation_lock)
                transferred = True
                self._send(HTTPStatus.ACCEPTED, job)
                return
            if self.path in {"/api/manager/update", "/api/reinstall", "/api/stack/update"}:
                self._send(HTTPStatus.CONFLICT, {"error": "Gesperrt: Container-Austausch und Rollback noch nicht freigegeben. Nur Image-Vorbereitung unterstützt."})
                return
            if self.path == "/api/dashboard/v4":
                if not self.manager.config.get("configured"):
                    raise ValueError("Zuerst den Stack konfigurieren")
                self._send(HTTPStatus.OK, self.manager.adaptive.configure(payload, self.manager.config))
                return
            if self.path == "/api/setup":
                self._validate_setup(payload, bool(self.manager.config.get("configured")))
                sync_result = self.manager.save_config(payload)
                response = self.manager.state()
                response.update(sync_result)
                self._send(HTTPStatus.OK, response)
                return
            if self.path == "/api/config/telegraf":
                path = self.manager.save_telegraf_config(str(payload.get("config", "")))
                self._send(HTTPStatus.OK, {"status": "saved", "path": path})
                return
            if self.path == "/api/install":
                self._send(HTTPStatus.OK, self.manager.install_stack())
                return
            if self.path == "/api/backup/dashboards":
                self._send(HTTPStatus.CONFLICT, {"error": "Dateikopie ersetzt: bitte verifizierten Backup-Job über /api/jobs verwenden"})
                return
            if self.path.startswith("/api/stack/"):
                action = self.path[len("/api/stack/"):]
                result = self.manager.stack_action(action)
                self._send(HTTPStatus.OK, result)
                return
            prefix = "/api/services/"
            if self.path.startswith(prefix):
                service, action = self.path[len(prefix):].split("/", 1)
                if action == "update":
                    if service not in SERVICE_DEFINITIONS or payload:
                        raise ValueError("Ungültiger Update-Auftrag")
                    job = self.manager.jobs.start_locked("stage-image", lambda stage: run_worker(self.manager.docker, service, self.manager.update_reports), self.manager.operation_lock)
                    transferred = True
                    self._send(HTTPStatus.ACCEPTED, job)
                    return
                result = self.manager.service_action(service, action)
                self._send(HTTPStatus.OK, result)
                return
            self._send(HTTPStatus.NOT_FOUND, {"error": "Nicht gefunden"})
        except (ValueError, json.JSONDecodeError, DockerUnavailable, DockerApiError, OSError) as error:
            self._send(HTTPStatus.BAD_REQUEST, {"error": str(error)})
        finally:
            if not transferred:
                self.manager.operation_lock.release()

    def do_PUT(self) -> None:  # noqa: N802
        if not self._require_auth():
            return
        if self._mutation_allowed():
            self._proxy("PUT")

    def do_DELETE(self) -> None:  # noqa: N802
        if not self._require_auth():
            return
        if self._mutation_allowed():
            self._proxy("DELETE")

    def _proxy(self, method: str) -> None:
        route, _, query = self.path.partition("?")
        target = self.manager.proxy_target(route)
        if not target:
            self._send(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Dienst ist nicht im Netzwerk bocki-monitoring erreichbar"})
            return
        hostname, port, path = target
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 16_000_000 or self.headers.get("Transfer-Encoding") or len(getattr(self.headers, "get_all", lambda *_: [])("Content-Length", [])) > 1:
                raise ValueError()
        except ValueError:
            self._send(HTTPStatus.BAD_REQUEST, {"error": "Ungültige oder zu große Proxy-Anfrage"})
            return
        body = self.rfile.read(length) if method in {"POST", "PUT", "DELETE"} else None
        connection = http.client.HTTPConnection(hostname, port, timeout=10)
        try:
            request_host = self.headers.get("Host", "")
            proxy_headers = {
                "Content-Type": self.headers.get("Content-Type", "application/octet-stream"),
                "Host": request_host,
                "X-Forwarded-Host": request_host,
                "X-Forwarded-Proto": self.headers.get("X-Forwarded-Proto", "http"),
            }
            if self.headers.get("Cookie"):
                proxy_headers["Cookie"] = self.headers.get("Cookie")
            connection.request(method, path + ("?" + query if query else ""), body=body, headers=proxy_headers)
            response = connection.getresponse()
            payload = response.read()
            self.send_response(response.status)
            for key, value in response.getheaders():
                if key.lower() not in {"connection", "content-length", "transfer-encoding"}:
                    if key.lower() == "location" and route.startswith("/grafana") and request_host:
                        location = urlsplit(value)
                        if location.hostname in {"localhost", "127.0.0.1", "bocki-aio-grafana"}:
                            value = urlunsplit((self.headers.get("X-Forwarded-Proto", "http"), request_host, location.path or "/", location.query, location.fragment))
                    if key.lower() == "location" and route.startswith("/grafana") and value.startswith("/") and not value.startswith("/grafana"):
                        value = "/grafana" + value
                    self.send_header(key, value)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (OSError, http.client.HTTPException) as error:
            self._send(HTTPStatus.BAD_GATEWAY, {"error": f"Dienst nicht erreichbar: {error}"})
        finally:
            connection.close()

    @staticmethod
    def _validate_setup(payload: dict[str, Any], configured: bool = False) -> None:
        allowed = {"public_host", "grafana_admin_user", "grafana_admin_password", "influx_admin_password", "organization", "bucket", "retention", "uptime_kuma_url"}
        if any(key not in allowed or not isinstance(value, str) for key, value in payload.items()):
            raise ValueError("Unbekanntes oder ungültiges Setup-Feld")
        required = ("grafana_admin_password", "influx_admin_password")
        if not configured and any(not str(payload.get(key, "")).strip() for key in required):
            raise ValueError("Grafana- und InfluxDB-Passwort sind erforderlich")
        for key in required:
            value = str(payload.get(key, ""))
            if value and not 8 <= len(value) <= 72:
                raise ValueError(f"{key} muss zwischen 8 und 72 Zeichen lang sein")
        for key in ("organization", "bucket", "retention", "grafana_admin_user", "public_host", "uptime_kuma_url"):
            if payload.get(key) and len(str(payload[key])) > 100:
                raise ValueError(f"Wert fuer {key} ist zu lang")

    def log_message(self, format: str, *args: object) -> None:
        return


def running_processes() -> list[str]:
    processes = []
    try:
        entries = list(Path("/proc").iterdir())
    except OSError:
        return processes
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            command = (entry / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
            command = command or (entry / "comm").read_text(encoding="utf-8").strip()
            if command:
                processes.append(f"{entry.name}: {command}")
        except (OSError, UnicodeError):
            continue
    return sorted(processes, key=lambda process: int(process.split(":", 1)[0]))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8800")))
    parser.add_argument("--data-dir", type=Path, default=Path(os.getenv("AIO_DATA_DIR", "/data")))
    args = parser.parse_args()
    configure_logging()
    LOG.info("Starting Bocki Grafana AIO version=%s", os.getenv("AIO_VERSION", "unknown"))
    LOG.info("Commit=%s", os.getenv("AIO_COMMIT", "unknown"))
    try:
        manager = Manager(args.data_dir)
    except Exception:
        LOG.error("Manager initialization failed; sensitive details omitted")
        raise SystemExit(1) from None
    Handler.manager = manager
    server = ThreadingHTTPServer((args.bind, args.port), Handler)
    LOG.info("WebUI listening on port=%d", args.port)
    LOG.info("Authentication enabled; configured=%s", bool(manager.config.get("configured")))
    LOG.info("Monitoring network initialization=%s", "warning" if manager.docker_error else "completed")
    LOG.info("Starting adaptive dashboard, backup schedule and discovery workers")
    stop = threading.Event()
    worker = threading.Thread(target=manager.adaptive.run, args=(lambda: dict(manager.config), stop, manager.operation_lock), daemon=True)
    worker.start()
    scheduler = threading.Thread(target=manager.backup_schedule.run, args=(stop,), daemon=True)
    scheduler.start()
    discovery = threading.Thread(target=manager.inventory.run, args=(lambda: dict(manager.config), stop, manager.operation_lock, manager.host_dashboards.sync), daemon=True)
    discovery.start()
    monitor = threading.Thread(target=StatusMonitor().run, args=(manager, stop, overview), daemon=True)
    monitor.start()
    try:
        server.serve_forever()
    finally:
        stop.set()
        server.server_close()
        LOG.info("Manager stopped")


if __name__ == "__main__":
    main()
