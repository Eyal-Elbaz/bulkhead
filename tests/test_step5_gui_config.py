"""Regression tests for Step 5: Tauri CSP, bundle identifier, and bulkhead.pyz resource."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAURI_CONF = ROOT / "ui" / "src-tauri" / "tauri.conf.json"


class TestStep5TauriConfig(unittest.TestCase):
    def test_tauri_conf_has_strict_csp_identifier_and_pyz_resource(self):
        conf = json.loads(TAURI_CONF.read_text(encoding="utf-8"))
        csp = ((conf.get("app") or {}).get("security") or {}).get("csp")
        self.assertIsInstance(csp, str)
        self.assertIn("default-src 'self'", csp)
        self.assertIn("script-src 'self'", csp)
        self.assertIn("connect-src 'self' ipc: http://ipc.localhost", csp)
        self.assertNotEqual(conf.get("identifier"), "ai.commandcode.bulkhead")
        resources = (conf.get("bundle") or {}).get("resources")
        self.assertTrue(resources)
        res_text = json.dumps(resources)
        self.assertIn("bulkhead.pyz", res_text)


if __name__ == "__main__":
    unittest.main()
