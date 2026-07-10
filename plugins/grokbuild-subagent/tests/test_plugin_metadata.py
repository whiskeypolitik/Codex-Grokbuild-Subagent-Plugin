"""Offline checks for the plugin, marketplace, and MCP metadata contract."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_ROOT = REPO_ROOT / "plugins" / "grokbuild-subagent"
MARKETPLACE_PATH = REPO_ROOT / ".agents" / "plugins" / "marketplace.json"
MANIFEST_PATH = PLUGIN_ROOT / ".codex-plugin" / "plugin.json"
MCP_PATH = PLUGIN_ROOT / ".mcp.json"


class PluginMetadataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.marketplace = json.loads(MARKETPLACE_PATH.read_text(encoding="utf-8"))
        cls.manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        cls.mcp = json.loads(MCP_PATH.read_text(encoding="utf-8"))

    def test_marketplace_identity_and_policy(self) -> None:
        self.assertEqual(self.marketplace["name"], "personal")
        self.assertEqual(self.marketplace["interface"], {"displayName": "Personal"})
        self.assertEqual(len(self.marketplace["plugins"]), 1)

        entry = self.marketplace["plugins"][0]
        self.assertEqual(entry["name"], "grokbuild-subagent")
        self.assertEqual(
            entry["source"],
            {"source": "local", "path": "./plugins/grokbuild-subagent"},
        )
        self.assertEqual(
            entry["policy"],
            {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
        )
        self.assertEqual(entry["category"], "Productivity")

    def test_manifest_identity_interface_and_component_scope(self) -> None:
        self.assertEqual(self.manifest["name"], "grokbuild-subagent")
        self.assertRegex(self.manifest["version"], r"^\d+\.\d+\.\d+$")
        self.assertTrue(self.manifest["description"].strip())
        self.assertEqual(self.manifest["author"]["name"], "Andrew Gordon")
        self.assertEqual(self.manifest["mcpServers"], "./.mcp.json")
        for optional_component in ("skills", "hooks", "apps"):
            self.assertNotIn(optional_component, self.manifest)

        interface = self.manifest["interface"]
        self.assertEqual(interface["displayName"], "GrokBuild Subagent")
        self.assertTrue(interface["shortDescription"].strip())
        self.assertTrue(interface["longDescription"].strip())
        self.assertEqual(interface["developerName"], "Andrew Gordon")
        self.assertEqual(interface["category"], "Productivity")
        self.assertGreaterEqual(len(interface["defaultPrompt"]), 1)
        self.assertLessEqual(len(interface["defaultPrompt"]), 3)
        self.assertTrue(all(isinstance(prompt, str) and prompt.strip() for prompt in interface["defaultPrompt"]))

        serialized = json.dumps(self.manifest)
        for forbidden in (
            "--tools",
            "--disallowed-tools",
            "--deny",
            "--disable-web-search",
            "--no-memory",
            "--no-subagents",
            "--max-turns",
        ):
            self.assertNotIn(forbidden, serialized)

    def test_mcp_command_tools_approval_and_host_timeouts(self) -> None:
        self.assertEqual(set(self.mcp), {"mcpServers"})
        servers = self.mcp["mcpServers"]
        self.assertEqual(set(servers), {"grokbuild-subagent"})
        server = servers["grokbuild-subagent"]
        self.assertEqual(server["command"], "/opt/homebrew/bin/python3")
        self.assertEqual(server["args"], ["-m", "bridge.server"])
        self.assertEqual(
            server["cwd"],
            "/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent",
        )
        self.assertEqual(server["enabled_tools"], ["grok_review", "grok_task"])
        self.assertEqual(server["default_tools_approval_mode"], "prompt")
        self.assertEqual(
            server["tools"],
            {
                "grok_review": {"approval_mode": "approve"},
                "grok_task": {"approval_mode": "prompt"},
            },
        )
        self.assertEqual(server["startup_timeout_sec"], 30)
        self.assertEqual(server["tool_timeout_sec"], 300)

        serialized = json.dumps(server)
        for forbidden in (
            "--tools",
            "--disallowed-tools",
            "--deny",
            "--disable-web-search",
            "--no-memory",
            "--no-subagents",
            "--max-turns",
        ):
            self.assertNotIn(forbidden, serialized)


if __name__ == "__main__":
    unittest.main()
