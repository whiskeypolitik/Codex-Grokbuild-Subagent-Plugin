"""Protocol and lifecycle tests for the dependency-free MCP server."""

from __future__ import annotations

import importlib
import io
import json
import threading
import time
import unittest
from typing import Any
from unittest import mock


def _load_server() -> Any:
    try:
        return importlib.import_module("bridge.server")
    except (ImportError, ModuleNotFoundError):
        return None


def _result_payload(server: Any, *, code: str | None = None) -> dict[str, Any]:
    contracts = importlib.import_module("bridge.contracts")
    if code is None:
        report = contracts.Report(
            status="DONE",
            files_changed="",
            tests_run="offline",
            result="ok",
            concerns="",
        )
        return contracts.result_payload("ok", None, report, {"run_dir": "/private/tmp/fake-run"})
    return contracts.result_payload("error", code, None, None)


def _transcript(*messages: dict[str, Any]) -> str:
    return "".join(json.dumps(message) + "\n" for message in messages)


class ServerTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = _load_server()

    def setUp(self) -> None:
        self.assertIsNotNone(
            self.server,
            "bridge.server is missing; implement the Task 4 stdio MCP server",
        )

    def run_server(
        self,
        input_text: str,
        execute_fn: Any | None = None,
    ) -> list[dict[str, Any]]:
        output = io.StringIO()
        self.server.serve_stdio(io.StringIO(input_text), output, execute_fn=execute_fn)
        messages: list[dict[str, Any]] = []
        for line in output.getvalue().splitlines():
            self.assertTrue(line, "server output must not contain blank diagnostics")
            messages.append(json.loads(line))
        return messages

    def test_initialize_list_call_and_shutdown_have_exact_public_surface(self) -> None:
        messages = self.run_server(
            _transcript(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
                },
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "grok_review", "arguments": {"root": "/tmp/review", "prompt": "Inspect."}},
                },
                {"jsonrpc": "2.0", "id": 4, "method": "shutdown", "params": {}},
                {"jsonrpc": "2.0", "method": "exit"},
            ),
            execute_fn=lambda mode, tool_input, cancellation: _result_payload(self.server),
        )
        self.assertEqual([message.get("id") for message in messages], [1, 2, 3, 4])
        initialize = messages[0]["result"]
        self.assertIn("protocolVersion", initialize)
        self.assertEqual(set(initialize["capabilities"]), {"tools"})
        self.assertEqual(set(initialize["serverInfo"]), {"name", "version"})

        listed = messages[1]["result"]
        self.assertEqual(set(listed), {"tools"})
        tools = listed["tools"]
        self.assertEqual([tool["name"] for tool in tools], ["grok_review", "grok_task"])
        for tool in tools:
            self.assertEqual(
                tool["inputSchema"],
                {
                    "type": "object",
                    "properties": {
                        "root": {"type": "string"},
                        "prompt": {"type": "string"},
                    },
                    "required": ["root", "prompt"],
                    "additionalProperties": False,
                },
            )
            self.assertEqual(set(tool["annotations"]), {"readOnlyHint", "destructiveHint"})
        self.assertEqual(tools[0]["annotations"], {"readOnlyHint": True, "destructiveHint": False})
        self.assertEqual(tools[1]["annotations"], {"readOnlyHint": False, "destructiveHint": True})
        self.assertNotIn("resources", listed)
        self.assertNotIn("prompts", listed)

        call_result = messages[2]["result"]
        self.assertFalse(call_result["isError"])
        self.assertEqual(set(call_result), {"content", "structuredContent", "isError"})
        self.assertEqual(call_result["content"][0]["type"], "text")
        self.assertEqual(json.loads(call_result["content"][0]["text"]), call_result["structuredContent"])
        self.assertEqual(call_result["structuredContent"]["outcome"], "ok")
        self.assertIsNone(messages[3]["result"])

    def test_protocol_errors_are_standard_and_unknown_tools_are_rejected(self) -> None:
        messages = self.run_server(
            "not json\n"
            + _transcript(
                [],
                {"jsonrpc": "2.0", "id": 1, "method": "does/not-exist"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "other", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "grok_review", "arguments": {"root": "/tmp"}}},
            )
        )
        self.assertEqual(messages[0]["error"]["code"], -32700)
        self.assertIsNone(messages[0]["id"])
        self.assertEqual(messages[1]["error"]["code"], -32600)
        self.assertEqual(messages[1]["id"], None)
        self.assertEqual(messages[2]["error"]["code"], -32601)
        self.assertEqual(messages[2]["id"], 1)
        self.assertEqual(messages[3]["error"]["code"], -32602)
        self.assertEqual(messages[3]["id"], 2)
        self.assertEqual(messages[4]["error"]["code"], -32602)
        self.assertEqual(messages[4]["id"], 3)

    def test_typed_error_sets_is_error_and_keeps_raw_output_out_of_response(self) -> None:
        secret = "PRIVATE_FAKE_SECRET_DO_NOT_RETURN"

        def execute(mode: str, tool_input: Any, cancellation: Any) -> dict[str, Any]:
            result = _result_payload(self.server, code="GROK_EXIT_ERROR")
            result["private"] = secret
            return result

        messages = self.run_server(
            _transcript(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "grok_review", "arguments": {"root": "/tmp", "prompt": "Inspect."}}},
                {"jsonrpc": "2.0", "id": 2, "method": "shutdown", "params": {}},
                {"jsonrpc": "2.0", "method": "exit"},
            ),
            execute_fn=execute,
        )
        call_result = messages[0]["result"]
        self.assertTrue(call_result["isError"])
        self.assertEqual(call_result["structuredContent"]["code"], "GROK_EXIT_ERROR")
        self.assertNotIn(secret, json.dumps(call_result))

    def test_cancellation_returns_one_typed_response_and_waits_for_fake_child(self) -> None:
        started = threading.Event()
        reaped = threading.Event()

        def execute(mode: str, tool_input: Any, cancellation: Any) -> dict[str, Any]:
            started.set()
            while not cancellation.is_cancelled():
                time.sleep(0.002)
            reaped.set()
            return _result_payload(self.server, code="GROK_CANCELLED")

        messages = self.run_server(
            _transcript(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "grok_review", "arguments": {"root": "/tmp", "prompt": "Inspect."}}},
                {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}},
            ),
            execute_fn=execute,
        )
        self.assertTrue(started.is_set())
        self.assertTrue(reaped.is_set())
        calls = [message for message in messages if message.get("id") == 1]
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0]["result"]["isError"])
        self.assertEqual(calls[0]["result"]["structuredContent"]["code"], "GROK_CANCELLED")

    def test_cancellation_preserves_runner_validated_artifacts(self) -> None:
        artifacts = {
            "run_dir": "/private/tmp/fake-run",
            "result": "/private/tmp/fake-run/result.json",
        }

        def execute(mode: str, tool_input: Any, cancellation: Any) -> dict[str, Any]:
            while not cancellation.is_cancelled():
                time.sleep(0.002)
            contracts = importlib.import_module("bridge.contracts")
            return contracts.result_payload("error", "GROK_CANCELLED", None, artifacts)

        messages = self.run_server(
            _transcript(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "grok_review", "arguments": {"root": "/tmp", "prompt": "Inspect."}}},
                {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}},
            ),
            execute_fn=execute,
        )
        payload = messages[0]["result"]["structuredContent"]
        self.assertEqual(payload["code"], "GROK_CANCELLED")
        self.assertEqual(payload["artifacts"], artifacts)

    def test_offline_smoke_timeout_proves_scaled_runner_cleanup_and_artifacts(self) -> None:
        smoke = importlib.import_module("scripts.mcp_smoke")
        evidence = smoke._injected_smoke()
        self.assertEqual(evidence.get("timeout_code"), "GROK_TIMEOUT")
        self.assertTrue(evidence.get("child_reaped"))
        self.assertTrue(evidence.get("process_group_reaped"))
        self.assertTrue(evidence.get("artifacts_complete"))
        self.assertLess(
            evidence.get("timeout_elapsed_sec", 999.0),
            evidence.get("host_deadline_sec", -1.0),
        )

    def test_stdin_eof_cancels_one_active_call_before_server_exit(self) -> None:
        reaped = threading.Event()

        def execute(mode: str, tool_input: Any, cancellation: Any) -> dict[str, Any]:
            while not cancellation.is_cancelled():
                time.sleep(0.002)
            reaped.set()
            return _result_payload(self.server, code="GROK_CANCELLED")

        messages = self.run_server(
            _transcript(
                {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "grok_review", "arguments": {"root": "/tmp", "prompt": "Inspect."}}},
            ),
            execute_fn=execute,
        )
        self.assertTrue(reaped.is_set())
        self.assertEqual([message.get("id") for message in messages], [9])
        self.assertEqual(messages[0]["result"]["structuredContent"]["code"], "GROK_CANCELLED")

    def test_cancellation_wait_uses_original_call_deadline_for_stuck_executor(self) -> None:
        server = self.server
        started = threading.Event()
        release = threading.Event()

        def execute(mode: str, tool_input: Any, cancellation: Any) -> dict[str, Any]:
            started.set()
            while not release.is_set():
                time.sleep(0.002)
            return _result_payload(server, code="GROK_CANCELLED")

        try:
            with mock.patch.object(server, "MCP_TOOL_TIMEOUT_SEC", 0.06):
                begin = time.monotonic()
                messages = self.run_server(
                    _transcript(
                        {
                            "jsonrpc": "2.0",
                            "id": 10,
                            "method": "tools/call",
                            "params": {
                                "name": "grok_review",
                                "arguments": {"root": "/tmp", "prompt": "Inspect."},
                            },
                        },
                        {
                            "jsonrpc": "2.0",
                            "method": "notifications/cancelled",
                            "params": {"requestId": 10},
                        },
                    ),
                    execute_fn=execute,
                )
                elapsed = time.monotonic() - begin
        finally:
            release.set()

        self.assertTrue(started.is_set())
        self.assertLess(elapsed, 0.10)
        self.assertEqual(messages, [])

    def test_second_concurrent_call_gets_active_call_error_and_does_not_start_child(self) -> None:
        started = threading.Event()
        release = threading.Event()
        count = 0
        lock = threading.Lock()

        def execute(mode: str, tool_input: Any, cancellation: Any) -> dict[str, Any]:
            nonlocal count
            with lock:
                count += 1
            started.set()
            while not release.is_set() and not cancellation.is_cancelled():
                time.sleep(0.002)
            return _result_payload(self.server, code="GROK_CANCELLED")

        def release_on_cancel() -> None:
            started.wait(1)
            release.set()

        threading.Thread(target=release_on_cancel, daemon=True).start()
        messages = self.run_server(
            _transcript(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "grok_review", "arguments": {"root": "/tmp", "prompt": "First."}}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "grok_review", "arguments": {"root": "/tmp", "prompt": "Second."}}},
            ),
            execute_fn=execute,
        )
        self.assertEqual(count, 1)
        active = [message for message in messages if message.get("id") == 2]
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0]["error"]["code"], -32000)
        first = [message for message in messages if message.get("id") == 1]
        self.assertEqual(len(first), 1)


if __name__ == "__main__":
    unittest.main()
