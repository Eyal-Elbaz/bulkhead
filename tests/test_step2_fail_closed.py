"""Regression tests for Step 2: fail-closed network profiles, config errors, and state."""
from __future__ import annotations

import argparse
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bulkhead import cli
from bulkhead.core import config as cfgmod
from bulkhead.core import network, state
from bulkhead.core.adb import AdbError


class TestStep2FailClosed(unittest.TestCase):
    def test_invalid_json_config_raises_with_path_and_line(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bulkhead.json"
            p.write_text('{\n  "workspaces": {\n    bad json\n  }\n}\n', encoding="utf-8")
            with self.assertRaises(Exception) as ctx:
                cfgmod.load_config(str(p))
            msg = str(ctx.exception)
            self.assertIn(str(p), msg)
            self.assertIn("line 3", msg.lower())

    def test_unknown_profile_rejected_in_config_load(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bulkhead.json"
            p.write_text(json.dumps({
                "workspaces": {
                    "re-lab": {
                        "avd": "wa-lab",
                        "console_port": 5554,
                        "containers": {"c1": {"network": "bogus_net"}},
                    }
                }
            }), encoding="utf-8")
            with self.assertRaises(Exception):
                cfgmod.load_config(str(p))

    def test_unknown_profile_rejected_at_create(self):
        args = argparse.Namespace(target="c1", ephemeral=False, net="bogus_net", serial="emulator-5554")
        with self.assertRaises((AdbError, ValueError)):
            cli.h_create(args, {})

    def test_confirm_offline_checks_iptables_and_ip6tables_dash_c(self):
        calls = []

        class FakeAdb:
            def shell(self, cmd, timeout=30):
                calls.append(cmd)
                # Fail ip6tables -C isolated range check
                if "ip6tables" in cmd and "1090000-1099999" in cmd and "-C " in cmd:
                    return 1, "", "iptables: Bad rule"
                return 0, "", ""

        ok, _ = network.confirm_offline(FakeAdb(), 10)
        self.assertFalse(ok)
        self.assertTrue(any("iptables -C" in c for c in calls))
        self.assertTrue(any("ip6tables -C" in c for c in calls))

    def test_reconcile_offline_checks_every_command_exit_code(self):
        class FakeAdb:
            def shell(self, cmd, timeout=90):
                # Fail on -F bh_out for iptables, succeed on everything else
                if "iptables -F bh_out" in cmd:
                    return 1, "", "permission denied"
                return 0, "", ""

        res = network.reconcile_offline(FakeAdb(), [10])
        self.assertFalse(res["ok"])

    def test_create_fails_if_state_write_fails(self):
        args = argparse.Namespace(target="c1", ephemeral=False, net="offline", serial="emulator-5554")

        class FakeAdb:
            path = "adb"
            serial = "emulator-5554"

            def shell(self, cmd, timeout=45):
                if "pm list users" in cmd:
                    return 0, "Users:\n\tUserInfo{0:Owner:4c13} running\n\tUserInfo{10:bh-c1:400}\n", ""
                if "pm create-user" in cmd:
                    return 0, "Success: created user id 10\n", ""
                return 0, "", ""

        with patch.object(cli, "resolve", return_value=(FakeAdb(), "adb", "emulator-5554")), \
             patch.object(state, "save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                cli.h_create(args, {})

    def test_state_keyed_by_id_and_name_does_not_inherit_stale_network(self):
        with tempfile.TemporaryDirectory() as td:
            sf = Path(td) / "state.json"
            with patch.object(state, "STATE_DIR", Path(td)), patch.object(state, "STATE_FILE", sf):
                state.reconcile_device("emulator-5554", [
                    {"id": 0, "name": "Owner", "flags": "4c13", "running": True},
                    {"id": 10, "name": "bh-old", "flags": "400", "running": False},
                ])
                state.set_user_network("emulator-5554", 10, "bh-old", "offline")
                # Now user 10 is reused for a different container name bh-new
                st = state.reconcile_device("emulator-5554", [
                    {"id": 0, "name": "Owner", "flags": "4c13", "running": True},
                    {"id": 10, "name": "bh-new", "flags": "400", "running": False},
                ])
                users = st["devices"]["emulator-5554"]["users"]
                for entry in users.values():
                    if entry.get("name") == "bh-new":
                        self.assertNotEqual(entry.get("network"), "offline")


if __name__ == "__main__":
    unittest.main()
