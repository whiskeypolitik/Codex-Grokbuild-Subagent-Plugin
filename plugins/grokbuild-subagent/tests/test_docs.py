"""Offline policy-checker and operator-documentation contract tests."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_ROOT = REPO_ROOT / "plugins" / "grokbuild-subagent"
README_PATH = PLUGIN_ROOT / "README.md"
CHECKER_PATH = PLUGIN_ROOT / "scripts" / "check_plugin_policy.py"
FIXTURE_PATH = PLUGIN_ROOT / "tests" / "fixtures" / "codex-mcp-get.json"
MCP_PATH = PLUGIN_ROOT / ".mcp.json"


class DocumentationAndPolicyTests(unittest.TestCase):
    def test_task5_files_exist(self) -> None:
        for path in (README_PATH, CHECKER_PATH, FIXTURE_PATH):
            with self.subTest(path=path):
                self.assertTrue(path.is_file(), f"missing Task 5 file: {path}")

    def test_readme_covers_runtime_policy_and_operator_flow(self) -> None:
        self.assertTrue(README_PATH.is_file(), f"missing README: {README_PATH}")
        text = README_PATH.read_text(encoding="utf-8").lower()
        required = (
            "trusted personal",
            "complete grok",
            "read-only",
            "workspace",
            "default_tools_approval_mode",
            "grok_review",
            "grok_task",
            "startup_timeout_sec",
            "tool_timeout_sec",
            "default_wall_timeout_sec = 240",
            "cleanup_reserve_sec = 60",
            "termination_grace_sec = 5",
            "240 + 60 = 300",
            "scaled fake-child",
            "zero codex approval",
            "exactly one codex approval",
            "--always-approve",
            "--sandbox read-only",
            "--sandbox workspace",
            "--cwd",
            "--prompt-file",
            "--output-format plain",
            "status: done | done_with_concerns | blocked",
            "files_changed:",
            "tests_run:",
            "result:",
            "concerns:",
            "/users/andrewgordon/.grok/bin/grok",
            "provenance",
            "grok_timeout",
            "grok_cancelled",
            "reap",
            "0700",
            "0600",
            "sandbox could not be applied, continuing without sandbox",
            "secret",
            "offline fake-child tests",
            "marketplace add",
            "update_plugin_cachebuster.py",
            "read_marketplace_name.py",
            "codex plugin add grokbuild-subagent@",
            "preserve the existing version prefix",
            "replace",
            "new thread",
            "two unrelated repository roots",
            "live smoke",
            "acp",
            "hooks",
            "apps",
            "external services",
            "persistent sessions",
            "does not expose approval modes",
        )
        missing = [marker for marker in required if marker not in text]
        self.assertEqual(missing, [], f"README is missing required policy text: {missing}")

    def test_mcp_approval_fields_are_static_source_contract(self) -> None:
        self.assertTrue(MCP_PATH.is_file(), f"missing MCP metadata: {MCP_PATH}")
        mcp = json.loads(MCP_PATH.read_text(encoding="utf-8"))
        server = mcp["mcpServers"]["grokbuild-subagent"]
        self.assertEqual(server["default_tools_approval_mode"], "prompt")
        self.assertEqual(server["tools"]["grok_review"]["approval_mode"], "approve")
        self.assertEqual(server["tools"]["grok_task"]["approval_mode"], "prompt")
        self.assertEqual(server["startup_timeout_sec"], 30)
        self.assertEqual(server["tool_timeout_sec"], 300)

    def test_fixture_and_checker_accept_observable_codex_metadata(self) -> None:
        self.assertTrue(FIXTURE_PATH.is_file(), f"missing fixture: {FIXTURE_PATH}")
        self.assertTrue(CHECKER_PATH.is_file(), f"missing checker: {CHECKER_PATH}")
        completed = subprocess.run(
            ["/opt/homebrew/bin/python3", str(CHECKER_PATH), str(FIXTURE_PATH)],
            cwd=str(PLUGIN_ROOT),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr or completed.stdout)

        fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(fixture["name"], "grokbuild-subagent")
        self.assertIsNone(fixture["disabled_reason"])
        self.assertIsNone(fixture["transport"]["env"])
        self.assertEqual(fixture["transport"]["env_vars"], [])
        self.assertEqual(fixture["startup_timeout_sec"], 30.0)
        self.assertEqual(fixture["tool_timeout_sec"], 300.0)
        self.assertNotIn("approval_mode", json.dumps(fixture))
        self.assertNotIn("default_tools_approval_mode", fixture)

    def test_checker_rejects_missing_or_contradictory_observable_fields(self) -> None:
        self.assertTrue(FIXTURE_PATH.is_file(), f"missing fixture: {FIXTURE_PATH}")
        self.assertTrue(CHECKER_PATH.is_file(), f"missing checker: {CHECKER_PATH}")
        fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory(prefix="grokbuild-policy-test-", dir="/private/tmp") as temp:
            temp_path = Path(temp)
            for name, mutation in (
                ("missing-timeout.json", lambda value: value.pop("tool_timeout_sec")),
                ("wrong-timeout.json", lambda value: value.__setitem__("tool_timeout_sec", 299)),
                ("missing-disabled.json", lambda value: value.pop("disabled_tools")),
                ("non-null-disabled.json", lambda value: value.__setitem__("disabled_tools", ["Bash"])),
                ("wrong-tools.json", lambda value: value.__setitem__("enabled_tools", ["grok_review"])),
            ):
                mutated = json.loads(json.dumps(fixture))
                mutation(mutated)
                path = temp_path / name
                path.write_text(json.dumps(mutated), encoding="utf-8")
                completed = subprocess.run(
                    ["/opt/homebrew/bin/python3", str(CHECKER_PATH), str(path)],
                    cwd=str(PLUGIN_ROOT),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    check=False,
                )
                with self.subTest(name=name):
                    self.assertNotEqual(completed.returncode, 0, completed.stdout)

    def test_checker_does_not_infer_approval_from_transport_output(self) -> None:
        source = CHECKER_PATH.read_text(encoding="utf-8") if CHECKER_PATH.is_file() else ""
        self.assertNotIn("approval_mode", source)
        self.assertNotIn("default_tools_approval_mode", source)


if __name__ == "__main__":
    unittest.main()
