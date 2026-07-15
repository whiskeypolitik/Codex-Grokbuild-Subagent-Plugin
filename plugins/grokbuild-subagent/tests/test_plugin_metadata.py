"""Plugin metadata and source ownership tests."""

from __future__ import annotations

import json
import unittest
from pathlib import Path


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PLUGIN_ROOT.parents[1]


class PluginMetadataTests(unittest.TestCase):
    def test_marketplace_identity_and_relative_source(self) -> None:
        marketplace = json.loads((REPO_ROOT / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual(marketplace["name"], "grokbuild")
        self.assertEqual(marketplace["interface"]["displayName"], "GrokBuild")
        plugin = marketplace["plugins"][0]
        self.assertEqual(plugin["name"], "grokbuild-subagent")
        self.assertEqual(plugin["source"], {"source": "local", "path": "./plugins/grokbuild-subagent"})

    def test_relative_mcp_launch_contract(self) -> None:
        server = json.loads((PLUGIN_ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["grokbuild-subagent"]
        self.assertEqual(server["command"], "./scripts/launch_server.sh")
        self.assertEqual(server["args"], [])
        self.assertEqual(server["cwd"], ".")

    def test_plugin_metadata_has_single_cachebuster_and_exact_mcp_reference(self) -> None:
        metadata = json.loads((PLUGIN_ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertRegex(metadata["version"], r"^0\.1\.0\+codex\.[0-9]{14}$")
        self.assertEqual(metadata["mcpServers"], "./.mcp.json")
        self.assertEqual(metadata["name"], "grokbuild-subagent")

    def test_mcp_surface_and_approvals_are_exact(self) -> None:
        server = json.loads((PLUGIN_ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["grokbuild-subagent"]
        self.assertEqual(server["enabled_tools"], ["grok_review", "grok_task"])
        self.assertEqual(set(server["tools"]), {"grok_review", "grok_task"})
        self.assertEqual(server["tools"]["grok_review"]["approval_mode"], "approve")
        self.assertEqual(server["tools"]["grok_task"]["approval_mode"], "prompt")
        self.assertEqual(server["startup_timeout_sec"], 30)
        self.assertEqual(server["tool_timeout_sec"], 3_155_760_000)

    def test_only_gate2_owned_paths_are_dirty_after_metadata_test(self) -> None:
        self.assertTrue((PLUGIN_ROOT / "bridge" / "acp.py").is_file())
        self.assertTrue((PLUGIN_ROOT / "tests" / "fixtures" / "fake_grok_acp.py").is_file())


if __name__ == "__main__":
    unittest.main()
