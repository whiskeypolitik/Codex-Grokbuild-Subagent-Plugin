"""MCP surface, typed results, cancellation, and recursion tests."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from contextlib import redirect_stderr
from pathlib import Path

from bridge import contracts, server


def transcript(*messages: dict[str, object]) -> str:
    return "".join(json.dumps(message) + "\n" for message in messages)


def success_payload() -> dict[str, object]:
    completion = contracts.ACPCompletion("end_turn", "done", (contracts.EventSummary("agent_message", "unknown"),), ())
    return contracts.result_payload("ok", None, completion, {"result": "/private/tmp/result.json"})


class ServerTests(unittest.TestCase):
    def run_server(self, input_text: str, execute_fn: object | None = None) -> list[dict[str, object]]:
        output = io.StringIO()
        server.serve_stdio(io.StringIO(input_text), output, execute_fn=execute_fn or (lambda *_: success_payload()))
        return [json.loads(line) for line in output.getvalue().splitlines()]

    def test_initialize_tools_and_shutdown_expose_exact_two_tools(self) -> None:
        messages = self.run_server(
            transcript(
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                {"jsonrpc": "2.0", "id": 3, "method": "shutdown", "params": {}},
                {"jsonrpc": "2.0", "method": "exit"},
            )
        )
        self.assertEqual([message["id"] for message in messages], [1, 2, 3])
        self.assertEqual([tool["name"] for tool in messages[1]["result"]["tools"]], ["grok_review", "grok_task"])
        self.assertNotIn("report", json.dumps(messages))

    def test_tools_call_returns_typed_completion_without_raw_child_data(self) -> None:
        secret = "PRIVATE_CHILD_SECRET"

        def execute(*_: object) -> dict[str, object]:
            value = success_payload()
            value["private"] = secret
            return value

        messages = self.run_server(
            transcript(
                {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "grok_review", "arguments": {"root": "/tmp", "prompt": "Inspect."}}},
                {"jsonrpc": "2.0", "id": 8, "method": "shutdown", "params": {}},
                {"jsonrpc": "2.0", "method": "exit"},
            ),
            execute,
        )
        payload = messages[0]["result"]
        self.assertFalse(payload["isError"])
        self.assertEqual(payload["structuredContent"]["result"]["stop_reason"], "end_turn")
        self.assertNotIn(secret, json.dumps(messages))

    def test_invalid_methods_and_arguments_are_json_rpc_errors(self) -> None:
        messages = self.run_server(
            "not json\n"
            + transcript(
                {"jsonrpc": "2.0", "id": 1, "method": "unknown"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "other", "arguments": {}}},
            )
        )
        self.assertEqual(messages[0]["error"]["code"], -32700)
        self.assertEqual(messages[1]["error"]["code"], -32601)
        self.assertEqual(messages[2]["error"]["code"], -32602)

    def test_cancellation_returns_one_typed_response(self) -> None:
        started = threading.Event()

        def execute(_: str, __: object, token: object) -> dict[str, object]:
            started.set()
            while not token.is_cancelled():
                time.sleep(0.001)
            return contracts.result_payload("error", "GROK_CANCELLED", None, None)

        messages = self.run_server(
            transcript(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "grok_review", "arguments": {"root": "/tmp", "prompt": "Inspect."}}},
                {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}},
            ),
            execute,
        )
        self.assertTrue(started.is_set())
        calls = [message for message in messages if message.get("id") == 1]
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["result"]["structuredContent"]["code"], "GROK_CANCELLED")

    def test_server_waits_for_completion_without_a_call_deadline(self) -> None:
        token = server.CancellationToken()
        finished = threading.Event()

        def work() -> None:
            time.sleep(0.05)
            finished.set()

        thread = threading.Thread(target=work)
        state = server._State(io.StringIO(), lambda *_: success_payload())
        active = server._ActiveCall(1, token, thread)
        state.active = active
        started = time.monotonic()
        thread.start()
        server._wait_active(state, cancel=False)
        self.assertTrue(finished.is_set())
        self.assertGreaterEqual(time.monotonic() - started, 0.04)
        self.assertNotIn("deadline", server._ActiveCall.__dataclass_fields__)

    def test_inherited_child_marker_writes_stderr_only_and_exits_78(self) -> None:
        command = [sys.executable, "-m", "bridge.server"]
        environment = dict(os.environ)
        environment["GROKBUILD_SUBAGENT_CHILD"] = "1"
        process = subprocess.run(command, input="{\"jsonrpc\":\"2.0\"}\n", text=True, capture_output=True, env=environment, cwd=Path(__file__).parents[1])
        self.assertEqual(process.returncode, 78)
        self.assertEqual(process.stdout, "")
        self.assertIn("ACP_POLICY_ERROR", process.stderr)

    def test_second_active_call_is_rejected_without_starting_executor(self) -> None:
        started = threading.Event()
        release = threading.Event()
        count = 0

        def execute(*_: object) -> dict[str, object]:
            nonlocal count
            count += 1
            started.set()
            while not release.is_set():
                time.sleep(0.001)
            return contracts.result_payload("error", "GROK_CANCELLED", None, None)

        def release_later() -> None:
            started.wait(1.0)
            release.set()

        threading.Thread(target=release_later, daemon=True).start()
        messages = self.run_server(
            transcript(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "grok_review", "arguments": {"root": "/tmp", "prompt": "one"}}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "grok_review", "arguments": {"root": "/tmp", "prompt": "two"}}},
            ),
            execute,
        )
        self.assertEqual(count, 1)
        self.assertEqual(next(message for message in messages if message.get("id") == 2)["error"]["code"], -32000)

    def test_recursion_guard_skips_direct_stdio_reader(self) -> None:
        output = io.StringIO()
        old = os.environ.get("GROKBUILD_SUBAGENT_CHILD")
        os.environ["GROKBUILD_SUBAGENT_CHILD"] = "1"
        try:
            with redirect_stderr(io.StringIO()):
                server.serve_stdio(io.StringIO("not json\n"), output)
        finally:
            if old is None:
                os.environ.pop("GROKBUILD_SUBAGENT_CHILD", None)
            else:
                os.environ["GROKBUILD_SUBAGENT_CHILD"] = old
        self.assertEqual(output.getvalue(), "")

    # Restored baseline server lifecycle coverage.
    def test_stdin_eof_cancels_one_active_call_before_server_exit(self) -> None:
        reaped = threading.Event()

        def execute(*_: object) -> dict[str, object]:
            reaped.set()
            return contracts.result_payload("error", "GROK_CANCELLED", None, None)

        messages = self.run_server(
            transcript(
                {
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "tools/call",
                    "params": {"name": "grok_review", "arguments": {"root": "/tmp", "prompt": "Inspect."}},
                }
            ),
            execute,
        )
        self.assertTrue(reaped.is_set())
        self.assertEqual([message.get("id") for message in messages], [9])
        self.assertEqual(messages[0]["result"]["structuredContent"]["code"], "GROK_CANCELLED")

    def test_cancellation_preserves_safe_runner_artifacts(self) -> None:
        artifacts = {"run_dir": "/private/tmp/fake-run", "result": "/private/tmp/fake-run/result.json"}

        def execute(*_: object) -> dict[str, object]:
            return contracts.result_payload("error", "GROK_CANCELLED", None, artifacts)

        messages = self.run_server(
            transcript(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "grok_review", "arguments": {"root": "/tmp", "prompt": "Inspect."}},
                },
                {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}},
            ),
            execute,
        )
        payload = messages[0]["result"]["structuredContent"]
        self.assertEqual(payload["code"], "GROK_CANCELLED")
        self.assertEqual(payload["artifacts"], artifacts)


if __name__ == "__main__":
    unittest.main()
