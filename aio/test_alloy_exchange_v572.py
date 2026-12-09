import unittest
from unittest.mock import Mock,patch
from . import alloy_exchange as x

OLD="a"*64
NEW="b"*64
OIMG="sha256:"+"c"*64
NIMG="sha256:"+"d"*64
POLICY={"Name":"unless-stopped","MaximumRetryCount":0}
class ExchangeTests(unittest.TestCase):
    def test_disabled_default(self):
        with patch.dict(x.os.environ,{},clear=True):
            with self.assertRaises(ValueError):x.exchange(Mock(),{},lambda _:None)
    def test_identity_blocks_foreign_candidate(self):
        d=Mock()
        d.inspect.return_value={"Id":NEW,"Image":NIMG,"Config":{"Labels":{}}}
        with self.assertRaises(ValueError):x._identity(d,NEW,NIMG,"ours")
        d.remove.assert_not_called()
    def test_config_preserves_custom_values(self):
        a={"Id":OLD,"Config":{"Hostname":OLD[:12],"Env":["A=1"],"Image":"old","Labels":{"a":"b"}}}
        b={"Id":NEW,"Config":{"Hostname":NEW[:12],"Env":["A=2"],"Image":"new","Labels":{"a":"b",x.LABEL:"ours"}}}
        self.assertNotEqual(x._normalized_config(a),x._normalized_config(b))
        b["Config"]["Env"]=["A=1"]
        self.assertEqual(x._normalized_config(a),x._normalized_config(b))
    def test_rollback_only_removes_owned_candidate(self):
        d=Mock()
        old={"Id":OLD,"Image":OIMG,"Name":"/held","State":{"Running":False}}
        new={"Id":NEW,"Image":NIMG,"Name":"/"+x.NAME,"Config":{"Labels":{x.LABEL:"ours"}},"State":{"Running":False}}
        def inspect(ident):
            if ident==NEW:return new
            if ident==x.NAME:return {**old,"Name":"/"+x.NAME}
            return old
        d.inspect.side_effect=inspect
        with patch.object(x,"_policy"),patch.object(x,"_ready"):
            x._rollback(d,OLD,NEW,OIMG,NIMG,"ours","held",POLICY,lambda _:None)
        d.remove.assert_called_once_with(NEW)
        d.rename.assert_called_once_with(OLD,x.NAME)
        d.start.assert_called_once_with(OLD)
    def test_oom_default_equivalence_only(self):
        for old,new in ((None,False),(False,None),(None,None),(False,False)):
            self.assertEqual(x._normalized_host({"HostConfig":{"OomKillDisable":old}}),
                             x._normalized_host({"HostConfig":{"OomKillDisable":new}}))
        self.assertEqual(x._normalized_host({"HostConfig":{}}),
                         x._normalized_host({"HostConfig":{"OomKillDisable":False}}))
        for value in (True,0,"false"):
            with self.assertRaises(ValueError):
                x._normalized_host({"HostConfig":{"OomKillDisable":value}})
        self.assertNotEqual(x._normalized_host({"HostConfig":{"Memory":0}}),
                            x._normalized_host({"HostConfig":{"Memory":123}}))
    def test_policy_requires_confirmation(self):
        d=Mock()
        d.inspect.return_value={"HostConfig":{"RestartPolicy":{"Name":"no","MaximumRetryCount":0}}}
        with self.assertRaises(ValueError):x._policy(d,OLD,POLICY)
