# GrokBuild ACP Bridge Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the plain-output Grok child with one fresh standard-library Python ACP v1 session per MCP call while preserving the exact two-tool MCP surface, approval policy, filesystem/worktree safety, private artifacts, and bounded lifecycle.

**Architecture:** Add one cohesive `bridge/acp.py` client that speaks ACP v1 NDJSON JSON-RPC over a bidirectional child stdio stream. Migrate contracts and runner atomically to an ACP-derived result, keep server/metadata boundaries narrow, and use a deterministic fake ACP peer for every offline transport and lifecycle test. ACP negotiation, sandbox proof, recursion checks, permission policy, and Git-derived facts all fail closed.

**Tech Stack:** `/opt/homebrew/bin/python3`, Python standard library only in production, `subprocess`, `threading`, `queue`, `json`, `fcntl`, Git, `unittest`, the fixed executable `/Users/andrewgordon/.grok/bin/grok`, Codex MCP metadata, and local plugin-creator cachebuster/validator helpers.

## Global Constraints

- Repository is `/Users/andrewgordon/Projects/grok-codex-plugin`, branch `main`, expected starting commit `73b244241a0c071a3b527ad35a90f5a7c93a72f6`; all commits are local; no remote, push, pull request, or publication.
- Production bridge runs with `/opt/homebrew/bin/python3` and imports only the Python standard library.
- Public MCP surface remains exactly `grok_review` and `grok_task`; `.mcp.json` remains `grok_review: approve` (zero host prompts) and `grok_task: prompt` (exactly one host approval before child launch).
- ACP fully replaces the plain child. No legacy output path, output-format flag, JSON/streaming-JSON intermediate, five-header report, prose parser, compatibility layer, or fallback may remain.
- Every call launches exactly one fresh `/Users/andrewgordon/.grok/bin/grok agent --no-leader --always-approve stdio` child and one fresh ACP session; no bridge-managed persistent sessions.
- Review sets child environment `GROK_SANDBOX=read-only`; task removes inherited `GROK_SANDBOX`; neither mode passes a sandbox argv flag.
- No tool allowlists, deny flags, capability filters, web/MCP/memory/subagent disablers, or internal turn cap may be added. Grok's complete normal capabilities remain available.
- Review roots are canonical existing directories and are rejected beneath `/Users/andrewgordon/.grok`, `/tmp`, `/var/tmp`, `/private/tmp`, `/private/var/tmp`, `/private/var/folders`, or `/var/folders`.
- Review sends no `session/prompt` until a new matching `ProfileApplied` event proves `profile=read-only`, `enforced=true`, canonical workspace, and `platform=macos/seatbelt`; missing, stale, malformed, ambiguous, or uncorrelated proof returns `ACP_SANDBOX_ERROR`.
- Task roots are canonical, existing, clean linked worktrees and are validated again immediately before spawn; the bridge never creates, resets, cleans, stashes, deletes, or promotes worktrees.
- Exact lifecycle constants are `DEFAULT_WALL_TIMEOUT_SEC = 240`, `CLEANUP_RESERVE_SEC = 60`, `TERMINATION_GRACE_SEC = 5`, and `MCP_TOOL_TIMEOUT_SEC = 300`, with `240 + 60 == 300`.
- Private artifacts stay below `$HOME/Library/Application Support/grokbuild-subagent/runs`; run directories are `0700`, files are `0600`, raw ACP frames/stderr/prompts/environment/secrets never leave private artifacts.
- Exact failure codes are `INVALID_INPUT`, `INVALID_ROOT`, `INVALID_WORKTREE`, `ARTIFACT_ERROR`, `GROK_EXEC_ERROR`, `GROK_TIMEOUT`, `GROK_CANCELLED`, `GROK_EXIT_ERROR`, `ACP_NEGOTIATION_ERROR`, `ACP_CAPABILITY_ERROR`, `ACP_PROTOCOL_ERROR`, `ACP_POLICY_ERROR`, `ACP_SANDBOX_ERROR`, and `ACP_OVERFLOW_ERROR`; `GROK_REPORT_ERROR` is removed.
- Public results use only typed ACP completion, safe event summaries, Git-derived changed files, and safe artifact paths; status/files/tests are never inferred from agent prose.
- `session/request_permission` is never surfaced as a user prompt. Under `--always-approve` it is a typed `ACP_POLICY_ERROR`; cancellation answers pending permission requests with ACP's cancelled outcome before local termination.
- Child process groups are created with `start_new_session=True`; cancellation/timeout/disconnect sends one ACP cancel when possible, TERM, KILL after the five-second grace, and waits for reaping before the 300-second host deadline.
- Recursion filtering removes only the exact server name `grokbuild-subagent` from `session/new.mcpServers`, preserves every other entry, and fails closed if initialize metadata independently advertises that exact name.
- Evidence source for external reuse is `/private/tmp/grokbuild-subagent-sdd/acp-external-reuse-audit-sol.md`; external commit is `336d904959c191d42864c2f37fc57c534ac55573`; no external code is copied or ported.
- Use one Luna Max writer at a time, then a fresh Sol High audit. Critical/Important findings are remediated by a fresh Luna Max writer and re-reviewed by a fresh Sol High reviewer. Do not use Terra.
- Do not modify `/Users/andrewgordon/Documents/Local AI TPS Optimization` or create implementation files under `/Users/andrewgordon/plugins`.
- Run plugin commands from `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent` unless a command gives an absolute path.

---

## Responsibility map

| File | Owner and boundary |
|---|---|
| `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/acp.py` | One child/session, NDJSON JSON-RPC framing, ID correlation, initialize/session/prompt, reverse requests, event projection, stop mapping, and protocol bounds. |
| `bridge/contracts.py` | Input bounds, typed failure set, `ChangedFile`, `EventSummary`, `ACPCompletion`, `result_payload`, artifact-path validation, and safe final-message projection. |
| `bridge/runner.py` | Root/worktree validation, version probe, private run files, Git snapshots, exact env/argv, deadlines, process-group cleanup, and ACP orchestration. |
| `bridge/server.py` | Exactly two MCP descriptors, one active call, host cancellation/disconnect, and safe JSON-RPC result serialization. |
| `tests/fixtures/fake_grok_acp.py` | Fake ACP agent peer with valid, reordered, reverse-request, malformed, overflow, EOF, and cancellation scenarios; no prose-report behavior. |
| `tests/test_contracts.py` | Structured contract/failure/bounds tests and legacy-token absence assertions. |
| `tests/test_acp.py` | Transport/correlation/state/handshake/update/policy/cancel/EOF/overflow tests. |
| `tests/test_runner.py` | Root/worktree/artifact/lifecycle migration, env/argv, sandbox-event proof, Git-derived files, and fake-child cleanup. |
| `tests/test_server.py` | MCP surface, cancellation/disconnect, typed result, and one-active-call behavior. |
| `scripts/check_plugin_policy.py` | Static source scan for forbidden legacy path/restrictions and observable MCP transport metadata checks. |
| `README.md` and `tests/test_docs.py` | ACP policy, offline/install/cachebuster/live-acceptance instructions and assertions. |
| `docs/superpowers/specs/2026-07-10-grok-codex-plugin-repository-design.md` and `docs/superpowers/plans/2026-07-10-grokbuild-mcp-subagent-bridge.md` | Historical top notices only; bodies remain unchanged. |

The focused `acp.py` module is intentionally not split into a transport
package, policy engine, or extension layer. The fake peer is a test fixture,
not production code.

### Task 1: Migrate contracts to structured ACP results

**Files:**

- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/contracts.py`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_contracts.py`

**Interfaces:**

- `parse_tool_input(value: object) -> ToolInput` remains the exact public input validator.
- Add `ChangedFile(path: str, kind: Literal["added", "modified", "deleted", "renamed", "untracked"])`.
- Add `EventSummary(kind: Literal["agent_message", "tool_call", "tool_update", "plan"], status: Literal["pending", "in_progress", "completed", "failed", "unknown"], title: str)`.
- Add `ACPCompletion(completion: Literal["completed"], stop_reason: Literal["end_turn"], final_message: str | None, event_summaries: tuple[EventSummary, ...], changed_files: tuple[ChangedFile, ...])`.
- Replace `Report` with `ACPCompletion`; remove `REPORT_STATUSES`, `REPORT_HEADERS`, `build_prompt`, `_header_value`, and `parse_report`.
- `result_payload(outcome: Literal["ok", "error"], code: str | None, result: ACPCompletion | None, artifacts: Mapping[str, object] | None) -> dict[str, object]` enforces success/error invariants.
- Add `safe_final_message(text: str) -> str | None` and `parse_git_status(raw: bytes) -> tuple[ChangedFile, ...]`; both fail with `ACP_OVERFLOW_ERROR` on their exact bounds.

- [ ] **Step 1: Write the failing contract tests.** Replace report fixtures with this complete shape and absence checks:

