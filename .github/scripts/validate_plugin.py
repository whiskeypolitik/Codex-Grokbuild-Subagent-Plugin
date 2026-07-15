#!/usr/bin/env python3
from __future__ import annotations

import json
import re
import stat
import sys
from pathlib import Path

VERSION = re.compile(r"^0\.1\.0\+codex\.[0-9]{14}$")
REQUIRED = (
    ".codex-plugin/plugin.json",
    ".mcp.json",
    "bridge/server.py",
    "scripts/launch_server.sh",
)


def validate(root: Path) -> list[str]:
    failures = [
        f"missing required file {path}"
        for path in REQUIRED
        if not (root / path).is_file()
    ]
    if failures:
        return failures
    try:
        manifest = json.loads(
            (root / ".codex-plugin/plugin.json").read_text(encoding="utf-8")
        )
        mcp = json.loads((root / ".mcp.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return [f"invalid JSON: {exc}"]
    if not isinstance(manifest, dict) or manifest.get("name") != "grokbuild-subagent":
        failures.append("manifest name is not grokbuild-subagent")
    version = manifest.get("version") if isinstance(manifest, dict) else None
    if not isinstance(version, str) or VERSION.fullmatch(version) is None:
        failures.append("manifest version is not 0.1.0+codex. plus 14 digits")
    if not isinstance(manifest, dict) or manifest.get("mcpServers") != "./.mcp.json":
        failures.append("manifest mcpServers is not ./.mcp.json")
    try:
        server = mcp["mcpServers"]["grokbuild-subagent"]
    except (KeyError, TypeError):
        server = None
    if not isinstance(server, dict):
        failures.append("MCP server entry is missing")
    elif (
        server.get("command") != "./scripts/launch_server.sh"
        or server.get("args") != []
        or server.get("cwd") != "."
    ):
        failures.append("relative launcher contract is invalid")
    if stat.S_IMODE((root / "scripts/launch_server.sh").stat().st_mode) != 0o755:
        failures.append("launcher mode is not 100755")
    return failures


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: validate_plugin.py <plugin-root>", file=sys.stderr)
        return 2
    failures = validate(Path(sys.argv[1]).resolve())
    if failures:
        for failure in failures:
            print(f"plugin validation: FAIL: {failure}", file=sys.stderr)
        return 1
    print("plugin validation: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
