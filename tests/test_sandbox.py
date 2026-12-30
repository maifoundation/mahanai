from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mahanai import sandbox, tools


class SandboxTests(unittest.TestCase):
    def tearDown(self) -> None:
        sandbox.set_sandbox_mode(None)

    def test_argv_mounts_only_workspace_and_drops_privileges(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td).resolve()
            (ws / "sub").mkdir()
            argv = sandbox.build_docker_argv("ls", workspace=ws, cwd=ws / "sub")
        self.assertEqual(["docker", "run", "--rm", "-i"], argv[:4])
        self.assertIn(f"{ws}:/workspace", argv)
        self.assertEqual("/workspace/sub", argv[argv.index("-w") + 1])
        self.assertEqual("none", argv[argv.index("--network") + 1])
        self.assertEqual("ALL", argv[argv.index("--cap-drop") + 1])
        self.assertIn("no-new-privileges", argv)
        self.assertEqual(["sh", "-c", "ls"], argv[-3:])

    def test_cwd_outside_workspace_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            with self.assertRaises(sandbox.SandboxError):
                sandbox.build_docker_argv("ls", workspace=Path(a), cwd=Path(b))

    def test_missing_docker_gives_clean_error(self) -> None:
        with patch.object(sandbox.shutil, "which", return_value=None):
            with self.assertRaisesRegex(sandbox.SandboxError, "docker.*not found"):
                sandbox.require_docker()

    def test_mode_precedence_flag_over_env(self) -> None:
        with patch.dict(os.environ, {"MAHANAI_SANDBOX": "docker"}):
            self.assertEqual("docker", sandbox.get_sandbox_mode())
            sandbox.set_sandbox_mode("none")
            self.assertEqual("none", sandbox.get_sandbox_mode())

    def test_run_command_tool_reports_missing_docker_instead_of_running_on_host(self) -> None:
        sandbox.set_sandbox_mode("docker")
        with tempfile.TemporaryDirectory() as td, \
             patch.object(sandbox.shutil, "which", return_value=None), \
             patch.object(tools, "_approve_command", return_value=(True, "")), \
             patch.object(sandbox.subprocess, "run") as run:
            out = json.loads(tools.run_command(Path(td), {"command": "echo hi"}))
        self.assertIn("docker", out["error"])
        run.assert_not_called()

    def test_run_command_tool_uses_docker_argv_when_sandboxed(self) -> None:
        sandbox.set_sandbox_mode("docker")

        class _Proc:
            returncode, stdout, stderr = 0, "ok\n", ""

        with tempfile.TemporaryDirectory() as td, \
             patch.object(sandbox, "require_docker"), \
             patch.object(tools, "_approve_command", return_value=(True, "")), \
             patch.object(sandbox.subprocess, "run", return_value=_Proc()) as run:
            out = json.loads(tools.run_command(Path(td), {"command": "echo hi"}))
        self.assertEqual("ok\n", out["output"])
        self.assertEqual("docker", run.call_args.args[0][0])
        self.assertNotIn("shell", run.call_args.kwargs)


if __name__ == "__main__":
    unittest.main()
