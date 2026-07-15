from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = PLUGIN_ROOT.parents[1] / ".github/scripts/validate_plugin.py"


class RepositoryValidatorTests(unittest.TestCase):
    def test_real_plugin_passes(self) -> None:
        result = subprocess.run(
            [sys.executable, str(VALIDATOR), str(PLUGIN_ROOT)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "plugin validation: PASS")

    def test_relative_command_failure_is_reported(self) -> None:
        with tempfile.TemporaryDirectory(prefix="grokbuild-validator-") as directory:
            copy = Path(directory) / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy)
            path = copy / ".mcp.json"
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["mcpServers"]["grokbuild-subagent"]["command"] = "/tmp/server"
            path.write_text(json.dumps(payload), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(VALIDATOR), str(copy)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("relative launcher contract", result.stderr)

    def test_version_rule_is_exact_cachebuster_shape(self) -> None:
        with tempfile.TemporaryDirectory(prefix="grokbuild-validator-version-") as directory:
            copy = Path(directory) / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy)
            path = copy / ".codex-plugin/plugin.json"
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["version"] = "0.1.1"
            path.write_text(json.dumps(payload), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(VALIDATOR), str(copy)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("manifest version", result.stderr)


if __name__ == "__main__":
    unittest.main()