```python
import inspect
import unittest

from bridge import contracts


class StructuredContractTests(unittest.TestCase):
    def test_failure_codes_and_legacy_symbols(self) -> None:
        expected = {
            "INVALID_INPUT", "INVALID_ROOT", "INVALID_WORKTREE", "ARTIFACT_ERROR",
            "GROK_EXEC_ERROR", "GROK_TIMEOUT", "GROK_CANCELLED", "GROK_EXIT_ERROR",
            "ACP_NEGOTIATION_ERROR", "ACP_CAPABILITY_ERROR", "ACP_PROTOCOL_ERROR",
            "ACP_POLICY_ERROR", "ACP_SANDBOX_ERROR", "ACP_OVERFLOW_ERROR",
        }
        self.assertEqual(contracts.FAILURE_CODES, frozenset(expected))
        source = inspect.getsource(contracts)
        for forbidden in ("GROK_REPORT_ERROR", "parse_report", "build_prompt", "REPORT_HEADERS", "STATUS: DONE"):
            self.assertNotIn(forbidden, source)

    def test_success_payload_has_only_structured_fields(self) -> None:
        result = contracts.ACPCompletion(
            completion="completed",
            stop_reason="end_turn",
            final_message="done",
            event_summaries=(contracts.EventSummary("tool_call", "completed", "Read file"),),
            changed_files=(contracts.ChangedFile("src/a.py", "modified"),),
        )
        payload = contracts.result_payload("ok", None, result, {"run_dir": "/private/run"})
        self.assertEqual(payload["outcome"], "ok")
        self.assertIsNone(payload["code"])
        self.assertEqual(payload["result"]["stop_reason"], "end_turn")
        self.assertEqual(payload["result"]["changed_files"][0]["path"], "src/a.py")
        self.assertNotIn("report", payload)

    def test_errors_have_no_result_and_pre_run_errors_have_no_artifacts(self) -> None:
        self.assertEqual(
            contracts.result_payload("error", "ACP_PROTOCOL_ERROR", None, {"run_dir": "/private/run"})["result"],
            None,
        )
        self.assertRaises(
            contracts.BridgeFailure,
            contracts.result_payload,
            "error", "INVALID_ROOT", None, {"run_dir": "/private/run"},
        )

    def test_safe_message_rejects_secret_markers_and_bounds(self) -> None:
        self.assertEqual(contracts.safe_final_message("Authorization: Bearer secret"), None)
        with self.assertRaises(contracts.BridgeFailure) as raised:
            contracts.safe_final_message("x" * (contracts.MAX_FINAL_MESSAGE_CHARS + 1))
        self.assertEqual(raised.exception.code, "ACP_OVERFLOW_ERROR")

    def test_git_status_parser_maps_only_relative_paths(self) -> None:
        raw = b" M src/a.py\0A  src/b.py\0?? new.txt\0 D old.txt\0"
        files = contracts.parse_git_status(raw)
        self.assertEqual(
            files,
            (
                contracts.ChangedFile("src/a.py", "modified"),
                contracts.ChangedFile("src/b.py", "added"),
                contracts.ChangedFile("new.txt", "untracked"),
                contracts.ChangedFile("old.txt", "deleted"),
            ),
        )


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the focused tests and record the expected failure.**

Run:

```text
/opt/homebrew/bin/python3 -m unittest -v tests.test_contracts
```

Expected: FAIL because `ACPCompletion`, `ChangedFile`, `EventSummary`, and
`safe_final_message` do not yet exist and the old report contract is still
present.

- [ ] **Step 3: Implement the minimal structured contracts.** Replace the report section of `contracts.py` with this complete implementation shape:

```python
MAX_FRAME_BYTES = 262144
MAX_TRANSCRIPT_BYTES = 1048576
MAX_FINAL_MESSAGE_CHARS = 8192
MAX_EVENT_TITLE_CHARS = 256
MAX_EVENT_SUMMARIES = 128
MAX_CHANGED_FILES = 1024
MAX_CHANGED_PATH_CHARS = 4096

FAILURE_CODES = frozenset({
    "INVALID_INPUT", "INVALID_ROOT", "INVALID_WORKTREE", "ARTIFACT_ERROR",
    "GROK_EXEC_ERROR", "GROK_TIMEOUT", "GROK_CANCELLED", "GROK_EXIT_ERROR",
    "ACP_NEGOTIATION_ERROR", "ACP_CAPABILITY_ERROR", "ACP_PROTOCOL_ERROR",
    "ACP_POLICY_ERROR", "ACP_SANDBOX_ERROR", "ACP_OVERFLOW_ERROR",
})

@dataclass(frozen=True)
class ChangedFile:
    path: str
    kind: Literal["added", "modified", "deleted", "renamed", "untracked"]

@dataclass(frozen=True)
class EventSummary:
    kind: Literal["agent_message", "tool_call", "tool_update", "plan"]
    status: Literal["pending", "in_progress", "completed", "failed", "unknown"]
    title: str

@dataclass(frozen=True)
class ACPCompletion:
    completion: Literal["completed"]
    stop_reason: Literal["end_turn"]
    final_message: str | None
    event_summaries: tuple[EventSummary, ...]
    changed_files: tuple[ChangedFile, ...]

def safe_final_message(text: str) -> str | None:
    if not isinstance(text, str):
        raise BridgeFailure("ACP_PROTOCOL_ERROR", "final message is not text")
    if len(text) > MAX_FINAL_MESSAGE_CHARS:
        raise BridgeFailure("ACP_OVERFLOW_ERROR", "final message exceeds bound")
    if any(ord(char) < 32 and char not in "\n\t" for char in text):
        raise BridgeFailure("ACP_PROTOCOL_ERROR", "final message contains a control character")
    lowered = text.lower()
    markers = ("authorization:", "bearer ", "api_key=", "api-key=", "xai-", "sk-", "begin private key")
    return None if any(marker in lowered for marker in markers) else text

def parse_git_status(raw: bytes) -> tuple[ChangedFile, ...]:
    if not isinstance(raw, bytes) or len(raw) > MAX_TRANSCRIPT_BYTES:
        raise BridgeFailure("ACP_OVERFLOW_ERROR", "git status exceeds bound")
    fields = raw.split(b"\0")
    result: list[ChangedFile] = []
    seen: set[str] = set()
    index = 0
    while index < len(fields):
        field = fields[index]
        if not field:
            index += 1
            continue
        if len(field) < 4 or field[2:3] != b" ":
            raise BridgeFailure("ACP_PROTOCOL_ERROR", "invalid porcelain status record")
        xy = field[:2].decode("ascii", "strict")
        path = field[3:].decode("utf-8", "strict")
        if "R" in xy:
            index += 1
            if index >= len(fields) or not fields[index]:
                raise BridgeFailure("ACP_PROTOCOL_ERROR", "rename record has no destination")
            path = fields[index].decode("utf-8", "strict")
        if not path or path.startswith("/") or "\x00" in path or len(path) > MAX_CHANGED_PATH_CHARS:
            raise BridgeFailure("ACP_PROTOCOL_ERROR", "invalid changed path")
        if path in seen:
            raise BridgeFailure("ACP_PROTOCOL_ERROR", "duplicate changed path")
        seen.add(path)
        if len(result) >= MAX_CHANGED_FILES:
            raise BridgeFailure("ACP_OVERFLOW_ERROR", "changed-file count exceeds bound")
        if "?" in xy:
            kind = "untracked"
        elif "D" in xy:
            kind = "deleted"
        elif "A" in xy:
            kind = "added"
        elif "R" in xy:
            kind = "renamed"
        else:
            kind = "modified"
        result.append(ChangedFile(path, kind))
        index += 1
    return tuple(result)
```

The implementation must also retain the existing exact input and artifact
path validators, update imports to `typing.Literal`, and serialize only the
fields named in `ACPCompletion`.

- [ ] **Step 4: Run focused and static checks.**

```text
/opt/homebrew/bin/python3 -m unittest -v tests.test_contracts
/opt/homebrew/bin/python3 - <<'PY'
from pathlib import Path
source = Path("bridge/contracts.py").read_text(encoding="utf-8")
for token in ("GROK_REPORT_ERROR", "parse_report", "build_prompt", "REPORT_HEADERS", "STATUS: DONE"):
    assert token not in source, token
print("contract legacy scan: PASS")
PY
```

Expected: all contract tests pass and the scan prints
`contract legacy scan: PASS`.

- [ ] **Step 5: Commit the contract migration.**

```text
git add bridge/contracts.py tests/test_contracts.py
git commit -m "refactor: replace report contract with ACP result"
```

Expected: one local commit and a clean worktree for the files owned by this
task. Report `STATUS`, `FILES_CHANGED`, `TESTS_RUN`, `RESULT`, `CONCERNS`, and
`COMMIT` to the coordinator, then wait for a fresh Sol High review.

### Task 2: Add the fake ACP peer and bounded JSON-RPC transport

**Files:**

- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/acp.py`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/fixtures/fake_grok_acp.py`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_acp.py`

