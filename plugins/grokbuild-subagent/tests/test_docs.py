"""Gate 2 documentation, policy, and metadata tests."""

from __future__ import annotations

import json
import os
import subprocess
import unittest
from pathlib import Path


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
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
        completed = subprocess.run(["/opt/homebrew/bin/python3", os.fspath(POLICY), os.fspath(FIXTURE)], capture_output=True, text=True, check=False)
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

    def test_full_discovery_retains_gate1_baseline_and_gate2_coverage(self) -> None:
        suite = unittest.defaultTestLoader.discover(start_dir="tests", pattern="test*.py")

        def count(node: unittest.TestSuite | unittest.TestCase) -> int:
            if isinstance(node, unittest.TestSuite):
                return sum(count(child) for child in node)
            return 1

        count = count(suite)
        self.assertGreaterEqual(count, 123)

    def test_smoke_covers_protocol_cancellation_and_cleanup_matrix(self) -> None:
        completed = subprocess.run(
            ["/opt/homebrew/bin/python3", os.fspath(PLUGIN_ROOT / "scripts" / "mcp_smoke.py")],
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


if __name__ == "__main__":
    unittest.main()
