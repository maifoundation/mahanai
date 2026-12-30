from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from mahanai import extras, tools


class LeanCoreTests(unittest.TestCase):
    def test_importing_agent_does_not_load_optional_extras(self) -> None:
        code = (
            "import sys, mahanai.agent, mahanai.tools\n"
            "bad = [m for m in ('mahanai.mmd_parser','mahanai.mai_parser','mahanai.plugin_security',"
            "'mahanai.plugin_signer','mahanai.plugin_audit','mahanai.store','mahanai.google_auth',"
            "'mahanai.google_tools','mahanai.agy_bridge','fastapi','uvicorn','pyautogui','PIL') if m in sys.modules]\n"
            "print(','.join(bad))\n"
        )
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
        self.assertEqual("", out.stdout.strip())

    def test_core_dependencies_exclude_extras(self) -> None:
        try:
            import tomllib
        except ImportError:  # Python 3.10
            import tomli as tomllib
        from pathlib import Path

        data = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
        core = " ".join(data["project"]["dependencies"]).lower()
        for pkg in ("fastapi", "uvicorn", "pyautogui", "pillow", "loguru"):
            self.assertNotIn(pkg, core)
        for extra in ("interact", "google", "plugins", "images", "bridge"):
            self.assertIn(extra, data["project"]["optional-dependencies"])


class ExtrasGatingTests(unittest.TestCase):
    def test_off_by_default_and_enable_disable_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"MAHANAI_CONFIG_DIR": td, "MAHANAI_EXTRAS": ""}):
            self.assertFalse(extras.is_enabled("plugins"))
            extras.enable("plugins")
            self.assertTrue(extras.is_enabled("plugins"))
            extras.disable("plugins")
            self.assertFalse(extras.is_enabled("plugins"))
            with self.assertRaises(ValueError):
                extras.enable("bogus")

    def test_env_var_enables(self) -> None:
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"MAHANAI_CONFIG_DIR": td, "MAHANAI_EXTRAS": "google, plugins"}):
            self.assertTrue(extras.is_enabled("google"))
            self.assertFalse(extras.is_enabled("interact"))

    def test_google_tools_hidden_and_blocked_unless_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"MAHANAI_CONFIG_DIR": td, "MAHANAI_EXTRAS": ""}):
            names = {t["function"]["name"] for t in tools.get_tools()}
            self.assertFalse(any(n.startswith(("gmail_", "drive_", "calendar_")) for n in names))
            self.assertNotIn("interact", names)
            result = tools.execute_tool("gmail_send", "{}", __import__("pathlib").Path(td))
            self.assertIn("optional extra", result)

    def test_interact_tool_hidden_and_blocked_unless_extra_enabled(self) -> None:
        from pathlib import Path
        from mahanai import config

        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"MAHANAI_CONFIG_DIR": td, "MAHANAI_EXTRAS": ""}):
            config.save_interact_enabled(True)
            names = {t["function"]["name"] for t in tools.get_tools()}
            self.assertNotIn("interact", names)
            result = tools.execute_tool("interact", '{"action":"screenshot"}', Path(td))
            self.assertIn("optional extra", result)


if __name__ == "__main__":
    unittest.main()
