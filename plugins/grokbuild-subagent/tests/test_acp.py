"""Focused ACP v1 transport/client tests for Gate 1."""

from __future__ import annotations

import io
import importlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any


def _load_acp() -> Any:
    try:
        return importlib.import_module("bridge.acp")
    except (ImportError, ModuleNotFoundError):
        return None


class ACPClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.acp = _load_acp()
        cls.fixture = Path(__file__).parent / "fixtures" / "fake_grok_acp.py"

    def setUp(self) -> None:
        self.assertIsNotNone(self.acp, "bridge.acp is missing")
        self.tmp = Path(tempfile.mkdtemp(prefix="acp-test-", dir="/private/tmp"))
        self.frames = self.tmp / "frames.ndjson"
        self.descendant = self.tmp / "descendant.pid"

    def tearDown(self) -> None:
        for pid_file in (self.descendant,):
            if pid_file.exists():
                try:
                    pid = int(pid_file.read_text(encoding="utf-8"))
                    os.kill(pid, signal.SIGKILL)
                except (OSError, ValueError):
                    pass

    def spawn(self, mode: str = "success") -> tuple[subprocess.Popen[bytes], Any]:
        env = os.environ.copy()
        env.update(
            {
                "FAKE_ACP_MODE": mode,
                "FAKE_ACP_FRAMES": str(self.frames),
                "FAKE_ACP_DESCENDANT_PID": str(self.descendant),
            }
        )
        process = subprocess.Popen(
            [sys.executable, str(self.fixture)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            start_new_session=True,
            env=env,
        )
        transport = self.acp.SubprocessTransport(process)
        return process, transport

    def client(self, process: subprocess.Popen[bytes], transport: Any, *, mode: str = "success") -> Any:
        return self.acp.ACPClient(
            transport=transport,
            process=process,
            root="/fixture/repo",
            deadline=time.monotonic() + 5,
            stderr_path=self.tmp / "stderr.bin",
        )

    def assert_process_stopped(self, process: subprocess.Popen[bytes]) -> None:
        self.assertIsNotNone(process.poll())
        with self.assertRaises(OSError):
            os.killpg(process.pid, 0)

    def memory_transport(self, stdout: bytes = b"", *, max_transcript_bytes: int = 1_024) -> Any:
        class MemoryProcess:
            def __init__(self) -> None:
                self.stdin = io.BytesIO()
                self.stdout = io.BytesIO(stdout)
                self.stderr = io.BytesIO()

            def poll(self) -> int:
                return 0

        return self.acp.SubprocessTransport(
            MemoryProcess(),
            max_frame_bytes=1_024,
            max_transcript_bytes=max_transcript_bytes,
        )

    def test_exact_transport_capacity_constants(self) -> None:
        self.assertEqual(self.acp.MAX_FRAME_BYTES, 67_108_864)
        self.assertEqual(self.acp.MAX_PROMPT_BYTES, 33_554_432)
        self.assertEqual(self.acp.MAX_PROMPT_BYTES, self.acp.MAX_FRAME_BYTES // 2)
        self.assertEqual(self.acp.MAX_TRANSCRIPT_BYTES, 1_073_741_824)
        self.assertFalse(hasattr(self.acp, "MAX_STDERR_BYTES"))
        self.assertFalse(hasattr(self.acp, "MAX_FINAL_MESSAGE_CHARS"))
        self.assertFalse(hasattr(self.acp, "MAX_EVENT_SUMMARIES"))

    def test_wire_json_encodes_utf8_directly(self) -> None:
        process = subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.stdin.buffer.readline()"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
        )
        transport = self.acp.SubprocessTransport(process, max_transcript_bytes=1_024)
        try:
            transport.send({"jsonrpc": "2.0", "method": "probe", "params": {"text": "café"}})
            self.assertIn("café".encode("utf-8"), transport.transcript)
            self.assertNotIn(b"caf\\u00e9", transport.transcript)
        finally:
            transport.close()
            transport.join(1)
            process.wait(timeout=1)

    def test_wire_json_rejects_lone_surrogate_as_typed_protocol_error(self) -> None:
        transport = self.memory_transport()
        try:
            with self.assertRaises(self.acp.ACPError) as raised:
                transport.send({"jsonrpc": "2.0", "id": "\ud800", "result": {}})
            self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")
        finally:
            transport.close()
            transport.join(1)

    def test_success_uses_exact_acp_v1_frames_and_projects_safe_result(self) -> None:
        process, transport = self.spawn()
        result = self.client(process, transport).run("inspect target")
        self.assertEqual(result.stop_reason, "end_turn")
        self.assertEqual(result.final_message, "done")
        self.assertEqual(
            [(event.kind, event.status) for event in result.event_summaries],
            [("agent_message", "unknown"), ("tool_call", "completed")],
        )
        self.assertIsNotNone(process.poll())
        descendant_pid = int(self.descendant.read_text(encoding="utf-8"))
        with self.assertRaises(OSError):
            os.kill(descendant_pid, 0)
        with self.assertRaises(OSError):
            os.killpg(process.pid, 0)
        self.assertFalse(any(thread.name.startswith("acp-") for thread in threading.enumerate()))
        frames = [json.loads(line) for line in self.frames.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(frames[0], {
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
        self.assertEqual(frames[1], {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "session/new",
            "params": {"cwd": "/fixture/repo", "additionalDirectories": [], "mcpServers": []},
        })
        self.assertEqual(frames[2], {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "session/prompt",
            "params": {
                "sessionId": "session-1",
                "prompt": [{"type": "text", "text": "inspect target"}],
            },
        })

    def test_live_shaped_extension_response_is_ignored_before_prompt_completion(self) -> None:
        process, transport = self.spawn("extension_response")
        result = self.client(process, transport, mode="extension_response").run("inspect target")
        self.assertEqual(result.stop_reason, "end_turn")
        self.assert_process_stopped(process)

    def test_extension_response_validation_rejects_malformed_reserved_numeric_and_reused_ids(self) -> None:
        acp = self.acp

        class SequenceTransport(acp.ACPTransport):
            def __init__(self, responses: list[dict[str, object]]) -> None:
                self.responses = list(responses)

            def send(self, message: dict[str, object]) -> None:
                return None

            def receive(self, deadline: float) -> dict[str, object]:
                if self.responses:
                    return self.responses.pop(0)
                while time.monotonic() < deadline:
                    time.sleep(0.001)
                raise acp.ACPError("GROK_TIMEOUT", "sequence exhausted")

        prefix = [
            {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}},
            {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "session-1"}},
        ]
        completion = {"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}}
        malformed = [
            {"jsonrpc": "2.0", "id": "opaque", "result": []},
            {"jsonrpc": "2.0", "id": "opaque"},
            {"jsonrpc": "2.0", "id": "opaque", "error": {"code": -1, "message": "extension failure"}},
            {"jsonrpc": "2.0", "id": 3, "result": {}},
            {"jsonrpc": "2.0", "id": 99, "result": {}},
        ]
        for frame in malformed:
            with self.subTest(frame=frame):
                transport = SequenceTransport(prefix + [frame, completion])
                with self.assertRaises(acp.ACPError) as raised:
                    acp.ACPClient(transport=transport, deadline=time.monotonic() + 1).run("probe")
                self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")

        extension = {"jsonrpc": "2.0", "id": "opaque", "result": {"private": True}}
        transport = SequenceTransport(prefix + [extension, extension, completion])
        with self.assertRaises(acp.ACPError) as raised:
            acp.ACPClient(transport=transport, deadline=time.monotonic() + 1).run("probe")
        self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")

        transport = SequenceTransport(prefix + [extension])
        with self.assertRaises(acp.ACPError) as raised:
            acp.ACPClient(transport=transport, deadline=time.monotonic() + 0.05).run("probe")
        self.assertEqual(raised.exception.code, "GROK_TIMEOUT")

    def test_permission_request_is_cancelled_once_and_returns_policy_error(self) -> None:
        process, transport = self.spawn("permission")
        with self.assertRaises(self.acp.ACPError) as raised:
            self.client(process, transport, mode="permission").run("inspect target")
        self.assertEqual(raised.exception.code, "ACP_POLICY_ERROR")
        frames = [json.loads(line) for line in self.frames.read_text(encoding="utf-8").splitlines()]
        cancel = [frame for frame in frames if frame.get("method") == "session/cancel"]
        self.assertEqual(cancel, [{
            "jsonrpc": "2.0",
            "method": "session/cancel",
            "params": {"sessionId": "session-1"},
        }])
        responses = [frame for frame in frames if frame.get("id") == "permission-1"]
        self.assertEqual(responses, [{
            "jsonrpc": "2.0",
            "id": "permission-1",
            "result": {"outcome": {"outcome": "cancelled"}},
        }])
        self.assertIsNotNone(process.poll())

    def test_permission_request_with_null_id_is_echoed_exactly_once(self) -> None:
        process, transport = self.spawn("permission_null")
        with self.assertRaises(self.acp.ACPError) as raised:
            self.client(process, transport, mode="permission_null").run("inspect target")
        self.assertEqual(raised.exception.code, "ACP_POLICY_ERROR")
        frames = [json.loads(line) for line in self.frames.read_text(encoding="utf-8").splitlines()]
        responses = [frame for frame in frames if frame.get("id") is None and "result" in frame]
        self.assertEqual(len(responses), 1)
        self.assertEqual(responses[0]["result"]["outcome"]["outcome"], "cancelled")
        self.assert_process_stopped(process)

    def test_non_default_session_id_is_echoed_unchanged(self) -> None:
        process, transport = self.spawn("non_default")
        result = self.client(process, transport, mode="non_default").run("inspect target")
        self.assertEqual(result.stop_reason, "end_turn")
        frames = [json.loads(line) for line in self.frames.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(frames[2]["params"]["sessionId"], "runtime-session")
        self.assert_process_stopped(process)

    def test_unknown_reverse_request_is_answered_once_then_protocol_error(self) -> None:
        process, transport = self.spawn("unknown_request")
        with self.assertRaises(self.acp.ACPError) as raised:
            self.client(process, transport).run("inspect target")
        self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")
        # The client raises immediately after sending the response; inspect
        # the transport-owned transcript rather than racing the fixture's
        # post-response record before process cleanup.
        frames = [json.loads(line) for line in transport.transcript.splitlines()]
        errors = [frame for frame in frames if frame.get("id") == "reverse-1" and "error" in frame]
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["jsonrpc"], "2.0")
        self.assertIn("error", errors[0])

    def test_protocol_rejects_response_id_mismatch_and_bad_protocol_version(self) -> None:
        for mode in ("bad_id", "bad_version", "float_version"):
            process, transport = self.spawn(mode)
            with self.assertRaises(self.acp.ACPError) as raised:
                self.client(process, transport).run("inspect target")
            self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")
            self.assert_process_stopped(process)

    def test_permission_before_active_prompt_is_protocol_error_without_answer_or_prompt(self) -> None:
        permission = {
            "jsonrpc": "2.0",
            "id": "permission-1",
            "method": "session/request_permission",
            "params": {
                "sessionId": None,
                "toolCall": {"toolCallId": "tool-1"},
                "options": [{"optionId": "allow", "name": "Allow once", "kind": "allow_once"}],
            },
        }

        class SequenceTransport(self.acp.ACPTransport):
            def __init__(self, responses: list[dict[str, object]]) -> None:
                self.responses = list(responses)
                self.sent: list[dict[str, object]] = []
                self.closed = False

            def send(self, message: dict[str, object]) -> None:
                self.sent.append(message)

            def receive(self, deadline: float) -> dict[str, object]:
                return self.responses.pop(0)

            def close(self) -> None:
                self.closed = True

        cases = {
            "before_initialize": [
                permission,
                {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}},
                {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "session-1"}},
                {"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}},
            ],
            "before_session_new": [
                {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}},
                permission,
                {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "session-1"}},
                {"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}},
            ],
        }
        for phase, responses in cases.items():
            with self.subTest(phase=phase):
                transport = SequenceTransport(responses)
                client = self.acp.ACPClient(transport=transport, deadline=time.monotonic() + 1)
                with self.assertRaises(self.acp.ACPError) as raised:
                    client.run("inspect target")
                self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")
                self.assertFalse(
                    any(frame.get("id") == "permission-1" and "result" in frame for frame in transport.sent)
                )
                self.assertFalse(any(frame.get("method") == "session/prompt" for frame in transport.sent))
                if phase == "before_initialize":
                    self.assertFalse(any(frame.get("method") == "session/new" for frame in transport.sent))
                else:
                    self.assertEqual(sum(frame.get("method") == "session/new" for frame in transport.sent), 1)
                self.assertTrue(transport.closed)
                self.assertFalse(client._running)

    def test_invalid_session_update_discriminator_is_protocol_error(self) -> None:
        process, transport = self.spawn("invalid_discriminator")
        with self.assertRaises(self.acp.ACPError) as raised:
            self.client(process, transport).run("inspect target")
        self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")
        self.assert_process_stopped(process)

    def test_malformed_permission_request_is_protocol_error_before_policy_cancel(self) -> None:
        process, transport = self.spawn("malformed_permission")
        with self.assertRaises(self.acp.ACPError) as raised:
            self.client(process, transport).run("inspect target")
        self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")
        frames = [json.loads(line) for line in self.frames.read_text(encoding="utf-8").splitlines()]
        self.assertFalse(any(frame.get("id") == "permission-1" and "result" in frame for frame in frames))
        self.assert_process_stopped(process)

    def test_protocol_rejects_invalid_json_rpc_request_id_types(self) -> None:
        for mode in ("bad_bool_id", "bad_fractional_id", "bad_large_id"):
            process, transport = self.spawn(mode)
            with self.assertRaises(self.acp.ACPError) as raised:
                self.client(process, transport).run("inspect target")
            self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")
            self.assert_process_stopped(process)

    def test_projection_keeps_only_fixed_safe_event_labels_and_text(self) -> None:
        process, transport = self.spawn("projection")
        result = self.client(process, transport, mode="projection").run("inspect target")
        self.assertEqual(result.final_message, "safe")
        self.assertEqual(
            [(event.kind, event.status) for event in result.event_summaries],
            [("plan", "unknown"), ("tool_update", "failed"), ("agent_message", "unknown")],
        )
        self.assert_process_stopped(process)

    def test_projection_does_not_cap_final_chunks_or_event_summaries(self) -> None:
        class MatrixTransport(self.acp.ACPTransport):
            def __init__(self, update_count: int) -> None:
                update = {
                    "sessionUpdate": "agent_message_chunk",
                    "content": {"type": "text", "text": "123456789"},
                }
                self.responses: list[dict[str, object]] = [
                    {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}},
                    {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "session-1"}},
                    *(
                        {
                            "jsonrpc": "2.0",
                            "method": "session/update",
                            "params": {"sessionId": "session-1", "update": update},
                        }
                        for _ in range(update_count)
                    ),
                    {"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}},
                ]

            def send(self, message: dict[str, object]) -> None:
                return None

            def receive(self, deadline: float) -> dict[str, object]:
                return self.responses.pop(0)

        accepted = self.acp.ACPClient(transport=MatrixTransport(1_100), deadline=time.monotonic() + 5)
        try:
            result = accepted.run("probe")
        except self.acp.ACPError as exc:
            self.fail(f"valid mapped summaries and final chunks should be accepted: {exc.code}")
        self.assertEqual(len(result.event_summaries), 1_100)
        self.assertEqual(result.final_message, "123456789" * 1_100)

    def test_all_official_unprojected_session_updates_are_validated_and_discarded(self) -> None:
        process, transport = self.spawn("official_updates")
        result = self.client(process, transport, mode="official_updates").run("inspect target")
        self.assertEqual(result.final_message, "done")
        self.assertEqual(
            [(event.kind, event.status) for event in result.event_summaries],
            [("agent_message", "unknown")],
        )
        self.assert_process_stopped(process)

    def test_embedded_resource_nested_shapes_are_protocol_errors(self) -> None:
        for mode in (
            "malformed_resource_empty",
            "malformed_resource_missing_uri",
            "malformed_resource_bad_text",
            "malformed_resource_bad_blob",
        ):
            process, transport = self.spawn(mode)
            with self.assertRaises(self.acp.ACPError) as raised:
                self.client(process, transport, mode=mode).run("inspect target")
            self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")
            self.assert_process_stopped(process)

    def test_permission_tool_call_binding_fields_are_protocol_validated_before_cancel(self) -> None:
        for mode in ("permission_bad_status", "permission_bad_kind", "permission_bad_title"):
            process, transport = self.spawn(mode)
            with self.assertRaises(self.acp.ACPError) as raised:
                self.client(process, transport, mode=mode).run("inspect target")
            self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")
            frames = [json.loads(line) for line in self.frames.read_text(encoding="utf-8").splitlines()]
            self.assertFalse(any(frame.get("id") == "permission-1" and "result" in frame for frame in frames))
            self.assert_process_stopped(process)

    def test_invalid_tool_status_is_protocol_error(self) -> None:
        for mode in ("invalid_tool_status", "explicit_unknown_status"):
            process, transport = self.spawn(mode)
            with self.assertRaises(self.acp.ACPError) as raised:
                self.client(process, transport, mode=mode).run("inspect target")
            self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")
            self.assert_process_stopped(process)

    def test_malformed_known_updates_are_protocol_errors(self) -> None:
        for mode in ("malformed_tool_call", "malformed_tool_update", "malformed_plan", "malformed_content"):
            process, transport = self.spawn(mode)
            with self.assertRaises(self.acp.ACPError) as raised:
                self.client(process, transport, mode=mode).run("inspect target")
            self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")
            self.assert_process_stopped(process)

    def test_pinned_schema_matrix_accepts_all_known_update_shapes(self) -> None:
        class MatrixTransport(self.acp.ACPTransport):
            def __init__(self, update: dict[str, object]) -> None:
                self.responses: list[dict[str, object]] = [
                    {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}},
                    {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "session-1"}},
                    {
                        "jsonrpc": "2.0",
                        "method": "session/update",
                        "params": {"sessionId": "session-1", "update": update},
                    },
                    {"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}},
                ]

            def send(self, message: dict[str, object]) -> None:
                return None

            def receive(self, deadline: float) -> dict[str, object]:
                return self.responses.pop(0)

        text = {
            "type": "text",
            "text": "text",
            "annotations": {"audience": ["user"], "priority": 0.5},
            "_meta": {},
        }
        updates = [
            {"sessionUpdate": "user_message_chunk", "content": text, "messageId": "m", "_meta": None},
            {"sessionUpdate": "agent_message_chunk", "content": text},
            {"sessionUpdate": "agent_thought_chunk", "content": {"type": "audio", "data": "AA==", "mimeType": "audio/wav"}},
            {
                "sessionUpdate": "tool_call",
                "toolCallId": "t",
                "title": "read",
                "kind": "read",
                "status": "pending",
                "content": [
                    {"type": "content", "content": {"type": "resource_link", "name": "x", "uri": "file:///x"}, "_meta": None},
                    {"type": "diff", "path": "/x", "oldText": None, "newText": "new", "_meta": {}},
                    {"type": "terminal", "terminalId": "term", "_meta": {}},
                ],
                "locations": [{"path": "/x", "line": 0, "_meta": None}],
                "_meta": {},
            },
            {"sessionUpdate": "tool_call", "toolCallId": "t-null", "title": "pending", "status": None},
            {
                "sessionUpdate": "tool_call_update",
                "toolCallId": "t",
                "kind": None,
                "status": None,
                "title": None,
                "content": None,
                "locations": None,
                "_meta": None,
            },
            {"sessionUpdate": "plan", "entries": [{"content": "step", "priority": "high", "status": "pending", "_meta": {}}], "_meta": None},
            {
                "sessionUpdate": "available_commands_update",
                "availableCommands": [{"name": "cmd", "description": "desc", "input": {"hint": "value", "_meta": {}}, "_meta": None}],
                "_meta": {},
            },
            {"sessionUpdate": "current_mode_update", "currentModeId": "mode", "_meta": None},
            {
                "sessionUpdate": "config_option_update",
                "configOptions": [
                    {"id": "model", "name": "Model", "type": "select", "currentValue": "one", "options": [{"value": "one", "name": "One", "description": None, "_meta": {}}], "category": "model", "_meta": {}},
                    {"id": "flag", "name": "Flag", "type": "boolean", "currentValue": True, "description": None, "category": "_custom", "_meta": None},
                ],
                "_meta": None,
            },
            {"sessionUpdate": "config_option_update", "configOptions": [{"id": "mode", "name": "Mode", "type": "select", "currentValue": "one", "options": [{"group": "g", "name": "Group", "options": [{"value": "one", "name": "One"}], "_meta": None}]}]},
            {"sessionUpdate": "session_info_update", "title": None, "updatedAt": "2026-07-11T00:00:00Z", "_meta": {}},
            {"sessionUpdate": "usage_update", "used": 1, "size": 2, "cost": {"amount": 0.5, "currency": "USD", "_meta": None}, "_meta": {}},
        ]
        for update in updates:
            transport = MatrixTransport(update)
            result = self.acp.ACPClient(transport=transport, deadline=time.monotonic() + 2).run("probe")
            self.assertEqual(result.stop_reason, "end_turn")
            if update.get("sessionUpdate") == "tool_call" and update.get("status") is None:
                self.assertEqual([(event.kind, event.status) for event in result.event_summaries], [("tool_call", "unknown")])

    def test_pinned_schema_matrix_rejects_known_malformed_shapes(self) -> None:
        class MatrixTransport(self.acp.ACPTransport):
            def __init__(self, update: dict[str, object]) -> None:
                self.responses: list[dict[str, object]] = [
                    {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}},
                    {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "session-1"}},
                    {
                        "jsonrpc": "2.0",
                        "method": "session/update",
                        "params": {"sessionId": "session-1", "update": update},
                    },
                    {"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}},
                ]

            def send(self, message: dict[str, object]) -> None:
                return None

            def receive(self, deadline: float) -> dict[str, object]:
                return self.responses.pop(0)

        malformed = [
            {"sessionUpdate": "user_message_chunk", "content": {"type": "text", "text": "x", "_meta": 7}},
            {"sessionUpdate": "agent_message_chunk", "content": {"type": "image", "data": "AA==", "mimeType": "image/png", "uri": 7}},
            {"sessionUpdate": "agent_thought_chunk", "content": {"type": "audio", "data": 7, "mimeType": "audio/wav"}},
            {"sessionUpdate": "agent_message_chunk", "content": {"type": "resource_link", "name": "x", "uri": "x", "size": True}},
            {"sessionUpdate": "agent_message_chunk", "content": {"type": "resource", "resource": {"uri": "x", "text": "x", "blob": "AA=="}}},
            {"sessionUpdate": "agent_message_chunk", "content": {"type": "resource", "resource": {"uri": "x", "text": "x", "_meta": 7}}},
            {"sessionUpdate": "tool_call", "toolCallId": "t", "title": "x", "content": None},
            {"sessionUpdate": "tool_call", "toolCallId": "t", "title": "x", "kind": "invalid"},
            {"sessionUpdate": "tool_call", "toolCallId": "t", "title": "x", "content": [{"type": "content", "content": {"type": "text", "text": "x"}, "_meta": 7}]},
            {"sessionUpdate": "tool_call_update", "toolCallId": "t", "content": [None]},
            {"sessionUpdate": "plan", "entries": [{"content": "x", "priority": "urgent", "status": "pending"}]},
            {"sessionUpdate": "plan", "entries": [{"content": "x", "priority": "high", "status": "pending", "_meta": 7}]},
            {"sessionUpdate": "available_commands_update", "availableCommands": [{"name": "c", "description": "d", "input": {}}]},
            {"sessionUpdate": "available_commands_update", "availableCommands": [], "_meta": 7},
            {"sessionUpdate": "current_mode_update", "currentModeId": "mode", "_meta": 7},
            {"sessionUpdate": "config_option_update", "configOptions": [{"id": "x", "name": "X", "type": "select", "currentValue": "v", "options": [{}]}]},
            {"sessionUpdate": "config_option_update", "configOptions": [{"id": "x", "name": "X", "type": "boolean", "currentValue": 1}]},
            {"sessionUpdate": "config_option_update", "configOptions": [], "_meta": 7},
            {"sessionUpdate": "session_info_update", "title": 7},
            {"sessionUpdate": "session_info_update", "_meta": 7},
            {"sessionUpdate": "usage_update", "used": 1, "size": 2, "cost": {"amount": 1, "currency": "USD", "_meta": 7}},
        ]
        for update in malformed:
            with self.subTest(update=update):
                transport = MatrixTransport(update)
                with self.assertRaises(self.acp.ACPError) as raised:
                    self.acp.ACPClient(transport=transport, deadline=time.monotonic() + 2).run("probe")
                self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")

    def test_session_update_params_meta_and_enum_containers_are_typed_protocol_errors(self) -> None:
        class MatrixTransport(self.acp.ACPTransport):
            def __init__(self, params: dict[str, object]) -> None:
                self.responses: list[dict[str, object]] = [
                    {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}},
                    {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "session-1"}},
                    {"jsonrpc": "2.0", "method": "session/update", "params": params},
                    {"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}},
                ]

            def send(self, message: dict[str, object]) -> None:
                return None

            def receive(self, deadline: float) -> dict[str, object]:
                return self.responses.pop(0)

        valid_update = {
            "sessionUpdate": "agent_message_chunk",
            "content": {"type": "text", "text": "safe"},
        }
        for invalid_meta in (7, []):
            with self.subTest(params_meta=invalid_meta):
                transport = MatrixTransport({"sessionId": "session-1", "update": valid_update, "_meta": invalid_meta})
                with self.assertRaises(self.acp.ACPError) as raised:
                    self.acp.ACPClient(transport=transport, deadline=time.monotonic() + 2).run("probe")
                self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")

        malformed_updates = [
            {
                "sessionUpdate": "tool_call",
                "toolCallId": "tool-1",
                "title": "read",
                "kind": {},
            },
            {
                "sessionUpdate": "tool_call",
                "toolCallId": "tool-1",
                "title": "read",
                "status": [],
            },
            {
                "sessionUpdate": "tool_call",
                "toolCallId": "tool-1",
                "title": "read",
                "content": [{"type": {}}],
            },
            {
                "sessionUpdate": "plan",
                "entries": [{"content": "step", "priority": {}, "status": "pending"}],
            },
            {
                "sessionUpdate": "plan",
                "entries": [{"content": "step", "priority": "high", "status": []}],
            },
            {
                "sessionUpdate": "config_option_update",
                "configOptions": [{"id": "mode", "name": "Mode", "type": {}, "currentValue": "x"}],
            },
            {
                "sessionUpdate": "agent_message_chunk",
                "content": {"type": "text", "text": "x", "annotations": {"audience": [{}]}},
            },
        ]
        for update in malformed_updates:
            with self.subTest(update=update):
                transport = MatrixTransport({"sessionId": "session-1", "update": update})
                with self.assertRaises(self.acp.ACPError) as raised:
                    self.acp.ACPClient(transport=transport, deadline=time.monotonic() + 2).run("probe")
                self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")

    def test_non_json_constants_are_protocol_errors_at_transport_parse(self) -> None:
        process, transport = self.spawn("non_json_constant")
        with self.assertRaises(self.acp.ACPError) as raised:
            self.client(process, transport, mode="non_json_constant").run("inspect target")
        self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")
        self.assert_process_stopped(process)

    def test_unknown_stop_reason_is_protocol_error(self) -> None:
        process, transport = self.spawn("invalid_stop_reason")
        with self.assertRaises(self.acp.ACPError) as raised:
            self.client(process, transport, mode="invalid_stop_reason").run("inspect target")
        self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")
        self.assert_process_stopped(process)

    def test_disconnect_eof_and_timeout_have_typed_cleanup(self) -> None:
        for mode, expected in (("disconnect", "ACP_PROTOCOL_ERROR"), ("eof", "ACP_PROTOCOL_ERROR"), ("timeout", "GROK_TIMEOUT")):
            process, transport = self.spawn(mode)
            client = self.acp.ACPClient(
                transport=transport,
                process=process,
                root="/fixture/repo",
                deadline=time.monotonic() + (0.25 if mode == "timeout" else 5),
                host_deadline=time.monotonic() + (2 if mode == "timeout" else 5),
                stderr_path=self.tmp / f"{mode}.stderr",
            )
            with self.assertRaises(self.acp.ACPError) as raised:
                client.run("inspect target")
            self.assertEqual(raised.exception.code, expected)
            self.assert_process_stopped(process)

    def test_transcript_overflow_is_typed_and_reaped(self) -> None:
        process, transport = self.spawn()
        transport.max_transcript_bytes = 1
        with self.assertRaises(self.acp.ACPError) as raised:
            self.client(process, transport).run("inspect target")
        self.assertEqual(raised.exception.code, "OUTPUT_OVERFLOW")
        self.assert_process_stopped(process)

    def test_partial_stdout_chunk_is_charged_before_frame_completion(self) -> None:
        partial = b'{"jsonrpc":"2.0"'
        transport = self.memory_transport(partial, max_transcript_bytes=len(partial) - 1)
        try:
            with self.assertRaises(self.acp.ACPError) as raised:
                transport.receive(time.monotonic() + 1)
            self.assertEqual(raised.exception.code, "OUTPUT_OVERFLOW")
        finally:
            transport.close()
            transport.join(1)

    def test_co_read_frames_are_charged_before_return_without_double_counting(self) -> None:
        first = {"jsonrpc": "2.0", "id": 1, "result": {}}
        second = {"jsonrpc": "2.0", "id": 2, "result": {}}
        first_raw = (json.dumps(first, separators=(",", ":")) + "\n").encode("utf-8")
        second_raw = (json.dumps(second, separators=(",", ":")) + "\n").encode("utf-8")
        payload = first_raw + second_raw

        transport = self.memory_transport(payload, max_transcript_bytes=len(payload) - 1)
        try:
            with self.assertRaises(self.acp.ACPError) as raised:
                transport.receive(time.monotonic() + 1)
            self.assertEqual(raised.exception.code, "OUTPUT_OVERFLOW")
        finally:
            transport.close()
            transport.join(1)

        transport = self.memory_transport(payload, max_transcript_bytes=len(payload))
        try:
            self.assertEqual(transport.receive(time.monotonic() + 1), first)
            self.assertEqual(transport.receive(time.monotonic() + 1), second)
            self.assertFalse(transport.overflowed)
            self.assertEqual(transport.transcript, payload)
        finally:
            transport.close()
            transport.join(1)

    def test_send_receive_and_stderr_share_one_exact_byte_budget(self) -> None:
        message = {"jsonrpc": "2.0", "id": 1, "method": "probe"}
        response = {"jsonrpc": "2.0", "id": 1, "result": {}}
        outgoing = (json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        incoming = (json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        stderr = b"err"
        script = (
            "import sys;"
            "sys.stdin.buffer.readline();"
            f"sys.stdout.buffer.write({incoming!r});sys.stdout.buffer.flush();"
            f"sys.stderr.buffer.write({stderr!r});sys.stderr.buffer.flush()"
        )

        def start(limit: int) -> tuple[subprocess.Popen[bytes], Any]:
            process = subprocess.Popen(
                [sys.executable, "-c", script],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
            )
            return process, self.acp.SubprocessTransport(
                process,
                max_frame_bytes=1_024,
                max_transcript_bytes=limit,
            )

        exact = len(outgoing) + len(incoming) + len(stderr)
        process, transport = start(exact)
        try:
            transport.send(message)
            self.assertEqual(transport.receive(time.monotonic() + 1), response)
            process.wait(timeout=1)
            transport.join(1)
            self.assertFalse(transport.overflowed)
            self.assertEqual(transport.transcript, outgoing + incoming)
            self.assertEqual(transport.stderr, stderr)
        finally:
            transport.close()
            transport.join(1)

        process, transport = start(exact - 1)
        try:
            transport.send(message)
            error = None
            try:
                transport.receive(time.monotonic() + 1)
            except self.acp.ACPError as exc:
                error = exc
            process.wait(timeout=1)
            transport.join(1)
            if error is None:
                with self.assertRaises(self.acp.ACPError) as raised:
                    transport.receive(time.monotonic() + 1)
                error = raised.exception
            self.assertEqual(error.code, "OUTPUT_OVERFLOW")
            self.assertTrue(transport.overflowed)
        finally:
            transport.close()
            transport.join(1)

    def test_oversized_frame_and_stderr_are_output_overflow(self) -> None:
        for mode in ("oversized_frame", "stderr_over"):
            process, transport = self.spawn(mode)
            if mode == "oversized_frame":
                transport.max_frame_bytes = 1_024
            else:
                transport.max_transcript_bytes = 2_048
            with self.assertRaises(self.acp.ACPError) as raised:
                self.client(process, transport).run("inspect target")
            self.assertEqual(raised.exception.code, "OUTPUT_OVERFLOW")
            self.assertIsNotNone(process.poll())

    def test_late_stderr_overflow_overrides_prompt_success(self) -> None:
        process, transport = self.spawn("stderr_late")
        transport.max_transcript_bytes = 2_048
        with self.assertRaises(self.acp.ACPError) as raised:
            self.client(process, transport).run("inspect target")
        self.assertEqual(raised.exception.code, "OUTPUT_OVERFLOW")
        self.assert_process_stopped(process)

    def test_cleanup_drains_stderr_before_close_and_preserves_late_overflow(self) -> None:
        events: list[str] = []

        class LateStderrTransport(self.acp.ACPTransport):
            stderr = b"late"

            def __init__(self) -> None:
                self.closed = False
                self.overflowed = False

            def close(self) -> None:
                events.append("close")
                self.closed = True

            def join(self, timeout: float) -> None:
                events.append("join")
                if not self.closed:
                    self.overflowed = True

        class ExitedProcess:
            pid = None
            stdin = io.BytesIO()
            stdout = None
            stderr = None

            def poll(self) -> int:
                return 0

            def wait(self, timeout: float) -> int:
                return 0

        transport = LateStderrTransport()
        client = self.acp.ACPClient(
            transport=transport,
            process=ExitedProcess(),
            deadline=time.monotonic() + 1,
        )
        with self.assertRaises(self.acp.ACPError) as raised:
            client._cleanup(True)
        self.assertEqual(raised.exception.code, "OUTPUT_OVERFLOW")
        self.assertEqual(events[:2], ["join", "close"])

    def test_callback_only_cancellation_token_does_not_signal_process(self) -> None:
        token = self.acp.CancellationToken()
        callbacks: list[str] = []
        token.add_callback(lambda: callbacks.append("cancelled"))
        token.cancel()
        token.cancel()
        self.assertTrue(token.is_cancelled())
        self.assertEqual(callbacks, ["cancelled"])

    def test_cancellation_token_requests_one_protocol_cancel_and_reaps(self) -> None:
        process, transport = self.spawn("timeout")
        token = self.acp.CancellationToken()
        client = self.acp.ACPClient(
            transport=transport,
            process=process,
            root="/fixture/repo",
            deadline=time.monotonic() + 5,
            host_deadline=time.monotonic() + 10,
            cancellation=token,
            stderr_path=self.tmp / "cancel.stderr",
        )
        outcome: list[Any] = []

        def invoke() -> None:
            try:
                client.run("inspect target")
            except self.acp.ACPError as exc:
                outcome.append(exc)

        thread = threading.Thread(target=invoke, name="acp-cancel-test")
        thread.start()
        time.sleep(0.1)
        token.cancel()
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(outcome), 1)
        self.assertEqual(outcome[0].code, "GROK_CANCELLED")
        frames = [json.loads(line) for line in self.frames.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(sum(frame.get("method") == "session/cancel" for frame in frames), 1)
        self.assert_process_stopped(process)

    def test_pre_cancelled_token_does_not_send_acp_frames(self) -> None:
        process, transport = self.spawn()
        token = self.acp.CancellationToken()
        token.cancel()
        with self.assertRaises(self.acp.ACPError) as raised:
            self.acp.ACPClient(
                transport=transport,
                process=process,
                root="/fixture/repo",
                deadline=time.monotonic() + 5,
                host_deadline=time.monotonic() + 5,
                cancellation=token,
                stderr_path=self.tmp / "pre-cancel.stderr",
            ).run("inspect target")
        self.assertEqual(raised.exception.code, "GROK_CANCELLED")
        self.assert_process_stopped(process)
        self.assertFalse(self.frames.exists())

    def test_stderr_artifact_is_private(self) -> None:
        process, transport = self.spawn()
        result = self.client(process, transport).run("inspect target")
        self.assertEqual(result.stop_reason, "end_turn")
        artifact = self.tmp / "stderr.bin"
        self.assertEqual(artifact.stat().st_mode & 0o777, 0o600)
        self.assertEqual(artifact.parent.stat().st_mode & 0o777, 0o700)

    def test_success_terminal_winner_blocks_callback_cancel_during_cleanup(self) -> None:
        class RaceTransport(self.acp.ACPTransport):
            def __init__(self, token: Any) -> None:
                self.token = token
                self.sent: list[dict[str, object]] = []
                self.responses = iter(
                    [
                        {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}},
                        {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "session-1"}},
                        {"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}},
                    ]
                )

            def send(self, message: dict[str, object]) -> None:
                self.sent.append(message)

            def receive(self, deadline: float) -> dict[str, object]:
                return next(self.responses)

            def close(self) -> None:
                self.token.cancel()

        token = self.acp.CancellationToken()
        transport = RaceTransport(token)
        result = self.acp.ACPClient(
            transport=transport,
            cancellation=token,
            deadline=time.monotonic() + 5,
        ).run("inspect target")
        self.assertEqual(result.stop_reason, "end_turn")
        self.assertFalse(any(frame.get("method") == "session/cancel" for frame in transport.sent))

    def test_cancellation_during_lifecycle_checkpoint_skips_prompt(self) -> None:
        class LifecycleTransport(self.acp.ACPTransport):
            def __init__(self) -> None:
                self.sent: list[dict[str, object]] = []
                self.responses: list[dict[str, object]] = [
                    {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}},
                    {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "session-1"}},
                    {"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}},
                ]

            def send(self, message: dict[str, object]) -> None:
                self.sent.append(message)

            def receive(self, deadline: float) -> dict[str, object]:
                return self.responses.pop(0)

        class Lifecycle:
            def __init__(self) -> None:
                self.client: Any | None = None

            def after_spawn(self) -> None:
                return None

            def after_session_new(self) -> None:
                assert self.client is not None
                self.client.cancel()

            def before_prompt(self) -> None:
                return None

        transport = LifecycleTransport()
        lifecycle = Lifecycle()
        client = self.acp.ACPClient(
            transport=transport,
            deadline=time.monotonic() + 5,
            sandbox_lifecycle=lifecycle,
        )
        lifecycle.client = client
        with self.assertRaises(self.acp.ACPError) as raised:
            client.run("inspect target")
        self.assertEqual(raised.exception.code, "GROK_CANCELLED")
        self.assertEqual(
            [frame.get("method") for frame in transport.sent],
            ["initialize", "session/new", "session/cancel"],
        )
        self.assertFalse(any(frame.get("method") == "session/prompt" for frame in transport.sent))

    def test_first_sandbox_checkpoint_waits_for_delayed_initialize_readiness(self) -> None:
        events: list[str] = []

        class DelayedTransport(self.acp.ACPTransport):
            def __init__(self) -> None:
                self.responses = [
                    {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}},
                    {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "session-1"}},
                    {"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}},
                ]

            def send(self, message: dict[str, object]) -> None:
                events.append(f"send:{message.get('method')}")

            def receive(self, deadline: float) -> dict[str, object]:
                response = self.responses.pop(0)
                if response.get("id") == 1:
                    time.sleep(0.02)
                    events.append("initialize-ready")
                return response

        class ReadinessLifecycle:
            def after_spawn(self) -> None:
                if "initialize-ready" not in events:
                    raise self.acp.ACPError("ACP_SANDBOX_ERROR", "sandbox policy was not ready")
                events.append("after_spawn")

            def after_session_new(self) -> None:
                events.append("after_session_new")

            def before_prompt(self) -> None:
                events.append("before_prompt")

        lifecycle = ReadinessLifecycle()
        lifecycle.acp = self.acp
        result = self.acp.ACPClient(
            transport=DelayedTransport(),
            deadline=time.monotonic() + 2,
            sandbox_lifecycle=lifecycle,
        ).run("inspect target")
        self.assertEqual(result.stop_reason, "end_turn")
        self.assertLess(events.index("initialize-ready"), events.index("after_spawn"))
        self.assertLess(events.index("after_spawn"), events.index("send:session/new"))
        self.assertEqual(
            [event for event in events if event in {"after_spawn", "after_session_new", "before_prompt"}],
            ["after_spawn", "after_session_new", "before_prompt"],
        )

    def test_sandbox_readiness_faults_fail_closed_before_session_creation(self) -> None:
        sandbox = importlib.import_module("bridge.sandbox_pid")
        probe_file = self.tmp / "sandbox-probe.txt"
        probe_file.write_text("probe\n", encoding="utf-8")

        class FaultTransport(self.acp.ACPTransport):
            def __init__(self) -> None:
                self.sent: list[dict[str, object]] = []
                self.responses = [
                    {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}},
                    {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "session-1"}},
                ]

            def send(self, message: dict[str, object]) -> None:
                self.sent.append(message)

            def receive(self, deadline: float) -> dict[str, object]:
                return self.responses.pop(0)

        def valid_policy(pid: int, operation: str, path: str) -> int:
            return 0 if operation == "file-read*" else 1

        def late_policy(pid: int, operation: str, path: str) -> int:
            raise sandbox.SandboxError("ACP_SANDBOX_ERROR", "sandbox policy was not ready")

        cases = {
            "missing": sandbox.SandboxProbe(),
            "late": sandbox.SandboxProbe(
                sandbox_check=late_policy,
                identity=lambda pid: (pid, "same-process"),
            ),
            "wrong_policy": sandbox.SandboxProbe(
                sandbox_check=lambda pid, operation, path: 0,
                identity=lambda pid: (pid, "same-process"),
            ),
            "child_exit": sandbox.SandboxProbe(
                sandbox_check=valid_policy,
                identity=lambda pid: None,
            ),
        }
        for label, probe in cases.items():
            with self.subTest(fault=label):
                transport = FaultTransport()
                lifecycle = sandbox.SandboxLifecycle(
                    probe,
                    pid=os.getpid(),
                    root=self.tmp,
                    existing_file=probe_file,
                )
                with self.assertRaises(self.acp.ACPError) as raised:
                    self.acp.ACPClient(
                        transport=transport,
                        deadline=time.monotonic() + 1,
                        sandbox_lifecycle=lifecycle,
                    ).run("inspect target")
                self.assertEqual(raised.exception.code, "ACP_SANDBOX_ERROR")
                self.assertFalse(any(frame.get("method") == "session/new" for frame in transport.sent))

    def test_cancellation_winning_after_final_check_skips_prompt_send(self) -> None:
        class RaceTransport(self.acp.ACPTransport):
            def __init__(self) -> None:
                self.sent: list[dict[str, object]] = []
                self.responses: list[dict[str, object]] = [
                    {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}},
                    {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "session-1"}},
                    {"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}},
                ]

            def send(self, message: dict[str, object]) -> None:
                self.sent.append(message)

            def receive(self, deadline: float) -> dict[str, object]:
                return self.responses.pop(0)

        transport = RaceTransport()
        client = self.acp.ACPClient(transport=transport, deadline=time.monotonic() + 5)
        original = client._raise_if_cancelled
        checks = 0

        def cancel_after_final_check() -> None:
            nonlocal checks
            original()
            checks += 1
            if checks == 3:
                client.cancel()

        client._raise_if_cancelled = cancel_after_final_check
        with self.assertRaises(self.acp.ACPError) as raised:
            client.run("inspect target")
        self.assertEqual(raised.exception.code, "GROK_CANCELLED")
        self.assertEqual(
            [frame.get("method") for frame in transport.sent],
            ["initialize", "session/new", "session/cancel"],
        )

    def test_permission_post_cancel_overflow_keeps_output_overflow_precedence(self) -> None:
        overflow_error = self.acp.ACPError("OUTPUT_OVERFLOW", "post-permission bounded stream overflow")

        class PermissionOverflowTransport(self.acp.ACPTransport):
            def __init__(self) -> None:
                self.sent: list[dict[str, object]] = []
                self.responses: list[object] = [
                    {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}},
                    {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "session-1"}},
                    {
                        "jsonrpc": "2.0",
                        "id": "permission-1",
                        "method": "session/request_permission",
                        "params": {
                            "sessionId": "session-1",
                            "toolCall": {"toolCallId": "tool-1"},
                            "options": [{"optionId": "allow", "name": "Allow once", "kind": "allow_once"}],
                        },
                    },
                    overflow_error,
                ]

            def send(self, message: dict[str, object]) -> None:
                self.sent.append(message)

            def receive(self, deadline: float) -> dict[str, object]:
                value = self.responses.pop(0)
                if isinstance(value, Exception):
                    raise value
                return value

        transport = PermissionOverflowTransport()
        with self.assertRaises(self.acp.ACPError) as raised:
            self.acp.ACPClient(transport=transport, deadline=time.monotonic() + 5).run("inspect target")
        self.assertEqual(raised.exception.code, "OUTPUT_OVERFLOW")


if __name__ == "__main__":
    unittest.main()
