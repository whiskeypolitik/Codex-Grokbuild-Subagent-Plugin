"""Small JSON-safe contracts for the ACP bridge."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal


MAX_ROOT_BYTES = 4_096
MAX_PROMPT_BYTES = 65_536
_REVIEW_INSTRUCTION = "Execution mode: review. Inspect only; do not modify the repository."
_TASK_INSTRUCTION = "Execution mode: task. Make only the requested changes in this clean linked worktree."
MAX_PROMPT_WRAPPER_BYTES = max(
    len(_REVIEW_INSTRUCTION.encode("utf-8")), len(_TASK_INSTRUCTION.encode("utf-8"))
) + 2
MAX_WRAPPED_PROMPT_BYTES = MAX_PROMPT_BYTES + MAX_PROMPT_WRAPPER_BYTES
MAX_FRAME_BYTES = 262_144
MAX_TRANSCRIPT_BYTES = 1_048_576
MAX_STDERR_BYTES = 262_144
MAX_FINAL_MESSAGE_CHARS = 8_192
MAX_EVENT_SUMMARIES = 1024
MAX_CHANGED_FILES = 1_024

FAILURE_CODES = frozenset(
    {
        "INVALID_INPUT",
        "INVALID_ROOT",
        "INVALID_WORKTREE",
        "ARTIFACT_ERROR",
        "GROK_EXEC_ERROR",
        "GROK_TIMEOUT",
        "GROK_CANCELLED",
        "GROK_EXIT_ERROR",
        "ACP_PROTOCOL_ERROR",
        "ACP_POLICY_ERROR",
        "ACP_SANDBOX_ERROR",
        "OUTPUT_OVERFLOW",
    }
)
_PRE_RUN_FAILURE_CODES = frozenset({"INVALID_INPUT", "INVALID_ROOT", "INVALID_WORKTREE"})
_CHANGED_FILE_KINDS = frozenset({"added", "modified", "deleted", "renamed", "untracked"})
_EVENT_KINDS = frozenset({"agent_message", "tool_call", "tool_update", "plan"})
_EVENT_STATUSES = frozenset({"pending", "in_progress", "completed", "failed", "unknown"})
_CREDENTIAL_MARKERS = (
    "authorization:",
    "bearer ",
    "api_key=",
    "apikey=",
    "token=",
    "secret=",
    "password=",
)

LiteralChangedKind = Literal["added", "modified", "deleted", "renamed", "untracked"]
LiteralEventKind = Literal["agent_message", "tool_call", "tool_update", "plan"]
LiteralEventStatus = Literal["pending", "in_progress", "completed", "failed", "unknown"]


class BridgeFailure(Exception):
    """Typed failure safe to expose to the MCP caller."""

    code: str
    message: str
    detail: str

    def __init__(self, code: str, message: str = "") -> None:
        if not isinstance(code, str) or code not in FAILURE_CODES:
            raise ValueError(f"unknown bridge failure code: {code}")
        self.code = code
        self.message = message or code
        self.detail = self.message
        super().__init__(self.message)


@dataclass(frozen=True)
class ToolInput:
    root: str
    prompt: str

    def to_dict(self) -> dict[str, str]:
        return {"root": self.root, "prompt": self.prompt}


@dataclass(frozen=True)
class ChangedFile:
    path: str
    kind: LiteralChangedKind

    def to_dict(self) -> dict[str, str]:
        return {"path": self.path, "kind": self.kind}


@dataclass(frozen=True)
class EventSummary:
    kind: LiteralEventKind
    status: LiteralEventStatus

    def to_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "status": self.status}


@dataclass(frozen=True)
class ACPTurn:
    stop_reason: str
    final_message: str | None
    event_summaries: tuple[EventSummary, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "stop_reason": self.stop_reason,
            "final_message": self.final_message,
            "event_summaries": [event.to_dict() for event in self.event_summaries],
        }


@dataclass(frozen=True)
class ACPCompletion:
    stop_reason: str
    final_message: str | None
    event_summaries: tuple[EventSummary, ...]
    changed_files: tuple[ChangedFile, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "stop_reason": self.stop_reason,
            "final_message": self.final_message,
            "event_summaries": [event.to_dict() for event in self.event_summaries],
            "changed_files": [changed.to_dict() for changed in self.changed_files],
        }


@dataclass(frozen=True)
class BridgeResult:
    outcome: Literal["ok", "error"]
    code: str | None
    result: ACPCompletion | None
    artifacts: Mapping[str, str] | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "code": self.code,
            "result": None if self.result is None else self.result.to_dict(),
            "artifacts": None if self.artifacts is None else dict(self.artifacts),
        }


def _input_failure(message: str) -> BridgeFailure:
    return BridgeFailure("INVALID_INPUT", message)


def _contains_control(value: str, *, allow_newlines: bool) -> bool:
    allowed = {9, 10, 13} if allow_newlines else set()
    return any(ord(char) < 32 and ord(char) not in allowed for char in value)


def _validate_text(value: Any, *, name: str, max_bytes: int, allow_newlines: bool = False) -> str:
    if not isinstance(value, str):
        raise _input_failure(f"{name} must be a string")
    if not value:
        raise _input_failure(f"{name} must not be empty")
    if "\x00" in value or _contains_control(value, allow_newlines=allow_newlines):
        raise _input_failure(f"{name} contains a control character")
    try:
        encoded = value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise _input_failure(f"{name} is not valid UTF-8") from exc
    if len(encoded) > max_bytes:
        raise _input_failure(f"{name} exceeds its byte bound")
    lowered = value.casefold()
    if any(marker in lowered for marker in _CREDENTIAL_MARKERS):
        raise _input_failure(f"{name} contains a credential marker")
    return value


def parse_tool_input(value: Any) -> ToolInput:
    if not isinstance(value, dict) or set(value) != {"root", "prompt"}:
        raise _input_failure("input must contain exactly root and prompt")
    root = _validate_text(value["root"], name="root", max_bytes=MAX_ROOT_BYTES)
    prompt = _validate_text(
        value["prompt"], name="prompt", max_bytes=MAX_PROMPT_BYTES, allow_newlines=True
    )
    return ToolInput(root=root, prompt=prompt)


def _safe_artifacts(artifacts: Any) -> dict[str, str]:
    if not isinstance(artifacts, Mapping):
        raise _input_failure("artifacts must be a mapping of safe paths")
    safe: dict[str, str] = {}
    for key, value in artifacts.items():
        if not isinstance(key, str) or not key or _contains_control(key, allow_newlines=False):
            raise _input_failure("artifact keys must be safe strings")
        if isinstance(value, os.PathLike):
            value = os.fspath(value)
        if not isinstance(value, str) or not value.startswith("/"):
            raise _input_failure("artifact values must be absolute safe paths")
        if _contains_control(value, allow_newlines=False) or "\x00" in value:
            raise _input_failure("artifact values must not contain controls")
        if any(part == ".." for part in value.split(os.sep)):
            raise _input_failure("artifact value escapes its root")
        try:
            path = os.path.normpath(value)
        except (TypeError, ValueError) as exc:
            raise _input_failure("artifact value is invalid") from exc
        if any(marker in value.casefold() for marker in _CREDENTIAL_MARKERS):
            raise _input_failure("artifact value contains a credential marker")
        safe[key] = value
    return safe


def _validate_event(event: Any) -> EventSummary:
    if not isinstance(event, EventSummary):
        raise _input_failure("event summaries must contain EventSummary values")
    if event.kind not in _EVENT_KINDS or event.status not in _EVENT_STATUSES:
        raise _input_failure("event summary value is invalid")
    return event


def _validate_changed(changed: Any) -> ChangedFile:
    if not isinstance(changed, ChangedFile):
        raise _input_failure("changed files must contain ChangedFile values")
    if not isinstance(changed.path, str) or not changed.path or _contains_control(changed.path, allow_newlines=False):
        raise _input_failure("changed file path is invalid")
    try:
        changed.path.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise _input_failure("changed file path is not valid UTF-8") from exc
    if changed.kind not in _CHANGED_FILE_KINDS:
        raise _input_failure("changed file kind is invalid")
    return changed


def _validate_completion(completion: Any) -> ACPCompletion:
    if not isinstance(completion, ACPCompletion):
        raise _input_failure("result must contain an ACPCompletion")
    if not isinstance(completion.stop_reason, str) or not completion.stop_reason:
        raise _input_failure("stop reason is invalid")
    try:
        completion.stop_reason.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise _input_failure("stop reason is not valid UTF-8") from exc
    if _contains_control(completion.stop_reason, allow_newlines=False):
        raise _input_failure("stop reason contains a control character")
    if completion.final_message is not None:
        _validate_text(
            completion.final_message,
            name="final message",
            max_bytes=MAX_FINAL_MESSAGE_CHARS * 4,
            allow_newlines=True,
        )
        if len(completion.final_message) > MAX_FINAL_MESSAGE_CHARS:
            raise _input_failure("final message exceeds its character bound")
    if not isinstance(completion.event_summaries, tuple) or len(completion.event_summaries) > MAX_EVENT_SUMMARIES:
        raise _input_failure("event summaries exceed their bound")
    for event in completion.event_summaries:
        _validate_event(event)
    if not isinstance(completion.changed_files, tuple) or len(completion.changed_files) > MAX_CHANGED_FILES:
        raise _input_failure("changed files exceed their bound")
    for changed in completion.changed_files:
        _validate_changed(changed)
    return completion


def result_payload(
    outcome: str,
    code: str | None,
    result: ACPCompletion | None,
    artifacts: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Build one safe JSON result and enforce success/failure invariants."""

    if outcome == "ok":
        if code is not None or result is None or artifacts is None:
            raise _input_failure("successful results require a result, null code, and artifacts")
        completion = _validate_completion(result)
        return {
            "outcome": "ok",
            "code": None,
            "result": completion.to_dict(),
            "artifacts": _safe_artifacts(artifacts),
        }
    if outcome == "error":
        if not isinstance(code, str) or code not in FAILURE_CODES or result is not None:
            raise _input_failure("failed results require one known code and no result")
        if code in _PRE_RUN_FAILURE_CODES and artifacts is not None:
            raise _input_failure("pre-run failures must not expose artifacts")
        return {
            "outcome": "error",
            "code": code,
            "result": None,
            "artifacts": None if artifacts is None else _safe_artifacts(artifacts),
        }
    raise _input_failure("outcome must be ok or error")


