import unittest
from unittest.mock import patch
from .runtime_log import container_status, route_name, job_kind, StatusMonitor, LOG, post_result

class RuntimeLogTests(unittest.TestCase):
    def test_status(self):
        self.assertEqual(container_status("Exited (2) 5 weeks ago"), "exited exit_code=2")
        self.assertEqual(container_status("Up 3 hours (healthy)"), "running")
        self.assertEqual(container_status("secret token"), "unknown")
        self.assertEqual(container_status("Exited (2) password=secret"), "exited exit_code=2")

    def test_allowlists(self):
        self.assertEqual(route_name("/api/services/influxdb/start"), "/api/services/influxdb/start")
        self.assertEqual(route_name("/api/setup?password=secret"), "other")
        self.assertEqual(job_kind("backup"), "backup")
        self.assertEqual(job_kind("secret"), "unknown")
        with patch.object(LOG, "log") as log:
            post_result("/api/setup?password=secret", 400)
            log.assert_not_called()

    def test_change_only_and_no_raw_content(self):
        monitor = StatusMonitor()
        sample = {"docker_available": True, "services": {
            "influxdb": {"status": "Exited (2) password=secret", "state": "inactive", "detail": "secret"}}}
        check = lambda _: sample
        with self.assertLogs(LOG, level="INFO") as logs:
            monitor.sample(None, check)
            monitor.sample(None, check)
            sample["services"]["influxdb"] = {"status": "Up 2 seconds", "state": "ready"}
            monitor.sample(None, check)
        result = "\n".join(logs.output)
        self.assertEqual(result.count("Service influxdb"), 2)
        self.assertIn("exit_code=2", result)
        self.assertNotIn("secret", result)

    def test_docker_unavailable(self):
        with self.assertLogs(LOG, level="INFO") as logs:
            StatusMonitor().sample(None, lambda _: {"docker_available": False, "services": {}})
        self.assertIn("Docker API unavailable", "\n".join(logs.output))
        self.assertNotIn("not-created", "\n".join(logs.output))
