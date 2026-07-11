"""Focused ACP v1 transport/client tests for Gate 1."""

from __future__ import annotations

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
        frames = [json.loads(line) for line in self.frames.read_text(encoding="utf-8").splitlines()]
        errors = [frame for frame in frames if frame.get("id") == "reverse-1"]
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

    def test_oversized_frame_and_stderr_are_output_overflow(self) -> None:
        for mode in ("oversized_frame", "stderr_over"):
            process, transport = self.spawn(mode)
            with self.assertRaises(self.acp.ACPError) as raised:
                self.client(process, transport).run("inspect target")
            self.assertEqual(raised.exception.code, "OUTPUT_OVERFLOW")
            self.assertIsNotNone(process.poll())

    def test_late_stderr_overflow_overrides_prompt_success(self) -> None:
        process, transport = self.spawn("stderr_late")
        with self.assertRaises(self.acp.ACPError) as raised:
            self.client(process, transport).run("inspect target")
        self.assertEqual(raised.exception.code, "OUTPUT_OVERFLOW")
        self.assert_process_stopped(process)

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

    def test_stderr_artifact_is_private_and_bounded(self) -> None:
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