**Interfaces:**

- `ACPTransport(process: subprocess.Popen[bytes], transcript: Callable[[bytes], None], deadline: float)` owns one reader thread, one writer lock, monotonic request IDs, and pending response queues.
- `ACPTransport.request(method: str, params: Mapping[str, object]) -> Mapping[str, object]` sends one bounded JSON-RPC request and waits for its correlated response.
- `ACPTransport.cancel_pending_permissions() -> None` answers each pending `session/request_permission` with `{"outcome":{"outcome":"cancelled"}}`.
- `ACPTransport.close() -> None` closes stdin, joins the reader, and leaves no pending request.
- `sanitize_mcp_servers(entries: Sequence[Mapping[str, object]]) -> tuple[dict[str, object], ...]` removes only exact self name and preserves all other entries.

- [ ] **Step 1: Write the failing transport tests.**

```python
import json
import subprocess
import sys
import time
import unittest
from pathlib import Path

from bridge.acp import ACPTransport, sanitize_mcp_servers
from bridge.contracts import BridgeFailure

FIXTURE = Path(__file__).parent / "fixtures" / "fake_grok_acp.py"


class TransportTests(unittest.TestCase):
    def spawn(self, mode: str = "echo") -> subprocess.Popen[bytes]:
        return subprocess.Popen(
            [sys.executable, str(FIXTURE), mode],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )

    def test_ids_are_correlated_when_notifications_precede_response(self) -> None:
        process = self.spawn("echo")
        transport = ACPTransport(process, lambda frame: None, time.monotonic() + 5.0)
        try:
            response = transport.request("test/echo", {"value": "ok"})
            self.assertEqual(response["value"], "ok")
            self.assertEqual(transport.request_count, 1)
        finally:
            transport.close()
            process.wait(timeout=2.0)

    def test_unknown_response_id_is_protocol_failure(self) -> None:
        process = self.spawn("unknown-id")
        transport = ACPTransport(process, lambda frame: None, time.monotonic() + 5.0)
        with self.assertRaises(BridgeFailure) as raised:
            transport.request("test/echo", {"value": "bad"})
        self.assertEqual(raised.exception.code, "ACP_PROTOCOL_ERROR")
        transport.close()
        process.wait(timeout=2.0)

    def test_exact_self_filter_preserves_other_servers(self) -> None:
        entries = (
            {"name": "grokbuild-subagent", "command": "self"},
            {"name": "filesystem", "command": "fs", "args": ["--safe"]},
            {"name": "grokbuild-subagent-copy", "command": "copy"},
        )
        self.assertEqual(
            sanitize_mcp_servers(entries),
            (entries[1], entries[2]),
        )


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the focused tests and observe the expected failure.**

```text
/opt/homebrew/bin/python3 -m unittest -v tests.test_acp.TransportTests
```

Expected: FAIL with `ModuleNotFoundError: No module named 'bridge.acp'`.

- [ ] **Step 3: Implement the fake peer with complete mode handling.** The fixture must be executable as a child and must support these modes: `echo`, `unknown-id`, `initialize`, `updates`, `permission`, `cancel`, `malformed`, `overflow`, `eof`, and `exit-nonzero`. Its transport loop is:

```python
#!/usr/bin/env python3
import json
import sys


