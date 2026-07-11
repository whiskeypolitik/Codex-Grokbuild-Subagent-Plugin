#!/opt/homebrew/bin/python3
"""Check the fields observable in ``codex mcp get --json``.

This checker intentionally validates transport metadata only.  Approval modes
are configured in the source ``.mcp.json`` and must be verified there and by
the live approval/event evidence, not inferred from transport output.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


EXPECTED_NAME = "grokbuild_subagent"
EXPECTED_COMMAND = "/opt/homebrew/bin/python3"
EXPECTED_ARGS = ["-m", "bridge.server"]
EXPECTED_CWD = "/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent"
EXPECTED_TOOLS = ["grok_review", "grok_task"]

_TOP_LEVEL_KEYS = {
    "name",
    "enabled",
    "disabled_reason",
    "transport",
    "enabled_tools",
    "disabled_tools",
    "startup_timeout_sec",
    "tool_timeout_sec",
}
_TRANSPORT_KEYS = {"type", "command", "args", "env", "env_vars", "cwd"}


class PolicyError(ValueError):
    """Raised for missing or contradictory observable metadata."""


def _expect(condition: bool, message: str) -> None:
    if not condition:
        raise PolicyError(message)


def validate_metadata(value: Any) -> None:
    """Validate one exact observable metadata object."""

    _expect(isinstance(value, dict), "metadata must be a JSON object")
    _expect(set(value) == _TOP_LEVEL_KEYS, "metadata keys do not match codex output")
    _expect(value["name"] == EXPECTED_NAME, "unexpected MCP server name")
    _expect(value["enabled"] is True, "MCP server must be enabled")
    _expect(value["disabled_reason"] is None, "disabled_reason must be null")

    transport = value["transport"]
    _expect(isinstance(transport, dict), "transport must be an object")
    _expect(set(transport) == _TRANSPORT_KEYS, "transport keys do not match codex output")
    _expect(transport["type"] == "stdio", "transport must be stdio")
    _expect(transport["command"] == EXPECTED_COMMAND, "unexpected bridge command")
    _expect(transport["args"] == EXPECTED_ARGS, "unexpected bridge arguments")
    _expect(transport["env"] is None, "transport env must be null")
    _expect(transport["env_vars"] == [], "transport env_vars must be empty")
    _expect(transport["cwd"] == EXPECTED_CWD, "unexpected bridge cwd")

    for key, expected in (("startup_timeout_sec", 30.0), ("tool_timeout_sec", 300.0)):
        value_number = value[key]
        _expect(
            isinstance(value_number, (int, float)) and not isinstance(value_number, bool),
            f"{key} must be numeric",
        )
        _expect(value_number == expected, f"{key} is not {expected:g} seconds")
    _expect(value["enabled_tools"] == EXPECTED_TOOLS, "enabled tool list is not exact")
    _expect("disabled_tools" in value, "codex output must expose disabled_tools")
    _expect(value["disabled_tools"] is None, "disabled_tools must be null")


def check_path(path: Path) -> None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise PolicyError(f"could not read JSON input: {exc}") from exc
    validate_metadata(value)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: check_plugin_policy.py <codex-mcp-get.json>", file=sys.stderr)
        return 2
    try:
        check_path(Path(args[0]))
    except PolicyError as exc:
        print(f"policy: FAIL: {exc}", file=sys.stderr)
        return 1
    print("policy: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
