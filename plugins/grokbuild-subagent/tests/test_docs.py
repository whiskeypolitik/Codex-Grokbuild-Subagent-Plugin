"""Gate 2 documentation, policy, and metadata tests."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PLUGIN_ROOT.parents[1]
README = PLUGIN_ROOT / "README.md"
MCP = PLUGIN_ROOT / ".mcp.json"
FIXTURE = PLUGIN_ROOT / "tests" / "fixtures" / "codex-mcp-get.json"
POLICY = PLUGIN_ROOT / "scripts" / "check_plugin_policy.py"


class DocumentationTests(unittest.TestCase):
    def test_gate2_files_exist_and_old_fixture_is_deleted(self) -> None:
        for path in (README, MCP, FIXTURE, POLICY, PLUGIN_ROOT / "tests" / "fixtures" / "fake_grok_acp.py"):
            self.assertTrue(path.is_file(), path)
        self.assertFalse((PLUGIN_ROOT / "tests" / "fixtures" / "fake_grok.py").exists())

    def test_readme_documents_acp_only_safety_and_acceptance(self) -> None:
        text = README.read_text(encoding="utf-8").lower()
        for marker in ("acp v1", "grok_review", "grok_task", "--always-approve", "grok_sandbox", "grokbuild_subagent_child", "240 seconds", "300 seconds", "three", "transcript.ndjson", "0700", "0600", "clean linked", "gate 1", "gate 2", "gate 3", "blocked"):
            self.assertIn(marker, text, marker)
        self.assertNotIn("status: done", text)
        self.assertNotIn("files_changed:", text)

    def test_mcp_approval_and_timeout_metadata_are_static(self) -> None:
        server = json.loads(MCP.read_text(encoding="utf-8"))["mcpServers"]["grokbuild-subagent"]
        self.assertEqual(server["default_tools_approval_mode"], "prompt")
        self.assertEqual(server["tools"]["grok_review"]["approval_mode"], "approve")
        self.assertEqual(server["tools"]["grok_task"]["approval_mode"], "prompt")
        self.assertEqual(server["startup_timeout_sec"], 30)
        self.assertEqual(server["tool_timeout_sec"], 300)

    def test_policy_checker_passes_observable_fixture(self) -> None:
        completed = subprocess.run([sys.executable, os.fspath(POLICY), os.fspath(FIXTURE)], capture_output=True, text=True, check=False)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.strip(), "policy: PASS")

    def test_readme_has_reinstall_and_cachebuster_commands(self) -> None:
        text = README.read_text(encoding="utf-8")
        self.assertIn("plugin marketplace add", text)
        self.assertIn("update_plugin_cachebuster.py", text)
        self.assertIn("plugin add", text)

    def test_policy_source_has_no_second_transport_selector(self) -> None:
        source = (PLUGIN_ROOT / "bridge" / "runner.py").read_text(encoding="utf-8")
        self.assertEqual(source.count("ACP_COMMAND"), 3)
        self.assertNotIn("subprocess.run", source)

    def test_runner_tests_import_without_tomllib(self) -> None:
        script = """
import builtins
import runpy
import sys

real_import = builtins.__import__

def blocked_import(name, *args, **kwargs):
    if name == "tomllib":
        raise ModuleNotFoundError("tomllib intentionally blocked")
    return real_import(name, *args, **kwargs)

builtins.__import__ = blocked_import
runpy.run_path(sys.argv[1], run_name="tests.test_runner")
"""
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.fspath(PLUGIN_ROOT) + os.pathsep + environment.get("PYTHONPATH", "")
        completed = subprocess.run(
            [sys.executable, "-c", script, os.fspath(PLUGIN_ROOT / "tests" / "test_runner.py")],
            capture_output=True,
            text=True,
            check=False,
            env=environment,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_smoke_covers_protocol_cancellation_and_cleanup_matrix(self) -> None:
        completed = subprocess.run(
            [sys.executable, os.fspath(PLUGIN_ROOT / "scripts" / "mcp_smoke.py")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        evidence = json.loads(completed.stdout)
        acp = evidence["acp"]
        self.assertEqual(acp["bad_version"], "ACP_PROTOCOL_ERROR")
        self.assertEqual(acp["bad_id"], "ACP_PROTOCOL_ERROR")
        self.assertEqual(acp["cancelled"], "GROK_CANCELLED")
        self.assertTrue(acp["cleanup"]["pipes_closed"])
        self.assertTrue(acp["cleanup"]["stderr_reader_joined"])
        self.assertTrue(acp["cleanup"]["process_group_gone"])

    def test_portable_active_mirrors_and_historical_retention(self) -> None:
        requirements = {
            "AGENTS.md": ("plugins/grokbuild-subagent/scripts/launch_server.sh", "GROKBUILD_PYTHON"),
            "docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md": ("./scripts/launch_server.sh", 'Path.home() / ".grok/bin/grok"', "No live Grok acceptance is required"),
            "docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md": ("packaging portability and optional native acceptance", "Do not run live Grok by default"),
            "plugins/grokbuild-subagent/README.md": ("./scripts/launch_server.sh", 'Path.home() / ".grok/bin/grok"', "never invoke live Grok"),
            "plugins/grokbuild-subagent/.mcp.json": ("./scripts/launch_server.sh", '"cwd": "."'),
        }
        for relative, markers in requirements.items():
            text = (REPO_ROOT / relative).read_text(encoding="utf-8")
            for marker in markers:
                self.assertIn(marker, text, f"{relative}: {marker}")
            self.assertNotIn("/Users/andrewgordon", text)
        for relative in (
            "docs/superpowers/specs/2026-07-10-grok-codex-plugin-repository-design.md",
            "docs/superpowers/plans/2026-07-10-grokbuild-mcp-subagent-bridge.md",
        ):
            self.assertIn("Historical / superseded", (REPO_ROOT / relative).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
