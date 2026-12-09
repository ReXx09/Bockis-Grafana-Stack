import unittest
from unittest.mock import Mock,patch
from pathlib import Path
from . import alloy_candidate as a

IMAGE="sha256:"+"a"*64
CID="b"*64
class CandidateTests(unittest.TestCase):
    def test_spec_isolated(self):
        spec=a.isolated_spec(IMAGE,Path("/tmp/config"),"test")
        h=spec["HostConfig"]
        self.assertEqual(h["NetworkMode"],"none")
        self.assertTrue(h["ReadonlyRootfs"])
        self.assertEqual(h["Binds"],["/tmp/config:/etc/alloy/config.alloy:ro"])
        self.assertNotIn("PortBindings",h)
        self.assertNotIn("Env",spec)
        self.assertFalse(h.get("Privileged",False))
        self.assertIn("ALL",h["CapDrop"])
    def test_bad_image(self):
        with self.assertRaises(ValueError):a.isolated_spec("latest",Path("/tmp/config"),"test")
    def test_only_owned_container_removed(self):
        d=Mock()
        d.request.return_value={"Id":CID}
        d.inspect.return_value={"Id":CID,"Image":IMAGE,"Config":{"Labels":{a.LABEL:"token"}},"HostConfig":{"NetworkMode":"none"},"State":{"Running":True}}
        d.exec_run.return_value="HTTP/1.0 200 OK"
        with patch.object(a.secrets,"token_hex",return_value="token"),patch.object(a.time,"sleep"):
            a.run_isolated(d,IMAGE,Path("/tmp/config"),lambda _:None)
        d.start.assert_called_once_with(CID)
        self.assertEqual(d.request.call_args.args,("DELETE","/containers/"+CID+"?force=1&v=1"))
    def test_foreign_container_never_started_or_removed(self):
        d=Mock()
        d.request.return_value={"Id":CID}
        d.inspect.return_value={"Id":CID,"Config":{"Labels":{}}}
        with self.assertRaises(ValueError):a.run_isolated(d,IMAGE,Path("/tmp/config"),lambda _:None)
        d.start.assert_not_called()
        self.assertEqual(d.request.call_count,1)
    def test_failed_candidate_cleanup(self):
        d=Mock()
        d.request.return_value={"Id":CID}
        d.inspect.return_value={"Id":CID,"Image":IMAGE,"Config":{"Labels":{a.LABEL:"token"}},"HostConfig":{"NetworkMode":"none"},"State":{"Running":False}}
        with patch.object(a.secrets,"token_hex",return_value="token"):
            with self.assertRaises(ValueError):a.run_isolated(d,IMAGE,Path("/tmp/config"),lambda _:None)
        self.assertEqual(d.request.call_args.args,("DELETE","/containers/"+CID+"?force=1&v=1"))
