from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from atlas import sip
from deploy import home


class InstallerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        p = patch.object(home, "ROOT", self.root)
        p.start()
        self.addCleanup(p.stop)

    def test_limit_cooldown_dedup_and_legacy(self):
        now = datetime(2026, 12, 21, 12, 0)
        batch = {"date": "2026-12-21", "event": 123}
        marker = sip.slot(self.root, now, batch, 3)
        self.assertIsNone(sip.slot(self.root, now, batch, 0))
        self.assertTrue(sip.reserve(self.root, marker))
        f = self.root / ("attempt-" + marker)
        os.utime(f, (now.timestamp(), now.timestamp()))
        self.assertIsNone(sip.slot(self.root, now, batch, 3))
        batch["event"] += 1
        self.assertIsNone(sip.slot(self.root, now, batch, 3))
        later = now.replace(hour=13)
        self.assertTrue(sip.slot(self.root, later, batch, 3))
        self.assertIsNone(sip.slot(self.root, later, batch, 1))
        self.assertIsNone(sip.slot(self.root, later, {"date": batch["date"], "event": "../bad"}, 3))

    def test_only_new_account(self):
        regions = [{"is-home-region": True, "region-name": "region"}]
        with patch.dict(os.environ, {"OCI_REGION": "region"}), patch.object(home, "oci", side_effect=[
                regions, [{"name":"ad1"}], [{"lifecycle-state":"RUNNING"}]]):
            with self.assertRaises(RuntimeError):
                home.preflight("tenant", {})

    def test_oracle_create_and_resume(self):
        (self.root / "admin").touch()
        state = {"name":"demo", "tenant":"tenant"}
        def oracle(cmd, *args):
            if cmd == "compute instance list-vnics":
                return [{"public-ip":"192.0.2.1"}]
            if cmd == "compute instance get":
                return {"lifecycle-state":"RUNNING"}
            return {"id":cmd}
        with patch.object(home, "oci", side_effect=oracle) as api, patch.object(home.time, "sleep"), \
             patch.object(home, "run", return_value=b"ATLAS_HOST ssh-ed25519 YWJj"):
            for _ in range(2):
                self.assertEqual(home.provision(state, "192.0.2.7", ["ad"], "official"), "192.0.2.1")
        calls = [c.args for c in api.call_args_list if c.args[0]=="compute instance launch"]
        self.assertEqual(len(calls), 1)
        self.assertIn("VM.Standard.A1.Flex", calls[0])
        self.assertNotIn("secret", (self.root/"boot.sh").read_text())
        self.assertEqual(json.loads(home.rules("192.0.2.7"))[0]["source"],"192.0.2.7/32")

    def test_worker_binding_and_cron(self):
        state = {"name":"atlas-demo", "secret":"key"}
        cf = home.Cloudflare("a"*32, "b"*40)
        cf.api = Mock(side_effect=[{"id":"kv"}, {}, {}, {}])
        with patch.object(home, "asset", return_value=b"export default {}"):
            cf.deploy(state, {"subdomain":"demo"})
        self.assertEqual(state["host"], "atlas-demo.demo.workers.dev")
        raw = cf.api.call_args_list[1].args[2]
        self.assertIn(b'"type": "secret_text"',raw)
        self.assertIn(b'"name": "RADAR"',raw)
        self.assertIn(b'"name": "AI"',raw)
        self.assertNotIn(b"b"*40,raw)
        self.assertEqual(cf.api.call_args.args[2], [{"cron":"0 9,11,13,15,17,18 * * *"}])

    def test_only_send_secrets_on_stdin(self):
        state = dict(owner="owner",caller="atlas",host="atlas.demo.workers.dev",daily_limit=2,secret="private_key")
        with patch.object(home,"asset",return_value=b"test"), patch.object(home,"ssh") as remote:
            home.remote_install("192.0.2.1", state, "hidden-pass")
        _, command, data = remote.call_args.args
        self.assertNotIn("hidden-pass",command)
        self.assertNotIn("private_key",command)
        self.assertEqual(json.loads(data)["password"],"hidden-pass")
