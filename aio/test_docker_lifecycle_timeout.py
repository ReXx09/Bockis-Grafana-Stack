import unittest
from unittest.mock import patch
from .docker_api import DockerClient

class LifecycleTimeoutTests(unittest.TestCase):
    def test_lifecycle_timeout_exceeds_normal_stop_grace(self):
        for method,path,expected in [
            ("POST","/containers/example/stop",60),
            ("POST","/containers/example/restart",60),
            ("POST","/containers/example/start",10),
            ("GET","/containers/example/json",10),
        ]:
            with self.subTest(path=path), patch("aio.docker_api.socket.socket") as factory:
                conn=factory.return_value
                conn.recv.side_effect=[b"HTTP/1.1 204 No Content\r\n\r\n",b""]
                DockerClient().request(method,path)
                conn.settimeout.assert_called_once_with(expected)
                conn.close.assert_called_once()
