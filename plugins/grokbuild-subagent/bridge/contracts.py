"""Dependency-free contracts shared by the GrokBuild bridge and MCP server."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


MAX_ROOT_BYTES = 4096
MAX_PROMPT_BYTES = 65536
MAX_STDOUT_BYTES = 262144
MAX_STDERR_BYTES = 262144
MAX_REPORT_BYTES = 65536
MAX_REPORT_FIELD_CHARS = 8192

FAILURE_CODES = frozenset(
    {
        "INVALID_INPUT",
        "INVALID_ROOT",
        "INVALID_WORKTREE",
        "ARTIFACT_ERROR",
        "GROK_EXEC_ERROR",
        "GROK_TIMEOUT",
        "GROK_CANCELLED",
        "GROK_SANDBOX_ERROR",
        "GROK_EXIT_ERROR",
        "GROK_REPORT_ERROR",
    }
)

REPORT_STATUSES = frozenset({"DONE", "DONE_WITH_CONCERNS", "BLOCKED"})
REPORT_HEADERS = (
    "STATUS",
    "FILES_CHANGED",
    "TESTS_RUN",
    "RESULT",
    "CONCERNS",
)
_PRE_RUN_FAILURE_CODES = frozenset({"INVALID_INPUT", "INVALID_ROOT", "INVALID_WORKTREE"})

_MODE_INSTRUCTIONS = {
    "review": "Execution mode: review. Use the built-in read-only sandbox. Do not modify the repository.",
    "task": "Execution mode: task. Use the built-in workspace sandbox. Make only the requested changes in the selected linked worktree.",
}


class BridgeFailure(Exception):
    """A typed bridge failure that is safe to expose to the MCP caller."""

    code: str
    message: str
    detail: str

    def __init__(self, code: str, message: str = "") -> None:
        if not isinstance(code, str) or code not in FAILURE_CODES:
            raise ValueError(f"unknown bridge failure code: {code}")
        self.code = code
        self.message = message
        self.detail = message
        super().__init__(message or code)


@dataclass(frozen=True)
class ToolInput:
    root: str
    prompt: str

    def to_dict(self) -> dict[str, str]:
        return {"root": self.root, "prompt": self.prompt}


@dataclass(frozen=True)
class Report:
    status: str
    files_changed: str
    tests_run: str
    result: str
    concerns: str

    def to_dict(self) -> dict[str, str]:
        return {
            "status": self.status,
            "files_changed": self.files_changed,
            "tests_run": self.tests_run,
            "result": self.result,
            "concerns": self.concerns,
        }


def _input_failure(message: str) -> BridgeFailure:
    return BridgeFailure("INVALID_INPUT", message)


def _validate_text(value: Any, *, name: str, max_bytes: int) -> str:
    if not isinstance(value, str):
        raise _input_failure(f"{name} must be a string")
    if not value:
        raise _input_failure(f"{name} must not be empty")
    if "\x00" in value:
        raise _input_failure(f"{name} must not contain NUL")
    try:
        encoded = value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise _input_failure(f"{name} is not valid UTF-8") from exc
    if len(encoded) > max_bytes:
        raise _input_failure(f"{name} exceeds its byte bound")
    return value


def parse_tool_input(value: Any) -> ToolInput:
    """Validate the exact public tool input shape.

    Root canonicalization and repository/worktree checks deliberately happen in
    the runner, not in this contract layer.
    """

    if not isinstance(value, dict) or set(value) != {"root", "prompt"}:
        raise _input_failure("input must contain exactly root and prompt")
    root = _validate_text(value["root"], name="root", max_bytes=MAX_ROOT_BYTES)
    prompt = _validate_text(value["prompt"], name="prompt", max_bytes=MAX_PROMPT_BYTES)
    return ToolInput(root=root, prompt=prompt)


def _safe_artifacts(artifacts: Any) -> dict[str, str]:
    if not isinstance(artifacts, Mapping):
        raise _input_failure("artifacts must be a mapping of safe paths")
    safe: dict[str, str] = {}
    for key, value in artifacts.items():
        if not isinstance(key, str) or not key or "\x00" in key:
            raise _input_failure("artifact keys must be non-empty strings")
        if isinstance(value, os.PathLike):
            value = os.fspath(value)
        if (
            not isinstance(value, str)
            or not value.startswith("/")
            or "\x00" in value
            or "\n" in value
            or "\r" in value
        ):
            raise _input_failure("artifact values must be absolute safe paths")
        safe[key] = value
    return safe


def result_payload(
    outcome: str,
    code: str | None,
    report: Report | None,
    artifacts: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Build a JSON-safe result while enforcing success/failure invariants."""

    if outcome == "ok":
        if code is not None or not isinstance(report, Report) or artifacts is None:
            raise _input_failure("successful results require a report, null code, and artifacts")
        return {
            "outcome": "ok",
            "code": None,
            "report": _validated_report_dict(report),
            "artifacts": _safe_artifacts(artifacts),
        }

    if outcome == "error":
        if not isinstance(code, str) or code not in FAILURE_CODES or report is not None:
            raise _input_failure("failed results require one known code and no report")
        if code in _PRE_RUN_FAILURE_CODES and artifacts is not None:
            raise _input_failure("pre-run failures must not expose artifacts")
        safe_artifacts = None if artifacts is None else _safe_artifacts(artifacts)
        return {
            "outcome": "error",
            "code": code,
            "report": None,
            "artifacts": safe_artifacts,
        }

    raise _input_failure("outcome must be ok or error")


