"""Build persistent configs and Docker container specifications for the stack."""

from __future__ import annotations

import json
import os
from .security_center import token_for
from pathlib import Path
from typing import Any

from .dashboard import system_dashboard_json
from .dashboards.opnsense import dashboard as opnsense_dashboard
from .dashboards.overview import dashboard as overview_dashboard
from .dashboards.raspberry import dashboard as raspberry_dashboard
from .dashboards.unraid import dashboard as unraid_dashboard
from .services import SERVICE_DEFINITIONS
from .dashboards.v3 import dashboard_files as v3_dashboard_files

NETWORK_NAME = "bocki-monitoring"

SERVICE_ICONS = {
    "grafana": "https://raw.githubusercontent.com/grafana/grafana/main/public/img/grafana_icon.svg",
    "influxdb": "https://www.vectorlogo.zone/logos/influxdata/influxdata-icon.svg",
    "telegraf": "https://raw.githubusercontent.com/influxdata/telegraf/master/assets/TelegrafTigerSmall.png",
    "loki": "https://raw.githubusercontent.com/grafana/loki/main/docs/sources/logo_and_name.png",
    "alloy": "https://raw.githubusercontent.com/grafana/alloy/main/docs/sources/assets/logo_alloy_dark.svg",
}

SERVICE_WEBUIS = {
    "grafana": "http://[IP]:[PORT:3000]",
    "influxdb": "http://[IP]:[PORT:8086]",
    "loki": "http://[IP]:[PORT:3100]",
    "alloy": "http://[IP]:[PORT:12345]",
}


