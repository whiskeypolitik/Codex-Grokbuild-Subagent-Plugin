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
import threading
import time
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


class _DelayedPolicyProbe(_Probe):
    def __init__(self, readiness: Path) -> None:
        super().__init__()
        self.readiness = readiness

    def check(self, pid: int, root: Path, existing_file: Path) -> None:
        if not self.readiness.exists():
            raise runner.sandbox_pid.SandboxError("ACP_SANDBOX_ERROR", "sandbox policy is not ready")
        super().check(pid, root, existing_file)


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


def _run_fake(
    mode: str,
    root: Path,
    home: Path,
    *,
    frames: Path,
    descendant: Path,
    probe: _Probe,
    cancellation: runner.CancellationToken | None = None,
    capture: dict[str, object] | None = None,
) -> dict[str, object]:
    environment = {
        "HOME": os.fspath(home),
        "FAKE_ACP_MODE": mode,
        "FAKE_ACP_FRAMES": os.fspath(frames),
        "FAKE_ACP_DESCENDANT_PID": os.fspath(descendant),
        "FAKE_ACP_ENVIRONMENT": os.fspath(home / f"{mode}.env.json"),
        "FAKE_ACP_READY": os.fspath(home / f"{mode}.ready"),
    }
    fake_command = [sys.executable, os.fspath(FAKE_ACP), "agent", "--no-leader", "--always-approve", "stdio"]
    real_spawn = runner._spawn
    real_transport = runner.acp.SubprocessTransport

    def spawn(*args: object, **kwargs: object) -> object:
        process = real_spawn(*args, **kwargs)
        if capture is not None:
            capture["process"] = process
            try:
                capture["process_group"] = os.getpgid(process.pid)
            except OSError:
                capture["process_group"] = process.pid
        return process

    def make_transport(process: object) -> object:
        transport = real_transport(process)
        if capture is not None:
            capture["transport"] = transport
        return transport

    patches = [
        mock.patch.object(runner, "SANDBOX_EXEC", None),
        mock.patch.object(runner, "GROK_BIN", Path(sys.executable)),
        mock.patch.object(runner, "ACP_COMMAND", fake_command),
        mock.patch.object(runner, "_new_probe", return_value=probe),
        mock.patch.dict(os.environ, environment, clear=False),
    ]
    if capture is not None:
        patches.extend(
            [
                mock.patch.object(runner, "_spawn", side_effect=spawn),
                mock.patch.object(runner.acp, "SubprocessTransport", side_effect=make_transport),
            ]
        )
    with patches[0], patches[1], patches[2], patches[3], patches[4]:
        if capture is None:
            result = runner.execute("review", {"root": os.fspath(root), "prompt": "Inspect target."}, cancellation)
        else:
            with patches[5], patches[6]:
                result = runner.execute("review", {"root": os.fspath(root), "prompt": "Inspect target."}, cancellation)
    observed = json.loads((home / f"{mode}.env.json").read_text(encoding="utf-8"))
    assert observed["GROKBUILD_SUBAGENT_CHILD"] == "1"
    assert observed["GROK_SANDBOX"] == "read-only"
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


def _cleanup_evidence(capture: dict[str, object], descendant: Path) -> dict[str, bool]:
    process = capture.get("process")
    transport = capture.get("transport")
    streams = tuple(getattr(process, name, None) for name in ("stdin", "stdout", "stderr"))
    pipes_closed = bool(streams) and all(getattr(stream, "closed", False) for stream in streams)
    stderr_thread = getattr(transport, "_stderr_thread", None)
    stderr_reader_joined = stderr_thread is not None and not stderr_thread.is_alive()
    names = {thread.name for thread in threading.enumerate() if thread.is_alive()}
    lifecycle_threads_gone = not any(
        any(token in name.casefold() for token in ("acp", "watcher", "finalizer"))
        for name in names
    )
    group = capture.get("process_group")
    process_group_gone = not bool(group and runner.acp._group_alive(group))
    descendant_gone = not descendant.exists() or _pid_dead(int(descendant.read_text(encoding="ascii")))
    return {
        "pipes_closed": pipes_closed,
        "stderr_reader_joined": stderr_reader_joined,
        "lifecycle_threads_gone": lifecycle_threads_gone,
        "process_group_gone": process_group_gone,
        "descendant_gone": descendant_gone,
    }


