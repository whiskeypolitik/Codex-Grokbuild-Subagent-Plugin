"""Bounded ACP v1 stdio client used by the Gate 1 bridge.

The module deliberately owns no production-selection logic.  It provides a
small JSON-RPC client, a callback-only cancellation token, and deadline
bounded process-group cleanup for the isolated bridge tests.
"""

from __future__ import annotations

import errno
import json
import math
import os
import select
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, BinaryIO, Callable

from .contracts import ACPTurn, EventSummary, MAX_WRAPPED_PROMPT_BYTES


MAX_FRAME_BYTES = 262_144
MAX_TRANSCRIPT_BYTES = 1_048_576
MAX_STDERR_BYTES = 262_144
MAX_PROMPT_BYTES = 65_536
MAX_FINAL_MESSAGE_CHARS = 8_192
MAX_EVENT_SUMMARIES = 1024
PROTOCOL_GRACE_SECONDS = 5.0
TERM_GRACE_SECONDS = 5.0

_STATUS_VALUES = frozenset({"pending", "in_progress", "completed", "failed"})
_CORE_RESPONSE_IDS = frozenset({1, 2, 3})
_CORE_RESPONSE_ID_STRINGS = frozenset({"1", "2", "3"})
_TOOL_KIND_VALUES = frozenset(
    {"read", "edit", "delete", "move", "search", "execute", "think", "fetch", "switch_mode", "other"}
)
_STOP_REASON_VALUES = frozenset({"end_turn", "max_tokens", "max_turn_requests", "refusal", "cancelled"})
_PLAN_PRIORITY_VALUES = frozenset({"high", "medium", "low"})
_PLAN_STATUS_VALUES = frozenset({"pending", "in_progress", "completed"})
_PERMISSION_OPTION_KINDS = frozenset({"allow_once", "allow_always", "reject_once", "reject_always"})
_SESSION_UPDATE_VALUES = frozenset(
    {
        "user_message_chunk",
        "agent_message_chunk",
        "agent_thought_chunk",
        "tool_call",
        "tool_call_update",
        "plan",
        "available_commands_update",
        "current_mode_update",
        "config_option_update",
        "session_info_update",
        "usage_update",
    }
)
_ERROR_CODES = frozenset(
    {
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


def _reject_json_constant(value: str) -> Any:
    raise ValueError(f"non-standard JSON constant: {value}")


class ACPError(Exception):
    """Typed failure safe for the runner to map to public contracts."""

    def __init__(self, code: str, message: str = "") -> None:
        if code not in _ERROR_CODES:
            raise ValueError(f"unknown ACP error code: {code}")
        self.code = code
        self.message = message or code
        super().__init__(self.message)


class CancellationToken:
    """Callback-only token; it never owns process or signal operations."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._callbacks: list[Callable[[], Any]] = []

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def add_callback(self, callback: Callable[[], Any]) -> None:
        if not callable(callback):
            raise TypeError("cancellation callback must be callable")
        with self._lock:
            if not self._event.is_set():
                self._callbacks.append(callback)
                return
        try:
            callback()
        except Exception:
            pass

    register_callback = add_callback

    def cancel(self) -> None:
        with self._lock:
            if self._event.is_set():
                return
            self._event.set()
            callbacks = tuple(self._callbacks)
            self._callbacks.clear()
        for callback in callbacks:
            try:
                callback()
            except Exception:
                pass


class ACPTransport:
    def send(self, message: dict[str, object]) -> None:
        raise NotImplementedError

    def receive(self, deadline: float) -> dict[str, object]:
        raise NotImplementedError

    def close(self) -> None:
        return None


def _is_request_id(value: Any) -> bool:
    if value is None or isinstance(value, str):
        return True
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    return -(2**63) <= value <= 2**63 - 1


def _same_id(left: Any, right: Any) -> bool:
    return type(left) is type(right) and left == right


def _remaining(deadline: float) -> float:
    return max(0.0, float(deadline) - time.monotonic())


def _kill_group(group: int | None, signum: int) -> None:
    if group is None:
        return
    try:
        os.killpg(int(group), signum)
    except OSError as exc:
        if exc.errno not in (errno.ESRCH, errno.EPERM):
            return


def _group_alive(group: int | None) -> bool:
    if not group:
        return False
    try:
        os.killpg(int(group), 0)
    except OSError as exc:
        return exc.errno != errno.ESRCH
    return True


class SubprocessTransport(ACPTransport):
    """NDJSON transport with raw-fd bounded reads and concurrent stderr drain."""

    def __init__(
        self,
        process: subprocess.Popen[bytes],
        *,
        max_frame_bytes: int = MAX_FRAME_BYTES,
        max_transcript_bytes: int = MAX_TRANSCRIPT_BYTES,
        max_stderr_bytes: int = MAX_STDERR_BYTES,
    ) -> None:
        self.process = process
        self.max_frame_bytes = int(max_frame_bytes)
        self.max_transcript_bytes = int(max_transcript_bytes)
        self.max_stderr_bytes = int(max_stderr_bytes)
        self._write_lock = threading.Lock()
        self._record_lock = threading.Lock()
        self._stdout_buffer = bytearray()
        self._transcript = bytearray()
        self._stderr = bytearray()
        self._overflow = threading.Event()
        self._closed = threading.Event()
        self._cancel_event: threading.Event | None = None
        self._stderr_done = threading.Event()
        self._stderr_thread = threading.Thread(
            target=self._drain_stderr,
            name="acp-stderr-reader",
            daemon=True,
        )
        self._stderr_thread.start()

    @property
    def transcript(self) -> bytes:
        with self._record_lock:
            return bytes(self._transcript)

    @property
    def stderr(self) -> bytes:
        with self._record_lock:
            return bytes(self._stderr)

    @property
    def overflowed(self) -> bool:
        return self._overflow.is_set()

    def bind_cancel_event(self, event: threading.Event) -> None:
        self._cancel_event = event

    def _record(self, raw: bytes) -> None:
        with self._record_lock:
            if len(self._transcript) + len(raw) > self.max_transcript_bytes:
                self._overflow.set()
                raise ACPError("OUTPUT_OVERFLOW", "ACP transcript exceeds its byte bound")
            self._transcript.extend(raw)

    def send(self, message: dict[str, object]) -> None:
        if not isinstance(message, dict):
            raise ACPError("ACP_PROTOCOL_ERROR", "ACP outgoing frame must be an object")
        raw = (json.dumps(message, ensure_ascii=True, separators=(",", ":")) + "\n").encode("utf-8")
        if len(raw) - 1 > self.max_frame_bytes:
            raise ACPError("OUTPUT_OVERFLOW", "ACP outgoing frame exceeds its byte bound")
        with self._write_lock:
            if self._closed.is_set() or self.process.stdin is None:
                raise ACPError("GROK_EXIT_ERROR", "ACP stdin is closed")
            self._record(raw)
            try:
                self.process.stdin.write(raw)
                self.process.stdin.flush()
            except (BrokenPipeError, OSError, ValueError) as exc:
                raise ACPError("GROK_EXIT_ERROR", "ACP stdin write failed") from exc

    def _read_fd(self, stream: BinaryIO, size: int) -> bytes:
        try:
            return os.read(stream.fileno(), size)
        except (AttributeError, OSError, ValueError):
            try:
                return bytes(stream.read(size))
            except (OSError, ValueError) as exc:
                raise ACPError("ACP_PROTOCOL_ERROR", "ACP stream read failed") from exc

    def _readline(self, deadline: float) -> bytes:
        stream = self.process.stdout
        if stream is None:
            raise ACPError("ACP_PROTOCOL_ERROR", "ACP stdout is unavailable")
        try:
            fd = stream.fileno()
        except (AttributeError, OSError, ValueError):
            fd = None
        while True:
            if self._overflow.is_set():
                raise ACPError("OUTPUT_OVERFLOW", "ACP bounded stream overflowed")
            if self._cancel_event is not None and self._cancel_event.is_set():
                raise ACPError("GROK_CANCELLED", "ACP call cancelled")
            newline = self._stdout_buffer.find(b"\n")
            if newline >= 0:
                if newline > self.max_frame_bytes:
                    raise ACPError("OUTPUT_OVERFLOW", "ACP frame exceeds its byte bound")
                raw = bytes(self._stdout_buffer[: newline + 1])
                del self._stdout_buffer[: newline + 1]
                return raw
            if len(self._stdout_buffer) > self.max_frame_bytes:
                raise ACPError("OUTPUT_OVERFLOW", "ACP frame exceeds its byte bound")
            left = _remaining(deadline)
            if left <= 0:
                raise ACPError("GROK_TIMEOUT", "ACP frame deadline expired")
            if fd is not None:
                try:
                    ready, _, _ = select.select([fd], [], [], min(left, 0.05))
                except (OSError, ValueError) as exc:
                    raise ACPError("ACP_PROTOCOL_ERROR", "ACP stdout became unreadable") from exc
                if not ready:
                    continue
            chunk = self._read_fd(stream, 65_536)
            if not chunk:
                if self._stdout_buffer:
                    raise ACPError("ACP_PROTOCOL_ERROR", "ACP frame ended without LF")
                raise ACPError("ACP_PROTOCOL_ERROR", "ACP peer disconnected")
            newline = chunk.find(b"\n")
            if newline >= 0:
                if len(self._stdout_buffer) + newline > self.max_frame_bytes:
                    raise ACPError("OUTPUT_OVERFLOW", "ACP frame exceeds its byte bound")
                self._stdout_buffer.extend(chunk[: newline + 1])
                self._stdout_buffer.extend(chunk[newline + 1 :])
            else:
                self._stdout_buffer.extend(chunk)
                if len(self._stdout_buffer) > self.max_frame_bytes:
                    raise ACPError("OUTPUT_OVERFLOW", "ACP frame exceeds its byte bound")

    def receive(self, deadline: float) -> dict[str, object]:
        raw = self._readline(deadline)
        self._record(raw)
        try:
            value = json.loads(raw[:-1].decode("utf-8"), parse_constant=_reject_json_constant)
        except (UnicodeDecodeError, ValueError) as exc:
            raise ACPError("ACP_PROTOCOL_ERROR", "ACP frame is not valid JSON") from exc
        if not isinstance(value, dict):
            raise ACPError("ACP_PROTOCOL_ERROR", "ACP frame must be an object")
        return value

    def _drain_stderr(self) -> None:
        stream = self.process.stderr
        try:
            if stream is None:
                return
            try:
                fd = stream.fileno()
            except (AttributeError, OSError, ValueError):
                fd = None
            while not self._closed.is_set():
                if fd is not None:
                    try:
                        ready, _, _ = select.select([fd], [], [], 0.05)
                    except (OSError, ValueError):
                        break
                    if not ready:
                        if self.process.poll() is not None:
                            # A final read below drains any bytes already queued.
                            pass
                        else:
                            continue
                try:
                    chunk = os.read(fd, 65_536) if fd is not None else bytes(stream.read(65_536))
                except (OSError, ValueError):
                    break
                if not chunk:
                    break
                with self._record_lock:
                    if len(self._stderr) + len(chunk) > self.max_stderr_bytes:
                        self._stderr.extend(chunk[: self.max_stderr_bytes + 1 - len(self._stderr)])
                        self._overflow.set()
                        break
                    self._stderr.extend(chunk)
        finally:
            self._stderr_done.set()

    def close(self) -> None:
        if self._closed.is_set():
            return
        self._closed.set()
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            try:
                if stream is not None:
                    stream.close()
            except (OSError, ValueError):
                pass

    def join(self, timeout: float) -> None:
        self._stderr_thread.join(timeout=max(0.0, timeout))


class ACPClient:
    """One initialize/session/new/session/prompt exchange."""

    def __init__(
        self,
        *,
        transport: ACPTransport,
        process: subprocess.Popen[bytes] | None = None,
        root: str = "/fixture/repo",
        deadline: float | None = None,
        host_deadline: float | None = None,
        cancellation: Any | None = None,
        stderr_path: Path | str | None = None,
        sandbox_lifecycle: Any | None = None,
    ) -> None:
        self.transport = transport
        self.process = process or getattr(transport, "process", None)
        self.root = str(root)
        self.deadline = float(
            host_deadline if host_deadline is not None else (deadline if deadline is not None else time.monotonic() + 300.0)
        )
        self.prompt_deadline = float(deadline if deadline is not None else self.deadline)
        self._cancel_event = threading.Event()
        self._cancel_lock = threading.Lock()
        self._cancel_sent = False
        self._terminal_winner: str | None = None
        self._prompt_send_active = False
        self._prompt_in_flight = False
        self._session_id: str | None = None
        self._reverse_ids: set[Any] = set()
        self._extension_response_ids: set[str] = set()
        self._policy_error = False
        self._policy_deadline: float | None = None
        self._events: list[EventSummary] = []
        self._message_parts: list[str] = []
        self._message_chars = 0
        self._running = False
        self._running_lock = threading.Lock()
        self._stderr_path = Path(stderr_path) if stderr_path is not None else None
        self._sandbox_lifecycle = sandbox_lifecycle
        self._process_group: int | None = None
        if self.process is not None:
            try:
                self._process_group = os.getpgid(int(self.process.pid))
            except (OSError, TypeError, ValueError):
                self._process_group = getattr(self.process, "pid", None)
        bind = getattr(self.transport, "bind_cancel_event", None)
        if callable(bind):
            bind(self._cancel_event)
        if cancellation is not None:
            callback = getattr(cancellation, "add_callback", None) or getattr(cancellation, "register_callback", None)
            if callable(callback):
                callback(self.cancel)
            already = getattr(cancellation, "cancelled", False)
            if callable(already):
                already = already()
            if already or bool(getattr(cancellation, "is_cancelled", lambda: False)()):
                self._cancel_event.set()

    def cancel(self) -> None:
        self._cancel_event.set()
        # Cancellation callbacks must never block a transport send. If the
        # prompt send owns lifecycle state, it will observe this event after
        # its legitimate write and perform the one protocol cancel itself.
        if not self._cancel_lock.acquire(blocking=False):
            return
        try:
            if self._terminal_winner == "success" or self._prompt_send_active:
                return
            if self._terminal_winner is None:
                self._terminal_winner = "cancel"
        finally:
            self._cancel_lock.release()
        self._request_cancel()

    def _send(self, message: dict[str, object]) -> None:
        if message.get("jsonrpc") != "2.0":
            raise ACPError("ACP_PROTOCOL_ERROR", "ACP outgoing frame missing JSON-RPC version")
        self.transport.send(message)

    def _request_cancel(self) -> None:
        with self._cancel_lock:
            if self._terminal_winner == "success" or self._cancel_sent or self._session_id is None:
                return
            self._cancel_sent = True
            session_id = self._session_id
        try:
            self._send({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": session_id}})
        except ACPError:
            return

    def _claim_terminal(self, winner: str) -> bool:
        with self._cancel_lock:
            if self._terminal_winner is None:
                self._terminal_winner = winner
                return True
            return self._terminal_winner == winner

    def _sandbox_checkpoint(self, stage: str) -> None:
        if self._sandbox_lifecycle is None:
            return
        method = getattr(self._sandbox_lifecycle, stage, None)
        if not callable(method):
            raise ACPError("ACP_SANDBOX_ERROR", "sandbox lifecycle checkpoint is unavailable")
        try:
            method()
        except ACPError:
            raise
        except Exception as exc:
            code = getattr(exc, "code", "ACP_SANDBOX_ERROR")
            if code not in _ERROR_CODES:
                code = "ACP_SANDBOX_ERROR"
            raise ACPError(code, "sandbox lifecycle checkpoint failed") from exc

    def _raise_if_cancelled(self) -> None:
        if self._cancel_event.is_set():
            raise ACPError("GROK_CANCELLED", "ACP call cancelled")
        with self._cancel_lock:
            if self._terminal_winner == "cancel":
                raise ACPError("GROK_CANCELLED", "ACP call cancelled")

    @staticmethod
    def _validate_frame(frame: Any) -> dict[str, object]:
        if not isinstance(frame, dict) or frame.get("jsonrpc") != "2.0":
            raise ACPError("ACP_PROTOCOL_ERROR", "ACP frame is not JSON-RPC 2.0")
        if "id" in frame and not _is_request_id(frame["id"]):
            raise ACPError("ACP_PROTOCOL_ERROR", "ACP request ID is invalid")
        return frame

    @staticmethod
    def _is_reserved_core_response_id(value: Any) -> bool:
        return (type(value) is int and value in _CORE_RESPONSE_IDS) or (
            type(value) is str and value in _CORE_RESPONSE_ID_STRINGS
        )

    def _validate_extension_response(self, frame: dict[str, object]) -> None:
        response_id = frame.get("id")
        if type(response_id) is not str or self._is_reserved_core_response_id(response_id):
            raise ACPError("ACP_PROTOCOL_ERROR", "ACP extension response ID is reserved or invalid")
        if response_id in self._extension_response_ids:
            raise ACPError("ACP_PROTOCOL_ERROR", "ACP extension response ID was reused")
        if "error" in frame or "result" not in frame or not isinstance(frame.get("result"), dict):
            raise ACPError("ACP_PROTOCOL_ERROR", "ACP extension response result is invalid")
        self._extension_response_ids.add(response_id)

    def _receive_until_response(self, expected_id: Any) -> dict[str, object]:
        while True:
            deadline = self._policy_deadline if self._policy_deadline is not None else self.prompt_deadline
            frame = self._validate_frame(self.transport.receive(deadline))
            if "method" in frame:
                self._handle_message(frame)
                continue
            if "id" in frame and isinstance(frame.get("id"), str) and not self._is_reserved_core_response_id(frame["id"]):
                self._validate_extension_response(frame)
                continue
            if "id" not in frame or not _same_id(frame["id"], expected_id):
                raise ACPError("ACP_PROTOCOL_ERROR", "ACP response ID does not echo request ID")
            if "error" in frame or not isinstance(frame.get("result"), dict):
                raise ACPError("ACP_PROTOCOL_ERROR", "ACP response result is invalid")
            return frame

    def _handle_message(self, frame: dict[str, object]) -> None:
        method = frame.get("method")
        if not isinstance(method, str):
            raise ACPError("ACP_PROTOCOL_ERROR", "ACP method is invalid")
        if "id" in frame:
            request_id = frame["id"]
            if request_id in self._reverse_ids:
                raise ACPError("ACP_PROTOCOL_ERROR", "duplicate reverse request ID")
            self._reverse_ids.add(request_id)
            if method == "session/request_permission":
                params = frame.get("params")
                self._validate_permission_request(params)
                self._request_cancel()
                self._send({
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {"outcome": {"outcome": "cancelled"}},
                })
                self._policy_error = True
                self._policy_deadline = min(
                    self.prompt_deadline,
                    time.monotonic() + PROTOCOL_GRACE_SECONDS,
                )
                return
            self._send({
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32601, "message": "Unsupported ACP request"},
            })
            raise ACPError("ACP_PROTOCOL_ERROR", "unknown ACP reverse request")
        if method == "session/update":
            self._project_update(frame.get("params"))
        # Unknown extension notifications are bounded privately and ignored.

    def _project_update(self, params: Any) -> None:
        if not isinstance(params, dict) or params.get("sessionId") != self._session_id:
            raise ACPError("ACP_PROTOCOL_ERROR", "session/update session is invalid")
        self._validate_meta(params)
        update = params.get("update")
        if not isinstance(update, dict) or not isinstance(update.get("sessionUpdate"), str):
            raise ACPError("ACP_PROTOCOL_ERROR", "session/update payload is invalid")
        discriminator = update["sessionUpdate"]
        if discriminator not in _SESSION_UPDATE_VALUES:
            raise ACPError("ACP_PROTOCOL_ERROR", "session/update discriminator is invalid")
        if discriminator in {"user_message_chunk", "agent_thought_chunk"}:
            self._validate_content_chunk(update)
            if discriminator == "agent_thought_chunk":
                return
            return
        if discriminator == "agent_message_chunk":
            self._validate_content_chunk(update)
            self._add_event("agent_message", "unknown")
            for text in self._text_values(update.get("content")):
                self._message_chars += len(text)
                if self._message_chars > MAX_FINAL_MESSAGE_CHARS:
                    raise ACPError("OUTPUT_OVERFLOW", "final message exceeds its character bound")
                self._message_parts.append(text)
        elif discriminator == "plan":
            self._validate_plan_entries(update.get("entries"))
            self._validate_meta(update)
            self._add_event("plan", "unknown")
        elif discriminator in {"tool_call", "tool_call_update"}:
            self._validate_tool_call(update, require_title=discriminator == "tool_call", update=discriminator == "tool_call_update")
            status: Any = update.get("status")
            if status is None:
                status = "unknown"
            elif not isinstance(status, str) or status not in _STATUS_VALUES:
                raise ACPError("ACP_PROTOCOL_ERROR", "tool status is invalid")
            self._add_event("tool_call" if discriminator == "tool_call" else "tool_update", status)
        elif discriminator == "available_commands_update":
            self._validate_available_commands(update.get("availableCommands"))
            self._validate_meta(update)
        elif discriminator == "current_mode_update":
            if not isinstance(update.get("currentModeId"), str):
                raise ACPError("ACP_PROTOCOL_ERROR", "current mode ID is invalid")
            self._validate_meta(update)
        elif discriminator == "config_option_update":
            self._validate_config_options(update.get("configOptions"))
            self._validate_meta(update)
        elif discriminator == "session_info_update":
            self._validate_optional_string(update, "title")
            self._validate_optional_string(update, "updatedAt")
            self._validate_meta(update)
        elif discriminator == "usage_update":
            used = update.get("used")
            size = update.get("size")
            if not self._is_uint64(used) or not self._is_uint64(size):
                raise ACPError("ACP_PROTOCOL_ERROR", "usage counters are invalid")
            if "cost" in update:
                cost = update["cost"]
                if cost is not None:
                    if (
                        not isinstance(cost, dict)
                        or not self._is_number(cost.get("amount"))
                        or not isinstance(cost.get("currency"), str)
                    ):
                        raise ACPError("ACP_PROTOCOL_ERROR", "usage cost is invalid")
                    self._validate_meta(cost)
            self._validate_meta(update)
        else:
            raise ACPError("ACP_PROTOCOL_ERROR", "session/update discriminator is invalid")

    @staticmethod
    def _validate_meta(value: Any) -> None:
        if "_meta" in value and value["_meta"] is not None and not isinstance(value["_meta"], dict):
            raise ACPError("ACP_PROTOCOL_ERROR", "ACP metadata is invalid")

    @staticmethod
    def _validate_optional_string(value: dict[str, object], key: str) -> None:
        if key in value and value[key] is not None and not isinstance(value[key], str):
            raise ACPError("ACP_PROTOCOL_ERROR", f"{key} is invalid")

    @staticmethod
    def _is_uint64(value: Any) -> bool:
        return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 2**64 - 1

    @staticmethod
    def _is_uint32(value: Any) -> bool:
        return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 2**32 - 1

    @staticmethod
    def _is_int64(value: Any) -> bool:
        return isinstance(value, int) and not isinstance(value, bool) and -(2**63) <= value <= 2**63 - 1

    @staticmethod
    def _is_number(value: Any) -> bool:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    @classmethod
    def _validate_content_chunk(cls, update: dict[str, object]) -> None:
        if "content" not in update:
            raise ACPError("ACP_PROTOCOL_ERROR", "content chunk is missing content")
        cls._validate_content_block(update["content"])
        message_id = update.get("messageId")
        if message_id is not None and not isinstance(message_id, str):
            raise ACPError("ACP_PROTOCOL_ERROR", "content chunk message ID is invalid")
        cls._validate_meta(update)

    @classmethod
    def _validate_available_commands(cls, commands: Any) -> None:
        if not isinstance(commands, list):
            raise ACPError("ACP_PROTOCOL_ERROR", "available commands are invalid")
        for command in commands:
            if not isinstance(command, dict) or not isinstance(command.get("name"), str) or not isinstance(
                command.get("description"), str
            ):
                raise ACPError("ACP_PROTOCOL_ERROR", "available command is invalid")
            if "input" in command:
                command_input = command["input"]
                if command_input is not None:
                    if not isinstance(command_input, dict) or not isinstance(command_input.get("hint"), str):
                        raise ACPError("ACP_PROTOCOL_ERROR", "available command input is invalid")
                    cls._validate_meta(command_input)
            cls._validate_meta(command)

    @classmethod
    def _validate_config_options(cls, options: Any) -> None:
        if not isinstance(options, list):
            raise ACPError("ACP_PROTOCOL_ERROR", "configuration options are invalid")
        for option in options:
            if not isinstance(option, dict) or not isinstance(option.get("id"), str) or not isinstance(
                option.get("name"), str
            ):
                raise ACPError("ACP_PROTOCOL_ERROR", "configuration option is invalid")
            option_type = option.get("type")
            if not isinstance(option_type, str) or option_type not in {"select", "boolean"}:
                raise ACPError("ACP_PROTOCOL_ERROR", "configuration option type is invalid")
            if option_type == "select":
                if not isinstance(option.get("currentValue"), str) or not isinstance(option.get("options"), list):
                    raise ACPError("ACP_PROTOCOL_ERROR", "select configuration option is invalid")
                cls._validate_select_options(option["options"])
            elif not isinstance(option.get("currentValue"), bool):
                raise ACPError("ACP_PROTOCOL_ERROR", "boolean configuration option is invalid")
            cls._validate_optional_string(option, "description")
            category = option.get("category")
            if category is not None and not isinstance(category, str):
                raise ACPError("ACP_PROTOCOL_ERROR", "configuration option category is invalid")
            cls._validate_meta(option)

    @classmethod
    def _validate_select_options(cls, options: Any) -> None:
        if not isinstance(options, list):
            raise ACPError("ACP_PROTOCOL_ERROR", "select options are invalid")
        if not options:
            return
        flat_valid = True
        grouped_valid = True
        for option in options:
            try:
                cls._validate_select_option(option)
            except ACPError:
                flat_valid = False
            try:
                cls._validate_select_group(option)
            except ACPError:
                grouped_valid = False
        if not flat_valid and not grouped_valid:
            raise ACPError("ACP_PROTOCOL_ERROR", "select options are invalid")

    @staticmethod
    def _validate_select_option(option: Any) -> None:
        if not isinstance(option, dict) or not isinstance(option.get("value"), str) or not isinstance(
            option.get("name"), str
        ):
            raise ACPError("ACP_PROTOCOL_ERROR", "select option is invalid")
        ACPClient._validate_optional_string(option, "description")
        ACPClient._validate_meta(option)

    @classmethod
    def _validate_select_group(cls, group: Any) -> None:
        if not isinstance(group, dict) or not isinstance(group.get("group"), str) or not isinstance(
            group.get("name"), str
        ) or not isinstance(group.get("options"), list):
            raise ACPError("ACP_PROTOCOL_ERROR", "select option group is invalid")
        for option in group["options"]:
            cls._validate_select_option(option)
        cls._validate_meta(group)

    @classmethod
    def _validate_tool_call(cls, tool_call: Any, *, require_title: bool = False, update: bool = False) -> None:
        if not isinstance(tool_call, dict) or not isinstance(tool_call.get("toolCallId"), str):
            raise ACPError("ACP_PROTOCOL_ERROR", "tool call ID is invalid")
        if require_title and not isinstance(tool_call.get("title"), str):
            raise ACPError("ACP_PROTOCOL_ERROR", "tool call title is invalid")
        if "title" in tool_call and (tool_call["title"] is not None or not update) and not isinstance(
            tool_call["title"], str
        ):
            raise ACPError("ACP_PROTOCOL_ERROR", "tool call title is invalid")
        kind = tool_call.get("kind")
        if (
            "kind" in tool_call
            and (kind is not None or not update)
            and (not isinstance(kind, str) or kind not in _TOOL_KIND_VALUES)
        ):
            raise ACPError("ACP_PROTOCOL_ERROR", "tool call kind is invalid")
        status = tool_call.get("status")
        if status is not None and (not isinstance(status, str) or status not in _STATUS_VALUES):
            raise ACPError("ACP_PROTOCOL_ERROR", "tool call status is invalid")
        if "content" in tool_call:
            content = tool_call["content"]
            if content is None and not update:
                raise ACPError("ACP_PROTOCOL_ERROR", "tool call content is invalid")
            if content is not None:
                cls._validate_tool_call_content(content)
        if "locations" in tool_call:
            locations = tool_call["locations"]
            if locations is None and not update:
                raise ACPError("ACP_PROTOCOL_ERROR", "tool call locations are invalid")
            if locations is not None:
                cls._validate_tool_call_locations(locations)
        cls._validate_meta(tool_call)

    @classmethod
    def _validate_tool_call_content(cls, content: Any) -> None:
        if not isinstance(content, list):
            raise ACPError("ACP_PROTOCOL_ERROR", "tool call content is invalid")
        for item in content:
            if not isinstance(item, dict):
                raise ACPError("ACP_PROTOCOL_ERROR", "tool call content item is invalid")
            item_type = item.get("type")
            if not isinstance(item_type, str) or item_type not in {"content", "diff", "terminal"}:
                raise ACPError("ACP_PROTOCOL_ERROR", "tool call content item is invalid")
            if item_type == "content":
                if "content" not in item:
                    raise ACPError("ACP_PROTOCOL_ERROR", "tool call content item is invalid")
                cls._validate_content_block(item["content"])
            elif item_type == "diff":
                if not isinstance(item.get("path"), str) or not isinstance(item.get("newText"), str):
                    raise ACPError("ACP_PROTOCOL_ERROR", "tool call diff is invalid")
                cls._validate_optional_string(item, "oldText")
            elif not isinstance(item.get("terminalId"), str):
                raise ACPError("ACP_PROTOCOL_ERROR", "tool call terminal is invalid")
            cls._validate_meta(item)

    @classmethod
    def _validate_tool_call_locations(cls, locations: Any) -> None:
        if not isinstance(locations, list):
            raise ACPError("ACP_PROTOCOL_ERROR", "tool call locations are invalid")
        for location in locations:
            if not isinstance(location, dict) or not isinstance(location.get("path"), str):
                raise ACPError("ACP_PROTOCOL_ERROR", "tool call location is invalid")
            if "line" in location and location["line"] is not None and not cls._is_uint32(location["line"]):
                raise ACPError("ACP_PROTOCOL_ERROR", "tool call location line is invalid")
            cls._validate_meta(location)

    def _validate_permission_request(self, params: Any) -> None:
        if (
            not isinstance(params, dict)
            or not isinstance(self._session_id, str)
            or not self._session_id
            or params.get("sessionId") != self._session_id
            or not self._prompt_in_flight
        ):
            raise ACPError("ACP_PROTOCOL_ERROR", "permission request session is invalid")
        tool_call = params.get("toolCall")
        self._validate_tool_call(tool_call, update=True)
        options = params.get("options")
        if not isinstance(options, list):
            raise ACPError("ACP_PROTOCOL_ERROR", "permission request options are invalid")
        for option in options:
            if (
                not isinstance(option, dict)
                or not isinstance(option.get("optionId"), str)
                or not isinstance(option.get("name"), str)
                or not isinstance(option.get("kind"), str)
                or option.get("kind") not in _PERMISSION_OPTION_KINDS
            ):
                raise ACPError("ACP_PROTOCOL_ERROR", "permission request option is invalid")
            self._validate_meta(option)
        self._validate_meta(params)

    @classmethod
    def _validate_content_block(cls, content: Any) -> None:
        if not isinstance(content, dict):
            raise ACPError("ACP_PROTOCOL_ERROR", "message content is invalid")
        block_type = content.get("type")
        if block_type == "text":
            if not isinstance(content.get("text"), str):
                raise ACPError("ACP_PROTOCOL_ERROR", "text content is invalid")
            cls._validate_annotations(content)
        elif isinstance(block_type, str) and block_type in {"image", "audio"}:
            if not isinstance(content.get("data"), str) or not isinstance(content.get("mimeType"), str):
                raise ACPError("ACP_PROTOCOL_ERROR", "media content is invalid")
            if block_type == "image":
                cls._validate_optional_string(content, "uri")
            cls._validate_annotations(content)
        elif block_type == "resource_link":
            if not isinstance(content.get("name"), str) or not isinstance(content.get("uri"), str):
                raise ACPError("ACP_PROTOCOL_ERROR", "resource link content is invalid")
            cls._validate_optional_string(content, "description")
            cls._validate_optional_string(content, "mimeType")
            cls._validate_optional_string(content, "title")
            if "size" in content and content["size"] is not None and not cls._is_int64(content["size"]):
                raise ACPError("ACP_PROTOCOL_ERROR", "resource link size is invalid")
            cls._validate_annotations(content)
        elif block_type == "resource":
            resource = content.get("resource")
            if not isinstance(resource, dict):
                raise ACPError("ACP_PROTOCOL_ERROR", "embedded resource content is invalid")
            cls._validate_embedded_resource(resource)
            cls._validate_annotations(content)
        else:
            raise ACPError("ACP_PROTOCOL_ERROR", "message content block type is invalid")
        cls._validate_meta(content)

    @classmethod
    def _validate_embedded_resource(cls, resource: dict[str, object]) -> None:
        if not isinstance(resource.get("uri"), str):
            raise ACPError("ACP_PROTOCOL_ERROR", "embedded resource URI is invalid")
        has_text = "text" in resource
        has_blob = "blob" in resource
        if has_text == has_blob:
            raise ACPError("ACP_PROTOCOL_ERROR", "embedded resource payload is invalid")
        if has_text and not isinstance(resource["text"], str):
            raise ACPError("ACP_PROTOCOL_ERROR", "embedded resource text is invalid")
        if has_blob and not isinstance(resource["blob"], str):
            raise ACPError("ACP_PROTOCOL_ERROR", "embedded resource blob is invalid")
        cls._validate_optional_string(resource, "mimeType")
        cls._validate_meta(resource)

    @classmethod
    def _validate_annotations(cls, value: dict[str, object]) -> None:
        annotations = value.get("annotations")
        if annotations is not None:
            if not isinstance(annotations, dict):
                raise ACPError("ACP_PROTOCOL_ERROR", "content annotations are invalid")
            audience = annotations.get("audience")
            if audience is not None:
                if not isinstance(audience, list) or any(
                    not isinstance(role, str) or role not in {"assistant", "user"} for role in audience
                ):
                    raise ACPError("ACP_PROTOCOL_ERROR", "content annotation audience is invalid")
            cls._validate_optional_string(annotations, "lastModified")
            priority = annotations.get("priority")
            if priority is not None and not cls._is_number(priority):
                raise ACPError("ACP_PROTOCOL_ERROR", "content annotation priority is invalid")
            cls._validate_meta(annotations)

    @classmethod
    def _text_values(cls, content: Any) -> tuple[str, ...]:
        cls._validate_content_block(content)
        if content.get("type") == "text":
            return (content["text"],)
        return ()

    @staticmethod
    def _validate_plan_entries(entries: Any) -> None:
        if not isinstance(entries, list):
            raise ACPError("ACP_PROTOCOL_ERROR", "plan entries are invalid")
        for entry in entries:
            if (
                not isinstance(entry, dict)
                or not isinstance(entry.get("content"), str)
                or not isinstance(entry.get("priority"), str)
                or entry.get("priority") not in _PLAN_PRIORITY_VALUES
                or not isinstance(entry.get("status"), str)
                or entry.get("status") not in _PLAN_STATUS_VALUES
            ):
                raise ACPError("ACP_PROTOCOL_ERROR", "plan entry is invalid")
            ACPClient._validate_meta(entry)

    def _add_event(self, kind: str, status: str) -> None:
        if len(self._events) >= MAX_EVENT_SUMMARIES:
            raise ACPError("OUTPUT_OVERFLOW", "event summary projection exceeds its bound")
        self._events.append(EventSummary(kind, status))

    def _send_prompt(self, session_id: str, prompt: str) -> None:
        message = {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "session/prompt",
            "params": {"sessionId": session_id, "prompt": [{"type": "text", "text": prompt}]},
        }
        with self._cancel_lock:
            if self._terminal_winner == "cancel" or self._cancel_event.is_set():
                raise ACPError("GROK_CANCELLED", "ACP call cancelled")
            self._prompt_send_active = True
            try:
                self._send(message)
            finally:
                self._prompt_send_active = False
            if self._cancel_event.is_set() and self._terminal_winner != "success":
                self._terminal_winner = "cancel"
        if self._terminal_winner == "cancel":
            self._request_cancel()
            raise ACPError("GROK_CANCELLED", "ACP call cancelled")

    def run(self, prompt: str) -> ACPTurn:
        if not isinstance(prompt, str) or not prompt or "\x00" in prompt:
            raise ACPError("ACP_PROTOCOL_ERROR", "prompt is invalid")
        try:
            prompt_bytes = prompt.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ACPError("ACP_PROTOCOL_ERROR", "prompt is not valid UTF-8") from exc
        if len(prompt_bytes) > MAX_WRAPPED_PROMPT_BYTES:
            raise ACPError("OUTPUT_OVERFLOW", "prompt exceeds its byte bound")
        with self._running_lock:
            if self._running:
                raise ACPError("ACP_PROTOCOL_ERROR", "ACP client is already running")
            self._running = True
        success = False
        try:
            if self._cancel_event.is_set():
                raise ACPError("GROK_CANCELLED", "ACP call cancelled")
            self._send({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": 1,
                    "clientCapabilities": {
                        "fs": {"readTextFile": False, "writeTextFile": False},
                        "terminal": False,
                    },
                    "clientInfo": {"name": "grokbuild-subagent", "version": "0.1.0"},
                },
            })
            initialize = self._receive_until_response(1)["result"]
            version = initialize.get("protocolVersion")
            if type(version) is not int or version != 1:
                raise ACPError("ACP_PROTOCOL_ERROR", "ACP protocol version is not 1")
            self._sandbox_checkpoint("after_spawn")
            self._raise_if_cancelled()
            self._send({
                "jsonrpc": "2.0",
                "id": 2,
                "method": "session/new",
                "params": {"cwd": self.root, "additionalDirectories": [], "mcpServers": []},
            })
            session_result = self._receive_until_response(2)["result"]
            session_id = session_result.get("sessionId")
            if not isinstance(session_id, str) or not session_id:
                raise ACPError("ACP_PROTOCOL_ERROR", "ACP session ID is invalid")
            self._session_id = session_id
            if self._cancel_event.is_set():
                raise ACPError("GROK_CANCELLED", "ACP call cancelled")
            self._sandbox_checkpoint("after_session_new")
            self._raise_if_cancelled()
            self._sandbox_checkpoint("before_prompt")
            self._raise_if_cancelled()
            self._send_prompt(session_id, prompt)
            self._prompt_in_flight = True
            try:
                response = self._receive_until_response(3)
            finally:
                self._prompt_in_flight = False
            stop_reason = response["result"].get("stopReason")
            if not isinstance(stop_reason, str) or stop_reason not in _STOP_REASON_VALUES:
                raise ACPError("ACP_PROTOCOL_ERROR", "ACP stop reason is invalid")
            if self._policy_error:
                raise ACPError("ACP_POLICY_ERROR", "ACP permission request is not allowed")
            if not self._claim_terminal("success"):
                raise ACPError("GROK_CANCELLED", "ACP call cancelled")
            success = True
            return ACPTurn(stop_reason, "".join(self._message_parts) or None, tuple(self._events))
        finally:
            self._cleanup(success)
            with self._running_lock:
                self._running = False

    def _cleanup(self, success: bool) -> None:
        has_session = not success and self._session_id is not None
        if has_session:
            self._request_cancel()
        process = self.process
        if process is None:
            try:
                self.transport.close()
            finally:
                join = getattr(self.transport, "join", None)
                if callable(join):
                    join(_remaining(self.deadline))
                if getattr(self.transport, "overflowed", False):
                    raise ACPError("OUTPUT_OVERFLOW", "ACP bounded stream overflowed")
            return
        # A failed exchange gets one bounded protocol-grace window while the
        # peer can consume session/cancel and finish its own response. Keep
        # stdin open for that window so the peer observes cancellation.
        if has_session:
            # Keep a slice of the host deadline for TERM/KILL after protocol
            # grace.  The normal 300-second host window still receives the
            # full five-second protocol grace; tighter host budgets skip the
            # grace rather than overrunning the caller's deadline.
            remaining = _remaining(self.deadline)
            grace_seconds = min(
                PROTOCOL_GRACE_SECONDS,
                max(0.0, remaining - TERM_GRACE_SECONDS),
            )
            grace_until = min(self.deadline, time.monotonic() + grace_seconds)
            while process.poll() is None and time.monotonic() < grace_until:
                time.sleep(min(0.01, _remaining(grace_until)))
        try:
            if process.stdin is not None:
                process.stdin.close()
        except (OSError, ValueError):
            pass
        if success:
            # A normal peer should exit after stdin closes. Give it a short
            # bounded opportunity before terminating any still-open child
            # descendant in the process group.
            success_until = min(self.deadline, time.monotonic() + 0.25)
            while process.poll() is None and time.monotonic() < success_until:
                time.sleep(min(0.01, _remaining(success_until)))
        if process.poll() is None or _group_alive(self._process_group):
            _kill_group(self._process_group, signal.SIGTERM)
            term_until = min(self.deadline, time.monotonic() + TERM_GRACE_SECONDS)
            while time.monotonic() < term_until and (process.poll() is None or _group_alive(self._process_group)):
                time.sleep(min(0.01, _remaining(term_until)))
        if process.poll() is None or _group_alive(self._process_group):
            _kill_group(self._process_group, signal.SIGKILL)
        try:
            left = _remaining(self.deadline)
            if left > 0:
                process.wait(timeout=left)
        except (OSError, subprocess.TimeoutExpired):
            pass
        try:
            self.transport.close()
        except Exception:
            pass
        join = getattr(self.transport, "join", None)
        if callable(join):
            join(_remaining(self.deadline))
        if self._stderr_path is not None:
            try:
                self._stderr_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                self._stderr_path.parent.chmod(0o700)
                self._stderr_path.write_bytes(getattr(self.transport, "stderr", b"")[:MAX_STDERR_BYTES])
                self._stderr_path.chmod(0o600)
            except OSError:
                pass
        if getattr(self.transport, "overflowed", False):
            raise ACPError("OUTPUT_OVERFLOW", "ACP bounded stream overflowed")


__all__ = [
    "ACPClient",
    "ACPError",
    "ACPTransport",
    "ACPTurn",
    "CancellationToken",
    "EventSummary",
    "MAX_EVENT_SUMMARIES",
    "MAX_FINAL_MESSAGE_CHARS",
    "MAX_FRAME_BYTES",
    "MAX_PROMPT_BYTES",
    "MAX_STDERR_BYTES",
    "MAX_TRANSCRIPT_BYTES",
    "MAX_WRAPPED_PROMPT_BYTES",
    "SubprocessTransport",
]
