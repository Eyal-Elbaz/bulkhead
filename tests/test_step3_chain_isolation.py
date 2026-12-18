"""Regression tests for Step 3: net apply/verify must not flush other containers' rules."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bulkhead.core import network, state


class TestStep3ChainIsolation(unittest.TestCase):
    def test_net_apply_direct_on_user11_preserves_user10_offline_rules(self):
        with tempfile.TemporaryDirectory() as td:
            sf = Path(td) / "state.json"
            with patch.object(state, "STATE_DIR", Path(td)), patch.object(state, "STATE_FILE", sf):
                state.reconcile_device("emulator-5554", [
                    {"id": 0, "name": "Owner", "flags": "4c13", "running": True},
                    {"id": 10, "name": "bh-off", "flags": "400", "running": False},
                    {"id": 11, "name": "bh-sib", "flags": "400", "running": False},
                ])
                state.set_user_network("emulator-5554", 10, "bh-off", "offline")

                cmds = []

                class FakeAdb:
                    serial = "emulator-5554"

                    def shell(self, cmd, timeout=60):
                        cmds.append(cmd)
                        if "pm list users" in cmd:
                            return 0, "Users:\n\tUserInfo{0:Owner:4c13} running\n\tUserInfo{10:bh-off:400}\n\tUserInfo{11:bh-sib:400}\n", ""
                        return 0, "", ""

                res = network.apply(FakeAdb(), 11, "direct")
                self.assertTrue(res["ok"])
                # User 10's offline REJECT rule must still be installed after applying direct to user 11
                self.assertTrue(any("1010000-1019999" in c and "-j REJECT" in c for c in cmds))

    def test_net_verify_uses_temp_chain_and_cleans_up(self):
        cmds = []

        class FakeAdb:
            serial = "emulator-5554"

            def shell(self, cmd, timeout=60):
                cmds.append(cmd)
                if "iptables -L " in cmd and "-v -x -n" in cmd:
                    return 0, (
                        "Chain bh_verify (1 references)\n"
                        "    pkts      bytes target     prot opt in     out     source               destination\n"
                        "      10     1000 REJECT     all  --  *      *       0.0.0.0/0            0.0.0.0/0            owner UID match 1010000-1019999\n"
                    ), ""
                return 0, "", ""

        with patch.object(network, "_monkey_launch", return_value=None):
            rep = network.verify(FakeAdb(), 10, wait_s=0)
        self.assertTrue(rep["ok"])
        # Must never flush bh_out
        self.assertFalse(any("-F bh_out" in c for c in cmds))
        # Must clean up the temporary chain
        self.assertTrue(any("-X bh_verify" in c for c in cmds))


if __name__ == "__main__":
    unittest.main()
