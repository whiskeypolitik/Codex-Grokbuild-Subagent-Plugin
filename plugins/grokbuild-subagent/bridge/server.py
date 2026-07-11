"""Dependency-free newline-delimited JSON-RPC MCP server."""

from __future__ import annotations

import copy
import json
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, TextIO

from .contracts import (
    BridgeFailure,
    Report,
    result_payload,
)
from .runner import CancellationToken, MCP_TOOL_TIMEOUT_SEC, execute


PROTOCOL_VERSION = "2025-06-18"
SERVER_NAME = "grokbuild-subagent"
SERVER_VERSION = "0.1.0"
ACTIVE_CALL_ERROR = -32000

_INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "root": {"type": "string"},
        "prompt": {"type": "string"},
    },
    "required": ["root", "prompt"],
    "additionalProperties": False,
}

_TOOL_DESCRIPTORS = (
    {
        "name": "grok_review",
        "description": "Inspect a repository with GrokBuild using its built-in read-only sandbox.",
        "inputSchema": _INPUT_SCHEMA,
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "grok_task",
        "description": "Implement a bounded task with GrokBuild in a selected clean linked worktree.",
        "inputSchema": _INPUT_SCHEMA,
        "annotations": {"readOnlyHint": False, "destructiveHint": True},
    },
)
_TOOL_NAMES = frozenset(tool["name"] for tool in _TOOL_DESCRIPTORS)


@dataclass
class _ActiveCall:
    request_id: Any
    token: CancellationToken
    thread: threading.Thread
    deadline: float


class _State:
    def __init__(self, writer: Any, execute_fn: Any) -> None:
        self.writer = writer
        self.execute_fn = execute_fn
        self.lock = threading.RLock()
        self.writer_lock = threading.Lock()
        self.active: _ActiveCall | None = None
        self.stop = False
        self.shutdown_requested = False

    def send(self, message: Mapping[str, Any]) -> None:
        encoded = json.dumps(message, ensure_ascii=True, separators=(",", ":"))
        with self.writer_lock:
            try:
                self.writer.write(encoded + "\n")
                flush = getattr(self.writer, "flush", None)
                if callable(flush):
                    flush()
            except (BrokenPipeError, OSError, ValueError):
                # A disconnected caller has no channel for a diagnostic.  The
                # active token is cancelled by the reader lifecycle below.
                pass


def _response(request_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def _jsonrpc_error(state: _State, request_id: Any, code: int, message: str) -> None:
    state.send(_error(request_id, code, message))


def _safe_payload(value: Any, *, cancelled: bool = False) -> dict[str, Any]:
    """Keep only the typed result fields and never echo child output."""

    if cancelled:
        artifacts = value.get("artifacts") if isinstance(value, Mapping) else None
        try:
            return result_payload("error", "GROK_CANCELLED", None, artifacts)
        except (BridgeFailure, TypeError, ValueError):
            return result_payload("error", "GROK_CANCELLED", None, None)
    if not isinstance(value, Mapping):
        return result_payload("error", "ARTIFACT_ERROR", None, None)
    outcome = value.get("outcome")
    if outcome == "ok":
        raw_report = value.get("report")
        if not isinstance(raw_report, Mapping):
            return result_payload("error", "ARTIFACT_ERROR", None, None)
        try:
            report = Report(
                status=raw_report["status"],
                files_changed=raw_report["files_changed"],
                tests_run=raw_report["tests_run"],
                result=raw_report["result"],
                concerns=raw_report["concerns"],
            )
            return result_payload("ok", None, report, value.get("artifacts"))
        except (KeyError, TypeError, BridgeFailure):
            return result_payload("error", "ARTIFACT_ERROR", None, None)
    if outcome == "error":
        try:
            return result_payload("error", value.get("code"), None, value.get("artifacts"))
        except (TypeError, ValueError, BridgeFailure):
            return result_payload("error", "ARTIFACT_ERROR", None, None)
    return result_payload("error", "ARTIFACT_ERROR", None, None)


def _call_result(payload: Mapping[str, Any]) -> dict[str, Any]:
    text = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": dict(payload),
        "isError": payload.get("outcome") == "error",
    }


def _finish_call(state: _State, active: _ActiveCall, raw_result: Any) -> None:
    with state.lock:
        cancelled = active.token.is_cancelled()
        payload = _safe_payload(raw_result, cancelled=cancelled)
        if state.active is active:
            state.active = None
    state.send(_response(active.request_id, _call_result(payload)))


def _run_call(state: _State, active: _ActiveCall, mode: str, arguments: Mapping[str, Any]) -> None:
    try:
        raw_result = state.execute_fn(mode, dict(arguments), active.token)
    except BridgeFailure as failure:
        raw_result = result_payload("error", failure.code, None, None)
    except Exception:
        # Exception text can contain paths, prompts, or secrets.  Keep the
        # public bridge response typed and deliberately uninformative.
        raw_result = result_payload("error", "ARTIFACT_ERROR", None, None)
    _finish_call(state, active, raw_result)