def send(value: object) -> None:
    sys.stdout.write(json.dumps(value, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def main() -> int:
    mode = sys.argv[1]
    for line in sys.stdin:
        if mode == "malformed":
            sys.stdout.write("not-json\n")
            sys.stdout.flush()
            return 0
        request = json.loads(line)
        request_id = request.get("id")
        if mode == "unknown-id":
            send({"jsonrpc": "2.0", "id": 999, "result": {"value": "wrong"}})
            return 0
        if mode == "overflow":
            send({"jsonrpc": "2.0", "id": request_id, "result": {"value": "x" * 300000}})
            return 0
        if mode == "permission":
            send({"jsonrpc": "2.0", "id": 88, "method": "session/request_permission", "params": {"sessionId": "s", "toolCall": {"toolCallId": "t"}, "options": []}})
            continue
        if mode == "eof":
            return 0
        if mode == "exit-nonzero":
            return 7
        send({"jsonrpc": "2.0", "method": "test/notification", "params": {"seen": True}})
        send({"jsonrpc": "2.0", "id": request_id, "result": {"value": request.get("params", {}).get("value", "ok")}})
        if mode == "cancel":
            return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Implement bounded framing and correlation in `bridge/acp.py`.**

```python
class BoundedTranscript:
    def __init__(self, write_frame: Callable[[bytes], None]) -> None:
        self._write_frame = write_frame
        self.total_bytes = 0
        self.lock = threading.Lock()

    def append(self, frame: bytes) -> None:
        if len(frame) > MAX_FRAME_BYTES:
            raise BridgeFailure("ACP_OVERFLOW_ERROR", "ACP frame exceeds bound")
        with self.lock:
            if self.total_bytes + len(frame) > MAX_TRANSCRIPT_BYTES:
                raise BridgeFailure("ACP_OVERFLOW_ERROR", "ACP transcript exceeds bound")
            self.total_bytes += len(frame)
            self._write_frame(frame)


class ACPTransport:
    def __init__(self, process: subprocess.Popen[bytes], transcript: Callable[[bytes], None], deadline: float) -> None:
        self.process = process
        self.transcript = transcript
        self.deadline = deadline
        self.next_id = 1
        self.request_count = 0
        self.pending: dict[int, queue.Queue[object]] = {}
        self.pending_methods: dict[int, str] = {}
        self.reverse_pending: set[int] = set()
        self.lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.closed = threading.Event()
        self.on_reverse_message: Callable[[Mapping[str, object]], None] = lambda message: None
        self.reader = threading.Thread(target=self._read_loop, name="grok-acp-reader", daemon=True)
        self.reader.start()

    def request(self, method: str, params: Mapping[str, object]) -> Mapping[str, object]:
        with self.lock:
            request_id = self.next_id
            self.next_id += 1
            reply: queue.Queue[object] = queue.Queue(maxsize=1)
            self.pending[request_id] = reply
            self.pending_methods[request_id] = method
        message = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": dict(params)}
        self._send(message)
        self.request_count += 1
        remaining = max(0.0, self.deadline - time.monotonic())
        try:
            value = reply.get(timeout=remaining)
        except queue.Empty as exc:
            raise BridgeFailure("GROK_TIMEOUT", "ACP response deadline expired") from exc
        if isinstance(value, BridgeFailure):
            raise value
        if not isinstance(value, Mapping):
            raise BridgeFailure("ACP_PROTOCOL_ERROR", "ACP response is not an object")
        return value

    def _send(self, value: Mapping[str, object]) -> None:
        encoded = (json.dumps(value, separators=(",", ":")) + "\n").encode("utf-8")
        if len(encoded) > MAX_FRAME_BYTES:
            raise BridgeFailure("ACP_OVERFLOW_ERROR", "outgoing ACP frame exceeds bound")
        with self.write_lock:
            if self.process.stdin is None:
                raise BridgeFailure("ACP_PROTOCOL_ERROR", "ACP stdin is closed")
            self.process.stdin.write(encoded)
            self.process.stdin.flush()

    def _read_loop(self) -> None:
        assert self.process.stdout is not None
        for raw_line in iter(self.process.stdout.readline, b""):
            if len(raw_line) > MAX_FRAME_BYTES:
                self._fail_all(BridgeFailure("ACP_OVERFLOW_ERROR", "incoming ACP frame exceeds bound"))
                return
            try:
                self.transcript(raw_line)
            except BridgeFailure as failure:
                self._fail_all(failure)
                return
            try:
                message = json.loads(raw_line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._fail_all(BridgeFailure("ACP_PROTOCOL_ERROR", "invalid ACP JSON frame"))
                return
            self._dispatch(message)
        if not self.closed.is_set():
            self._fail_all(BridgeFailure("ACP_PROTOCOL_ERROR", "ACP peer reached EOF"))

    def _dispatch(self, message: object) -> None:
        if not isinstance(message, Mapping) or message.get("jsonrpc") != "2.0":
            self._fail_all(BridgeFailure("ACP_PROTOCOL_ERROR", "invalid JSON-RPC message"))
            return
        if "id" in message and ("result" in message or "error" in message):
            request_id = message["id"]
            with self.lock:
                reply = self.pending.pop(request_id, None) if isinstance(request_id, int) else None
                self.pending_methods.pop(request_id, None) if isinstance(request_id, int) else None
            if reply is None:
                self._fail_all(BridgeFailure("ACP_PROTOCOL_ERROR", "unknown or duplicate response id"))
                return
            if "error" in message:
                reply.put(BridgeFailure("ACP_PROTOCOL_ERROR", "ACP peer returned an error"))
            else:
                reply.put(message.get("result"))
            return
        if isinstance(message.get("method"), str):
            if isinstance(message.get("id"), int):
                with self.lock:
                    self.reverse_pending.add(message["id"])
            self.on_reverse_message(message)
            return
        self._fail_all(BridgeFailure("ACP_PROTOCOL_ERROR", "unclassified JSON-RPC message"))

    def _fail_all(self, failure: BridgeFailure) -> None:
        with self.lock:
            replies = tuple(self.pending.values())
            self.pending.clear()
            self.pending_methods.clear()
        for reply in replies:
            reply.put(failure)

    def cancel_pending_permissions(self) -> None:
        for request_id in tuple(self.reverse_pending):
            self._send({"jsonrpc": "2.0", "id": request_id, "result": {"outcome": {"outcome": "cancelled"}}})
            with self.lock:
                self.reverse_pending.discard(request_id)

    def finish_reverse_request(self, request_id: int) -> None:
        with self.lock:
            self.reverse_pending.discard(request_id)

    def close(self) -> None:
        self.closed.set()
        if self.process.stdin is not None:
            self.process.stdin.close()
        self.reader.join(timeout=1.0)
        self._fail_all(BridgeFailure("ACP_PROTOCOL_ERROR", "ACP transport closed"))
```

`on_reverse_message` is assigned by `ACPClient` in Task 3. The worker must
ensure all exceptions from the reader are delivered to pending requests and
never leak raw frame text in a public exception.

- [ ] **Step 5: Run transport tests and commit.**

```text
/opt/homebrew/bin/python3 -m unittest -v tests.test_acp.TransportTests
git add bridge/acp.py tests/fixtures/fake_grok_acp.py tests/test_acp.py
git commit -m "test: add bounded ACP transport fixture"
```

Expected: all transport tests pass, no fake child remains, and one local
commit is created. Obtain the fresh Sol High review before Task 3.

### Task 3: Implement initialize/session flow and event projection

**Files:**

- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/acp.py`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/fixtures/fake_grok_acp.py`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_acp.py`

**Interfaces:**

- `ACPClient(process, root, mode, deadline, transcript) -> None`.
- `ACPClient.run(prompt: str, mcp_servers: Sequence[Mapping[str, object]]) -> ACPCompletion`.
- `ACPClient.cancel() -> None` and `ACPClient.close() -> None` are idempotent.
- `project_update(update: Mapping[str, object]) -> None` records bounded safe summaries and private message chunks.
- `map_stop_reason(value: object, cancelled: bool) -> tuple[str, str | None]` returns completion/code mapping.

- [ ] **Step 1: Add failing handshake/projection tests.**

```python
class SessionFlowTests(unittest.TestCase):
    def test_initialize_session_prompt_and_updates(self) -> None:
        process = self.spawn("updates")
        client = ACPClient(process, Path("/repo"), "task", time.monotonic() + 5.0, lambda frame: None)
        completion = client.run("inspect and verify", ())
        self.assertEqual(completion.completion, "completed")
        self.assertEqual(completion.stop_reason, "end_turn")
        self.assertEqual(completion.final_message, "verified")
        self.assertEqual(completion.event_summaries[0].kind, "tool_call")
        client.close()
        process.wait(timeout=2.0)

    def test_wrong_protocol_version_is_negotiation_error_before_prompt(self) -> None:
        process = self.spawn("bad-version")
        client = ACPClient(process, Path("/repo"), "task", time.monotonic() + 5.0, lambda frame: None)
        with self.assertRaises(BridgeFailure) as raised:
            client.run("prompt", ())
        self.assertEqual(raised.exception.code, "ACP_NEGOTIATION_ERROR")
        self.assertEqual(process.wait(timeout=2.0), 0)

    def test_permission_request_is_policy_failure_without_inner_prompt(self) -> None:
        process = self.spawn("permission")
        client = ACPClient(process, Path("/repo"), "task", time.monotonic() + 5.0, lambda frame: None)
        with self.assertRaises(BridgeFailure) as raised:
            client.run("prompt", ())
        self.assertEqual(raised.exception.code, "ACP_POLICY_ERROR")
        client.close()
        process.wait(timeout=2.0)
```

- [ ] **Step 2: Run and observe failure.**

```text
/opt/homebrew/bin/python3 -m unittest -v tests.test_acp.SessionFlowTests
```

Expected: FAIL because `ACPClient`, `project_update`, and stop mapping are not
implemented and the fixture does not yet emit lifecycle frames.

- [ ] **Step 3: Extend the fake peer with exact ACP lifecycle frames.** For `updates`, respond to `initialize` with protocol `1`, capabilities mapping, and `_meta.mcpServers`; respond to `session/new` with `sessionId`; on `session/prompt`, emit one `session/update` tool call, one `agent_message_chunk` with `verified`, and a prompt result with `stopReason: end_turn`. For `bad-version`, return protocol `99`. For `permission`, send `session/request_permission` while prompt is pending and record the client's cancelled response in a file passed by `FAKE_ACP_RECORD`.

- [ ] **Step 4: Implement session state and projection.** Use these concrete methods inside `ACPClient`:

```python
def __init__(self, process: subprocess.Popen[bytes], root: Path, mode: str, deadline: float, transcript: Callable[[bytes], None]) -> None:
    self.root = root
    self.mode = mode
    self.deadline = deadline
    self.session_id: str | None = None
    self.cancel_requested = False
    self.message_chunks: list[str] = []
    self.event_summaries: list[EventSummary] = []
    self.transport = ACPTransport(process, transcript, deadline)
    self.transport.on_reverse_message = self._on_reverse_message

def run(self, prompt: str, mcp_servers: Sequence[Mapping[str, object]]) -> ACPCompletion:
    self._state = "INITIALIZING"
    initialized = self.transport.request("initialize", {
        "protocolVersion": 1,
        "clientCapabilities": {},
        "clientInfo": {"name": "grokbuild-subagent", "version": "1"},
    })
    protocol_version = initialized.get("protocolVersion")
    if protocol_version not in (1, "1"):
        raise BridgeFailure("ACP_NEGOTIATION_ERROR", "unsupported ACP protocol version")
    capabilities = initialized.get("agentCapabilities")
    if not isinstance(capabilities, Mapping):
        capabilities = initialized.get("capabilities")
    if not isinstance(capabilities, Mapping):
        raise BridgeFailure("ACP_CAPABILITY_ERROR", "agent capabilities are missing")
    check_discovered_self(initialized)
    self._state = "SESSION_CREATING"
    session = self.transport.request("session/new", {
        "cwd": str(self.root),
        "mcpServers": [dict(entry) for entry in sanitize_mcp_servers(mcp_servers)],
    })
    session_id = session.get("sessionId")
    if not isinstance(session_id, str) or not session_id:
        raise BridgeFailure("ACP_CAPABILITY_ERROR", "session/new returned no session id")
    self.session_id = session_id
    self._state = "PROMPTING"
    prompt_result = self.transport.request("session/prompt", {
        "sessionId": session_id,
        "prompt": [{"type": "text", "text": prompt}],
    })
    reason = prompt_result.get("stopReason")
    completion, code = map_stop_reason(reason, self.cancel_requested)
    if code is not None:
        raise BridgeFailure(code, "ACP prompt did not complete")
    if completion != "completed":
        raise BridgeFailure("ACP_PROTOCOL_ERROR", "unexpected completion state")
    return ACPCompletion(
        completion="completed",
        stop_reason="end_turn",
        final_message=safe_final_message("".join(self.message_chunks)),
        event_summaries=tuple(self.event_summaries),
        changed_files=(),
    )

def _on_reverse_message(self, message: Mapping[str, object]) -> None:
    method = message.get("method")
    if method == "session/update":
        params = message.get("params")
        if not isinstance(params, Mapping) or params.get("sessionId") != self.session_id:
            raise BridgeFailure("ACP_PROTOCOL_ERROR", "session/update session id mismatch")
        update = params.get("update")
        if not isinstance(update, Mapping):
            raise BridgeFailure("ACP_PROTOCOL_ERROR", "session/update has no object")
        self.project_update(update)
        return
    if method == "session/request_permission":
        request_id = message.get("id")
        if isinstance(request_id, int):
            self.transport._send({"jsonrpc": "2.0", "id": request_id, "result": {"outcome": {"outcome": "cancelled"}}})
            self.transport.finish_reverse_request(request_id)
        self.cancel_requested = True
        raise BridgeFailure("ACP_POLICY_ERROR", "unexpected inner permission request")
    if isinstance(method, str) and method.startswith("x.ai/") and "id" not in message:
        return
    if "id" in message:
        request_id = message["id"]
        self.transport._send({"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": "Method not found"}})
    raise BridgeFailure("ACP_PROTOCOL_ERROR", "unsupported ACP reverse request")

def project_update(self, update: Mapping[str, object]) -> None:
    name = update.get("sessionUpdate")
    if not isinstance(name, str):
        raise BridgeFailure("ACP_PROTOCOL_ERROR", "session update name is missing")
    if name == "agent_message_chunk":
        content = update.get("content")
        if isinstance(content, Mapping) and isinstance(content.get("text"), str):
            next_size = sum(len(chunk) for chunk in self.message_chunks) + len(content["text"])
            if next_size > MAX_FINAL_MESSAGE_CHARS:
                raise BridgeFailure("ACP_OVERFLOW_ERROR", "final message exceeds bound")
            self.message_chunks.append(content["text"])
        return
    if name == "agent_thought_chunk":
        return
    if name in {"tool_call", "tool_call_update", "plan"}:
        title = update.get("title") if isinstance(update.get("title"), str) else ""
        status = update.get("status") if update.get("status") in {"pending", "in_progress", "completed", "failed", "unknown"} else "unknown"
        if len(title) > MAX_EVENT_TITLE_CHARS or len(self.event_summaries) >= MAX_EVENT_SUMMARIES:
            raise BridgeFailure("ACP_OVERFLOW_ERROR", "event summary bound exceeded")
        kind = "tool_call" if name == "tool_call" else "tool_update" if name == "tool_call_update" else "plan"
        self.event_summaries.append(EventSummary(kind, status, title))
        return

def map_stop_reason(value: object, cancelled: bool) -> tuple[str, str | None]:
    if value == "end_turn":
        return "completed", None
    if value == "cancelled":
        return "cancelled", "GROK_CANCELLED" if cancelled else "ACP_PROTOCOL_ERROR"
    if value in {"max_tokens", "max_turns", "refusal"}:
        return "incomplete", "ACP_POLICY_ERROR"
    return "unknown", "ACP_PROTOCOL_ERROR"
```

The actual implementation wires `transport.on_reverse_message` to
`_on_reverse_message`, serializes unknown extension notifications privately,
and uses a lock to ensure a prompt response and cancellation produce one
terminal decision.

- [ ] **Step 5: Run ACP tests and commit.**

```text
/opt/homebrew/bin/python3 -m unittest -v tests.test_acp
git add bridge/acp.py tests/fixtures/fake_grok_acp.py tests/test_acp.py
git commit -m "feat: implement ACP session flow and event projection"
```

Expected: all ACP tests pass, including reverse request handling and no raw
frame in raised messages. Obtain a fresh Sol High review.

### Task 4: Add review sandbox proof, task launch policy, and recursion checks

**Files:**

- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/acp.py`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/runner.py`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_acp.py`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_runner.py`

**Interfaces:**

- `child_launch(mode: Literal["review", "task"]) -> tuple[list[str], dict[str, str]]` returns the exact command/env contract.
- `reject_writable_review_root(root: Path) -> None` raises `ACP_SANDBOX_ERROR` for every writable exception.
- `SandboxProof(event_path: Path, lock_file: IO[str], root: Path, launch_time: datetime, offset: int)` and `wait_for_profile_applied(proof: SandboxProof, deadline: float) -> None` implement fail-closed event proof.
- `check_discovered_self(initialize_result: Mapping[str, object]) -> None` raises `ACP_POLICY_ERROR` only for exact self name.

- [ ] **Step 1: Write failing policy tests.**

```python
import io
from datetime import datetime, timezone

class LaunchPolicyTests(unittest.TestCase):
    def test_review_and_task_environment_contract(self) -> None:
        review_argv, review_env = runner.child_launch("review")
        task_argv, task_env = runner.child_launch("task")
        self.assertEqual(review_argv, ["/Users/andrewgordon/.grok/bin/grok", "agent", "--no-leader", "--always-approve", "stdio"])
        self.assertEqual(task_argv, review_argv)
        self.assertEqual(review_env["GROK_SANDBOX"], "read-only")
        self.assertNotIn("GROK_SANDBOX", task_env)
        for argv in (review_argv, task_argv):
            self.assertFalse(any(arg.startswith("--output-format") for arg in argv))
            self.assertNotIn("--sandbox", argv)

    def test_every_writable_review_exception_is_rejected(self) -> None:
        roots = [Path.home() / ".grok", Path("/tmp"), Path("/var/tmp"), Path("/private/tmp"), Path("/private/var/tmp"), Path("/private/var/folders"), Path("/var/folders")]
        for root in roots:
            with self.subTest(root=root):
                with self.assertRaises(BridgeFailure) as raised:
                    runner.reject_writable_review_root(root / "fixture")
                self.assertEqual(raised.exception.code, "ACP_SANDBOX_ERROR")

    def test_profile_event_must_match_new_offset_workspace_and_enforcement(self) -> None:
        proof = acp.SandboxProof(Path("/sandbox-events.jsonl"), io.StringIO(), Path("/non-temp/review"), datetime.now(timezone.utc), 100)
        event = {"event_type": "ProfileApplied", "profile": "read-only", "enforced": True, "workspace": "/non-temp/review", "platform": "macos/seatbelt", "timestamp": proof.launch_time.isoformat()}
        self.assertTrue(acp.match_profile_event(event, proof, 101))
        self.assertFalse(acp.match_profile_event(event | {"enforced": False}, proof, 101))
        other = acp.SandboxProof(Path("/sandbox-events.jsonl"), io.StringIO(), Path("/other"), proof.launch_time, 100)
        self.assertFalse(acp.match_profile_event(event, other, 101))

    def test_initialize_self_metadata_fails_but_lookalike_survives(self) -> None:
        acp.check_discovered_self({"_meta": {"mcpServers": [{"name": "grokbuild-subagent-copy"}]}})
        with self.assertRaises(BridgeFailure) as raised:
            acp.check_discovered_self({"_meta": {"mcpServers": [{"name": "grokbuild-subagent"}]}})
        self.assertEqual(raised.exception.code, "ACP_POLICY_ERROR")
```

- [ ] **Step 2: Run the focused tests and observe failure.**

```text
/opt/homebrew/bin/python3 -m unittest -v tests.test_runner.LaunchPolicyTests tests.test_acp.LaunchPolicyTests
```

Expected: FAIL because the new launch, root, sandbox-event, and metadata
functions do not exist.

- [ ] **Step 3: Implement exact launch and root policy.**

```python
WRITABLE_REVIEW_ROOTS = tuple(
    path.resolve(strict=False)
    for path in (
        Path.home() / ".grok", Path("/tmp"), Path("/var/tmp"), Path("/private/tmp"),
        Path("/private/var/tmp"), Path("/private/var/folders"), Path("/var/folders"),
    )
)

def child_launch(mode: str) -> tuple[list[str], dict[str, str]]:
    if mode not in {"review", "task"}:
        raise BridgeFailure("INVALID_INPUT", "mode must be review or task")
    env = os.environ.copy()
    if mode == "review":
        env["GROK_SANDBOX"] = "read-only"
    else:
        env.pop("GROK_SANDBOX", None)
    return [GROK_BIN, "agent", "--no-leader", "--always-approve", "stdio"], env

def reject_writable_review_root(root: Path) -> None:
    canonical = root.expanduser().resolve(strict=False)
    if any(canonical == base or canonical.is_relative_to(base) for base in WRITABLE_REVIEW_ROOTS):
        raise BridgeFailure("ACP_SANDBOX_ERROR", "review root is writable under read-only profile")

def check_discovered_self(initialize_result: Mapping[str, object]) -> None:
    meta = initialize_result.get("_meta")
    if not isinstance(meta, Mapping):
        return
    servers = meta.get("mcpServers")
    if not isinstance(servers, list):
        return
    for server in servers:
        if isinstance(server, Mapping) and server.get("name") == "grokbuild-subagent":
            raise BridgeFailure("ACP_POLICY_ERROR", "child metadata exposes the bridge itself")
```

- [ ] **Step 4: Implement event proof with lock, offset, and timestamp checks.** Use `$HOME/.grok/sandbox-events.jsonl` and `$HOME/.grok/sandbox-events.lock`; reject any malformed line, duplicate matching candidate, old offset, wrong workspace/profile/platform, or `enforced` value other than JSON `true`. Hold `fcntl.flock(lock_file, LOCK_EX)` from offset capture through proof. A 10-second timeout returns `ACP_SANDBOX_ERROR` without calling `session/prompt`.

```python
import fcntl
import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import IO, Mapping

@dataclass(frozen=True)
class SandboxProof:
    event_path: Path
    lock_file: IO[str]
    root: Path
    launch_time: datetime
    offset: int

def match_profile_event(event: object, proof: SandboxProof, event_offset: int) -> bool:
    if event_offset <= proof.offset or not isinstance(event, Mapping):
        return False
    timestamp = event.get("timestamp")
    if not isinstance(timestamp, str):
        return False
    try:
        event_time = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError:
        return False
    if event_time < proof.launch_time or event_time > datetime.now(timezone.utc) + timedelta(seconds=1):
        return False
    return (
        event.get("event_type") == "ProfileApplied"
        and event.get("profile") == "read-only"
        and event.get("enforced") is True
        and event.get("workspace") == str(proof.root)
        and event.get("platform") == "macos/seatbelt"
    )

def prepare_sandbox_proof(root: Path) -> SandboxProof:
    event_path = Path.home() / ".grok" / "sandbox-events.jsonl"
    lock_path = Path.home() / ".grok" / "sandbox-events.lock"
    lock_file = lock_path.open("a+", encoding="utf-8")
    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
    offset = event_path.stat().st_size if event_path.exists() else 0
    return SandboxProof(event_path, lock_file, root, datetime.now(timezone.utc), offset)

def wait_for_profile_applied(proof: SandboxProof, deadline: float) -> None:
    proof_deadline = min(deadline, time.monotonic() + 10.0)
    while time.monotonic() < proof_deadline:
        matches = 0
        if proof.event_path.exists():
            with proof.event_path.open("rb") as stream:
                stream.seek(proof.offset)
                while True:
                    offset = stream.tell()
                    line = stream.readline()
                    if not line:
                        break
                    try:
                        event = json.loads(line.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise BridgeFailure("ACP_SANDBOX_ERROR", "sandbox event log is malformed") from exc
                    if match_profile_event(event, proof, offset):
                        matches += 1
        if matches == 1:
            return
        if matches > 1:
            raise BridgeFailure("ACP_SANDBOX_ERROR", "sandbox event correlation is ambiguous")
        time.sleep(0.05)
    raise BridgeFailure("ACP_SANDBOX_ERROR", "matching ProfileApplied event was not observed")
```

The runner calls `proof = prepare_sandbox_proof(root)` before `Popen`, calls
`wait_for_profile_applied(proof, deadline)` after spawn and before ACP prompt,
then closes `proof.lock_file` in `finally`; no concurrent bridge review can
claim the same append-only event.

- [ ] **Step 5: Run exact policy tests and commit.**

```text
/opt/homebrew/bin/python3 -m unittest -v tests.test_runner.LaunchPolicyTests tests.test_acp.LaunchPolicyTests
git add bridge/acp.py bridge/runner.py tests/test_acp.py tests/test_runner.py
git commit -m "feat: enforce ACP launch and sandbox policy"
```

Expected: launch argv contains only `agent --no-leader --always-approve stdio`,
review env sets the profile, task env removes it, writable exceptions fail,
and exact self metadata fails. Obtain a fresh Sol High review.

### Task 5: Integrate ACP into the runner and delete the plain/report path

**Files:**

- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/runner.py`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/server.py`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_runner.py`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_server.py`

**Interfaces:**

- Preserve `execute(mode: str, tool_input: object, cancellation: object | None = None) -> dict[str, object]`.
- Replace `grok_argv`, `_build_prompt_bytes`, `build_prompt`, `parse_report`, and any five-header/report branches with `child_launch`, `ACPClient.run`, and `result_payload`.
- Add `git_snapshot(root: Path, deadline: float) -> tuple[ChangedFile, ...]` and `merge_git_facts(before: tuple[ChangedFile, ...], after: tuple[ChangedFile, ...]) -> tuple[ChangedFile, ...]`.
- `server._safe_payload(value: object) -> dict[str, object]` accepts only the new `ACPCompletion` fields and never constructs a report.

- [ ] **Step 1: Add failing integration/static tests.**

```python
class ACPRunnerIntegrationTests(unittest.TestCase):
    def test_fake_acp_success_returns_structured_completion_and_git_files(self) -> None:
        result = self.execute_fake_acp("updates", mode="task")
        self.assertEqual(result["outcome"], "ok")
        self.assertIsNone(result["code"])
        self.assertEqual(result["result"]["completion"], "completed")
        self.assertNotIn("report", result)
        self.assertIn("changed_files", result["result"])

    def test_source_contains_no_plain_or_report_path(self) -> None:
        source = "\n".join(Path(path).read_text(encoding="utf-8") for path in ("bridge/contracts.py", "bridge/runner.py", "bridge/server.py"))
        forbidden = ("--output-format plain", "--output-format json", "--output-format streaming-json", "build_prompt", "parse_report", "REPORT_HEADERS", "STATUS: DONE", "fallback")
        for token in forbidden:
            self.assertNotIn(token, source)

    def test_task_validation_runs_again_immediately_before_spawn(self) -> None:
        calls: list[str] = []
        self.run_with_validation_hook(lambda: calls.append("revalidated"))
        self.assertEqual(calls, ["revalidated"])
```

- [ ] **Step 2: Run and observe failure.**

```text
/opt/homebrew/bin/python3 -m unittest -v tests.test_runner.ACPRunnerIntegrationTests
```

Expected: FAIL because runner still invokes the top-level output child and
server still serializes `Report`.

- [ ] **Step 3: Implement ACP orchestration and Git-independent result assembly.** The central runner branch must have this complete shape:

```python
def execute(mode: str, tool_input: object, cancellation: object | None = None) -> dict[str, object]:
    parsed = parse_tool_input(tool_input)
    root = validate_review_root(parsed.root) if mode == "review" else validate_linked_worktree(parsed.root)
    run_dir = create_run()
    artifacts = artifact_paths(run_dir)
    deadline = time.monotonic() + DEFAULT_WALL_TIMEOUT_SEC
    before = git_snapshot(root, deadline)
    version = probe_version(deadline)
    if mode == "review":
        reject_writable_review_root(root)
    if mode == "task":
        validate_linked_worktree(root, deadline=deadline)
    argv, environment = child_launch(mode)
    proof: SandboxProof | None = None
    process: subprocess.Popen[bytes] | None = None
    client: ACPClient | None = None
    payload: dict[str, object]
    try:
        if mode == "review":
            proof = prepare_sandbox_proof(root)
        process = subprocess.Popen(
            argv,
            cwd=str(root),
            env=environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            start_new_session=True,
        )
        token = cancellation if cancellation is not None else CancellationToken()
        token.register_process_group(os.getpgid(process.pid))
        transcript = PrivateTranscript(artifacts["transcript"])
        client = ACPClient(process, root, mode, deadline, transcript)
        if proof is not None:
            wait_for_profile_applied(proof, deadline)
        completion = client.run(parsed.prompt, ())
        completion = dataclasses.replace(completion, changed_files=git_snapshot(root, deadline))
        if process.wait(timeout=max(0.0, deadline - time.monotonic())) != 0:
            raise BridgeFailure("GROK_EXIT_ERROR", "ACP child exited non-zero")
        payload = result_payload("ok", None, completion, artifacts)
    except BridgeFailure as failure:
        if client is not None:
            client.cancel()
        if process is not None:
            terminate_and_reap(process, os.getpgid(process.pid), failure.code == "GROK_TIMEOUT", time.monotonic() + CLEANUP_RESERVE_SEC)
        payload = result_payload("error", failure.code, None, artifacts)
    except OSError:
        payload = result_payload("error", "GROK_EXEC_ERROR", None, artifacts)
    finally:
        if client is not None:
            client.close()
        if proof is not None:
            proof.lock_file.close()
        write_private_result(artifacts["result"], payload)
        write_private_provenance(artifacts["provenance"], mode, root, argv, version, process.returncode)
    return payload
```

The implementation must replace the shown conceptual helpers with concrete
existing runner functions, preserve the fixed cleanup reserve, capture
bounded stderr privately, and never include prompt/child output in `payload`.
`git_snapshot` uses `git status --porcelain=v1 -z`; it does not read agent
claims.

- [ ] **Step 4: Update server safe serialization.** `_safe_payload` must construct `ACPCompletion` only from the exact fields `completion`, `stop_reason`, `final_message`, `event_summaries`, and `changed_files`; malformed values map to `ARTIFACT_ERROR`. It must return `isError: true` only for `outcome == "error"` and never echo an exception string.

```python
def _safe_payload(value: object) -> dict[str, object]:
    if not isinstance(value, Mapping):
        return result_payload("error", "ARTIFACT_ERROR", None, None)
    if value.get("outcome") == "error":
        return result_payload("error", value.get("code"), None, value.get("artifacts"))
    if value.get("outcome") != "ok" or value.get("code") is not None:
        return result_payload("error", "ARTIFACT_ERROR", None, None)
    raw = value.get("result")
    if not isinstance(raw, Mapping):
        return result_payload("error", "ARTIFACT_ERROR", None, None)
    try:
        completion = ACPCompletion(
            completion=raw["completion"],
            stop_reason=raw["stop_reason"],
            final_message=raw["final_message"],
            event_summaries=tuple(EventSummary(**item) for item in raw["event_summaries"]),
            changed_files=tuple(ChangedFile(**item) for item in raw["changed_files"]),
        )
    except (KeyError, TypeError, ValueError, BridgeFailure):
        return result_payload("error", "ARTIFACT_ERROR", None, None)
    return result_payload("ok", None, completion, value.get("artifacts"))
```

- [ ] **Step 5: Run integration and absence tests.**

```text
/opt/homebrew/bin/python3 -m unittest -v tests.test_runner.ACPRunnerIntegrationTests tests.test_server
```

Expected: fake ACP success returns a structured completion, task revalidates,
and all forbidden source tokens are absent.

- [ ] **Step 6: Commit the atomic migration.**

```text
git add bridge/runner.py bridge/server.py tests/test_runner.py tests/test_server.py
git commit -m "refactor: route runner and MCP server through ACP"
```

Expected: one local commit containing no legacy runner/report implementation;
obtain a fresh Sol High review before lifecycle hardening.

### Task 6: Complete cancellation, deadlines, bounds, artifacts, and cleanup

**Files:**

- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/acp.py`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/runner.py`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/fixtures/fake_grok_acp.py`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_acp.py`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_runner.py`

**Interfaces:**

- `terminate_and_reap(process: subprocess.Popen[bytes], process_group: int, timed_out: bool, deadline: float) -> None` sends TERM, waits five seconds, sends KILL, and waits for `poll() is not None`.
- `read_bounded(stream: BinaryIO, maximum: int, deadline: float) -> bytes` returns bounded bytes or raises `ACP_OVERFLOW_ERROR`.
- `PrivateTranscript(path: Path).append(frame: bytes) -> None` enforces `MAX_FRAME_BYTES` and `MAX_TRANSCRIPT_BYTES` and writes mode `0600`.
- `write_private_result(path: Path, payload: Mapping[str, object]) -> None` and `write_private_provenance(path: Path, payload: Mapping[str, object]) -> None` never expose raw child content.

- [ ] **Step 1: Write failing lifecycle tests.**

```python
class LifecycleTests(unittest.TestCase):
    def test_cancel_sends_acp_cancel_then_reaps_process_group(self) -> None:
        holder = self.start_async_fake("cancel")
        holder.token.cancel()
        holder.thread.join(timeout=2.0)
        self.assertFalse(holder.thread.is_alive())
        self.assertIsNotNone(holder.process.poll())
        self.assertEqual(holder.result["code"], "GROK_CANCELLED")

    def test_timeout_scaled_deadline_finishes_before_host_deadline(self) -> None:
        started = time.monotonic()
        result = self.run_scaled_fake(child_deadline=0.25, cleanup_reserve=0.20, host_deadline=0.45, mode="sleep")
        elapsed = time.monotonic() - started
        self.assertEqual(result["code"], "GROK_TIMEOUT")
        self.assertLess(elapsed, 0.45)
        self.assertTrue(result["artifacts"]["result"])

    def test_frame_stderr_and_event_overflow_are_typed(self) -> None:
        self.assertEqual(self.execute_fake_acp("overflow")["code"], "ACP_OVERFLOW_ERROR")
        self.assertEqual(self.execute_fake_acp("stderr-overflow")["code"], "ACP_OVERFLOW_ERROR")
        self.assertEqual(self.execute_fake_acp("event-overflow")["code"], "ACP_OVERFLOW_ERROR")

    def test_private_artifacts_have_modes_and_public_payload_is_safe(self) -> None:
        result = self.execute_fake_acp("secret")
        self.assertNotIn("secret", json.dumps(result))
        for path in self.artifact_paths(result).values():
            mode = stat.S_IMODE(Path(path).stat().st_mode)
            self.assertEqual(mode, 0o600 if Path(path).is_file() else 0o700)
```

- [ ] **Step 2: Run and observe failure.**

```text
/opt/homebrew/bin/python3 -m unittest -v tests.test_acp.LifecycleTests tests.test_runner.LifecycleTests
```

Expected: FAIL because ACP cancellation, bounded stream reads, private
transcript modes, and scaled deadline helpers are incomplete.

- [ ] **Step 3: Add fake fault modes and implement cleanup.** The fake peer must support `sleep`, `stderr-overflow`, `event-overflow`, and `secret`; `sleep` ignores stdin until terminated and writes its PID to `FAKE_ACP_PID_FILE`; `stderr-overflow` writes 262145 bytes to stderr; `event-overflow` emits 129 valid update summaries; `secret` emits a message containing `Authorization: Bearer test-secret` and a tool title containing no secret. The runner must cap each frame, total transcript, stderr, final text, event count, changed-file count, and path length before serialization.

```python
def read_bounded(stream: BinaryIO, maximum: int, deadline: float) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while time.monotonic() < deadline:
        chunk = stream.read(65536)
        if not chunk:
            return b"".join(chunks)
        total += len(chunk)
        if total > maximum:
            raise BridgeFailure("ACP_OVERFLOW_ERROR", "child stream exceeds bound")
        chunks.append(chunk)
    raise BridgeFailure("GROK_TIMEOUT", "child stream deadline expired")

def append_event(summary: EventSummary, summaries: list[EventSummary]) -> None:
    if len(summaries) >= MAX_EVENT_SUMMARIES:
        raise BridgeFailure("ACP_OVERFLOW_ERROR", "event summary count exceeds bound")
    if len(summary.title) > MAX_EVENT_TITLE_CHARS:
        raise BridgeFailure("ACP_OVERFLOW_ERROR", "event title exceeds bound")
    summaries.append(summary)
```

- [ ] **Step 4: Implement fixed cleanup arithmetic.** Use `deadline = start + 240`, reserve `60` seconds for `session/cancel`, TERM/KILL/reap, artifact writes, and serialization; assert `240 + 60 == 300` at import. On host cancellation, call `ACPClient.cancel()` exactly once, answer permission requests with cancelled outcome, signal the process group, wait five seconds, signal KILL, and call `process.wait()` before returning. On timeout, map to `GROK_TIMEOUT`; on token/disconnect, map to `GROK_CANCELLED`; never use a child stdout marker.

```python
assert DEFAULT_WALL_TIMEOUT_SEC + CLEANUP_RESERVE_SEC == MCP_TOOL_TIMEOUT_SEC

def terminate_and_reap(process: subprocess.Popen[bytes], process_group: int, timed_out: bool, deadline: float) -> None:
    if process.poll() is None:
        os.killpg(process_group, signal.SIGTERM)
        grace_deadline = min(deadline, time.monotonic() + TERMINATION_GRACE_SEC)
        while process.poll() is None and time.monotonic() < grace_deadline:
            time.sleep(0.02)
        if process.poll() is None:
            os.killpg(process_group, signal.SIGKILL)
    remaining = max(0.0, deadline - time.monotonic())
    process.wait(timeout=remaining)
    if process.poll() is None:
        raise BridgeFailure("GROK_TIMEOUT" if timed_out else "GROK_CANCELLED", "child was not reaped")
```

- [ ] **Step 5: Run the full offline lifecycle suite and commit.**

```text
/opt/homebrew/bin/python3 -m unittest -v tests.test_acp.LifecycleTests tests.test_runner.LifecycleTests
git add bridge/acp.py bridge/runner.py tests/fixtures/fake_grok_acp.py tests/test_acp.py tests/test_runner.py
git commit -m "feat: bound ACP lifecycle and private artifacts"
```

Expected: cancellation, timeout, overflow, reaping, and secret-safe artifact
tests pass before the scaled host deadline. Obtain a fresh Sol High review.

### Task 7: Update MCP documentation, policy checks, and cachebuster instructions

**Files:**

- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/server.py`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/scripts/check_plugin_policy.py`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/README.md`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_docs.py`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_server.py`

**Interfaces:**

- `server.py` continues `serve_stdio(reader: TextIO, writer: TextIO, execute_fn: Callable[..., object] = execute) -> None` and lists exactly two tools.
- `check_plugin_policy.py` accepts one `codex mcp get --json` path, checks emitted transport fields, and scans production source for forbidden legacy/restriction tokens.
- README documents ACP flow, review/task env, complete capabilities, static/live approvals, event proof, recursion filter, structured result, failure codes, private artifacts, bounds, 240/60/300 deadlines, install/cachebuster/new-task flow, and acceptance evidence.

- [ ] **Step 1: Write failing docs/policy tests.**

```python
class ACPDocumentationTests(unittest.TestCase):
    def test_readme_contains_binding_acp_policy(self) -> None:
        text = README_PATH.read_text(encoding="utf-8")
        for phrase in (
            "grok agent --no-leader --always-approve stdio",
            "GROK_SANDBOX=read-only",
            "ProfileApplied",
            "enforced=true",
            "ACP_POLICY_ERROR",
            "ACP_OVERFLOW_ERROR",
            "session/request_permission",
            "grokbuild-subagent",
            "240 + 60 = 300",
            "cachebuster",
            "new thread",
            "remote side effects",
        ):
            self.assertIn(phrase, text)

    def test_policy_scan_rejects_legacy_source_tokens(self) -> None:
        with self.assertRaises(SystemExit):
            check_plugin_policy.scan_source("build_prompt('review', prompt)")

    def test_mcp_descriptors_remain_exactly_two(self) -> None:
        self.assertEqual({tool["name"] for tool in server.TOOL_DESCRIPTORS}, {"grok_review", "grok_task"})
```

- [ ] **Step 2: Run and observe failure.**

```text
/opt/homebrew/bin/python3 -m unittest -v tests.test_docs tests.test_server
```

Expected: FAIL because README and policy checker still document the removed
transport and the source scan does not know ACP forbidden tokens.

- [ ] **Step 3: Implement server/policy/docs changes.** `check_plugin_policy.py` must scan only production `bridge/*.py` and reject each exact token `--output-format`, `build_prompt`, `parse_report`, `REPORT_HEADERS`, `GROK_REPORT_ERROR`, `--tools`, `--disallowed-tools`, `--deny`, `--max-turns`, `--disable-web-search`, `--no-memory`, and `--no-subagents`. It must allow those strings in this plan and in test assertions when the scan excludes docs/tests. README commands must use exact absolute plugin paths and the plugin-creator helpers for marketplace add, `read_marketplace_name.py`, `update_plugin_cachebuster.py`, reinstall, and a fresh task.

```python
FORBIDDEN_PRODUCTION_TOKENS = (
    "--output-format", "build_prompt", "parse_report", "REPORT_HEADERS",
    "GROK_REPORT_ERROR", "--tools", "--disallowed-tools", "--deny",
    "--max-turns", "--disable-web-search", "--no-memory", "--no-subagents",
)

def scan_source(source: str) -> None:
    for token in FORBIDDEN_PRODUCTION_TOKENS:
        if token in source:
            raise SystemExit(f"forbidden production token: {token}")

def check_transport(data: Mapping[str, object]) -> None:
    server = data["mcpServers"]["grokbuild-subagent"]
    if server["command"] != "/opt/homebrew/bin/python3":
        raise SystemExit("wrong MCP command")
    if server["args"] != ["-m", "bridge.server"]:
        raise SystemExit("wrong MCP args")
    if server["enabled_tools"] != ["grok_review", "grok_task"]:
        raise SystemExit("wrong enabled tools")
    if server["startup_timeout_sec"] != 30.0 or server["tool_timeout_sec"] != 300.0:
        raise SystemExit("wrong host timeout")
```

- [ ] **Step 4: Run docs/policy tests and commit.**

```text
/opt/homebrew/bin/python3 -m unittest -v tests.test_docs tests.test_server
/opt/homebrew/bin/python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
git add bridge/server.py scripts/check_plugin_policy.py README.md tests/test_docs.py tests/test_server.py
git commit -m "docs: document ACP policy and acceptance"
```

Expected: documentation and policy tests pass; checker reports the exact two
tools and host timeout fields; obtain a fresh Sol High review.

### Task 8: Full offline, install, and live acceptance gate

**Files:**

- Read-only verification: all plugin files under `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent`.
- Evidence only, never committed: operator-created non-temp review root, operator-created clean linked task worktree, and private run artifacts.

**Interfaces:**

- Offline gate must finish without launching `/Users/andrewgordon/.grok/bin/grok`.
- Live review must use a root outside every sandbox writable exception and must prove the matching `ProfileApplied` event before prompt.
- Live task must use an operator-created clean linked worktree and one host approval before launch.
- Final repository check must show clean plugin/main state, no remote, and unchanged old TPS repository.

- [ ] **Step 1: Run the complete offline gate.**

```text
cd /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent
/opt/homebrew/bin/python3 -m unittest discover -s tests -v
/opt/homebrew/bin/python3 scripts/mcp_smoke.py
/opt/homebrew/bin/python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
/Users/andrewgordon/Projects/grok-codex-plugin/.venv/bin/python3 /Users/andrewgordon/.codex/skills/.system/plugin-creator/scripts/validate_plugin.py /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent
```

Expected: all tests, fake ACP smoke, policy check, and plugin validator exit
zero; no live Grok process is started; no source scan finds a legacy path.

- [ ] **Step 2: Install from the repository marketplace and verify two roots.**

```text
/Applications/ChatGPT.app/Contents/Resources/codex plugin marketplace add /Users/andrewgordon/Projects/grok-codex-plugin
/opt/homebrew/bin/python3 /Users/andrewgordon/.codex/skills/.system/plugin-creator/scripts/update_plugin_cachebuster.py /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent
MARKETPLACE_NAME="$(/opt/homebrew/bin/python3 /Users/andrewgordon/.codex/skills/.system/plugin-creator/scripts/read_marketplace_name.py --marketplace-path /Users/andrewgordon/Projects/grok-codex-plugin/.agents/plugins/marketplace.json)"
/Applications/ChatGPT.app/Contents/Resources/codex plugin add "grokbuild-subagent@$MARKETPLACE_NAME"
```

Start a fresh Codex task after installation and cachebuster. From two
unrelated disposable repository roots, record that `grokbuild-subagent` is
visible and exposes only the two MCP tools. Do not edit plugin metadata in this
task unless the validator reports a real failure; any correction is a new
Luna Max task with a fresh Sol High review.

- [ ] **Step 3: Run live review acceptance.** Use an operator-created existing
Git repository outside all writable exceptions, such as a separately
authorized `/Users/andrewgordon/ACP-Acceptance/review-root`, not any temp
directory. Before the call record `git status --porcelain=v1 -z` and a content
hash. Invoke `grok_review` with a prompt requiring file inspection and a safe
shell read. Evidence must show:

```text
zero Codex approval prompts
review child argv exactly [grok, agent, --no-leader, --always-approve, stdio]
child env GROK_SANDBOX=read-only
new ProfileApplied event with profile=read-only and enforced=true
event workspace equals canonical review root
no session/request_permission request
ACP stopReason=end_turn and structured completion
safe artifact paths only in public result
Git before and after identical
```

If the root is temp, the event is missing/ambiguous, or the proof cannot be
correlated, mark the live gate `ACP_SANDBOX_ERROR` and do not claim review
success.

- [ ] **Step 4: Run live task acceptance after one host approval.** The operator
creates a clean linked worktree from a disposable primary checkout and keeps
the primary untouched. Invoke `grok_task` with a prompt requiring inspection,
one file edit, shell execution, and a real test/verification command. Evidence
must show:

```text
exactly one top-level Codex approval request and grant before child launch
task child env has no inherited GROK_SANDBOX
task child argv exactly [grok, agent, --no-leader, --always-approve, stdio]
no session/request_permission request after launch
ACP stopReason=end_turn and structured completion
Git-derived changed_files identifies the requested edit
inspection, edit, shell, and test/verification events are bounded summaries
private run files are 0700/0600 and public result contains no raw transcript
linked worktree contains only the requested change after verification
primary checkout remains clean and unchanged
plugin checkout remains clean
no Git remote is configured
/Users/andrewgordon/Documents/Local AI TPS Optimization is unchanged
```

Do not count `--always-approve` as host approval and do not infer approval
events from child prose or ACP event text.

- [ ] **Step 5: Run the final source/evidence/repository audit.**

```text
cd /Users/andrewgordon/Projects/grok-codex-plugin
git diff --check
git status --short --branch
git remote -v
rg -n --glob 'plugins/grokbuild-subagent/bridge/*.py' --glob 'plugins/grokbuild-subagent/scripts/*.py' 'output-format|build_prompt|parse_report|REPORT_HEADERS|GROK_REPORT_ERROR|--tools|--disallowed-tools|--deny|--max-turns|disable-web|no-memory|no-subagents|fallback'
git -C /Users/andrewgordon/Documents/Local\ AI\ TPS\ Optimization status --short --branch
```

Expected: `git diff --check` exits zero; `git status` is clean after the final
docs/implementation commits; `git remote -v` prints nothing; the forbidden
token scan prints nothing; and the old TPS repository reports no change.

- [ ] **Step 6: Obtain the fresh Sol High final review.** Sol reviews the full
diff, all offline/live evidence, exact approval counts/order, non-temp sandbox
proof, fake-peer lifecycle coverage, private artifact modes, no-remote state,
and unchanged old TPS repository. A Critical or Important finding starts a
fresh Luna Max remediation task, affected tests rerun, and a fresh Sol High
review. Completion is allowed only after Sol returns READY with zero Critical
or Important findings.

- [ ] **Step 7: Commit the final evidence report locally.** The coordinator
records the final local commit hashes and test outputs. No push, pull request,
publication, or remote is created.

## Self-review checklist

Before handing the plan to the coordinator, verify:

- Every design requirement maps to a numbered task and an exact test or live gate.
- Every production interface has one spelling and one type across tasks.
- No task defers work, refers to another task instead of repeating required code, or asks for unspecified validation without an expected command result.
- The plan contains no implementation stub and names one concrete architecture.
- Legacy source scans are explicit and do not accidentally reject this plan's historical references because tests scan production files only.
- Review sandbox evidence is fail closed; temp roots are never used for the authoritative live review gate.
- Host approval evidence is external and ordered; child auto-approval is never counted.
- Public result facts are ACP/Git-derived and private raw transcript rules are explicit.
- The old 2026-07-10 docs receive notices only; their historical bodies are not rewritten.
