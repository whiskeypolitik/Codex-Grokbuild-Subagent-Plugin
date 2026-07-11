"""Offline checks for the plugin, marketplace, and MCP metadata contract."""

from __future__ import annotations

import json
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_ROOT = REPO_ROOT / "plugins" / "grokbuild-subagent"
MARKETPLACE_PATH = REPO_ROOT / ".agents" / "plugins" / "marketplace.json"
MANIFEST_PATH = PLUGIN_ROOT / ".codex-plugin" / "plugin.json"
MCP_PATH = PLUGIN_ROOT / ".mcp.json"


class PluginMetadataTests(unittest.TestCase):
    def test_marketplace_identity_and_policy(self) -> None:
        self.assertTrue(MARKETPLACE_PATH.is_file(), f"Missing required file: {MARKETPLACE_PATH}")
        marketplace = json.loads(MARKETPLACE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(set(marketplace), {"name", "interface", "plugins"})
        self.assertEqual(marketplace["name"], "personal")
        self.assertEqual(marketplace["interface"], {"displayName": "Personal"})
        self.assertEqual(len(marketplace["plugins"]), 1)

        entry = marketplace["plugins"][0]
        self.assertEqual(set(entry), {"name", "source", "policy", "category"})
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
        self.assertTrue(MANIFEST_PATH.is_file(), f"Missing required file: {MANIFEST_PATH}")
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        self.assertEqual(
            set(manifest),
            {"name", "version", "description", "author", "interface", "mcpServers"},
        )
        self.assertEqual(manifest["name"], "grokbuild-subagent")
        self.assertRegex(
            manifest["version"],
            r"^\d+\.\d+\.\d+(?:\+codex\.[A-Za-z0-9_.-]+)?$",
        )
        self.assertTrue(manifest["description"].strip())
        self.assertEqual(set(manifest["author"]), {"name"})
        self.assertEqual(manifest["author"]["name"], "Andrew Gordon")
        self.assertEqual(manifest["mcpServers"], "./.mcp.json")

        interface = manifest["interface"]
        self.assertEqual(
            set(interface),
            {
                "displayName",
                "shortDescription",
                "longDescription",
                "developerName",
                "category",
                "capabilities",
                "defaultPrompt",
            },
        )
        self.assertEqual(interface["displayName"], "GrokBuild Subagent")
        self.assertTrue(interface["shortDescription"].strip())
        self.assertTrue(interface["longDescription"].strip())
        self.assertEqual(interface["developerName"], "Andrew Gordon")
        self.assertEqual(interface["category"], "Productivity")
        self.assertEqual(interface["capabilities"], ["Review", "Write"])
        self.assertGreaterEqual(len(interface["defaultPrompt"]), 1)
        self.assertLessEqual(len(interface["defaultPrompt"]), 3)
        self.assertTrue(all(isinstance(prompt, str) and prompt.strip() for prompt in interface["defaultPrompt"]))

    def test_mcp_command_tools_approval_and_host_timeouts(self) -> None:
        self.assertTrue(MCP_PATH.is_file(), f"Missing required file: {MCP_PATH}")
        mcp = json.loads(MCP_PATH.read_text(encoding="utf-8"))
        self.assertEqual(set(mcp), {"mcpServers"})
        servers = mcp["mcpServers"]
        self.assertEqual(set(servers), {"grokbuild-subagent"})
        server = servers["grokbuild-subagent"]
        self.assertEqual(
            set(server),
            {
                "command",
                "args",
                "cwd",
                "enabled_tools",
                "default_tools_approval_mode",
                "tools",
                "startup_timeout_sec",
                "tool_timeout_sec",
            },
        )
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


if __name__ == "__main__":
    unittest.main()