def build_prompt(mode: str, user_prompt: str) -> str:
    """Construct the deterministic child prompt for review or task mode."""

    if not isinstance(mode, str) or mode not in _MODE_INSTRUCTIONS:
        raise _input_failure("mode must be review or task")
    _validate_text(user_prompt, name="prompt", max_bytes=MAX_PROMPT_BYTES)

    report_block = "\n".join(
        (
            "STATUS: DONE | DONE_WITH_CONCERNS | BLOCKED",
            "FILES_CHANGED:",
            "TESTS_RUN:",
            "RESULT:",
            "CONCERNS:",
        )
    )
    return (
        f"{user_prompt}\n\n"
        f"{_MODE_INSTRUCTIONS[mode]}\n\n"
        "Return a terminal report with exactly these headers in this order:\n"
        f"{report_block}\n"
    )


def _report_failure(message: str) -> BridgeFailure:
    return BridgeFailure("GROK_REPORT_ERROR", message)


def _validated_report_dict(report: Report) -> dict[str, str]:
    values: dict[str, Any] = {
        "status": report.status,
        "files_changed": report.files_changed,
        "tests_run": report.tests_run,
        "result": report.result,
        "concerns": report.concerns,
    }
    if any(not isinstance(value, str) for value in values.values()):
        raise _input_failure("report fields must be strings")
    if values["status"] not in REPORT_STATUSES:
        raise _input_failure("report status is invalid")
    if any("\x00" in value for value in values.values()):
        raise _input_failure("report fields must not contain NUL")
    if any(len(value) > MAX_REPORT_FIELD_CHARS for value in values.values()):
        raise _input_failure("report field exceeds its character bound")
    return values


def _header_value(line: str, header: str) -> str | None:
    prefix = f"{header}:"
    if not line.startswith(prefix):
        return None
    raw_value = line[len(prefix) :]
    if len(raw_value) > MAX_REPORT_FIELD_CHARS:
        raise _report_failure("report field exceeds its character bound")
    return raw_value.strip()


def parse_report(raw: bytes) -> Report:
    """Parse one bounded five-header child report without exposing raw output."""

    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise _report_failure("report output must be bytes")
    raw_bytes = bytes(raw)
    if len(raw_bytes) > MAX_REPORT_BYTES:
        raise _report_failure("report exceeds its byte bound")
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _report_failure("report is not valid UTF-8") from exc
    if text.startswith("\ufeff"):
        text = text[1:]
    if "\x00" in text:
        raise _report_failure("report must not contain NUL")

    lines = text.splitlines()
    if not lines:
        raise _report_failure("report is empty")

    matches: list[tuple[int, list[str]]] = []
    for start, line in enumerate(lines):
        status = _header_value(line, "STATUS")
        if status is None:
            continue
        expected = ["FILES_CHANGED", "TESTS_RUN", "RESULT", "CONCERNS"]
        if status not in REPORT_STATUSES or start + 4 >= len(lines):
            continue
        values = [status]
        valid = True
        for offset, header in enumerate(expected, start=1):
            value = _header_value(lines[start + offset], header)
            if value is None:
                valid = False
                break
            values.append(value)
        if valid:
            matches.append((start, values))

    if len(matches) != 1:
        raise _report_failure("report must contain exactly one ordered five-header block")

    start, values = matches[0]
    end = start + len(REPORT_HEADERS)
    for index, line in enumerate(lines):
        if start <= index < end:
            continue
        if any(line.startswith(f"{header}:") for header in REPORT_HEADERS):
            raise _report_failure("report contains duplicate or header-like lines")

    if any(len(value) > MAX_REPORT_FIELD_CHARS for value in values):
        raise _report_failure("report field exceeds its character bound")

    return Report(
        status=values[0],
        files_changed=values[1],
        tests_run=values[2],
        result=values[3],
        concerns=values[4],
    )
