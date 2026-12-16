"""Use a private home and empty PATH. Never launch package managers in tests."""
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
setup = runpy.run_path(str(ROOT / "setup.py"))


class RuntimeTests(unittest.TestCase):
    def test_no_launcher_then_bundled_only(self):
        with tempfile.TemporaryDirectory(prefix="运行 test ") as folder:
            home = Path(folder)
            env = dict(os.environ, HOME=folder, USERPROFILE=folder, PATH=folder)
            runtime = home / ".cache/codex-runtimes/codex-primary-runtime/dependencies/python"
            if os.name == "nt":
                command = [shutil.which("pwsh") or shutil.which("powershell"), "-NoProfile",
                           "-NonInteractive", "-File", str(ROOT / "bootstrap.ps1")]
            else:
                command = ["/bin/sh", str(ROOT / "bootstrap.sh")]

            def probe():
                return subprocess.run(command, cwd=folder, capture_output=True, env=env,
                                      encoding="utf-8", errors="replace", timeout=30)

            missing = probe()
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("3.10+", missing.stderr)
            runtime.parent.mkdir(parents=True)
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(Path(sys.executable).parent), str(runtime))
            else:
                (runtime / "bin").mkdir(parents=True)
                (runtime / "bin/python3").symlink_to(sys.executable)
            try:
                selected = probe()
                self.assertEqual(selected.returncode, 0, selected.stderr)
                self.assertTrue(Path(selected.stdout.strip()).samefile(sys.executable))
            finally:
                if os.name == "nt":
                    runtime.rmdir()

    def test_scoped_probes_and_minimum_node(self):
        with patch.dict(os.environ, PATH=""):
            self.assertEqual(setup["missing_dependencies"]({"listing-generation"}), [])
            self.assertEqual(setup["missing_dependencies"]({"web-access"}), ["node"])
        with patch("shutil.which", return_value="node"), patch(
                "subprocess.check_output", side_effect=["v20.9.0", "v22.1.0"]):
            self.assertFalse(setup["check_node_version"]()[0])
            self.assertTrue(setup["check_node_version"]()[0])

    def test_install_requires_successful_recheck(self):
        with patch("subprocess.run") as run:
            run.side_effect = [subprocess.CompletedProcess([], status) for status in (1, 0, 1)]
            self.assertNotEqual(setup["install_dependency"]("openpyxl"), 0)
            self.assertEqual(run.call_args_list[1].args[0], [sys.executable, "-m", "pip", "install", "openpyxl"])