class StackOrchestrator:
    def __init__(self, data_dir: Path, host_data_dir: Path, docker: Any) -> None:
        self.data_dir = data_dir
        self.host_data_dir = host_data_dir
        self.docker = docker
        self.generated_dir = data_dir / "generated"
        self.host_generated_dir = host_data_dir / "generated"

    def provision_files(self, config: dict[str, Any]) -> None:
        self.generated_dir.mkdir(parents=True, exist_ok=True)
        self.host_generated_dir.mkdir(parents=True, exist_ok=True)
        for name in ("influxdb", "influxdb-config", "grafana", "loki"):
            directory = self.host_data_dir / name
            directory.mkdir(parents=True, exist_ok=True)
            directory.chmod(0o777)
        custom_telegraf = self.host_data_dir / "telegraf.custom.conf"
        telegraf_content = custom_telegraf.read_text(encoding="utf-8") if custom_telegraf.exists() else telegraf_config(config)
        legacy_dashboards = {
            "opnsense-firewall-v1.json": "bocki-opnsense-firewall",
            "bocki-all-in-one-v1.json": "bocki-all-in-one",
        }
        dashboard_directories = (
            self.generated_dir,
            self.host_generated_dir,
            self.host_data_dir / "grafana" / "dashboards",
        )
        for directory in dashboard_directories:
            for name, uid in legacy_dashboards.items():
                target = directory / name
                if not target.exists():
                    continue
                try:
                    is_legacy = json.loads(target.read_text(encoding="utf-8")).get("uid") == uid
                except (OSError, json.JSONDecodeError):
                    is_legacy = False
                if is_legacy:
                    target.unlink()
        for directory in dashboard_directories:
            target = directory / "bocki-all-in-one-v2.json"
            if not target.exists():
                continue
            try:
                payload = json.loads(target.read_text(encoding="utf-8"))
                row_titles = {
                    panel.get("title")
                    for panel in payload.get("panels", [])
                    if panel.get("type") == "row"
                }
                is_old_overview = payload.get("uid") == "bocki-all-in-one-v2" and "Uebersicht" in row_titles
            except (OSError, json.JSONDecodeError):
                is_old_overview = False
            if is_old_overview:
                target.unlink()
        files = {
            "loki-config.yml": LOKI_CONFIG,
            "alloy-config.alloy": ALLOY_CONFIG,
            "telegraf.conf": telegraf_content,
            "grafana-datasource.yml": grafana_datasource(config),
            "grafana-dashboards.yml": GRAFANA_DASHBOARDS,
            "system-metrics-v1.json": system_dashboard_json(config["bucket"]),
            "bocki-all-in-one-v2.json": overview_dashboard(config["bucket"], bool(config.get("uptime_kuma_url"))),
            "bocki-unraid-v2.json": unraid_dashboard(config["bucket"]),
            "bocki-raspberry-v1.json": raspberry_dashboard(config["bucket"]),
            "bocki-opnsense-v2.json": opnsense_dashboard(config["bucket"]),
            **v3_dashboard_files(bool(config.get("uptime_kuma_url"))),
        }
        for name, content in files.items():
            for directory in (self.generated_dir, self.host_generated_dir):
                target = directory / name
                if (name.endswith(".json") or name == "grafana-dashboards.yml") and target.exists():
                    continue
                if name in {"telegraf.conf", "grafana-datasource.yml"}:
                    # Preserve inode for existing bind mounts; no symlink traversal.
                    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
                    with os.fdopen(fd, "w", encoding="utf-8") as file:
                        os.fchmod(file.fileno(), 0o600)
                        file.truncate(0)
                        file.write(content)
                else:
                    target.write_text(content, encoding="utf-8")

    def install(self, config: dict[str, Any]) -> list[str]:
        self.provision_files(config)
        self.docker.ensure_network(NETWORK_NAME)
        manager_name = config.get("manager_container_name", "bocki-grafana-aio")
        try:
            self.docker.connect_network(NETWORK_NAME, manager_name)
        except Exception:
            pass
        created = []
        for service, definition in SERVICE_DEFINITIONS.items():
            name = f"bocki-aio-{service}"
            if self.docker.container_exists(name):
                continue
            self.docker.pull(definition["image"])
            self.docker.create_container(name, self.container_spec(service, config))
            self.docker.start(name)
            created.append(service)
        return created

    def reinstall(self, config: dict[str, Any]) -> list[str]:
        self.provision_files(config)
        self.docker.ensure_network(NETWORK_NAME)
        manager_name = config.get("manager_container_name", "bocki-grafana-aio")
        try:
            self.docker.connect_network(NETWORK_NAME, manager_name)
        except Exception:
            pass
        recreated = []
        for service, definition in SERVICE_DEFINITIONS.items():
            name = f"bocki-aio-{service}"
            self.docker.pull(definition["image"])
            if self.docker.container_exists(name):
                self.docker.remove(name)
            self.docker.create_container(name, self.container_spec(service, config))
            self.docker.start(name)
            recreated.append(service)
        return recreated

    def container_spec(self, service: str, config: dict[str, Any]) -> dict[str, Any]:
        image = SERVICE_DEFINITIONS[service]["image"]
        host = self.host_data_dir
        binds = []
        environment = ["TZ=Europe/Berlin"]
        ports: dict[str, list[dict[str, str]]] = {}
        exposed: dict[str, dict[str, object]] = {}

        if service == "influxdb":
            binds += [f"{host / 'influxdb'}:/var/lib/influxdb2", f"{host / 'influxdb-config'}:/etc/influxdb2"]
            environment += [
                "DOCKER_INFLUXDB_INIT_MODE=setup",
                f"DOCKER_INFLUXDB_INIT_USERNAME={config['influx_admin_user']}",
                f"DOCKER_INFLUXDB_INIT_PASSWORD={config['influx_admin_password']}",
                f"DOCKER_INFLUXDB_INIT_ADMIN_TOKEN={config['influx_admin_token']}",
                f"DOCKER_INFLUXDB_INIT_ORG={config['organization']}",
                f"DOCKER_INFLUXDB_INIT_BUCKET={config['bucket']}",
                f"DOCKER_INFLUXDB_INIT_RETENTION={config['retention']}",
            ]
            add_port(ports, exposed, 8086, config.get("influxdb_port", 8086), "tcp")
        elif service == "grafana":
            binds += [
                f"{host / 'grafana'}:/var/lib/grafana",
                f"{self.host_generated_dir / 'grafana-datasource.yml'}:/etc/grafana/provisioning/datasources/datasource.yml:ro",
                f"{self.host_generated_dir / 'grafana-dashboards.yml'}:/etc/grafana/provisioning/dashboards/dashboards.yml:ro",
                f"{self.host_generated_dir / 'system-metrics-v1.json'}:/var/lib/grafana/dashboards/system-metrics-v1.json:ro",
                f"{self.host_generated_dir / 'bocki-all-in-one-v2.json'}:/var/lib/grafana/dashboards/bocki-all-in-one-v2.json:ro",
                f"{self.host_generated_dir / 'bocki-unraid-v2.json'}:/var/lib/grafana/dashboards/bocki-unraid-v2.json:ro",
                f"{self.host_generated_dir / 'bocki-raspberry-v1.json'}:/var/lib/grafana/dashboards/bocki-raspberry-v1.json:ro",
                f"{self.host_generated_dir / 'bocki-opnsense-v2.json'}:/var/lib/grafana/dashboards/bocki-opnsense-v2.json:ro",
            ]
            binds += [f"{self.host_generated_dir / filename}:/var/lib/grafana/dashboards/{filename}:ro"
                      for filename in v3_dashboard_files()]
            public_host = str(config.get("public_host", "")).strip()
            root_url = f"http://{public_host}:8800/grafana/" if public_host else "%(protocol)s://%(domain)s/grafana/"
            environment += [
                f"GF_SECURITY_ADMIN_USER={config['grafana_admin_user']}",
                f"GF_SECURITY_ADMIN_PASSWORD={config['grafana_admin_password']}",
                "GF_USERS_ALLOW_SIGN_UP=false",
                f"GF_SERVER_ROOT_URL={root_url}",
                "GF_SERVER_SERVE_FROM_SUB_PATH=true",
            ]
            add_port(ports, exposed, 3000, config.get("grafana_port", 3000), "tcp")
        elif service == "telegraf":
            binds += [
                f"{self.host_generated_dir / 'telegraf.conf'}:/etc/telegraf/telegraf.conf:ro",
                "/var/run/docker.sock:/var/run/docker.sock:ro",
                "/mnt:/mnt:ro",
                "/sys:/sys:ro",
                "/dev:/dev:ro",
            ]
            environment += [f"INFLUX_TOKEN={token_for(config, 'telegraf')}", f"INFLUX_ORG={config['organization']}", f"INFLUX_BUCKET={config['bucket']}"]
        elif service == "loki":
            binds += [f"{host / 'loki'}:/loki", f"{self.host_generated_dir / 'loki-config.yml'}:/etc/loki/config.yml:ro"]
            if os.getenv("AIO_INTERNAL_LOG_PORTS") != "1":
                add_port(ports, exposed, 3100, config.get("loki_port", 3100), "tcp")
        elif service == "alloy":
            binds += [f"{self.host_generated_dir / 'alloy-config.alloy'}:/etc/alloy/config.alloy:ro"]
            add_port(ports, exposed, 5514, config.get("syslog_port", 5514), "udp")
            if os.getenv("AIO_INTERNAL_LOG_PORTS") != "1":
                add_port(ports, exposed, 12345, config.get("alloy_port", 12345), "tcp")

        labels = {
            "net.unraid.docker.managed": "dockerman",
            "net.unraid.docker.icon": SERVICE_ICONS[service],
        }
        if service in SERVICE_WEBUIS:
            labels["net.unraid.docker.webui"] = SERVICE_WEBUIS[service]
        spec = {
            "Image": image,
            "Env": environment,
            "Labels": labels,
            "HostConfig": {"Binds": binds, "RestartPolicy": {"Name": "unless-stopped"}, "PortBindings": ports, "NetworkMode": NETWORK_NAME},
            "NetworkingConfig": {"EndpointsConfig": {NETWORK_NAME: {"Aliases": [service]}}},
        }
        if service == "telegraf":
            spec["User"] = "0"
            spec["HostConfig"]["Privileged"] = True
            spec["HostConfig"]["CapAdd"] = ["SYS_RAWIO"]
        if service == "grafana":
            spec["User"] = "0"
        if service == "loki":
            spec["User"] = "0"
        if service == "influxdb":
            spec["User"] = "0"
        healthcheck = SERVICE_DEFINITIONS[service].get("healthcheck")
        if healthcheck:
            spec["Healthcheck"] = {"Test": healthcheck, "Interval": 30_000_000_000, "Timeout": 10_000_000_000, "Retries": 5, "StartPeriod": 20_000_000_000}
        if exposed:
            spec["ExposedPorts"] = exposed
        if service == "loki":
            spec["Cmd"] = ["-config.file=/etc/loki/config.yml"]
        if service == "alloy":
            spec["Cmd"] = ["run", "--server.http.listen-addr=0.0.0.0:12345", "/etc/alloy/config.alloy"]
        return spec


