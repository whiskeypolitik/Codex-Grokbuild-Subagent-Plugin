#!/opt/homebrew/bin/python3
"""Check observable MCP metadata and the ACP-only production policy."""

from __future__ import annotations

import json
import re
import sys
import tokenize
from pathlib import Path
from typing import Any


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_NAME = "grokbuild-subagent"
EXPECTED_COMMAND = "/opt/homebrew/bin/python3"
EXPECTED_ARGS = ["-m", "bridge.server"]
EXPECTED_CWD = str(PLUGIN_ROOT)
EXPECTED_TOOLS = ["grok_review", "grok_task"]

_TOP_LEVEL_KEYS = {
    "name", "enabled", "disabled_reason", "transport", "enabled_tools",
    "disabled_tools", "startup_timeout_sec", "tool_timeout_sec",
}
_TRANSPORT_KEYS = {"type", "command", "args", "env", "env_vars", "cwd"}
_FORBIDDEN = (
    "--prompt-file", "--output-format", "--sandbox", "--tools", "--disallowed-tools",
    "--deny", "--no-web", "--no-mcp", "--no-memory", "--no-subagents",
    "turn_cap", "--max-turn", "grok_report_error", "parse_report", "class report",
)


class PolicyError(ValueError):
    pass


def _expect(condition: bool, message: str) -> None:
    if not condition:
        raise PolicyError(message)


def validate_metadata(value: Any) -> None:
    _expect(isinstance(value, dict), "metadata must be a JSON object")
    _expect(set(value) == _TOP_LEVEL_KEYS, "metadata keys do not match codex output")
    _expect(value["name"] == EXPECTED_NAME, "unexpected MCP server name")
    _expect(value["enabled"] is True, "MCP server must be enabled")
    _expect(value["disabled_reason"] is None, "disabled_reason must be null")
    transport = value["transport"]
    _expect(isinstance(transport, dict) and set(transport) == _TRANSPORT_KEYS, "transport shape is invalid")
    _expect(transport["type"] == "stdio", "transport must be stdio")
    _expect(transport["command"] == EXPECTED_COMMAND, "unexpected bridge command")
    _expect(transport["args"] == EXPECTED_ARGS, "unexpected bridge arguments")
    _expect(transport["env"] is None and transport["env_vars"] == [], "transport environment is not empty")
    _expect(transport["cwd"] == EXPECTED_CWD, "unexpected bridge cwd")
    _expect(value["enabled_tools"] == EXPECTED_TOOLS, "enabled tool list is not exact")
    _expect(value["disabled_tools"] is None, "disabled_tools must be null")
    _expect(value["startup_timeout_sec"] == 30.0, "startup timeout is not 30 seconds")
    _expect(value["tool_timeout_sec"] == 300.0, "tool timeout is not 300 seconds")


def _token_text(path: Path) -> str:
    try:
        with path.open("rb") as handle:
            tokens = tokenize.tokenize(handle.readline)
            values = [token.string for token in tokens if token.type in {tokenize.NAME, tokenize.STRING, tokenize.OP}]
    except (OSError, tokenize.TokenError, UnicodeError) as exc:
        raise PolicyError(f"could not tokenize {path}: {exc}") from exc
    return " ".join(values).casefold()


def validate_source_policy() -> None:
    source = "\n".join(_token_text(path) for path in sorted((PLUGIN_ROOT / "bridge").glob("*.py")))
    for forbidden in _FORBIDDEN:
        _expect(forbidden.casefold() not in source, f"forbidden legacy/restrictive token: {forbidden}")
    runner_text = (PLUGIN_ROOT / "bridge" / "runner.py").read_text(encoding="utf-8")
    expected = r'ACP_COMMAND = \[str\(GROK_BIN\), "agent", "--no-leader", "--always-approve", "stdio"\]'
    _expect(re.search(expected, runner_text) is not None, "exact ACP command is missing")
    _expect("GROKBUILD_SUBAGENT_CHILD" in runner_text and "GROK_SANDBOX" in runner_text, "child environment overlay is missing")


def check_path(path: Path) -> None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise PolicyError(f"could not read JSON input: {exc}") from exc
    validate_metadata(value)
    validate_source_policy()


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