def build_prompt(mode: str, user_prompt: str) -> str:
    """Add only the mode boundary; ACP carries the user prompt itself."""

    if mode == "review":
        instruction = _REVIEW_INSTRUCTION
    elif mode == "task":
        instruction = _TASK_INSTRUCTION
    else:
        raise _input_failure("mode must be review or task")
    _validate_text(user_prompt, name="prompt", max_bytes=MAX_PROMPT_BYTES, allow_newlines=True)
    return f"{instruction}\n\n{user_prompt}"


__all__ = [
    "ACPTurn",
    "ACPCompletion",
    "BridgeFailure",
    "BridgeResult",
    "ChangedFile",
    "EventSummary",
    "FAILURE_CODES",
    "MAX_CHANGED_FILES",
    "MAX_EVENT_SUMMARIES",
    "MAX_FINAL_MESSAGE_CHARS",
    "MAX_FRAME_BYTES",
    "MAX_PROMPT_BYTES",
    "MAX_PROMPT_WRAPPER_BYTES",
    "MAX_WRAPPED_PROMPT_BYTES",
    "MAX_ROOT_BYTES",
    "MAX_STDERR_BYTES",
    "MAX_TRANSCRIPT_BYTES",
    "ToolInput",
    "build_prompt",
    "parse_tool_input",
    "result_payload",
]
