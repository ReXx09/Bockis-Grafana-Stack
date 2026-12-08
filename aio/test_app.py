import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from aio.app import Handler, Manager, running_processes
from aio.docker_api import DockerApiError, DockerClient
from aio.filterlog import FilterlogParseError, parse_filterlog
from aio.orchestrator import SERVICE_ICONS, telegraf_config
from aio.dashboard import unified_dashboard_json
from aio.services import ALLOWED_ACTIONS, SERVICE_DEFINITIONS


class ManagerTests(unittest.TestCase):
    class FakeDocker:
        def __init__(self, socket_path):
            self.socket_path = socket_path
            self.calls = []
            self.container_present = False

        def containers(self):
            return [{"Names": ["/bocki-aio-grafana"], "Status": "Up 2 minutes", "Id": "abc123"}]

        def action(self, container_name, action):
            self.calls.append((container_name, action))

        def pull(self, image):
            self.calls.append(("pull", image))

        def ensure_network(self, name):
            self.calls.append(("network", name))

        def container_exists(self, name):
            return self.container_present and name == "bocki-aio-telegraf"

        def remove(self, name):
            self.calls.append(("remove", name))

        def rename(self, name, new_name):
            self.calls.append(("rename", name, new_name))

        def create_container(self, name, spec):
            self.calls.append(("create", name, spec))

        def start(self, name):
            self.calls.append(("start", name))

        def inspect(self, name):
            if name == "bocki-grafana-aio":
                return {
                    "Id": "manager123",
                    "Image": "sha256:old",
                    "Config": {"Image": "ghcr.io/rexx09/bockis-grafana-aio:latest", "Env": ["AIO_VERSION=0.3.28"], "Labels": {}},
                    "HostConfig": {"Binds": ["/data:/data"], "RestartPolicy": {"Name": "unless-stopped"}, "NetworkMode": "bridge"},
                    "NetworkSettings": {"Networks": {"bridge": {"Aliases": ["bocki-grafana-aio"]}}},
                }
            if name != "bocki-aio-grafana":
                raise DockerApiError("no such container")
            return {"Id": "abc123", "State": {"Status": "running"}, "NetworkSettings": {"Networks": {"bocki-monitoring": {"IPAddress": "172.30.0.7"}}}, "Image": "sha256:old"}

        def image_id(self, image):
            self.calls.append(("image_id", image))
            return image if image.startswith("sha256:") else "sha256:new"

        def logs(self, name, tail=200):
            self.calls.append(("logs", name, tail))
            return f"log output for {name}"

        def exec_run(self, name, cmd):
            self.calls.append(("exec", name, cmd))
            return ""

    def test_fresh_state_contains_only_known_services(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Manager(Path(directory)).state()

        self.assertFalse(state["configured"])
        self.assertEqual(set(state["services"]), set(SERVICE_DEFINITIONS))
        self.assertTrue(set(state["services"]).isdisjoint({"postgres", "random-container"}))

    def test_uptime_kuma_prometheus_integration_is_optional(self):
        base_config = {"influx_admin_token": "token", "organization": "home", "bucket": "homelab"}
        self.assertNotIn("[[inputs.prometheus]]", telegraf_config(base_config))

        config = dict(base_config, uptime_kuma_url="http://uptime-kuma:3001/")
        prometheus_config = telegraf_config(config)
        self.assertIn("[[inputs.prometheus]]", prometheus_config)
        self.assertIn('urls = ["http://uptime-kuma:3001/metrics"]', prometheus_config)

        dashboard = json.loads(unified_dashboard_json("homelab", True))
        uptime_rows = [panel for panel in dashboard["panels"] if panel.get("title") == "Uptime Kuma"]
        self.assertEqual(len(uptime_rows), 1)
        response_panels = [panel for panel in dashboard["panels"] if panel.get("title") == "Antwortzeit"]
        self.assertEqual(len(response_panels), 1)
        self.assertIn('r._measurement == "monitor_response_time"', response_panels[0]["targets"][0]["query"])

    def test_docker_client_decodes_chunked_responses(self):
        body = b"3\r\n[1,\r\n4\r\n2,3]\r\n0\r\n\r\n"

        self.assertEqual(DockerClient._decode_chunked(body), b"[1,2,3]")

    def test_docker_client_demuxes_log_frames(self):
        frame = b"\x01\x00\x00\x00\x00\x00\x00\x05hello" + b"\x02\x00\x00\x00\x00\x00\x00\x05world"

        self.assertEqual(DockerClient._demux_logs(frame), "helloworld")

    def test_running_processes_returns_pid_prefixed_entries(self):
        processes = running_processes()

        self.assertIsInstance(processes, list)
        self.assertTrue(all(": " in process for process in processes))

    def test_setup_requires_both_passwords(self):
        with self.assertRaises(ValueError):
            Handler._validate_setup({"grafana_admin_password": "only-one"})

    def test_actions_are_explicitly_limited(self):
        self.assertEqual(ALLOWED_ACTIONS, {"start", "stop", "restart", "update"})

    def test_state_reads_only_managed_container_names(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            manager = Manager(Path(directory) / "data", self.FakeDocker(str(socket_path)))

            self.assertEqual(manager.state()["services"]["grafana"]["status"], "Up 2 minutes")
            self.assertEqual(manager.state()["services"]["loki"]["status"], "not-created")

    def test_service_action_maps_to_known_container(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(Path(directory) / "data", docker)

            result = manager.service_action("grafana", "restart")

            self.assertEqual(result["status"], "requested")
            self.assertIn(("bocki-aio-grafana", "restart"), docker.calls)

    def test_update_manager_recreates_container_after_pulling_new_image(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(Path(directory) / "data", docker)

            result = manager.update_manager()

            self.assertEqual(result["status"], "recreated")
            self.assertLess(docker.calls.index(("bocki-grafana-aio", "stop")), docker.calls.index(("rename", "bocki-grafana-aio", "bocki-grafana-aio-old")))
            self.assertLess(docker.calls.index(("pull", "ghcr.io/rexx09/bockis-grafana-aio:latest")), docker.calls.index(("rename", "bocki-grafana-aio", "bocki-grafana-aio-old")))
            self.assertLess(docker.calls.index(("rename", "bocki-grafana-aio", "bocki-grafana-aio-old")), docker.calls.index(("start", "bocki-grafana-aio")))
            self.assertEqual(docker.calls[-1], ("remove", "bocki-grafana-aio-old"))

    def test_stack_action_controls_all_services(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(Path(directory) / "data", docker)

            result = manager.stack_action("restart")

            self.assertEqual(result["services"], list(SERVICE_DEFINITIONS))
            self.assertEqual(
                [call for call in docker.calls if len(call) == 2 and call[1] == "restart"],
                [(f"bocki-aio-{service}", "restart") for service in SERVICE_DEFINITIONS],
            )

    def test_service_action_update_reports_availability(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(Path(directory) / "data", docker)

            result = manager.service_action("grafana", "update")

            self.assertTrue(result["update_available"])
            self.assertIn(("image_id", "grafana/grafana:11.5.2"), docker.calls)

    def test_service_logs_returns_container_output(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(Path(directory) / "data", docker)

            logs = manager.service_logs("grafana")

            self.assertEqual(logs, "log output for bocki-aio-grafana")

    def test_webui_check_reports_http_status(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            manager = Manager(Path(directory) / "data", self.FakeDocker(str(socket_path)))
            response = Mock(status=200, reason="OK")

            with patch("aio.app.http.client.HTTPConnection") as connection_class:
                connection_class.return_value.getresponse.return_value = response

                result = manager.webui_check("grafana")

            self.assertEqual(result, {"service": "grafana", "reachable": True, "status": 200, "reason": "OK"})
            connection_class.return_value.request.assert_called_once_with("GET", "/grafana/")

    def test_webui_check_reports_http_error_and_rejects_unknown_service(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            manager = Manager(Path(directory) / "data", self.FakeDocker(str(socket_path)))
            response = Mock(status=503, reason="Service Unavailable")

            with patch("aio.app.http.client.HTTPConnection") as connection_class:
                connection_class.return_value.getresponse.return_value = response

                result = manager.webui_check("grafana")

            self.assertFalse(result["reachable"])
            self.assertEqual(result["status"], 503)
            with self.assertRaisesRegex(ValueError, "keine WebUI"):
                manager.webui_check("telegraf")

    def test_webui_check_api_route_returns_diagnostic(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            manager = Manager(Path(directory) / "data", self.FakeDocker(str(socket_path)))
            handler = Handler.__new__(Handler)
            handler.manager = manager
            handler.path = "/api/services/grafana/webui-check"

            with patch.object(handler, "_require_auth", return_value=True), patch.object(handler, "_send") as send:
                with patch.object(manager, "webui_check", return_value={"service": "grafana", "reachable": True, "status": 200, "reason": "OK"}):
                    handler.do_GET()

            send.assert_called_once_with(200, {"service": "grafana", "reachable": True, "status": 200, "reason": "OK"})

    def test_admin_password_is_generated_and_persisted(self):
        with tempfile.TemporaryDirectory() as directory:
            data_dir = Path(directory) / "data"
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            first = Manager(data_dir, self.FakeDocker(str(socket_path)))
            second = Manager(data_dir, self.FakeDocker(str(socket_path)))

            self.assertEqual(first.admin_password, second.admin_password)
            self.assertTrue((data_dir / "admin_password.txt").exists())

    def test_save_config_resets_grafana_admin_password_in_running_container(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(Path(directory) / "data", docker)

            manager.save_config({"grafana_admin_password": "newpass123", "influx_admin_password": "influx123"})

            self.assertIn(("exec", "bocki-aio-grafana", ["grafana-cli", "admin", "reset-admin-password", "newpass123"]), docker.calls)
            self.assertTrue(any(call[0] == "exec" and call[1] == "bocki-aio-influxdb" and "password" in call[2] for call in docker.calls))

    def test_save_config_reports_changed_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(Path(directory) / "data", docker)

            result = manager.save_config({"grafana_admin_password": "first123", "influx_admin_password": "influx123", "organization": "custom-org"})

            self.assertIn("organization", result["changed_fields"])
            self.assertIn("grafana_admin_password", result["changed_fields"])
            self.assertTrue(result["grafana_password_synced"])
            self.assertTrue(result["influx_password_synced"])

    def test_save_config_skips_password_reset_when_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(Path(directory) / "data", docker)
            manager.save_config({"grafana_admin_password": "first123", "influx_admin_password": "influx123"})
            docker.calls.clear()

            manager.save_config({"grafana_admin_password": "", "organization": "home"})

            self.assertFalse(any(call[0] == "exec" for call in docker.calls))

    def test_authentication_accepts_only_correct_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            manager = Manager(Path(directory) / "data", self.FakeDocker(str(socket_path)))
            manager.admin_user = "admin"
            manager.admin_password = "secret"
            handler = Handler.__new__(Handler)
            handler.manager = manager

            handler.headers = {"Authorization": "Basic " + base64.b64encode(b"admin:secret").decode()}
            self.assertTrue(handler._authenticated())

            handler.headers = {"Authorization": "Basic " + base64.b64encode(b"admin:wrong").decode()}
            self.assertFalse(handler._authenticated())

            handler.headers = {}
            self.assertFalse(handler._authenticated())

    def test_send_ignores_disconnected_client(self):
        handler = Handler.__new__(Handler)
        handler.send_response = Mock(side_effect=BrokenPipeError())

        handler._send(200, {"status": "ok"})

        handler.send_response.assert_called_once_with(200)

    def test_proxy_uses_managed_container_ip(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            manager = Manager(Path(directory) / "data", self.FakeDocker(str(socket_path)))

            self.assertEqual(manager.proxy_target("/grafana/"), ("172.30.0.7", 3000, "/grafana/"))

    def test_proxy_falls_back_to_managed_container_name(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            docker.inspect = lambda name: {"NetworkSettings": {"Networks": {}}}
            manager = Manager(Path(directory) / "data", docker)

            self.assertEqual(manager.proxy_target("/grafana/"), ("bocki-aio-grafana", 3000, "/grafana/"))

    def test_proxy_forwards_client_cookie_to_backend(self):
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "docker.sock"
            socket_path.touch()
            manager = Manager(Path(directory) / "data", self.FakeDocker(str(socket_path)))
            handler = Handler.__new__(Handler)
            handler.manager = manager
            handler.headers = {"Host": "192.168.8.111:8800", "Cookie": "grafana_session=abc123"}
            handler.path = "/grafana/login"
            handler.send_response = Mock()
            handler.send_header = Mock()
            handler.end_headers = Mock()
            handler.wfile = Mock()
            response = Mock(status=200, reason="OK")
            response.getheaders.return_value = []
            response.read.return_value = b""

            with patch("aio.app.http.client.HTTPConnection") as connection_class:
                connection_class.return_value.getresponse.return_value = response
                handler._proxy("GET")

            _, kwargs = connection_class.return_value.request.call_args
            self.assertEqual(kwargs["headers"]["Cookie"], "grafana_session=abc123")

    def test_grafana_root_url_uses_configured_public_host(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            socket_path = root / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(root / "data", docker)
            manager.save_config({"grafana_admin_password": "grafana", "influx_admin_password": "influx", "host_data_dir": str(root / "host"), "public_host": "192.168.8.111"})

            manager.install_stack()

            specs = [call[2] for call in docker.calls if call[0] == "create"]
            grafana_spec = next(spec for spec in specs if spec["Image"] == "grafana/grafana:11.5.2")
            self.assertIn("GF_SERVER_ROOT_URL=http://192.168.8.111:8800/grafana/", grafana_spec["Env"])

    def test_install_creates_all_services_and_configs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            socket_path = root / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(root / "data", docker)
            manager.save_config({"grafana_admin_password": "grafana", "influx_admin_password": "influx", "host_data_dir": str(root / "host")})

            result = manager.install_stack()

            self.assertEqual(set(result["created"]), set(SERVICE_DEFINITIONS))
            self.assertTrue((root / "data" / "generated" / "telegraf.conf").exists())
            dashboard_provider = (root / "data" / "generated" / "grafana-dashboards.yml").read_text(encoding="utf-8")
            self.assertIn("allowUiUpdates: true", dashboard_provider)
            self.assertIn("disableDeletion: true", dashboard_provider)
            self.assertIn("updateIntervalSeconds: 0", dashboard_provider)
            specs = [call[2] for call in docker.calls if call[0] == "create"]
            telegraf_spec = next(spec for spec in specs if spec["Image"] == "ghcr.io/rexx09/bockis-telegraf:1.34-smart")
            self.assertIn("/mnt:/mnt:ro", telegraf_spec["HostConfig"]["Binds"])
            self.assertIn("/sys:/sys:ro", telegraf_spec["HostConfig"]["Binds"])
            self.assertIn("/dev:/dev:ro", telegraf_spec["HostConfig"]["Binds"])
            self.assertTrue(telegraf_spec["HostConfig"]["Privileged"])
            self.assertEqual(telegraf_spec["HostConfig"]["CapAdd"], ["SYS_RAWIO"])
            telegraf_conf = (root / "data" / "generated" / "telegraf.conf").read_text(encoding="utf-8")
            self.assertIn("[[inputs.system]]", telegraf_conf)
            self.assertIn("[[inputs.diskio]]", telegraf_conf)
            self.assertIn("[[inputs.processes]]", telegraf_conf)
            self.assertIn("total = true", telegraf_conf)
            self.assertIn('interval = "60s"', telegraf_conf)
            self.assertIn('flush_jitter = "2s"', telegraf_conf)
            self.assertIn("[[inputs.temp]]", telegraf_conf)
            self.assertIn("[[inputs.smart]]", telegraf_conf)
            self.assertIn('/dev/sdb -d sat', telegraf_conf)
            self.assertIn('read_method = "sequential"', telegraf_conf)
            self.assertIn('nocheck = "never"', telegraf_conf)
            self.assertFalse((root / "data" / "generated" / "opnsense-firewall-v1.json").exists())
            system_dashboard = root / "data" / "generated" / "system-metrics-v1.json"
            system_payload = json.loads(system_dashboard.read_text(encoding="utf-8"))
            self.assertEqual(system_payload["uid"], "bocki-system-metrics")
            self.assertIn('from(bucket: "homelab")', system_payload["panels"][0]["targets"][0]["query"])
            unified_dashboard = root / "data" / "generated" / "bocki-all-in-one-v2.json"
            unified_payload = json.loads(unified_dashboard.read_text(encoding="utf-8"))
            self.assertEqual(unified_payload["uid"], "bocki-all-in-one-v2")
            self.assertEqual([panel["title"] for panel in unified_payload["panels"] if panel["type"] == "row"], ["Status", "Server Hardware", "Array und SMART", "Netzwerk", "Firewall", "Docker"])
            self.assertGreater(sum(panel["type"] != "row" for panel in unified_payload["panels"]), 0)
            self.assertIn("count_over_time", json.dumps(unified_payload))
            self.assertIn('r.cpu != \\"cpu-total\\"', json.dumps(unified_payload))
            network_panels = {panel["title"]: panel for panel in unified_payload["panels"] if panel.get("title") in {"DOWNLOAD", "UPLOAD"}}
            self.assertEqual(set(network_panels), {"DOWNLOAD", "UPLOAD"})
            self.assertTrue(all(panel["fieldConfig"]["defaults"]["unit"] == "Mbits" for panel in network_panels.values()))
            self.assertTrue(all("/ 1000000.0" in panel["targets"][0]["query"] for panel in network_panels.values()))
            resource_panels = {panel["title"]: panel for panel in unified_payload["panels"] if panel.get("title") in {"CPU LAST", "RAM"}}
            self.assertEqual(set(resource_panels), {"CPU LAST", "RAM"})
            self.assertTrue(all(panel["type"] == "bargauge" and panel["options"]["orientation"] == "vertical" for panel in resource_panels.values()))
            self.assertTrue(all(panel["fieldConfig"]["defaults"]["unit"] == "percent" and panel["fieldConfig"]["defaults"]["max"] == 100 for panel in resource_panels.values()))
            self.assertIn('r._measurement == \\"system\\" and r._field == \\"uptime\\"', json.dumps(unified_payload))
            uptime_panels = [panel for panel in unified_payload["panels"] if panel.get("title") == "UPTIME"]
            self.assertTrue(uptime_panels)
            self.assertTrue(all(panel["fieldConfig"]["defaults"]["unit"] == "dtdurations" for panel in uptime_panels))
            self.assertEqual({link["uid"] for link in unified_payload["links"] if link.get("type") == "dashboard"}, {"bocki-all-in-one-v2", "bocki-unraid-v2", "bocki-raspberry", "bocki-opnsense-v2"})
            for filename, uid, host_filter in (
                ("bocki-unraid-v2.json", "bocki-unraid-v2", 'r.host == "bocki-aio"'),
                ("bocki-raspberry-v1.json", "bocki-raspberry", "r.host =~ /^raspi/"),
                ("bocki-opnsense-v2.json", "bocki-opnsense-v2", 'r.host == "opnsense"'),
            ):
                payload = json.loads((root / "data" / "generated" / filename).read_text(encoding="utf-8"))
                self.assertEqual(payload["uid"], uid)
                self.assertIn(host_filter.replace('"', '\\"'), json.dumps(payload))
                if uid == "bocki-unraid-v2":
                    smart_panels = [panel for panel in payload["panels"] if panel.get("title") == "Festplatten-Temperatur"]
                    self.assertEqual(len(smart_panels), 1)
                    self.assertEqual(smart_panels[0]["type"], "bargauge")
                    opnsense_payload = json.loads((root / "data" / "generated" / "bocki-opnsense-v2.json").read_text(encoding="utf-8"))
                    self.assertEqual(opnsense_payload["uid"], "bocki-opnsense-v2")
                    self.assertIn("Firewall-Ereignisse", {panel.get("title") for panel in opnsense_payload["panels"]})
                    self.assertIn("CPU-Auslastung", {panel.get("title") for panel in opnsense_payload["panels"]})
                    self.assertEqual(smart_panels[0]["options"]["orientation"], "horizontal")
                    self.assertIn("|> last()", smart_panels[0]["targets"][0]["query"])
                    core_panels = [panel for panel in payload["panels"] if panel.get("title") == "CPU-Kern-Temperaturen"]
                    self.assertEqual(len(core_panels), 1)
                    self.assertEqual(core_panels[0]["type"], "bargauge")
                    self.assertIn('r.sensor =~ /(?i)core/', core_panels[0]["targets"][0]["query"])
                    usage_panels = [panel for panel in payload["panels"] if panel.get("title") == "CPU-Kerne (%)"]
                    self.assertEqual(len(usage_panels), 1)
                    self.assertEqual(usage_panels[0]["type"], "bargauge")
                    self.assertEqual(usage_panels[0]["options"]["orientation"], "vertical")
                    self.assertIn('100.0 - r._value', usage_panels[0]["targets"][0]["query"])
            alloy = (root / "data" / "generated" / "alloy-config.alloy").read_text(encoding="utf-8")
            self.assertIn('loki.process "filterlog"', alloy)
            self.assertIn("stage.structured_metadata", alloy)
            self.assertEqual(sum(call[0] == "create" for call in docker.calls), 5)
            specs = [call[2] for call in docker.calls if call[0] == "create"]
            self.assertEqual({spec["Labels"]["net.unraid.docker.icon"] for spec in specs}, set(SERVICE_ICONS.values()))
            self.assertTrue(all(spec["Labels"]["net.unraid.docker.managed"] == "dockerman" for spec in specs))
            grafana_spec = next(spec for spec in specs if spec["Image"] == "grafana/grafana:11.5.2")
            self.assertEqual(grafana_spec["Labels"]["net.unraid.docker.webui"], "http://[IP]:[PORT:3000]")
            checked_specs = [spec for spec in specs if spec["Image"] != "ghcr.io/rexx09/bockis-telegraf:1.34-smart"]
            self.assertTrue(all("Healthcheck" in spec for spec in checked_specs))
            loki_spec = next(spec for spec in specs if spec["Image"] == "grafana/loki:3.4.2")
            self.assertEqual(loki_spec["User"], "0")

    def test_reprovision_keeps_existing_dashboard_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            socket_path = root / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(root / "data", docker)
            manager.save_config({"grafana_admin_password": "grafana", "influx_admin_password": "influx", "host_data_dir": str(root / "host")})

            manager.install_stack()
            persisted_dashboards = root / "host" / "grafana" / "dashboards"
            persisted_dashboards.mkdir(parents=True)
            (persisted_dashboards / "bocki-all-in-one-v1.json").write_text('{"uid":"bocki-all-in-one"}\n', encoding="utf-8")
            (persisted_dashboards / "opnsense-firewall-v1.json").write_text('{"uid":"bocki-opnsense-firewall"}\n', encoding="utf-8")
            dashboard_path = root / "data" / "generated" / "bocki-all-in-one-v1.json"
            dashboard_path.write_text('{"title":"Meine UI-Anpassung"}\n', encoding="utf-8")
            manager.install_stack()

            self.assertEqual(dashboard_path.read_text(encoding="utf-8"), '{"title":"Meine UI-Anpassung"}\n')
            self.assertEqual(json.loads((persisted_dashboards / "bocki-all-in-one-v1.json").read_text())["uid"], "bocki-all-in-one")
            self.assertEqual(json.loads((persisted_dashboards / "opnsense-firewall-v1.json").read_text())["uid"], "bocki-opnsense-firewall")

    def test_reprovision_keeps_existing_v2_dashboard_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            socket_path = root / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(root / "data", docker)
            manager.save_config({"grafana_admin_password": "grafana", "influx_admin_password": "influx", "host_data_dir": str(root / "host")})

            manager.install_stack()
            dashboard_path = root / "data" / "generated" / "bocki-unraid-v2.json"
            dashboard_path.write_text('{"title":"Meine Unraid UI-Anpassung"}\n', encoding="utf-8")
            manager.install_stack()

            self.assertEqual(dashboard_path.read_text(encoding="utf-8"), '{"title":"Meine Unraid UI-Anpassung"}\n')

    def test_reprovision_preserves_old_overview_v2(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            socket_path = root / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(root / "data", docker)
            manager.save_config({"grafana_admin_password": "grafana", "influx_admin_password": "influx", "host_data_dir": str(root / "host")})

            manager.install_stack()
            dashboard_path = root / "data" / "generated" / "bocki-all-in-one-v2.json"
            dashboard_path.write_text(json.dumps({
                "uid": "bocki-all-in-one-v2",
                "panels": [{"type": "row", "title": "Uebersicht"}],
            }), encoding="utf-8")
            manager.install_stack()

            migrated = json.loads(dashboard_path.read_text(encoding="utf-8"))
            self.assertEqual(migrated["uid"], "bocki-all-in-one-v2")
            self.assertEqual(migrated["panels"], [{"type":"row","title":"Uebersicht"}])

    def test_reinstall_recreates_services_and_keeps_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            socket_path = root / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(root / "data", docker)
            manager.save_config({"grafana_admin_password": "grafana", "influx_admin_password": "influx"})
            persistent = root / "host" / "grafana" / "grafana.db"
            persistent.parent.mkdir(parents=True)
            persistent.write_text("keep", encoding="utf-8")
            manager.config["host_data_dir"] = str(root / "host")

            result = manager.reinstall_stack()

            self.assertEqual(set(result["recreated"]), set(SERVICE_DEFINITIONS))
            self.assertEqual(persistent.read_text(encoding="utf-8"), "keep")
            self.assertTrue((root / "data" / "backups").exists())

    def test_backup_grafana_dashboards_copies_json_and_database(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            socket_path = root / "docker.sock"
            socket_path.touch()
            manager = Manager(root / "data", self.FakeDocker(str(socket_path)))
            manager.config["host_data_dir"] = str(root / "host")
            generated = root / "host" / "generated"
            grafana = root / "host" / "grafana"
            generated.mkdir(parents=True)
            grafana.mkdir(parents=True)
            (generated / "bocki-unraid-v2.json").write_text('{"title":"Custom"}\n', encoding="utf-8")
            (grafana / "grafana.db").write_bytes(b"sqlite")

            backup = manager.backup_grafana_dashboards()

            self.assertEqual((backup / "dashboards" / "bocki-unraid-v2.json").read_text(encoding="utf-8"), '{"title":"Custom"}\n')
            self.assertEqual((backup / "grafana.db").read_bytes(), b"sqlite")

    def test_custom_telegraf_config_survives_provisioning(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            socket_path = root / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(root / "data", docker)
            manager.save_config({"grafana_admin_password": "grafana123", "influx_admin_password": "influx123"})
            host_data = root / "host"
            manager.config["host_data_dir"] = str(host_data)
            custom = "[agent]\n  interval = \"5s\"\n"

            manager.save_telegraf_config(custom)

            active = host_data / "generated" / "telegraf.conf"
            self.assertEqual(active.read_text(encoding="utf-8"), custom)

    def test_invalid_telegraf_config_is_rejected_before_write(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            socket_path = root / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(root / "data", docker)
            manager.save_config({"grafana_admin_password": "grafana123", "influx_admin_password": "influx123"})
            manager.config["host_data_dir"] = str(root / "host")
            custom_path = root / "host" / "telegraf.custom.conf"
            invalid = "[agent\n  interval = \"5s\"\n"

            with self.assertRaisesRegex(ValueError, "Ungueltige Telegraf-TOML"):
                manager.save_telegraf_config(invalid)

            self.assertFalse(custom_path.exists())

    def test_telegraf_save_backups_previous_config_and_restarts_container(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            socket_path = root / "docker.sock"
            socket_path.touch()
            docker = self.FakeDocker(str(socket_path))
            manager = Manager(root / "data", docker)
            manager.save_config({"grafana_admin_password": "grafana123", "influx_admin_password": "influx123"})
            manager.config["host_data_dir"] = str(root / "host")

            manager.save_telegraf_config("[agent]\n  interval = \"10s\"\n")
            docker.container_present = True
            manager.save_telegraf_config("[agent]\n  interval = \"5s\"\n")

            backups = list((root / "data" / "backups" / "telegraf").glob("*.conf"))
            self.assertEqual(len(backups), 1)
            self.assertIn('interval = "10s"', backups[0].read_text(encoding="utf-8"))
            self.assertIn(("bocki-aio-telegraf", "restart"), docker.calls)

    def test_filterlog_parser_extracts_firewall_event(self):
        message = "<134>Aug 25 12:00:00 firewall filterlog: 1,,,1000000103,igb0,match,block,in,4,0x0,,64,0,0,none,17,udp,60,203.0.113.10,192.0.2.20,4444,443"

        event = parse_filterlog(message)

        self.assertEqual(event.action, "block")
        self.assertEqual(event.interface, "igb0")
        self.assertEqual(event.source_port, 4444)
        self.assertEqual(event.destination_port, 443)

    def test_filterlog_parser_rejects_invalid_ip(self):
        message = "1,,,tracker,igb0,match,pass,in,4,0x0,,64,0,0,none,6,tcp,60,not-an-ip,192.0.2.20,1,2"

        with self.assertRaises(FilterlogParseError):
            parse_filterlog(message)


if __name__ == "__main__":
    unittest.main()
