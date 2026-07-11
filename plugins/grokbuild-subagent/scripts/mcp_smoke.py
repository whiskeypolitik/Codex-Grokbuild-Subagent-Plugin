#!/opt/homebrew/bin/python3
"""Offline MCP handshake and lifecycle smoke; never launches the real Grok binary."""

from __future__ import annotations

import io
import json
import selectors
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
MCP_PATH = PLUGIN_ROOT / ".mcp.json"
REAL_GROK = "/Users/andrewgordon/.grok/bin/grok"

sys.path.insert(0, str(PLUGIN_ROOT))

from bridge import contracts, server  # noqa: E402


def _line(process: subprocess.Popen[str], timeout: float = 2.0) -> dict[str, Any]:
    assert process.stdout is not None
    selector = selectors.DefaultSelector()
    try:
        selector.register(process.stdout, selectors.EVENT_READ)
        if not selector.select(timeout):
            raise AssertionError("MCP server did not produce a response before the smoke deadline")
        line = process.stdout.readline()
    finally:
        selector.close()
    if not line:
        raise AssertionError("MCP server closed stdout before a response")
    try:
        value = json.loads(line)
    except json.JSONDecodeError as exc:
        raise AssertionError("MCP server emitted non-JSON stdout") from exc
    if not isinstance(value, dict) or value.get("jsonrpc") != "2.0":
        raise AssertionError("MCP server emitted a non-JSON-RPC response")
    return value


def _send(process: subprocess.Popen[str], message: dict[str, Any]) -> None:
    assert process.stdin is not None
    process.stdin.write(json.dumps(message, separators=(",", ":")) + "\n")
    process.stdin.flush()


def _handshake_smoke() -> dict[str, Any]:
    metadata = json.loads(MCP_PATH.read_text(encoding="utf-8"))
    config = metadata["mcpServers"]["grokbuild-subagent"]
    command = [config["command"], *config["args"]]
    assert command == ["/opt/homebrew/bin/python3", "-m", "bridge.server"]
    assert config["cwd"] == str(PLUGIN_ROOT)

    process = subprocess.Popen(
        command,
        cwd=config["cwd"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        shell=False,
    )
    try:
        _send(
            process,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "offline-smoke", "version": "1"}},
            },
        )
        initialize = _line(process)
        assert initialize["id"] == 1 and "result" in initialize
        _send(process, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        _send(process, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        listed = _line(process)
        tools = listed["result"]["tools"]
        assert [tool["name"] for tool in tools] == ["grok_review", "grok_task"]
        assert len(tools) == 2
        _send(process, {"jsonrpc": "2.0", "id": 3, "method": "unknown/method"})
        unknown = _line(process)
        assert unknown["error"]["code"] == -32601
        _send(
            process,
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "unknown", "arguments": {}}},
        )
        invalid_call = _line(process)
        assert invalid_call["error"]["code"] == -32602
        _send(process, {"jsonrpc": "2.0", "id": 5, "method": "shutdown", "params": {}})
        shutdown = _line(process)
        assert shutdown["id"] == 5 and shutdown["result"] is None
        _send(process, {"jsonrpc": "2.0", "method": "exit"})
        process.stdin.close()
        assert process.wait(timeout=2.0) == 0
        stderr = process.stderr.read() if process.stderr is not None else ""
        assert REAL_GROK not in stderr
        assert not stderr
        return {"tool_names": [tool["name"] for tool in tools], "responses": 5}
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=2.0)


def _call_message(request_id: int) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "tools/call",
        "params": {"name": "grok_review", "arguments": {"root": "/tmp", "prompt": "offline"}},
    }


def _injected_smoke() -> dict[str, Any]:
    cancelled = threading.Event()

    def cancellation_runner(mode: str, arguments: dict[str, str], token: Any) -> dict[str, Any]:
        while not token.is_cancelled():
            time.sleep(0.002)
        cancelled.set()
        return contracts.result_payload("error", "GROK_CANCELLED", None, None)

    output = io.StringIO()
    server.serve_stdio(
        io.StringIO(json.dumps(_call_message(10)) + "\n" + json.dumps({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 10}}) + "\n"),
        output,
        execute_fn=cancellation_runner,
    )
    cancellation_messages = [json.loads(line) for line in output.getvalue().splitlines()]
    assert cancelled.is_set()
    assert cancellation_messages[0]["result"]["structuredContent"]["code"] == "GROK_CANCELLED"

    child_deadline = 0.02
    cleanup_reserve = 0.08
    host_deadline = child_deadline + cleanup_reserve

    def timeout_runner(mode: str, arguments: dict[str, str], token: Any) -> dict[str, Any]:
        time.sleep(child_deadline * 1.5)
        return contracts.result_payload("error", "GROK_TIMEOUT", None, None)

    started = time.monotonic()
    output = io.StringIO()
    server.serve_stdio(
        io.StringIO(
            json.dumps(_call_message(11))
            + "\n"
            + json.dumps({"jsonrpc": "2.0", "id": 12, "method": "shutdown", "params": {}})
            + "\n"
            + json.dumps({"jsonrpc": "2.0", "method": "exit"})
            + "\n"
        ),
        output,
        execute_fn=timeout_runner,
    )
    elapsed = time.monotonic() - started
    timeout_messages = [json.loads(line) for line in output.getvalue().splitlines()]
    assert elapsed < host_deadline
    assert timeout_messages[0]["result"]["structuredContent"]["code"] == "GROK_TIMEOUT"

    disconnected = threading.Event()

    def disconnect_runner(mode: str, arguments: dict[str, str], token: Any) -> dict[str, Any]:
        while not token.is_cancelled():
            time.sleep(0.002)
        disconnected.set()
        return contracts.result_payload("error", "GROK_CANCELLED", None, None)

    output = io.StringIO()
    server.serve_stdio(io.StringIO(json.dumps(_call_message(13)) + "\n"), output, execute_fn=disconnect_runner)
    disconnect_messages = [json.loads(line) for line in output.getvalue().splitlines()]
    assert disconnected.is_set()
    assert disconnect_messages[0]["result"]["structuredContent"]["code"] == "GROK_CANCELLED"
    return {"cancellation": True, "timeout_elapsed_sec": round(elapsed, 4), "disconnect": True}


def main() -> None:
    evidence = {"handshake": _handshake_smoke(), "injected_lifecycle": _injected_smoke()}
    print(json.dumps(evidence, sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"mcp_smoke failed: {exc}") from exc
