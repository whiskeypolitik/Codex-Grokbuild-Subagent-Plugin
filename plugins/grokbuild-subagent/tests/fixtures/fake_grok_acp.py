#!/opt/homebrew/bin/python3
"""Small deterministic ACP v1 peer used only by offline Gate 2 tests."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path


MODE = os.environ.get("FAKE_ACP_MODE", "success")
FRAMES = Path(os.environ.get("FAKE_ACP_FRAMES", "/private/tmp/fake-acp-frames.ndjson"))
DESCENDANT = Path(os.environ.get("FAKE_ACP_DESCENDANT_PID", "/private/tmp/fake-acp-descendant.pid"))
ENVIRONMENT = os.environ.get("FAKE_ACP_ENVIRONMENT")
READY = Path(os.environ.get("FAKE_ACP_READY", "/private/tmp/fake-acp-ready"))
SESSION_ID = "runtime-session" if MODE == "non_default" else "session-1"


def send(frame: dict[str, object]) -> None:
    raw = json.dumps(frame, separators=(",", ":"), ensure_ascii=True)
    sys.stdout.write(raw + "\n")
    sys.stdout.flush()


def read() -> dict[str, object] | None:
    line = sys.stdin.buffer.readline()
    if not line:
        return None
    return json.loads(line)


def record(frame: dict[str, object]) -> None:
    FRAMES.parent.mkdir(parents=True, exist_ok=True)
    with FRAMES.open("a", encoding="utf-8") as handle:
        json.dump(frame, handle, separators=(",", ":"), ensure_ascii=True)
        handle.write("\n")


def main() -> int:
    if ENVIRONMENT:
        Path(ENVIRONMENT).write_text(
            json.dumps(
                {
                    "GROK_SANDBOX": os.environ.get("GROK_SANDBOX"),
                    "GROKBUILD_SUBAGENT_CHILD": os.environ.get("GROKBUILD_SUBAGENT_CHILD"),
                },
                sort_keys=True,
            ),
            encoding="utf-8",
        )
    initialize = read()
    if initialize is None:
        return 0
    record(initialize)
    if MODE == "oversized_frame":
        sys.stdout.write("x" * 262145 + "\n")
        sys.stdout.flush()
        time.sleep(5)
        return 0
    if MODE == "stderr_over":
        sys.stderr.write("e" * 262145)
        sys.stderr.flush()
        time.sleep(5)
        return 0
    if MODE == "delayed_policy":
        time.sleep(0.05)
        READY.parent.mkdir(parents=True, exist_ok=True)
        READY.write_text("ready", encoding="utf-8")
    if MODE == "bad_id":
        send({"jsonrpc": "2.0", "id": 99, "result": {"protocolVersion": 1}})
    elif MODE == "bad_version":
        send({"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 2}})
    elif MODE == "float_version":
        send({"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1.0}})
    else:
        send({"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}})
    session_new = read()
    if session_new is None:
        return 0
    record(session_new)
    send({"jsonrpc": "2.0", "id": 2, "result": {"sessionId": SESSION_ID}})
    prompt = read()
    if prompt is None:
        return 0
    record(prompt)
    if MODE == "extension_response":
        send({
            "jsonrpc": "2.0",
            "id": "grok-extension-1",
            "result": {"opaque": {"value": "ignored"}},
        })
        send({"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}})
        sys.stdin.buffer.read()
        return 0
    if MODE == "non_json_constant":
        sys.stdout.write(
            '{"jsonrpc":"2.0","method":"extension/notice","params":{"private":{"value":NaN}}}\n'
        )
        sys.stdout.write('{"jsonrpc":"2.0","id":3,"result":{"stopReason":"end_turn"}}\n')
        sys.stdout.flush()
        sys.stdin.buffer.read()
        return 0
    if MODE in {"disconnect", "eof"}:
        return 0
    if MODE == "hang":
        cancellation = read()
        if cancellation is not None:
            record(cancellation)
        time.sleep(60)
        return 0
    if MODE == "delayed_success":
        time.sleep(0.05)
    if MODE in {"permission", "permission_null"}:
        permission_id: int | str | None = None if MODE == "permission_null" else "permission-1"
        send({
            "jsonrpc": "2.0",
            "id": permission_id,
            "method": "session/request_permission",
            "params": {
                "sessionId": SESSION_ID,
                "toolCall": {"toolCallId": "tool-1"},
                "options": [{"optionId": "allow", "name": "Allow once", "kind": "allow_once"}],
            },
        })
        while True:
            frame = read()
            if frame is None:
                return 0
            record(frame)
            if frame.get("method") == "session/cancel":
                response = {"jsonrpc": "2.0", "id": permission_id, "result": {"outcome": {"outcome": "cancelled"}}}
                record(response)
                send({
                    "jsonrpc": "2.0",
                    "method": "session/update",
                    "params": {
                        "sessionId": SESSION_ID,
                        "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "post-cancel"}},
                    },
                })
                send({"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "cancelled"}})
                return 0
    if MODE in {"permission_bad_status", "permission_bad_kind", "permission_bad_title"}:
        tool_call = {"toolCallId": "tool-1"}
        if MODE == "permission_bad_status":
            tool_call["status"] = "invented"
        elif MODE == "permission_bad_kind":
            tool_call["kind"] = "invented"
        else:
            tool_call["title"] = 7
        send({
            "jsonrpc": "2.0",
            "id": "permission-1",
            "method": "session/request_permission",
            "params": {
                "sessionId": SESSION_ID,
                "toolCall": tool_call,
                "options": [{"optionId": "allow", "name": "Allow once", "kind": "allow_once"}],
            },
        })
        while True:
            frame = read()
            if frame is None:
                return 0
            record(frame)
            if frame.get("method") == "session/cancel":
                send({"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "cancelled"}})
                return 0
    if MODE == "malformed_permission":
        send({
            "jsonrpc": "2.0",
            "id": "permission-1",
            "method": "session/request_permission",
            "params": {
                "sessionId": SESSION_ID,
                "toolCall": {},
                "options": [{"optionId": "allow"}],
            },
        })
        while True:
            frame = read()
            if frame is None:
                return 0
            record(frame)
            if frame.get("method") == "session/cancel":
                send({"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "cancelled"}})
                return 0
    if MODE == "unknown_request":
        send({"jsonrpc": "2.0", "id": "reverse-1", "method": "session/unknown", "params": {}})
        response = read()
        if response is not None:
            record(response)
        time.sleep(5)
        return 0
    if MODE == "projection":
        send({
            "jsonrpc": "2.0",
            "method": "extension/notice",
            "params": {"ignored": "private"},
        })
        send({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": SESSION_ID,
                "update": {
                    "sessionUpdate": "plan",
                    "entries": [{"content": "private", "priority": "low", "status": "pending"}],
                },
            },
        })
        send({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": SESSION_ID,
                "update": {"sessionUpdate": "tool_call_update", "toolCallId": "tool-1", "status": "failed"},
            },
        })
        send({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": SESSION_ID,
                "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "safe"}},
            },
        })
        send({"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}})
        sys.stdin.buffer.read()
        return 0
    if MODE == "official_updates":
        updates = [
            {"sessionUpdate": "user_message_chunk", "content": {"type": "text", "text": "user"}},
            {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "private"}},
            {"sessionUpdate": "available_commands_update", "availableCommands": []},
            {"sessionUpdate": "current_mode_update", "currentModeId": "default"},
            {"sessionUpdate": "config_option_update", "configOptions": []},
            {"sessionUpdate": "session_info_update", "title": "private"},
            {"sessionUpdate": "usage_update", "used": 1, "size": 2},
            {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "done"}},
        ]
        for update in updates:
            send({
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {"sessionId": SESSION_ID, "update": update},
            })
        send({"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}})
        sys.stdin.buffer.read()
        return 0
    if MODE in {"malformed_tool_call", "malformed_tool_update", "malformed_plan", "malformed_content"}:
        if MODE == "malformed_tool_call":
            update = {"sessionUpdate": "tool_call", "status": "pending"}
        elif MODE == "malformed_tool_update":
            update = {"sessionUpdate": "tool_call_update", "status": "completed"}
        elif MODE == "malformed_plan":
            update = {"sessionUpdate": "plan", "entries": [{"content": "private"}]}
        else:
            update = {"sessionUpdate": "agent_message_chunk", "content": [{"type": "text", "text": "safe"}]}
        send({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {"sessionId": SESSION_ID, "update": update},
        })
        send({"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}})
        sys.stdin.buffer.read()
        return 0
    if MODE.startswith("malformed_resource_"):
        if MODE == "malformed_resource_empty":
            resource = {}
        elif MODE == "malformed_resource_missing_uri":
            resource = {"text": "private"}
        elif MODE == "malformed_resource_bad_text":
            resource = {"uri": "file:///x", "text": 7}
        else:
            resource = {"uri": "file:///x", "blob": 7}
        send({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": SESSION_ID,
                "update": {
                    "sessionUpdate": "agent_message_chunk",
                    "content": {"type": "resource", "resource": resource},
                },
            },
        })
        send({"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}})
        sys.stdin.buffer.read()
        return 0
    if MODE == "invalid_discriminator":
        send({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": SESSION_ID,
                "update": {"sessionUpdate": "invalid_extension"},
            },
        })
        send({"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}})
        sys.stdin.buffer.read()
        return 0
    if MODE in {"invalid_tool_status", "explicit_unknown_status"}:
        send({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": SESSION_ID,
                "update": {
                    "sessionUpdate": "tool_call",
                    "toolCallId": "tool-1",
                    "title": "Reading configuration file",
                    "status": "not-official" if MODE == "invalid_tool_status" else "unknown",
                },
            },
        })
        if MODE == "explicit_unknown_status":
            send({"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}})
            sys.stdin.buffer.read()
        return 0
    if MODE == "invalid_stop_reason":
        send({"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "invented"}})
        sys.stdin.buffer.read()
        return 0
    if MODE == "bad_bool_id":
        send({"jsonrpc": "2.0", "id": True, "result": {"stopReason": "end_turn"}})
        return 0
    if MODE == "bad_fractional_id":
        send({"jsonrpc": "2.0", "id": 3.5, "result": {"stopReason": "end_turn"}})
        return 0
    if MODE == "bad_large_id":
        send({"jsonrpc": "2.0", "id": 2**63, "result": {"stopReason": "end_turn"}})
        return 0
    try:
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        DESCENDANT.write_text(str(child.pid), encoding="utf-8")
    except OSError:
        child = None
    send({
        "jsonrpc": "2.0",
        "method": "session/update",
        "params": {
            "sessionId": SESSION_ID,
            "update": {
                "sessionUpdate": "agent_message_chunk",
                "content": {"type": "text", "text": "done"},
            },
        },
    })
    if MODE == "stderr_late":
        send({"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}})
        time.sleep(0.05)
        sys.stderr.write("e" * 262145)
        sys.stderr.flush()
        sys.stdin.buffer.read()
        return 0
    send({
        "jsonrpc": "2.0",
        "method": "session/update",
        "params": {
            "sessionId": SESSION_ID,
            "update": {
                "sessionUpdate": "tool_call",
                "toolCallId": "tool-1",
                "title": "Reading configuration file",
                "kind": "read",
                "status": "completed",
            },
        },
    })
    send({"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}})
    # Keep both pipes open until the client closes stdin, exercising cleanup.
    sys.stdin.buffer.read()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