def add_port(bindings: dict[str, list[dict[str, str]]], exposed: dict[str, dict[str, object]], internal: int, external: int, protocol: str) -> None:
    key = f"{internal}/{protocol}"
    bindings[key] = [{"HostPort": str(external)}]
    exposed[key] = {}


def telegraf_config(config: dict[str, Any]) -> str:
    uptime_kuma = str(config.get("uptime_kuma_url", "")).strip().rstrip("/")
    uptime_block = f'\n[[inputs.prometheus]]\n  urls = ["{uptime_kuma}/metrics"]\n  metric_version = 2\n' if uptime_kuma else ""
    return f'''[agent]
    interval = "10s"
    round_interval = true
    flush_jitter = "2s"
    hostname = "bocki-aio"

[[outputs.influxdb_v2]]
    urls = ["http://influxdb:8086"]
    token = {json.dumps(token_for(config, "telegraf"), ensure_ascii=False)}
    organization = "{config["organization"]}"
    bucket = "{config["bucket"]}"

[[inputs.cpu]]
    percpu = true
    totalcpu = true

[[inputs.mem]]
[[inputs.system]]
[[inputs.net]]
[[inputs.disk]]
    ignore_fs = ["tmpfs", "devtmpfs", "devfs", "overlay"]
[[inputs.diskio]]
[[inputs.processes]]
[[inputs.temp]]
[[inputs.smart]]
    interval = "60s"
    path_smartctl = "/usr/sbin/smartctl"
    attributes = true
    devices = ["/dev/sdb -d sat", "/dev/sdc -d sat", "/dev/sdd -d sat", "/dev/sde -d sat", "/dev/sdf -d sat", "/dev/nvme0 -d nvme"]
    read_method = "sequential"
    nocheck = "never"
[[inputs.docker]]
    endpoint = "unix:///var/run/docker.sock"
    gather_services = false
    timeout = "5s"
    perdevice = true
    total = true
{uptime_block}
# Optional: USV-Metriken (benoetigt einen laufenden apcupsd auf dem Unraid-Host)
# [[inputs.apcupsd]]
#   servers = ["tcp://127.0.0.1:3551"]
#   # In Docker: 127.0.0.1 ist der Container; Host-IP bei Bedarf einsetzen.

# Alternative: NUT / Network UPS Tools (nur bei vorhandener USV aktivieren)
# [[inputs.upsd]]
#   server = "192.168.1.10" # Beispiel; durch erreichbaren NUT-Host ersetzen
#   port = 3493
#   force_float = true

# Optional: Mainboard-/CPU-Sensoren (benoetigt lm-sensors auf dem Host und Zugriff auf /sys)
# [[inputs.sensors]]
'''


