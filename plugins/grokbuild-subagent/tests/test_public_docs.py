from __future__ import annotations

import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
ACTIVE = tuple(REPO_ROOT / name for name in ("README.md", "CONTRIBUTING.md", "SECURITY.md", "LICENSE"))
HISTORICAL = (
    REPO_ROOT / "docs/superpowers/specs/2026-07-10-grok-codex-plugin-repository-design.md",
    REPO_ROOT / "docs/superpowers/plans/2026-07-10-grokbuild-mcp-subagent-bridge.md",
)


class PublicDocsTests(unittest.TestCase):
    def test_public_files_and_markers(self) -> None:
        for path in ACTIVE + HISTORICAL:
            self.assertTrue(path.is_file(), path)
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8").lower()
        contributing = (REPO_ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8").lower()
        security = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8").lower()
        license_text = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
        for marker in (
            "unofficial",
            "openai",
            "xai",
            "codex",
            "grok",
            "macos",
            "grok_review",
            "grok_task",
            "grokbuild",
            "telemetry",
            "troubleshooting",
            "uninstall",
        ):
            self.assertIn(marker, readme)
        for marker in (
            "python 3.10",
            "unittest",
            "check_plugin_policy.py",
            "mcp_smoke.py",
            "security invariants",
            "private run",
            "pull request",
            "tinker",
        ):
            self.assertIn(marker, contributing)
        for marker in ("private security advisories", "main", "public disclosure", "trust boundary"):
            self.assertIn(marker, security)
        self.assertIn("MIT License", license_text)
        self.assertIn("Copyright (c) 2026 Andrew Gordon", license_text)
        for path in ACTIVE:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("/Users/", text)
            self.assertNotIn("/home/andrew", text)

    def test_historical_documents_are_retained_and_labeled(self) -> None:
        for path in HISTORICAL:
            self.assertIn("Historical / superseded", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
