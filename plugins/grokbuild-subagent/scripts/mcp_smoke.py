#!/opt/homebrew/bin/python3
"""Offline ACP/MCP smoke; it never invokes the real Grok executable."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
MCP_PATH = PLUGIN_ROOT / ".mcp.json"
FAKE_ACP = PLUGIN_ROOT / "tests" / "fixtures" / "fake_grok_acp.py"
sys.path.insert(0, str(PLUGIN_ROOT))

from bridge import contracts, runner, server  # noqa: E402


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", os.fspath(root), *args], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class _Probe:
    def __init__(self) -> None:
        self.calls: list[tuple[int, str, str]] = []

    def check(self, pid: int, root: Path, existing_file: Path) -> None:
        os.kill(pid, 0)
        self.calls.append((pid, os.fspath(root), os.fspath(existing_file)))


def _server_handshake() -> dict[str, object]:
    output = io.StringIO()
    transcript = "".join(
        json.dumps(message, separators=(",", ":")) + "\n"
        for message in (
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 3, "method": "shutdown", "params": {}},
            {"jsonrpc": "2.0", "method": "exit"},
        )
    )
    server.serve_stdio(io.StringIO(transcript), output, execute_fn=lambda *_: contracts.result_payload("error", "INVALID_INPUT", None, None))
    messages = [json.loads(line) for line in output.getvalue().splitlines()]
    assert [message["id"] for message in messages] == [1, 2, 3]
    tools = messages[1]["result"]["tools"]
    assert [tool["name"] for tool in tools] == ["grok_review", "grok_task"]
    return {"tool_names": [tool["name"] for tool in tools], "responses": len(messages)}


def _run_fake(mode: str, root: Path, home: Path, *, frames: Path, descendant: Path, probe: _Probe) -> dict[str, object]:
    environment = {
        "HOME": os.fspath(home),
        "FAKE_ACP_MODE": mode,
        "FAKE_ACP_FRAMES": os.fspath(frames),
        "FAKE_ACP_DESCENDANT_PID": os.fspath(descendant),
        "FAKE_ACP_ENVIRONMENT": os.fspath(home / f"{mode}.env.json"),
    }
    fake_command = [sys.executable, os.fspath(FAKE_ACP), "agent", "--no-leader", "--always-approve", "stdio"]
    with mock.patch.object(runner, "GROK_BIN", Path(sys.executable)), mock.patch.object(runner, "ACP_COMMAND", fake_command), mock.patch.object(runner, "_new_probe", return_value=probe), mock.patch.dict(os.environ, environment, clear=False):
        result = runner.execute("review", {"root": os.fspath(root), "prompt": "Inspect target."})
    observed = json.loads((home / f"{mode}.env.json").read_text(encoding="utf-8"))
    assert observed == {"GROKBUILD_SUBAGENT_CHILD": "1", "GROK_SANDBOX": "read-only"}
    return result


def _assert_wire_frames(path: Path) -> None:
    frames = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert frames[0] == {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": 1,
            "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
            "clientInfo": {"name": "grokbuild-subagent", "version": "0.1.0"},
        },
    }
    assert frames[1] == {"jsonrpc": "2.0", "id": 2, "method": "session/new", "params": {"cwd": frames[1]["params"]["cwd"], "additionalDirectories": [], "mcpServers": []}}
    assert frames[2]["jsonrpc"] == "2.0" and frames[2]["id"] == 3 and frames[2]["method"] == "session/prompt"
    assert frames[2]["params"]["prompt"] == [{"type": "text", "text": "Execution mode: review. Inspect only; do not modify the repository.\n\nInspect target."}]


def _pid_dead(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except (OSError, ProcessLookupError):
        return True
    return False


def main() -> None:
    metadata = json.loads(MCP_PATH.read_text(encoding="utf-8"))
    config = metadata["mcpServers"]["grokbuild-subagent"]
    assert config["command"] == "/opt/homebrew/bin/python3"
    assert config["args"] == ["-m", "bridge.server"]
    assert config["tools"]["grok_review"]["approval_mode"] == "approve"
    assert config["tools"]["grok_task"]["approval_mode"] == "prompt"

    root = Path(tempfile.mkdtemp(prefix="grokbuild-acp-smoke-root-", dir="/private/tmp"))
    home = Path(tempfile.mkdtemp(prefix="grokbuild-acp-smoke-home-", dir="/private/tmp"))
    try:
        _git(root, "init", "-q")
        _git(root, "config", "user.email", "acp-smoke@example.invalid")
        _git(root, "config", "user.name", "ACP Smoke")
        (root / "target.txt").write_text("before\n", encoding="utf-8")
        _git(root, "add", "target.txt")
        _git(root, "commit", "-qm", "seed")
        frames = home / "frames.ndjson"
        descendant = home / "descendant.pid"
        probe = _Probe()
        first = _run_fake("success", root, home, frames=frames, descendant=descendant, probe=probe)
        assert first["outcome"] == "ok"
        assert first["result"]["final_message"] == "done"
        assert first["result"]["changed_files"] == []
        assert len(probe.calls) == 3
        assert first["artifacts"]["result"].startswith(os.fspath(home))
        assert descendant.exists() and _pid_dead(int(descendant.read_text(encoding="ascii")))
        _assert_wire_frames(frames)

        second = _run_fake("projection", root, home, frames=frames, descendant=home / "descendant2.pid", probe=probe)
        assert second["outcome"] == "ok"
        assert all(set(event) == {"kind", "status"} for event in second["result"]["event_summaries"])

        permission = _run_fake("permission", root, home, frames=home / "permission.ndjson", descendant=home / "permission.pid", probe=probe)
        assert permission["outcome"] == "error" and permission["code"] == "ACP_POLICY_ERROR"
        permission_frames = [json.loads(line) for line in (home / "permission.ndjson").read_text(encoding="utf-8").splitlines()]
        assert sum(frame.get("method") == "session/cancel" for frame in permission_frames) == 1

        disconnect = _run_fake("disconnect", root, home, frames=home / "disconnect.ndjson", descendant=home / "disconnect.pid", probe=probe)
        assert disconnect["outcome"] == "error" and disconnect["code"] == "ACP_PROTOCOL_ERROR"

        timeout_command = [sys.executable, os.fspath(FAKE_ACP), "agent", "--no-leader", "--always-approve", "stdio"]
        timeout_environment = {"HOME": os.fspath(home), "FAKE_ACP_MODE": "timeout", "FAKE_ACP_FRAMES": os.fspath(home / "timeout.ndjson"), "FAKE_ACP_DESCENDANT_PID": os.fspath(home / "timeout.pid")}
        with mock.patch.object(runner, "ACP_COMMAND", timeout_command), mock.patch.object(runner, "GROK_BIN", Path(sys.executable)), mock.patch.object(runner, "_new_probe", return_value=probe), mock.patch.object(runner, "MCP_TOOL_TIMEOUT_SEC", 0.5), mock.patch.object(runner, "DEFAULT_WALL_TIMEOUT_SEC", 0.2), mock.patch.object(runner, "CLEANUP_RESERVE_SEC", 0.3), mock.patch.dict(os.environ, timeout_environment, clear=False):
            timeout = runner.execute("review", {"root": os.fspath(root), "prompt": "Inspect target."})
        assert timeout["outcome"] == "error" and timeout["code"] == "GROK_TIMEOUT"

        result = {"handshake": _server_handshake(), "acp": {"review_checks": len(probe.calls), "success": True, "permission": permission["code"], "disconnect": disconnect["code"], "timeout": timeout["code"]}}
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    finally:
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"mcp_smoke failed: {exc}") from exc