def grafana_datasource(config: dict[str, Any]) -> str:
    payload = {
        "apiVersion": 1,
        "datasources": [
            {"uid": "InfluxDB", "name": "InfluxDB", "type": "influxdb", "access": "proxy", "url": "http://influxdb:8086", "database": config["bucket"], "jsonData": {"version": "Flux", "organization": config["organization"], "defaultBucket": config["bucket"], "tlsSkipVerify": True}, "secureJsonData": {"token": token_for(config, "grafana")}, "isDefault": True},
            {"uid": "Loki", "name": "Loki", "type": "loki", "access": "proxy", "url": "http://loki:3100"},
        ],
    }
    return json.dumps(payload, indent=2) + "\n"


GRAFANA_DASHBOARDS = """apiVersion: 1\nproviders:\n  - name: Bocki\n    type: file\n    folder: Bocki - Vorlagen\n    folderUid: bocki-templates\n    allowUiUpdates: true\n    disableDeletion: false\n    updateIntervalSeconds: 0\n    options:\n      path: /var/lib/grafana/dashboards\n"""

LOKI_CONFIG = """auth_enabled: false\nserver:\n  http_listen_port: 3100\ncommon:\n  path_prefix: /loki\n  storage:\n    filesystem:\n      chunks_directory: /loki/chunks\n      rules_directory: /loki/rules\n  replication_factor: 1\n  ring:\n    kvstore:\n      store: inmemory\nschema_config:\n  configs:\n    - from: 2024-01-01\n      store: tsdb\n      object_store: filesystem\n      schema: v13\n      index:\n        prefix: index_\n        period: 24h\nlimits_config:\n  retention_period: 168h\ncompactor:\n  working_directory: /loki/compactor\n  retention_enabled: true\n  delete_request_store: filesystem\n"""

from .alloy_firewall import config as firewall_alloy_config
ALLOY_CONFIG = firewall_alloy_config()