def main() -> None:
    metadata = json.loads(MCP_PATH.read_text(encoding="utf-8"))
    config = metadata["mcpServers"]["grokbuild-subagent"]
    assert config["command"] == "./scripts/launch_server.sh"
    assert config["args"] == []
    assert config["cwd"] == "."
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

        extension = _run_fake(
            "extension_response",
            root,
            home,
            frames=home / "extension-response.ndjson",
            descendant=home / "extension-response.pid",
            probe=probe,
        )
        assert extension["outcome"] == "ok"

        delayed_probe = _DelayedPolicyProbe(home / "delayed_policy.ready")
        delayed = _run_fake(
            "delayed_policy",
            root,
            home,
            frames=home / "delayed-policy.ndjson",
            descendant=home / "delayed-policy.pid",
            probe=delayed_probe,
        )
        assert delayed["outcome"] == "ok"
        assert len(delayed_probe.calls) == 3

        bad_version = _run_fake(
            "bad_version",
            root,
            home,
            frames=home / "bad-version.ndjson",
            descendant=home / "bad-version.pid",
            probe=probe,
        )
        assert bad_version["outcome"] == "error" and bad_version["code"] == "ACP_PROTOCOL_ERROR"
        bad_id = _run_fake(
            "bad_id",
            root,
            home,
            frames=home / "bad-id.ndjson",
            descendant=home / "bad-id.pid",
            probe=probe,
        )
        assert bad_id["outcome"] == "error" and bad_id["code"] == "ACP_PROTOCOL_ERROR"

        cleanup_capture: dict[str, object] = {}
        cleanup_descendant = home / "cleanup-descendant.pid"
        cleanup = _run_fake(
            "success",
            root,
            home,
            frames=home / "cleanup.ndjson",
            descendant=cleanup_descendant,
            probe=probe,
            capture=cleanup_capture,
        )
        assert cleanup["outcome"] == "ok"
        cleanup_evidence = _cleanup_evidence(cleanup_capture, cleanup_descendant)
        assert all(cleanup_evidence.values()), cleanup_evidence

        second = _run_fake("projection", root, home, frames=frames, descendant=home / "descendant2.pid", probe=probe)
        assert second["outcome"] == "ok"
        assert all(set(event) == {"kind", "status"} for event in second["result"]["event_summaries"])

        permission = _run_fake("permission", root, home, frames=home / "permission.ndjson", descendant=home / "permission.pid", probe=probe)
        assert permission["outcome"] == "error" and permission["code"] == "ACP_POLICY_ERROR"
        permission_frames = [json.loads(line) for line in (home / "permission.ndjson").read_text(encoding="utf-8").splitlines()]
        assert sum(frame.get("method") == "session/cancel" for frame in permission_frames) == 1

        disconnect = _run_fake("disconnect", root, home, frames=home / "disconnect.ndjson", descendant=home / "disconnect.pid", probe=probe)
        assert disconnect["outcome"] == "error" and disconnect["code"] == "ACP_PROTOCOL_ERROR"

        cancellation_token = runner.CancellationToken()
        cancellation_holder: dict[str, object] = {}
        cancellation_capture: dict[str, object] = {}
        cancellation_frames = home / "cancelled.ndjson"
        cancellation_descendant = home / "cancelled.pid"

        def cancel_call() -> None:
            cancellation_holder["result"] = _run_fake(
                "timeout",
                root,
                home,
                frames=cancellation_frames,
                descendant=cancellation_descendant,
                probe=probe,
                cancellation=cancellation_token,
                capture=cancellation_capture,
            )

        cancellation_thread = threading.Thread(target=cancel_call, name="smoke-cancel-call")
        cancellation_thread.start()
        deadline = time.monotonic() + 5.0
        while (not cancellation_frames.exists() or len(cancellation_frames.read_bytes().splitlines()) < 3) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert cancellation_frames.exists()
        cancellation_token.cancel()
        cancellation_thread.join(10.0)
        assert not cancellation_thread.is_alive()
        cancelled = cancellation_holder["result"]
        assert cancelled["outcome"] == "error" and cancelled["code"] == "GROK_CANCELLED"
        cancelled_frames = [json.loads(line) for line in cancellation_frames.read_text(encoding="utf-8").splitlines()]
        assert sum(frame.get("method") == "session/cancel" for frame in cancelled_frames) == 1
        cancellation_evidence = _cleanup_evidence(cancellation_capture, cancellation_descendant)
        assert all(cancellation_evidence.values()), cancellation_evidence

        timeout_command = [sys.executable, os.fspath(FAKE_ACP), "agent", "--no-leader", "--always-approve", "stdio"]
        timeout_environment = {"HOME": os.fspath(home), "FAKE_ACP_MODE": "timeout", "FAKE_ACP_FRAMES": os.fspath(home / "timeout.ndjson"), "FAKE_ACP_DESCENDANT_PID": os.fspath(home / "timeout.pid")}
        with mock.patch.object(runner, "SANDBOX_EXEC", None), mock.patch.object(runner, "ACP_COMMAND", timeout_command), mock.patch.object(runner, "GROK_BIN", Path(sys.executable)), mock.patch.object(runner, "_new_probe", return_value=probe), mock.patch.object(runner, "MCP_TOOL_TIMEOUT_SEC", 0.5), mock.patch.object(runner, "DEFAULT_WALL_TIMEOUT_SEC", 0.2), mock.patch.object(runner, "CLEANUP_RESERVE_SEC", 0.3), mock.patch.dict(os.environ, timeout_environment, clear=False):
            timeout = runner.execute("review", {"root": os.fspath(root), "prompt": "Inspect target."})
        assert timeout["outcome"] == "error" and timeout["code"] == "GROK_TIMEOUT"

        result = {
            "handshake": _server_handshake(),
            "acp": {
                "review_checks": len(probe.calls),
                "success": True,
                "extension_response": extension["outcome"],
                "delayed_policy": delayed["outcome"],
                "permission": permission["code"],
                "disconnect": disconnect["code"],
                "timeout": timeout["code"],
                "bad_version": bad_version["code"],
                "bad_id": bad_id["code"],
                "cancelled": cancelled["code"],
                "cleanup": cleanup_evidence,
            },
        }
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    finally:
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"mcp_smoke failed: {exc}") from exc