def _start_call(state: _State, request_id: Any, mode: str, arguments: Mapping[str, Any]) -> None:
    with state.lock:
        if state.active is not None:
            _jsonrpc_error(state, request_id, ACTIVE_CALL_ERROR, "one active call is already running")
            return
        token = CancellationToken()
        active = _ActiveCall(
            request_id=request_id,
            token=token,
            thread=None,  # type: ignore[arg-type]
            deadline=time.monotonic() + float(MCP_TOOL_TIMEOUT_SEC),
        )
        thread = threading.Thread(
            target=_run_call,
            args=(state, active, mode, arguments),
            name="grokbuild-call",
            daemon=True,
        )
        active.thread = thread
        state.active = active
        thread.start()


def _cancel_active(state: _State) -> _ActiveCall | None:
    with state.lock:
        active = state.active
        if active is not None:
            active.token.cancel()
        return active


def _wait_active(state: _State, *, cancel: bool, grace: float = 0.05) -> None:
    with state.lock:
        active = state.active
    if active is None:
        return
    if cancel:
        active.token.cancel()
    elif active.thread.is_alive():
        active.thread.join(timeout=max(0.0, grace))
        if not active.thread.is_alive():
            return
        active.token.cancel()
    deadline = active.deadline
    while active.thread.is_alive() and time.monotonic() < deadline:
        active.thread.join(timeout=min(0.05, max(0.0, deadline - time.monotonic())))


def _readline(reader: Any) -> tuple[bool, str]:
    try:
        raw = reader.readline()
    except (OSError, ValueError):
        return True, ""
    if raw == "" or raw == b"":
        return True, ""
    if isinstance(raw, bytes):
        try:
            return False, raw.decode("utf-8")
        except UnicodeDecodeError:
            # Keep the line non-empty so the caller emits the JSON-RPC parse
            # error instead of silently treating malformed bytes as a blank
            # notification.
            return False, "\ufffd"
    if not isinstance(raw, str):
        return False, ""
    return False, raw


def _params_object(message: Mapping[str, Any]) -> Mapping[str, Any] | None:
    params = message.get("params", {})
    return params if isinstance(params, Mapping) else None


def _handle_message(state: _State, message: Any) -> None:
    if not isinstance(message, Mapping) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        _jsonrpc_error(state, message.get("id") if isinstance(message, Mapping) else None, -32600, "Invalid Request")
        return
    method = message["method"]
    has_id = "id" in message
    request_id = message.get("id")

    if method == "notifications/initialized":
        return
    if method in {"notifications/cancelled", "$/cancelRequest"}:
        params = _params_object(message)
        if params is None:
            return
        target_id = params.get("requestId")
        with state.lock:
            active = state.active
            if active is not None and active.request_id == target_id:
                active.token.cancel()
        return
    if method == "exit":
        _cancel_active(state)
        _wait_active(state, cancel=True)
        state.stop = True
        return

    if method == "initialize":
        if not has_id:
            return
        if _params_object(message) is None:
            _jsonrpc_error(state, request_id, -32602, "Invalid params")
            return
        state.send(
            _response(
                request_id,
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                },
            )
        )
        return
    if method == "ping":
        if has_id:
            state.send(_response(request_id, {}))
        return
    if method == "tools/list":
        if not has_id:
            return
        if _params_object(message) is None:
            _jsonrpc_error(state, request_id, -32602, "Invalid params")
            return
        state.send(_response(request_id, {"tools": copy.deepcopy(list(_TOOL_DESCRIPTORS))}))
        return
    if method == "shutdown":
        if not has_id:
            return
        if _params_object(message) is None:
            _jsonrpc_error(state, request_id, -32602, "Invalid params")
            return
        _wait_active(state, cancel=False)
        state.shutdown_requested = True
        state.send(_response(request_id, None))
        return
    if method == "tools/call":
        if not has_id:
            return
        params = _params_object(message)
        if params is None:
            _jsonrpc_error(state, request_id, -32602, "Invalid params")
            return
        name = params.get("name")
        arguments = params.get("arguments")
        if (
            name not in _TOOL_NAMES
            or not isinstance(arguments, Mapping)
            or set(arguments) != {"root", "prompt"}
            or not isinstance(arguments.get("root"), str)
            or not isinstance(arguments.get("prompt"), str)
        ):
            _jsonrpc_error(state, request_id, -32602, "Invalid params")
            return
        _start_call(state, request_id, "review" if name == "grok_review" else "task", arguments)
        return
    if has_id:
        _jsonrpc_error(state, request_id, -32601, "Method not found")


def serve_stdio(reader: TextIO, writer: TextIO, execute_fn: Any = execute) -> None:
    """Serve newline-delimited JSON-RPC until ``exit`` or stdin EOF."""

    state = _State(writer, execute if execute_fn is None else execute_fn)
    while not state.stop:
        eof, line = _readline(reader)
        if eof:
            _cancel_active(state)
            _wait_active(state, cancel=True)
            state.stop = True
            break
        try:
            if not line.strip():
                continue
            message = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError, TypeError):
            _jsonrpc_error(state, None, -32700, "Parse error")
            continue
        _handle_message(state, message)

    _wait_active(state, cancel=True)


def main() -> None:
    import sys

    serve_stdio(sys.stdin, sys.stdout)


__all__ = ["serve_stdio", "main"]


if __name__ == "__main__":
    main()
