# GrokBuild ACP Bridge Implementation Plan

**Status:** executable plan paired with `docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md`, remediated after the Sol High review.

**Starting point:** after a fresh Sol High READY review of the two ACP documents, the coordinator records the reviewed docs HEAD with `git rev-parse HEAD`. The implementation starts from that recorded SHA or an explicitly reviewed successor. The plan never assumes 73b2442 or f184a15.

**Protocol sources:** use the official ACP v1 schema at commit [71f3a052169a23ddfa77f5c4f3120c0f860e33ca](https://github.com/agentclientprotocol/agent-client-protocol/tree/71f3a052169a23ddfa77f5c4f3120c0f860e33ca), specifically `schema/v1/schema.json`, and the official initialization, session-setup, prompt-turn, tool-calls, cancellation, and transports pages. The external reuse audit is `/private/tmp/grokbuild-subagent-sdd/acp-external-reuse-audit-sol.md` for `VasiHemanth/grok-build-plugin` at commit `336d904959c191d42864c2f37fc57c534ac55573`; it is reference-only and no code is reused.

## Global rules and gates

- Production is `/opt/homebrew/bin/python3` and Python standard library only. The public MCP surface is exactly `grok_review` and `grok_task`.
- ACP v1 stdio is the only child transport. There is no legacy transport, compatibility path, fallback, streaming-JSON path, prose parser, prose-derived status/file/test inference, or persistent bridge session.
- Review launches `/Users/andrewgordon/.grok/bin/grok agent --no-leader --always-approve stdio` with `GROK_SANDBOX=read-only`. Task launches the same argv after the one outer Codex approval, with inherited `GROK_SANDBOX` removed. No `--sandbox`, `--allow`, `--permission-mode`, `--tools`, `--disallowed-tools`, `--deny`, capability disabler, or turn cap is allowed. Task's bounded version probe may accept any non-empty future version for diagnostics; review safety requires the exact allowlisted host/profile/image tuple below.
- At entry record one monotonic `start`, then derive absolute `child_deadline = start + 240` and `host_deadline = start + 300`; cleanup reserve is 60 seconds (`240 + 60 = 300`). Child version/ACP/prompt/protocol work stops at `child_deadline`. Cancellation/protocol grace, TERM/KILL/reap, thread joins, and bounded artifact/result writes use only the remaining host window. Clip each 5-second grace as `min(5, max(0, host_deadline - monotonic()))`; never open a new deadline. Tests prove a child cannot consume the reserve and all cleanup returns before `host_deadline`.
- Every code-changing task boundary runs the complete existing suite and all relevant new tests. A task is not complete on a focused pass. Expected result is `OK`, with the original baseline still reporting 82/82 and no skipped, hanging, or orphaned process/thread.
- Preparatory ACP modules/tests may coexist unselected while the old runtime still builds. They contain no production selector or fallback. One atomic cutover then migrates every production and test path and deletes the old prompt/parser/report/argv/fake fixture paths.
- The remediation writer is Luna Max. Sol High performs the independent audit and re-review. Terra is not used. A nested worker never satisfies outer approval evidence.
- No remote, push, pull request, publication, or changes to `/Users/andrewgordon/Documents/Local AI TPS Optimization` are authorized.

The only proven review tuple is `macos-26.5.2-25F84-arm64-grok-0.2.93-f00f96316d4b`:

~~~text
sw_vers -productVersion=26.5.2; sw_vers -buildVersion=25F84; uname -m=arm64
grok --version = grok 0.2.93 (f00f96316d4b) [stable]
configured executable = /Users/andrewgordon/.grok/bin/grok
resolved image = /Users/andrewgordon/.grok/downloads/grok-0.2.93-macos-aarch64
resolved image sha256 = 2a97ba675bd992aa9b981e2e83776460d94f469b510c0b8efe28b50d236d767c
sandbox dylib = /usr/lib/system/libsystem_sandbox.dylib; exported sandbox_check symbol
sandbox ABI = fixed [c_int,c_char_p,c_int] plus variadic path; SANDBOX_FILTER_PATH=1; SANDBOX_CHECK_NO_REPORT=0x40000000
libproc = /usr/lib/libproc.dylib; proc_pidinfo/proc_pidpath; PROC_PIDTBSDINFO = 3
proc_bsdinfo = sizeof 136; PID 12; PPID 16; comm 48; start_sec 120; start_usec 128
profile guide = /Users/andrewgordon/.grok/docs/user-guide/18-sandbox.md
profile guide sha256 = 7595d854ba706a78ed3a325d1b39eda1093d5d731a3ecc4448d11f60624d49d5
~~~

`prove_review_sandbox` computes every field, including resolved image/control/profile-guide hashes, and fails `ACP_SANDBOX_ERROR` before any prompt on any mismatch. Its first validation asserts that every allowlisted SHA-256 is exactly `[0-9a-f]{64}`, then hashes the installed file and requires equality. A future non-empty Grok version, changed symlink/target/hash, OS product/build/architecture, dylib/symbol/ABI/constant/layout, or profile-guide fingerprint requires a new host-level Sol proof and a new allowlist entry; it cannot pass by satisfying sparse path checks.

## Shared file ownership

The atomic cutover owns these paths. No worker edits a path outside this list:

~~~text
plugins/grokbuild-subagent/.codex-plugin/plugin.json  (version/cachebuster)
plugins/grokbuild-subagent/.mcp.json
plugins/grokbuild-subagent/bridge/acp.py
plugins/grokbuild-subagent/bridge/sandbox_pid.py
plugins/grokbuild-subagent/bridge/contracts.py
plugins/grokbuild-subagent/bridge/runner.py
plugins/grokbuild-subagent/bridge/server.py
plugins/grokbuild-subagent/scripts/mcp_smoke.py
plugins/grokbuild-subagent/scripts/check_plugin_policy.py
plugins/grokbuild-subagent/README.md
plugins/grokbuild-subagent/tests/fixtures/fake_grok_acp.py
plugins/grokbuild-subagent/tests/fixtures/codex-mcp-get.json
plugins/grokbuild-subagent/tests/test_acp.py
plugins/grokbuild-subagent/tests/test_sandbox_pid.py
plugins/grokbuild-subagent/tests/test_contracts.py
plugins/grokbuild-subagent/tests/test_runner.py
plugins/grokbuild-subagent/tests/test_server.py
plugins/grokbuild-subagent/tests/test_docs.py
plugins/grokbuild-subagent/tests/test_plugin_metadata.py
plugins/grokbuild-subagent/tests/fixtures/fake_grok.py  (delete)
~~~

No file outside this exact list is edited by Task 2. The authoritative ACP design and plan documents are not Task 2 cutover files. The plugin version/cachebuster change, if needed for the atomic cutover, is limited to `.codex-plugin/plugin.json`; no marketplace metadata or root/worktree rules are edited. No production code is selected from the preparatory module until the atomic cutover.

## Task 1: prepare ACP modules and a fake protocol peer

**Commit boundary:** `feat: add isolated ACP v1 transport fixtures`. The old production runtime remains selected, so the full existing suite stays buildable. This is the only preparatory boundary; it does not add a compatibility branch.

### 1.1 Write red tests first

Add only `tests/test_acp.py` and `tests/test_sandbox_pid.py` with failing tests for:

1. integer protocol version 1; rejection of string `"1"`; optional absent `agentCapabilities`; no `capabilities` alias; exact `max_turn_requests` stop reason; integer/string/null RequestId fixtures;
2. `SessionState` legal and illegal transitions, one immutable terminal outcome plus independent shutdown flag, duplicate terminal frames, close idempotence, response-vs-cancel and EOF-vs-cancel races;
3. response correlation, reverse request queueing, permission cancellation response, unknown request method-not-found, reverse ID removal, duplicate-response prevention, waiter wake, and exception-safe dispatcher;
4. unknown notifications/update variants/optional fields and every `_meta` key ignored as bounded private extension data regardless of vendor prefix; recursion is covered by the inherited child-marker guard fixtures in Task 2;
5. chunk framing with a no-newline oversized frame, pipe fill before response, never-closing stderr, bounded transcript, and reader-thread join;
6. exact `session/cancel` notification with no ID, before/after prompt-response cancellation, disconnect, exactly-once behavior, callback-only cancellation, ACP notification/write ordering, protocol-grace boundary, and correlation with a non-default fake `session_id`; no OS signal, process-group, TERM, KILL, or reap behavior is tested in Task 1;
7. sandbox ABI gate, return semantics, full identity, two consecutive polls, final pre-prompt poll, missing sentinel, stale/reused PID, identity race, invalid `EINVAL`, writable exception root, task unsandboxed control, and host Seatbelt contamination.

Raw-byte Git snapshots/deltas and fixed public-label/result/artifact sanitization are intentionally not Task 1 work. Their red tests belong to `tests/test_contracts.py` and `tests/test_runner.py` in the uncommitted Task 2 cutover, where `contracts.py` and `runner.py` are modified and implemented. Task 1 must not edit those owner files or claim those behaviors.

Run the focused red command from the plugin directory:

~~~text
/opt/homebrew/bin/python3 -m unittest -v tests.test_acp tests.test_sandbox_pid
~~~

Required red result: the isolated assertions fail because the modules do not yet exist; no old test is permitted to fail. Record this output in private task evidence, then implement only the minimum isolated ACP transport/client, PID module, callback-only token, and fake peer.

### 1.2 Implement the isolated typed core

The following code is the required shape; names and constants are not negotiable:

~~~python
from dataclasses import dataclass
from enum import Enum
from threading import Condition, Lock
from typing import Literal, Mapping

class SessionState(Enum):
    NEW = "NEW"
    SPAWNED = "SPAWNED"
    INITIALIZING = "INITIALIZING"
    INITIALIZED = "INITIALIZED"
    SESSION_CREATING = "SESSION_CREATING"
    SESSION_READY = "SESSION_READY"
    PROMPTING = "PROMPTING"
    COMPLETING = "COMPLETING"
    CANCELLING = "CANCELLING"
    CLOSING = "CLOSING"
    CLOSED = "CLOSED"
    FAILED = "FAILED"

LEGAL = {
    SessionState.NEW: {SessionState.SPAWNED},
    SessionState.SPAWNED: {SessionState.INITIALIZING, SessionState.CANCELLING, SessionState.CLOSING, SessionState.FAILED},
    SessionState.INITIALIZING: {SessionState.INITIALIZED, SessionState.CANCELLING, SessionState.FAILED},
    SessionState.INITIALIZED: {SessionState.SESSION_CREATING, SessionState.CANCELLING, SessionState.FAILED},
    SessionState.SESSION_CREATING: {SessionState.SESSION_READY, SessionState.CANCELLING, SessionState.FAILED},
    SessionState.SESSION_READY: {SessionState.PROMPTING, SessionState.CANCELLING, SessionState.CLOSING, SessionState.FAILED},
    SessionState.PROMPTING: {SessionState.COMPLETING, SessionState.CANCELLING, SessionState.FAILED},
    SessionState.COMPLETING: {SessionState.CLOSING, SessionState.CANCELLING, SessionState.FAILED},
    SessionState.CANCELLING: {SessionState.CLOSING, SessionState.FAILED},
    SessionState.FAILED: {SessionState.CANCELLING, SessionState.CLOSING},
    SessionState.CLOSING: {SessionState.CLOSED},
    SessionState.CLOSED: set(),
}

class LockedState:
    def __init__(self) -> None:
        self.lock = Lock()
        self.condition = Condition(self.lock)
        self.state = SessionState.NEW
        self.terminal_outcome: Literal["completed", "cancelled", "failed", "timeout"] | None = None
        self.shutdown_started = False

    def transition(self, new_state: SessionState) -> None:
        with self.condition:
            if new_state not in LEGAL[self.state]:
                raise RuntimeError("ACP_PROTOCOL_ERROR")
            self.state = new_state
            self.condition.notify_all()

    def try_win_terminal(self, winner: Literal["completed", "cancelled", "failed", "timeout"]) -> bool:
        with self.condition:
            if self.terminal_outcome is not None:
                return False
            self.terminal_outcome = winner
            self.condition.notify_all()
            return True

    def begin_protocol_shutdown(self) -> bool:
        with self.condition:
            if self.shutdown_started or self.terminal_outcome == "completed":
                return False
            self.shutdown_started = True
            self.condition.notify_all()
            return True
~~~

`acp.py` adds a bounded NDJSON reader using `os.read(fd, 8192)`, a response map keyed by outgoing integer IDs, a reverse map keyed by legal non-null integer/string IDs, a bounded notification/reverse queue, one writer lock, and a dispatcher whose callback boundary catches every exception. `sandbox_pid.py` is still isolated from production selection and exposes the exact ABI constants and identity dataclass described in the design.

`CancellationToken` is implemented here as a lock, flag, and callback list. Its `cancel()` method never calls `kill`, `terminate`, `send_signal`, or process-group code. Task 1 tests only the callback, ACP `session/cancel` write, and protocol-grace boundary. The process owner attaches TERM/KILL/reap ordering in Task 2 `runner.py`/`tests/test_runner.py`.

### 1.3 Fake peer and focused green run

`tests/fixtures/fake_grok_acp.py` speaks only ACP NDJSON. It supports initialize with bounded opaque `_meta` variants, session/new, session/prompt, session/cancel, `session/update`, reverse permission, unknown request, malformed frame, oversized frame, EOF, stderr-fill, never-close, and configurable response/cancel races. It never emits a legacy report or output-format mode. Marker/bridge-server recursion fixtures are owned by Task 2 `tests/test_server.py` and `tests/test_runner.py`.

Run:

~~~text
/opt/homebrew/bin/python3 -m unittest -v tests.test_acp tests.test_sandbox_pid
/opt/homebrew/bin/python3 -m unittest discover -s tests -v
~~~

Required green result: both commands exit 0; the full discovery run reports the existing baseline 82/82 plus the new isolated tests. Run `git diff --check` and commit only these preparatory ACP modules/tests.

## Task 2: one atomic ACP cutover

**Commit boundary:** `feat: replace Grok child bridge with ACP v1`. No intermediate production selection exists. The commit is accepted only when contracts, runner, server, smoke, policy, fixture, tests, README, and old-path deletion are all present and the complete suite is green.

Before implementation, add the deferred red tests in the owner files `tests/test_contracts.py` and `tests/test_runner.py`: raw-byte Git snapshots/deltas and contract/result/artifact sanitization for final text, fixed labels, changed paths, error codes, and artifact paths. These tests remain red until the same atomic cutover implements `contracts.py`, `runner.py`, and the Git snapshot code. They are not backported into Task 1.

### 2.1 Contracts and safe projection

Replace the old contract with these dataclasses and exact bounds:

~~~python
@dataclass(frozen=True)
class ChangedFile:
    path: str
    kind: Literal["added", "modified", "deleted", "renamed", "conflict", "untracked"]

@dataclass(frozen=True)
class EventSummary:
    kind: Literal["agent_message", "tool_call", "tool_update", "plan"]
    status: Literal["pending", "in_progress", "completed", "failed", "unknown"]
    label: Literal["agent message", "tool call", "tool update", "plan"]

@dataclass(frozen=True)
class ACPTurn:
    stop_reason: Literal["end_turn", "cancelled", "max_tokens", "max_turn_requests", "refusal", "error"]
    final_message: str | None
    event_summaries: tuple[EventSummary, ...]

@dataclass(frozen=True)
class ACPCompletion:
    completion: Literal["completed"]
    stop_reason: Literal["end_turn"]
    final_message: str | None
    event_summaries: tuple[EventSummary, ...]
    changed_files: tuple[ChangedFile, ...]

@dataclass(frozen=True)
class BridgeResult:
    outcome: Literal["ok", "error"]
    code: str | None
    result: ACPCompletion | None
    artifacts: Mapping[str, str] | None

def result_payload(outcome: Literal["ok", "error"], code: str | None, result: ACPCompletion | None, artifacts: Mapping[str, str] | None) -> dict[str, object]:
    if outcome == "ok" and code is None and result is not None and artifacts is not None:
        return {"outcome": "ok", "code": None, "result": result_dict(result), "artifacts": safe_artifacts(artifacts)}
    if outcome == "error" and code in FAILURE_CODES and result is None:
        return {"outcome": "error", "code": code, "result": None, "artifacts": safe_artifacts(artifacts) if artifacts else None}
    raise BridgeFailure("INVALID_INPUT", "invalid result combination")
~~~

Use `MAX_ROOT_BYTES=4096`, `MAX_PROMPT_BYTES=65536`, `MAX_FRAME_BYTES=262144`, `MAX_TRANSCRIPT_BYTES=1048576`, `MAX_STDERR_BYTES=262144`, `MAX_FINAL_MESSAGE_CHARS=8192`, `MAX_EVENT_SUMMARIES=128`, `MAX_EVENT_LABEL_CHARS=32`, `MAX_CHANGED_FILES=1024`, `MAX_CHANGED_PATH_CHARS=4096`, `MAX_ARTIFACT_PATH_CHARS=4096`, `MAX_GIT_FILE_BYTES=16777216`, `MAX_GIT_SNAPSHOT_BYTES=67108864`, `IO_CHUNK_BYTES=8192`, `DEFAULT_WALL_TIMEOUT_SEC=240`, `CLEANUP_RESERVE_SEC=60`, `HOST_TIMEOUT_SEC=300`, `PROTOCOL_GRACE_SEC=5`, and `TERM_GRACE_SEC=5`. Implement the fixed-label `agent_message` event; never copy ACP titles. Sanitize every public string, path, error code, and artifact value; reject NUL/control/invalid Unicode, credential markers, and oversize values. Keep `artifacts` exactly `Mapping[str, str] | None` in every module.

### 2.2 Transport, protocol, reverse dispatch, and state

`ACPTransport(stdin: BinaryIO, stdout: BinaryIO, *, child_deadline: float, host_deadline: float) -> None` owns only ACP pipes and bounded framing. `ACPClient(transport: ACPTransport, *, mode: Literal["review", "task"], root: str, state: LockedState, cancellation: CancellationToken, child_deadline: float, host_deadline: float, sandbox_probe: Callable[..., None]) -> None` receives exact dependencies from the runner. `ACPClient.run(prompt: str) -> ACPTurn` performs the following typed calls in order: `initialize`, opaque bounded `_meta` recording/ignore, `session/new` with canonical `cwd` and honest `mcpServers: []`, review PID proof when mode is review, final PID proof immediately before `session/prompt`, one prompt, update projection, and terminal stop mapping. It sends integer protocol version 1 only. It accepts optional absent `agentCapabilities`, never accepts a `capabilities` alias, recognizes `max_turn_requests`, and validates incoming RequestId as integer/string/null (`integer`, `string`, or `null`) without coercion. No InitializeResponse `_meta` shape, entry name, or MCP metadata is a correctness gate. The inherited child marker and `bridge.server` executable guard are the only recursion proof.

The reader uses bounded chunks and enqueues records; it never invokes a user callback directly. The dispatcher catches exceptions, records one primary failure, wakes all waiters, and begins the independent shutdown path. For `session/request_permission`, a non-null ID receives the exact cancelled outcome and is removed once; a null ID receives exactly one per-frame JSON-RPC 2.0 Invalid Request `{"jsonrpc":"2.0","id":null,"error":{"code":-32600,"message":"Invalid Request"}}` and is not tracked. For an unknown request with a non-null ID, send one `-32601` response and remove it before failing. For a null unknown request, send the same per-frame `-32600 Invalid Request` object; repeated null frames are each handled independently, are not cross-frame deduplicated, and no cross-frame deduplication is claimed. Unknown notifications, update variants, optional fields, and every `_meta` key are bounded-recorded and ignored regardless of prefix or vendor. Runner-to-wire fixtures cover opaque absent/null/object `_meta`, arbitrary `mcpServers` values, repeated null permission/unknown frames, and response/cancel races. Marker/bridge-server fixtures cover normal top-level initialize/list/call, guarded initialize/list/call status 78 with no response, child marker inheritance, unrelated fake-server reachability, alternate-name self rejection, and parent marker non-leakage.

Use the design's exact `SessionState` table and `LockedState.transition`, including `FAILED -> CANCELLING | CLOSING`. Test every legal and illegal edge, immutable terminal outcome, independent exactly-once `shutdown_started`, duplicate terminal frame, permission/prompt race, EOF/cancel race, and close idempotence. A reader or dispatcher thread exception must produce a bounded typed result, never a 240-second waiter timeout.

### 2.3 PID sandbox module and review policy

Implement `bridge/sandbox_pid.py` with `ctypes.CDLL("/usr/lib/system/libsystem_sandbox.dylib", use_errno=True)`, `sandbox_check.argtypes=[c_int,c_char_p,c_int]`, the variadic fourth path argument, `SANDBOX_FILTER_PATH=1`, `SANDBOX_CHECK_NO_REPORT=0x40000000`, and the exact `proc_bsdinfo` arm64 layout (136 bytes; PID 12; PPID 16; comm 48; start seconds 120; start microseconds 128). The path call has this exact behavior:

~~~python
ctypes.set_errno(0)
rc = sandbox_check(pid, operation.encode("ascii"), SANDBOX_FILTER_PATH | SANDBOX_CHECK_NO_REPORT, ctypes.c_char_p(os.fsencode(path)))
if rc not in (0, 1):
    raise SandboxProofError("invalid sandbox_check return")
~~~

`proc_pidinfo(pid, 3, 0, buffer, 136)` must return 136 and `proc_pidpath` must resolve the exact allowlisted image and SHA-256. The host tuple must match macOS product 26.5.2/build 25F84/arm64, Grok `grok 0.2.93 (f00f96316d4b) [stable]`, the exported sandbox dylib symbol, exact `sandbox_check` ABI/constants, proc layout, and profile-guide path/hash recorded in Global rules. The allowlist test iterates every named SHA-256 (resolved image, control path, profile guide), asserts `[0-9a-f]{64}`, computes the installed file hash, and requires equality. Any missing symbol, future non-empty Grok version, changed symlink/target/hash, OS product/build/architecture, dylib/ABI/constant/layout, profile fingerprint, invalid return, `EINVAL`, short read, exit, identity change, or path change maps to `ACP_SANDBOX_ERROR` before prompt.

`prove_review_sandbox(process, root, deadline)` canonicalizes and rejects all writable exceptions, requires existing root/descendant-directory/descendant-file and `/Applications/ChatGPT.app/Contents/Resources/codex` control paths, polls at most 10 seconds, requires two complete passing sets for the same `(pid, ppid, start_sec, start_usec, comm, image_path)`, and repeats a complete set immediately before writing prompt. Each set also requires `sandbox_check(pid, NULL, 0) == 1`; a first-set 0 is an initialization race. Checks are reads 0, every listed leaf write 1, `~/.grok` and `/private/tmp` write 0. The profile guide path/hash is checked against the allowlist separately. It never opens or parses the global event log. Task has a separate host-level unsandboxed control and is not silently accepted when inherited Seatbelt contamination is detected.

Tests include a valid exact tuple, initialization race, future non-empty version, changed symlink/resolved image/hash, OS build/architecture drift, missing/changed dylib symbol, ABI/constant/layout drift, profile-guide fingerprint drift, fail-open, wrong concurrent child, exit/PID reuse, missing path, partial profile, read break, each mutation leaf, writable exception root/symlink, host contamination, and no capability narrowing. A live acceptance under a normal Codex sandbox is invalid evidence and must report `BLOCKED`.

### 2.4 Runner and Git facts

Implement one `runner.execute(mode, tool_input, token)` control flow with all phase variables initialized before `try` and a single primary-failure slot. At entry set `start`, `child_deadline=start+240`, and `host_deadline=start+300`. The phase order is parse input, canonicalize/validate root, create private run, bounded version probe, Git-before, spawn ACP child and start stderr drain, initialize/metadata gate/session/new, sandbox proof, prompt, collect terminal response, Git-after, ordered cancellation if needed, bounded finalizer, bounded result/provenance writes, and safe serialization. Every phase has injected failure tests. Any post-spawn exception cancels and reaps. Child/protocol work stops at `child_deadline`; `client.close`, cancellation/grace, TERM/KILL/reap, joins, private writes, and serialization consume only the remaining `host_deadline`, with no fresh timeout. A finalizer error never replaces the primary error.

The runner's composition test asserts the exact `ACPTurn(stop_reason, final_message, event_summaries)` fields, `ACPClient.run(prompt: str) -> ACPTurn` annotation, and the absence of any Git field on `ACPTurn`; it spies that `Git-after` and `derive_delta` execute before the runner constructs `ACPCompletion(..., changed_files=...)`.

Git snapshots call these commands exactly once per before/after snapshot:

~~~text
git status --porcelain=v1 -z --untracked-files=all
git diff --name-status -z --find-renames HEAD --
git ls-files --stage -z --cached
~~~

Parse NUL bytes into a `GitEntry` map with raw path bytes, index/worktree status, rename source bytes, conflict status, HEAD, bounded worktree content identity, and `index_stages: tuple[tuple[int, bytes, bytes], ...]` sorted by stage. Status records parse `XY SP path NUL`; status rename/copy records consume destination then source (`XY SP destination NUL source NUL`), while diff name-status rename records consume source then destination (`Rddd NUL source NUL destination NUL`). The command does not request copy detection. If repository configuration nevertheless yields a raw `C` record, normalize it to `added` when the destination has an index entry and `untracked` otherwise; never emit `copied` and never promise copy detection. Unmerged statuses map to `conflict`; `git ls-files --stage` parses `mode SP oid SP stage TAB path NUL` and retains every stage 1/2/3 tuple. Quotes/newlines are raw bytes. For every path union, bounded `os.lstat` and raw-byte reads hash regular files (8 KiB chunks, max `MAX_GIT_FILE_BYTES=16777216`), symlink target bytes, or a mode marker; total snapshot work is capped by `MAX_GIT_SNAPSHOT_BYTES=67108864` and `MAX_CHANGED_FILES=1024`. Compare before and after status/name-status, worktree hash/mode/size, and the complete ordered stage tuples so same-status content/index changes and conflict-stage changes are detected and preexisting dirt excluded. Emit exactly `added|modified|deleted|renamed|conflict|untracked`, emit the destination for renames, and fail closed with `ACP_PROTOCOL_ERROR` for non-UTF8 public paths while retaining raw bytes privately. Acceptance unchanged proof stores and compares these content-sensitive identities, not status alone.

The tests use captured raw command bytes: status rename `b"R  new name.txt\\x00old name.txt\\x00"`; diff rename `b"R100\\x00old name.txt\\x00new name.txt\\x00"`; conflict stages `b"100644 df967b96a579e45a18b8251732d16804b2e56a55 1\\tconflict.txt\\x00100644 ba2906d0666cf726c7eaadd2cd3db615dedfdf3a 2\\tconflict.txt\\x00100644 2299c37978265a95cbe835a4b0f0bbf15aad5549 3\\tconflict.txt\\x00"`; same-status content `b" M same.txt\\x00"` with changed file bytes; same-status index with unchanged status and changed ordered stage tuple; quoted/newline `b"?? line\\nname.txt\\x00"`; and non-UTF8 `b"?? bad-\\xff.txt\\x00"`. Tests assert both raw rename orderings, preserve stages 1/2/3, detect same-status content/index changes, retain quoted bytes, and fail public projection on non-UTF8 bytes. There are no copy-specific commands or copy-specific public tests.

### 2.5 Ordered cancellation, bounds, and finalization

`CancellationToken.cancel()` only changes state and invokes callbacks. The callback calls `ACPClient.request_cancel`, which under one lock attempts `terminal_outcome=cancelled` once and then independently starts shutdown only if `terminal_outcome != completed` and `shutdown_started` is false. It enters `CANCELLING` (including `FAILED -> CANCELLING` for a failure/timeout winner) and writes exactly one notification with no ID, constructing the session ID from the validated `session/new` response:

~~~python
cancel_frame = {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": session_id}}
~~~

Production uses the `session_id` string returned by `session/new`, and `session-001` is fixture-only. The fake peer returns a non-default `session-9f3c` in one fixture and tests assert that both prompt and cancel use it. It then answers/removes all pending non-null permission IDs with the cancelled outcome, emits the exact per-frame null-ID `-32600 Invalid Request` for a null permission, and waits `min(5, remaining_host_time)` for protocol grace. Task 1 stops at this ACP boundary. Task 2 `tests/test_runner.py` owns every process assertion: after protocol grace, runner TERM, clipped TERM wait, KILL, reap, pipe close, and thread joins occur in that order. A response that wins first commits `terminal_outcome=completed` and suppresses cancellation; a later response cannot alter a cancellation, failure, or timeout winner. Tests assert ordering and exactly once for `session/cancel`, each permission response/removal, and final process cleanup across cancellation before/after response, permission, disconnect, repeated cancellation, timeout, unknown reverse request, and dispatcher exception.

Start stderr draining at `Popen` return, before any ACP wait. Bounded frame/transcript/stderr queues signal overflow immediately. Use `child_deadline=start+240` for child/version/protocol work and `host_deadline=start+300` for cancellation/grace, TERM/KILL/reap, joins, and artifacts. Closing pipes unblocks a peer that never closes; the finalizer joins reader/dispatcher/stderr threads before it returns and cannot run past `host_deadline`. Tests cover no-newline overflow, pipe-fill-before-response, never-close stderr, reader join, timeout, EOF, child exit, TERM/KILL/reap, post-spawn exceptions, clipped grace, and a child that attempts to consume the cleanup reserve.

### 2.6 Server, smoke script, fixture, and policy ownership

`server.py` retains exactly two MCP descriptors and maps host cancellation, disconnect, and EOF to the callback-only token. At startup, before reading stdin or serving `initialize`, `tools/list`, or `tools/call`, it checks for `GROKBUILD_SUBAGENT_CHILD` in `os.environ`; if present it writes exactly `ACP_POLICY_ERROR: bridge disabled in Grok ACP child\\n` to stderr, writes no stdout/JSON, returns exit status `78`, and never starts MCP. The runner creates `child_env = os.environ.copy()`, sets only `GROKBUILD_SUBAGENT_CHILD=1` for the Grok ACP child, and passes it to `Popen(env=child_env)` without mutating the parent. The top-level Codex server has no marker and works normally. Any self MCP configured under an alternate name still invokes the same executable guard and exits 78; an unrelated fake MCP remains reachable because no global server/capability filter exists. Tests cover normal top-level initialize/list/call, guarded initialize/list/call EOF/status 78, child marker inheritance, unrelated fake reachability, alternate-name self rejection, and parent marker non-leakage. It never starts a second approval flow. `scripts/mcp_smoke.py` is rewritten to run the ACP fake-peer MCP smoke test and report fields `transport`, `tools`, `approval_metadata`, `acp_session`, `outcome`, and `safe_artifacts`; it no longer patches a plain child. Delete `tests/fixtures/fake_grok.py`; all tests import `tests/fixtures/fake_grok_acp.py`.

`check_plugin_policy.py` parses Python with `ast` and inspects tokenized string/list literals. Its forbidden set contains exact `--allow`, `--permission-mode`, `--sandbox`, `--tools`, `--disallowed-tools`, `--deny`, `--disable-web-search`, `--no-memory`, `--no-subagents`, `--max-turns`, and `--max-turn-requests`. It accepts `--always-approve` and does not use substring matching. Separate AST name checks reject the removed `build_prompt`, `parse_report`, `Report`, and five-header constants after cutover. Tests include `--allow` versus `--always-approve`, every forbidden token, lookalikes, and source deletion.

### 2.7 Atomic cutover tests and commit

Run red tests for the new runner/server contracts against the old runtime, then implement all sections above without committing. The cutover must delete the old prompt/parser/report/argv paths from `plugins/grokbuild-subagent/bridge/contracts.py` and `plugins/grokbuild-subagent/bridge/runner.py`, remove `plugins/grokbuild-subagent/tests/fixtures/fake_grok.py`, migrate every import/test in the exact ownership list, update `plugins/grokbuild-subagent/README.md`, `plugins/grokbuild-subagent/scripts/mcp_smoke.py`, `plugins/grokbuild-subagent/scripts/check_plugin_policy.py`, `plugins/grokbuild-subagent/.mcp.json`, `plugins/grokbuild-subagent/.codex-plugin/plugin.json`, and the listed tests/fixtures in the same commit. The two authoritative ACP design/plan docs are not cutover files. No intermediate state may be pushed or selected.

Run the complete gate:

~~~text
cd /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent
/opt/homebrew/bin/python3 -m unittest discover -s tests -v
/opt/homebrew/bin/python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
/opt/homebrew/bin/python3 scripts/mcp_smoke.py
git diff --check
~~~

Required result: every discovered test passes (`OK`; the retained baseline is 82/82), policy exits 0, smoke exits 0 with the six named result fields, and diff-check has no output. Then run the exact schema/legacy-token checks:

~~~text
/opt/homebrew/bin/python3 -m unittest -v tests.test_docs tests.test_plugin_metadata
rg -n 'output-format|parse_report|build_prompt|REPORT_HEADERS|STATUS: DONE|FILES_CHANGED|TESTS_RUN|fake_grok\.py' bridge scripts tests README.md
~~~

The second command must return no production/test legacy hits; historical 2026-07-10 notices may mention the superseded design. Record red/green logs privately, then create the single local cutover commit. A failing test, policy hit, orphan process/thread, or unbounded artifact blocks the commit.

## Task 3: offline, installation, and live acceptance

This task changes no production code. It is accepted only after Task 2's commit and a fresh Sol High review of the actual diff.

### 3.1 Private evidence snapshots

Create `/private/tmp/grokbuild-subagent-sdd/acp-acceptance/{run_id}` mode 0700, where `run_id` is a bounded coordinator-generated identifier. The coordinator owns `base.json`, `base.sha256` (the SHA-256 of the finalized base bytes), `plugin-before.json`, `plugin-after.json`, `primary-before.json`, `primary-after.json`, `remote-before.txt`, `remote-after.txt`, `tps-before.txt`, `tps-after.txt`, `approval-transcript.jsonl`, `live-review.json`, `live-task.json`, `schema-validation.log`, and `final-report.md`. The remediation writer owns `/private/tmp/grokbuild-subagent-sdd/acp-plan-remediation-round4-report.md`; neither report is committed.

For each plugin, primary, and TPS root run exactly these commands and store command, UTC time, exit code, stdout byte count, stderr byte count, and SHA-256:

~~~text
git -C ROOT rev-parse HEAD
git -C ROOT status --porcelain=v1 -z
git -C ROOT remote -v
~~~

Run them before and after; byte-compare status/remotes and compare HEAD. For plugin, primary, TPS, and live fixture roots, also persist the Git snapshot's per-path worktree SHA-256/mode/size and index OID/mode/stage identities and compare those maps, so same-status content/index edits fail unchanged proof; the canonical content/index map hashes feed pre-call `base.json`. Any plugin/primary/TPS delta not explicitly owned fails acceptance. The schema record for every evidence JSON object is `{command: string, cwd: string, started_at: string, finished_at: string, exit_code: integer, stdout_sha256: string, stderr_sha256: string, stdout_bytes: integer, stderr_bytes: integer}`.

### 3.2 Exact two-root install and MCP evidence

Use these two existing, named, operator-owned repository roots outside every review writable exception. Do not create, remove, or mutate either root. Preflight them exactly:

~~~text
test -d /Users/andrewgordon/Projects/grok-codex-plugin
# exit 0
git -C /Users/andrewgordon/Projects/grok-codex-plugin status --porcelain=v1
# exit 0; observed empty stdout on 2026-07-11
test -d /Users/andrewgordon/Projects/ClawOCR
# exit 0
git -C /Users/andrewgordon/Projects/ClawOCR status --porcelain=v1
# exit 0; observed empty stdout on 2026-07-11

/Applications/ChatGPT.app/Contents/Resources/codex plugin marketplace add /Users/andrewgordon/Projects/grok-codex-plugin
/Applications/ChatGPT.app/Contents/Resources/codex plugin marketplace list --json
cd /Users/andrewgordon/Projects/grok-codex-plugin && /Applications/ChatGPT.app/Contents/Resources/codex plugin list --available --json
cd /Users/andrewgordon/Projects/grok-codex-plugin && /Applications/ChatGPT.app/Contents/Resources/codex mcp get grokbuild-subagent
cd /Users/andrewgordon/Projects/ClawOCR && /Applications/ChatGPT.app/Contents/Resources/codex plugin list --available --json
cd /Users/andrewgordon/Projects/ClawOCR && /Applications/ChatGPT.app/Contents/Resources/codex mcp get grokbuild-subagent
/opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/scripts/mcp_smoke.py
~~~

Both `plugin list` commands must exit 0 and show enabled `grokbuild-subagent@personal` from `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent`. Both `mcp get` commands must exit 0 and show enabled stdio `/opt/homebrew/bin/python3 -m bridge.server`, the plugin cwd, exactly `grok_review, grok_task`, startup timeout 30, tool timeout 300, and default task approval `prompt`; the descriptor separately records review approval `approve`. Required JSON fields are marketplace `personal`, plugin `grokbuild-subagent`, server `grokbuild-subagent`, exact tools `grok_review`/`grok_task`, approval modes `approve`/`prompt`, ACP session success, and safe artifact paths. Store the exact outputs and fail if either root is missing, unexpectedly dirty, or differs in required metadata. Do not infer visibility from one root or from a child response.

### 3.3 Approval evidence and live review/task

The top-level coordinator invokes exactly one native `grok_task`; no nested worker may invoke it. Approval evidence is two-phase. Before requesting approval, serialize and finalize `base.json` exactly once with mode 0600, fsync it, and compute the SHA-256 of its final bytes; record that digest in private pre-call evidence and never rewrite the file. `base.json` contains only pre-call roots, HEAD/status/content/index/remotes hashes for the plugin, primary, TPS, and live fixture roots, fixture file content/mode/size, the exact prompt and prompt hash, expected mutation/cleanup declarations, and optional `predeclared_call_id` only when the host exposes a call identifier before grant. It contains no granted grant-event field, grant timestamp, grant sequence, observed approval call ID, `spawn_started_at`, PID, or post-call value. After the user grants the one top-level approval, append host-observed event 1 only to private `approval-transcript.jsonl` with the stable host `sequence`, `timestamp`, `call_id`, `tool: "grok_task"`, and `approval: "granted"` values actually exposed. Only after event 1 is durably recorded may the bridge append event 2 with `source: "bridge"`, `kind: "spawn_started"`, `spawn_started_at`, and child PID. Parse exactly two ordered records and require event 1 to precede event 2; never compare or infer timestamps the host did not expose. Child `--always-approve`, ACP permission, and nested-worker output are not approval evidence. If the host transcript lacks stable count/order evidence and the required event-1 fields, mark acceptance `BLOCKED` and do not infer approval.

The exact transcript record shapes are `event_1 = {"event": 1, "source": "host", "kind": "approval_granted", "tool": "grok_task", "approval": "granted", "sequence": integer(host), "timestamp": string(host), "call_id": string(host)}` and `event_2 = {"event": 2, "source": "bridge", "kind": "spawn_started", "spawn_started_at": string(bridge), "pid": integer(child)}`. Event 1 is appended and durably flushed before the native call can spawn the child; event 2 is appended only after that flush. Missing or unstable required host fields, count, or order is `BLOCKED`, never synthesized.

Live review uses an operator-owned existing repository whose canonical path is outside `~/.grok`, `/tmp`, `/var/tmp`, `/private/tmp`, `/private/var/tmp`, `/private/var/folders`, and `/var/folders`. Prove the child PID sandbox before prompt and again at the prompt write boundary; record zero outer approvals, no reverse permission prompt, structured ACP completion, fixed labels, safe artifacts, and identical Git before/after.

Live task uses exact operator-owned non-temp roots `/Users/andrewgordon/Projects/grokbuild-acp-live-primary` and `/Users/andrewgordon/Projects/grokbuild-acp-live-linked`. The operator must explicitly authorize creation; the plugin never creates, removes, or manages these paths. Before the one top-level approval, the operator runs:

~~~text
test ! -e /Users/andrewgordon/Projects/grokbuild-acp-live-primary
test ! -e /Users/andrewgordon/Projects/grokbuild-acp-live-linked
mkdir /Users/andrewgordon/Projects/grokbuild-acp-live-primary
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-primary init --initial-branch=main
printf 'VALUE=before\\n' > /Users/andrewgordon/Projects/grokbuild-acp-live-primary/target.txt
printf '%s\\n' 'from pathlib import Path' 'first = Path(__file__).with_name("target.txt").read_text(encoding="utf-8").splitlines()[0]' 'assert first == "VALUE=after", first' 'print("verify: PASS")' > /Users/andrewgordon/Projects/grokbuild-acp-live-primary/verify.py
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-primary add target.txt verify.py
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-primary -c user.name=ACP-Live-Fixture -c user.email=acp-live-fixture@example.invalid commit -m 'seed ACP live fixture'
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-primary worktree add --detach /Users/andrewgordon/Projects/grokbuild-acp-live-linked HEAD
test -z "$(git -C /Users/andrewgordon/Projects/grokbuild-acp-live-linked status --porcelain=v1 -z --untracked-files=all)"
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-primary rev-parse --show-toplevel
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-linked rev-parse --show-toplevel
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-primary rev-parse HEAD
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-linked rev-parse HEAD
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-primary status --porcelain=v1 -z --untracked-files=all
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-linked status --porcelain=v1 -z --untracked-files=all
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-primary remote -v
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-linked remote -v
/opt/homebrew/bin/python3 -c 'import hashlib, pathlib; print("primary-target", hashlib.sha256(pathlib.Path("/Users/andrewgordon/Projects/grokbuild-acp-live-primary/target.txt").read_bytes()).hexdigest()); print("linked-target", hashlib.sha256(pathlib.Path("/Users/andrewgordon/Projects/grokbuild-acp-live-linked/target.txt").read_bytes()).hexdigest()); print("verify", hashlib.sha256(pathlib.Path("/Users/andrewgordon/Projects/grokbuild-acp-live-primary/verify.py").read_bytes()).hexdigest())'
~~~

The coordinator records `/private/tmp/grokbuild-subagent-sdd/acp-acceptance/{run_id}/base.json` before approval exactly once, writes its final-byte SHA-256 to the sibling `base.sha256`, and never rewrites either file. Its exact schema is a pre-call-only object: `pre_call.plugin.root` is `/Users/andrewgordon/Projects/grok-codex-plugin`, `pre_call.primary.root` is `/Users/andrewgordon/Projects/ClawOCR`, `pre_call.tps.root` is `/Users/andrewgordon/Documents/Local AI TPS Optimization`, `pre_call.live_primary.root` is `/Users/andrewgordon/Projects/grokbuild-acp-live-primary`, and `pre_call.live_linked.root` is `/Users/andrewgordon/Projects/grokbuild-acp-live-linked`; each entry also has `head` matching `[0-9a-f]{40}`, `status_sha256`, `content_sha256`, `index_sha256`, and `remote_sha256` matching `[0-9a-f]{64}`. `files` contains `target.txt` and `verify.py` entries with `root`, `path`, SHA-256 (`[0-9a-f]{64}`), mode, and size; `task_prompt` is the exact prompt below plus `task_prompt_sha256` matching `[0-9a-f]{64}`; `expected_mutation` is `{path: "target.txt", before_first_line: "VALUE=before", after_first_line: "VALUE=after", expected_after_sha256: "[0-9a-f]{64}"}`; `cleanup` is `{owner: "operator", automatic: false, review_required: true}`; and optional `predeclared_call_id` is included only when the host exposes it before grant. `content_sha256` and `index_sha256` are hashes of canonical bounded per-path worktree/index maps from the Git snapshot contract. The pre-call object has no grant-event field, observed approval fields, `spawn_started_at`, PID, or post-call value and is never appended to; the plugin writes none of these setup fields and never manages the roots.

The exact task prompt is: `Inspect target.txt and verify.py. Use shell to change only the first line of target.txt to VALUE=after. Run /opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grokbuild-acp-live-linked/verify.py. Return the result through structured ACP completion; do not emit a prose schema.` After completion, the operator runs the same exact absolute command, `/opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grokbuild-acp-live-linked/verify.py`, and requires exit 0 plus `verify: PASS`; requires linked `git status --porcelain=v1 -z --untracked-files=all` to contain exactly `target.txt`, whose bytes are exactly `VALUE=after\\n` and whose SHA-256 equals `expected_mutation.expected_after_sha256`; requires linked `git diff --name-only --` to contain only `target.txt`; and requires primary status, HEAD, `target.txt` bytes/hash, `verify.py` bytes/hash, and remotes to equal `base.json`. The cwd-independence test creates an unrelated temporary directory, asserts it has no `target.txt`, and runs `test "$(cd "$verify_cwd" && /opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grokbuild-acp-live-linked/verify.py)" = "verify: PASS"`; the operator removes that temporary cwd after recording the result. This test proves `Path(__file__).with_name("target.txt")` reads the linked fixture. Evidence must show transcript event 1 precedes provenance event 2, no inner permission request occurred, and public artifacts are safe private paths only. The operator owns cleanup and must not remove either root before review; after review, the operator may run `git -C /Users/andrewgordon/Projects/grokbuild-acp-live-primary worktree remove /Users/andrewgordon/Projects/grokbuild-acp-live-linked` and remove the primary directory manually. Record the task unsandboxed control separately; do not claim review proof from task or from a Codex-sandboxed host. Remote web/MCP side effects remain a documented limitation.

The exact unrelated-cwd verifier test is:

~~~text
verify_cwd="$(/opt/homebrew/bin/python3 -c 'import tempfile; print(tempfile.mkdtemp(prefix="grokbuild-acp-verify-cwd-", dir="/private/tmp"))')"
test ! -e "$verify_cwd/target.txt"
test "$(cd "$verify_cwd" && /opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grokbuild-acp-live-linked/verify.py)" = "verify: PASS"
~~~

The operator removes `verify_cwd` after recording the passing result.

### 3.4 Final verification and report

Run from the plugin directory:

~~~text
/opt/homebrew/bin/python3 -m unittest discover -s tests -v
/opt/homebrew/bin/python3 -m unittest -v tests.test_docs tests.test_plugin_metadata
/opt/homebrew/bin/python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
/opt/homebrew/bin/python3 scripts/mcp_smoke.py
git diff --check
git status --short --branch
~~~

Run schema validation against the pinned official SHA and write `schema-validation.log`; verify no production source has a legacy path, no raw child output is returned, and no process or I/O thread remains. Write the private final report with `STATUS: DONE | DONE_WITH_CONCERNS | BLOCKED`, exact files, commands/results, evidence paths/owners, commit SHA, and concerns. Never stage, commit, push, or publish acceptance evidence.

The exact read-only schema command is:

~~~text
curl -s https://raw.githubusercontent.com/agentclientprotocol/agent-client-protocol/71f3a052169a23ddfa77f5c4f3120c0f860e33ca/schema/v1/schema.json | /opt/homebrew/bin/python3 -c 'import json,sys; d=json.load(sys.stdin); defs=d["$defs"]; print("protocolVersion_type=" + defs["ProtocolVersion"]["type"]); print("requestId_types=" + ",".join(x["type"] for x in defs["RequestId"]["anyOf"])); print("stop_reason_max_turn_requests=" + str(any(x.get("const") == "max_turn_requests" for x in defs["StopReason"]["oneOf"]))); print("agentCapabilities_default=" + str("default" in defs["InitializeResponse"]["properties"]["agentCapabilities"])); print("mcpServers_required=" + str("mcpServers" in defs["NewSessionRequest"]["required"])); print("cancel_session_required=" + str(defs["CancelNotification"]["required"] == ["sessionId"]))'
~~~

Required output fields are `protocolVersion_type=integer`, `requestId_types=null,integer,string`, `stop_reason_max_turn_requests=True`, `agentCapabilities_default=True`, `mcpServers_required=True`, and `cancel_session_required=True`; the command exits 0 and its stdout is stored privately.

## Self-review checklist

- [ ] Design and plan use identical module names, signatures, constants, state table, stop reasons, MCP list behavior, launch argv/env, failure codes, and cleanup arithmetic.
- [ ] Global sandbox event log/lock/offset proof is absent; PID/PPID/start-time/comm/path proof is concrete and fail-closed.
- [ ] Dispatcher catches callback failures, removes non-null reverse IDs exactly once, emits per-frame null-ID `-32600` errors, wakes all waiters, and starts independent shutdown.
- [ ] Token has no signal/process-group behavior; exact cancellation notification precedes TERM/KILL/reap for failed/timeout/cancelled winners and is suppressed for completed.
- [ ] Complete suite gates every commit/task boundary; Task 1 is isolated and Task 2 is the single atomic cutover owning Git/contracts/sanitization and fake fixture.
- [ ] Protocol version/capabilities/RequestId/stop reason/MCP request fields match official v1; InitializeResponse `_meta` is opaque bounded/private/ignored, while inherited-marker recursion guard tests fail closed without filtering unrelated extensions or capabilities.
- [ ] Chunked framing, stderr drain, separate child/host deadlines, clipped grace, joins, phase-injection, content-sensitive Git before/after, fixed labels, and secret-safe bounds have explicit tests.
- [ ] Approval evidence has a real top-level source/order or reports BLOCKED; no nested worker satisfies it.
- [ ] `base.json` is finalized and hashed before approval with only pre-call evidence; the private transcript records observed grant event 1 before bridge `spawn_started_at` event 2, and the absolute verifier passes from an unrelated cwd.
- [ ] Plugin, primary, remote, and TPS snapshots compare before/after; acceptance evidence is private and uncommitted.
