# GrokBuild ACP Bridge Implementation Plan

**Status:** executable plan paired with `docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md`, remediated after the Sol High review.

**Starting point:** after a fresh Sol High READY review of the two ACP documents, the coordinator records the reviewed docs HEAD with `git rev-parse HEAD`. The implementation starts from that recorded SHA or an explicitly reviewed successor. The plan never assumes 73b2442 or f184a15.

**Protocol sources:** use the official ACP v1 schema at commit [71f3a052169a23ddfa77f5c4f3120c0f860e33ca](https://github.com/agentclientprotocol/agent-client-protocol/tree/71f3a052169a23ddfa77f5c4f3120c0f860e33ca), specifically `schema/v1/schema.json`, and the official initialization, session-setup, prompt-turn, tool-calls, cancellation, and transports pages. The external reuse audit is `/private/tmp/grokbuild-subagent-sdd/acp-external-reuse-audit-sol.md` for `VasiHemanth/grok-build-plugin` at commit `336d904959c191d42864c2f37fc57c534ac55573`; it is reference-only and no code is reused.

## Global rules and gates

- Production is `/opt/homebrew/bin/python3` and Python standard library only. The public MCP surface is exactly `grok_review` and `grok_task`.
- ACP v1 stdio is the only child transport. There is no legacy transport, compatibility path, fallback, streaming-JSON path, prose parser, prose-derived status/file/test inference, or persistent bridge session.
- Review launches `/Users/andrewgordon/.grok/bin/grok agent --no-leader --always-approve stdio` with `GROK_SANDBOX=read-only`. Task launches the same argv after the one outer Codex approval, with inherited `GROK_SANDBOX` removed. No `--sandbox`, `--allow`, `--permission-mode`, `--tools`, `--disallowed-tools`, `--deny`, capability disabler, or turn cap is allowed.
- The child wall budget is 240 seconds, the host budget is 300 seconds, and cleanup reserve is 60 seconds (`240 + 60 = 300`). Protocol grace is 5 seconds and TERM grace is 5 seconds. Every finalizer action uses the original monotonic deadline.
- Every code-changing task boundary runs the complete existing suite and all relevant new tests. A task is not complete on a focused pass. Expected result is `OK`, with the original baseline still reporting 82/82 and no skipped, hanging, or orphaned process/thread.
- Preparatory ACP modules/tests may coexist unselected while the old runtime still builds. They contain no production selector or fallback. One atomic cutover then migrates every production and test path and deletes the old prompt/parser/report/argv/fake fixture paths.
- The remediation writer is Luna Max. Sol High performs the independent audit and re-review. Terra is not used. A nested worker never satisfies outer approval evidence.
- No remote, push, pull request, publication, or changes to `/Users/andrewgordon/Documents/Local AI TPS Optimization` are authorized.

## Shared file ownership

The atomic cutover owns these paths. No worker edits a path outside this list:

~~~text
plugins/grokbuild-subagent/bridge/acp.py
plugins/grokbuild-subagent/bridge/sandbox_pid.py
plugins/grokbuild-subagent/bridge/contracts.py
plugins/grokbuild-subagent/bridge/runner.py
plugins/grokbuild-subagent/bridge/server.py
plugins/grokbuild-subagent/scripts/mcp_smoke.py
plugins/grokbuild-subagent/scripts/check_plugin_policy.py
plugins/grokbuild-subagent/README.md
plugins/grokbuild-subagent/tests/fixtures/fake_grok_acp.py
plugins/grokbuild-subagent/tests/test_acp.py
plugins/grokbuild-subagent/tests/test_sandbox_pid.py
plugins/grokbuild-subagent/tests/test_contracts.py
plugins/grokbuild-subagent/tests/test_runner.py
plugins/grokbuild-subagent/tests/test_server.py
plugins/grokbuild-subagent/tests/test_docs.py
plugins/grokbuild-subagent/tests/test_plugin_metadata.py
plugins/grokbuild-subagent/tests/fixtures/fake_grok.py  (delete)
~~~

`.mcp.json`, `plugin.json`, marketplace metadata, and existing root/worktree rules remain unchanged except where tests require the ACP contract to be documented. No production code is selected from the preparatory module until the atomic cutover.

## Task 1: prepare ACP modules and a fake protocol peer

**Commit boundary:** `feat: add isolated ACP v1 transport fixtures`. The old production runtime remains selected, so the full existing suite stays buildable. This is the only preparatory boundary; it does not add a compatibility branch.

### 1.1 Write red tests first

Add `tests/test_acp.py` and `tests/test_sandbox_pid.py` with failing tests for:

1. integer protocol version 1; rejection of string `"1"`; optional absent `agentCapabilities`; no `capabilities` alias; exact `max_turn_requests` stop reason; integer/string/null RequestId fixtures;
2. `SessionState` legal and illegal transitions, one terminal winner, duplicate terminal frames, close idempotence, response-vs-cancel and EOF-vs-cancel races;
3. response correlation, reverse request queueing, permission cancellation response, unknown request method-not-found, reverse ID removal, duplicate-response prevention, waiter wake, and exception-safe dispatcher;
4. unknown notifications/update variants/optional fields/`_meta` ignored regardless of vendor prefix;
5. chunk framing with a no-newline oversized frame, pipe fill before response, never-closing stderr, bounded transcript, and reader-thread join;
6. exact `session/cancel` notification with no ID, before/after prompt-response cancellation, disconnect, exactly-once behavior, and no TERM before protocol grace;
7. sandbox ABI gate, return semantics, full identity, two consecutive polls, final pre-prompt poll, missing sentinel, stale/reused PID, identity race, invalid `EINVAL`, writable exception root, task unsandboxed control, and host Seatbelt contamination;
8. raw-byte Git snapshots/deltas for staged, unstaged, untracked, deleted, rename, copy, conflict, quoted, non-UTF8, and preexisting changes;
9. fixed public labels, `agent_message` projection, artifact signature `Mapping[str, str] | None`, and secret/control/oversize sanitization across final text, paths, errors, and artifacts.

Run the focused red command from the plugin directory:

~~~text
/opt/homebrew/bin/python3 -m unittest -v tests.test_acp tests.test_sandbox_pid
~~~

Required red result: the new assertions fail because the modules do not yet exist; no old test is permitted to fail. Record this output in the private task evidence, then implement the minimum isolated modules.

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
    SessionState.FAILED: {SessionState.CLOSING},
    SessionState.CLOSING: {SessionState.CLOSED},
    SessionState.CLOSED: set(),
}

class LockedState:
    def __init__(self) -> None:
        self.lock = Lock()
        self.condition = Condition(self.lock)
        self.state = SessionState.NEW
        self.terminal_winner: str | None = None

    def transition(self, new_state: SessionState) -> None:
        with self.condition:
            if new_state not in LEGAL[self.state]:
                raise RuntimeError("ACP_PROTOCOL_ERROR")
            self.state = new_state
            self.condition.notify_all()

    def try_win_terminal(self, winner: Literal["completed", "cancelled", "failed", "timeout"]) -> bool:
        with self.condition:
            if self.terminal_winner is not None:
                return False
            self.terminal_winner = winner
            self.condition.notify_all()
            return True
~~~

`acp.py` adds a bounded NDJSON reader using `os.read(fd, 8192)`, a response map keyed by outgoing integer IDs, a reverse map keyed by legal non-null integer/string IDs, a bounded notification/reverse queue, one writer lock, and a dispatcher whose callback boundary catches every exception. `sandbox_pid.py` is still isolated from production selection and exposes the exact ABI constants and identity dataclass described in the design.

`CancellationToken` is implemented here as a lock, flag, and callback list. Its `cancel()` method never calls `kill`, `terminate`, `send_signal`, or process-group code. The process owner will attach those behaviors in Task 2.

### 1.3 Fake peer and focused green run

`tests/fixtures/fake_grok_acp.py` speaks only ACP NDJSON. It supports initialize, session/new, session/prompt, session/cancel, `session/update`, reverse permission, unknown request, malformed frame, oversized frame, EOF, stderr-fill, never-close, and configurable response/cancel races. It never emits a legacy report or output-format mode.

Run:

~~~text
/opt/homebrew/bin/python3 -m unittest -v tests.test_acp tests.test_sandbox_pid
/opt/homebrew/bin/python3 -m unittest discover -s tests -v
~~~

Required green result: both commands exit 0; the full discovery run reports the existing baseline 82/82 plus the new isolated tests. Run `git diff --check` and commit only these preparatory ACP modules/tests.

## Task 2: one atomic ACP cutover

**Commit boundary:** `feat: replace Grok child bridge with ACP v1`. No intermediate production selection exists. The commit is accepted only when contracts, runner, server, smoke, policy, fixture, tests, README, and old-path deletion are all present and the complete suite is green.

### 2.1 Contracts and safe projection

Replace the old contract with these dataclasses and exact bounds:

~~~python
@dataclass(frozen=True)
class ChangedFile:
    path: str
    kind: Literal["added", "modified", "deleted", "renamed", "untracked"]

@dataclass(frozen=True)
class EventSummary:
    kind: Literal["agent_message", "tool_call", "tool_update", "plan"]
    status: Literal["pending", "in_progress", "completed", "failed", "unknown"]
    label: Literal["agent message", "tool call", "tool update", "plan"]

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

Use `MAX_ROOT_BYTES=4096`, `MAX_PROMPT_BYTES=65536`, `MAX_FRAME_BYTES=262144`, `MAX_TRANSCRIPT_BYTES=1048576`, `MAX_STDERR_BYTES=262144`, `MAX_FINAL_MESSAGE_CHARS=8192`, `MAX_EVENT_SUMMARIES=128`, `MAX_EVENT_LABEL_CHARS=32`, `MAX_CHANGED_FILES=1024`, `MAX_CHANGED_PATH_CHARS=4096`, `MAX_ARTIFACT_PATH_CHARS=4096`, and `IO_CHUNK_BYTES=8192`. Implement the fixed-label `agent_message` event; never copy ACP titles. Sanitize every public string, path, error code, and artifact value; reject NUL/control/invalid Unicode, credential markers, and oversize values. Keep `artifacts` exactly `Mapping[str, str] | None` in every module.

### 2.2 Transport, protocol, reverse dispatch, and state

`ACPClient.run(prompt: str) -> ACPCompletion` performs the following typed calls in order: `initialize`, `session/new` with canonical `cwd` and `mcpServers: []`, review PID proof when mode is review, final PID proof immediately before `session/prompt`, one prompt, update projection, and terminal stop mapping. It sends integer protocol version 1 only. It accepts optional absent `agentCapabilities`, never accepts a `capabilities` alias, recognizes `max_turn_requests`, and validates incoming RequestId as integer/string/null (`integer`, `string`, or `null`) without coercion.

The reader uses bounded chunks and enqueues records; it never invokes a user callback directly. The dispatcher catches exceptions, calls `fail_once`, wins one terminal failure, answers/removes a reverse request exactly once, and notifies all pending waiters. For `session/request_permission`, send the exact cancelled outcome, remove the same ID, then initiate policy cancellation. For an unknown request with an ID, send one `-32601` response and remove it before failing. For null IDs, send one null-ID error and do not insert an integer alias. Unknown notifications, update variants, optional fields, and `_meta` are bounded-recorded and ignored regardless of prefix.

Use the design's exact `SessionState` table and `LockedState.transition`. Test every legal and illegal edge, terminal winner, duplicate terminal frame, permission/prompt race, EOF/cancel race, and close idempotence. A reader or dispatcher thread exception must produce a bounded typed result, never a 240-second waiter timeout.

### 2.3 PID sandbox module and review policy

Implement `bridge/sandbox_pid.py` with `ctypes.CDLL("/usr/lib/system/libsystem_sandbox.dylib", use_errno=True)`, `sandbox_check.argtypes=[c_int,c_char_p,c_int]`, the variadic fourth path argument, `SANDBOX_FILTER_PATH=1`, `SANDBOX_CHECK_NO_REPORT=0x40000000`, and the exact `proc_bsdinfo` arm64 layout (136 bytes; PID 12; PPID 16; comm 48; start seconds 120; start microseconds 128). The path call has this exact behavior:

~~~python
ctypes.set_errno(0)
rc = sandbox_check(pid, operation.encode("ascii"), SANDBOX_FILTER_PATH | SANDBOX_CHECK_NO_REPORT, ctypes.c_char_p(os.fsencode(path)))
if rc not in (0, 1):
    raise SandboxProofError("invalid sandbox_check return")
~~~

`proc_pidinfo(pid, 3, 0, buffer, 136)` must return 136 and `proc_pidpath` must resolve the fixed Grok image. Any missing symbol, OS/ABI mismatch, invalid return, `EINVAL`, short read, exit, identity change, or path change maps to `ACP_SANDBOX_ERROR`.

`prove_review_sandbox(process, root, deadline)` canonicalizes and rejects all writable exceptions, requires existing root/descendant-directory/descendant-file/fingerprint paths, polls at most 10 seconds, requires two complete passing sets for the same `(pid, ppid, start_sec, start_usec, comm, image_path)`, and repeats a complete set immediately before writing prompt. Each set also requires `sandbox_check(pid, NULL, 0) == 1`; a first-set 0 is an initialization race. Checks are reads 0, every listed leaf write 1, `~/.grok` and `/private/tmp` write 0. It never opens or parses the global event log. Task has a separate host-level unsandboxed control and is not silently accepted when inherited Seatbelt contamination is detected.

Tests include initialization race, fail-open, wrong concurrent child, exit/PID reuse, missing path, partial profile, read break, each mutation leaf, writable exception root/symlink, ABI/symbol drift, host contamination, and no capability narrowing. A live acceptance under a normal Codex sandbox is invalid evidence and must report `BLOCKED`.

### 2.4 Runner and Git facts

Implement one `runner.execute(mode, tool_input, token)` control flow with all phase variables initialized before `try` and a single primary-failure slot. The phase order is parse input, canonicalize/validate root, create private run, bounded version probe, Git-before, spawn ACP child and start stderr drain, initialize/session/new, sandbox proof, prompt, collect terminal response, Git-after, ordered cancellation if needed, bounded finalizer, bounded result/provenance writes, and safe serialization. Every phase has injected failure tests. Any post-spawn exception cancels and reaps. `client.close`, private writes, and serialization consume the remaining host deadline; a finalizer error never replaces the primary error.

Git snapshots call these commands exactly once per before/after snapshot:

~~~text
git status --porcelain=v1 -z --untracked-files=all
git diff --name-status -z --find-renames --find-copies HEAD --
~~~

Parse NUL bytes into a `GitEntry` map with raw path bytes, index/worktree status, source/destination for rename/copy, conflict status, and HEAD. Compare before and after maps so preexisting dirt is excluded. Emit destination for rename/copy, include staged/unstaged/untracked/deleted/conflict, accept quote/newline bytes from `-z`, and fail closed with `ACP_PROTOCOL_ERROR` for non-UTF8 public paths while retaining them privately. Tests spy that each named command runs once per snapshot and cover all listed cases.

### 2.5 Ordered cancellation, bounds, and finalization

`CancellationToken.cancel()` only changes state and invokes callbacks. The callback calls `ACPClient.request_cancel`, which under one lock wins cancellation once, enters `CANCELLING`, writes exactly one notification with no ID:

~~~json
{"jsonrpc":"2.0","method":"session/cancel","params":{"sessionId":"session-001"}}
~~~

It then answers/removes all pending permission IDs with the cancelled outcome, waits `PROTOCOL_GRACE_SEC=5`, and lets the runner TERM, wait `TERM_GRACE_SEC=5`, KILL, reap, close pipes, and join every thread. A response that wins first prevents cancellation; a later response cannot alter a cancellation winner. Tests assert ordering and exactly once for cancellation before/after response, permission, disconnect, repeated cancellation, and timeout.

Start stderr draining at `Popen` return, before any ACP wait. Bounded frame/transcript/stderr queues signal overflow immediately. Use one monotonic deadline shared by child, protocol grace, process cleanup, joins, and artifact writes. Closing pipes unblocks a peer that never closes; the finalizer joins reader/dispatcher/stderr threads before it returns. Tests cover no-newline overflow, pipe-fill-before-response, never-close stderr, reader join, timeout, EOF, child exit, TERM/KILL/reap, and post-spawn exceptions.

### 2.6 Server, smoke script, fixture, and policy ownership

`server.py` retains exactly two MCP descriptors and maps host cancellation, disconnect, and EOF to the callback-only token. It never starts a second approval flow. `scripts/mcp_smoke.py` is rewritten to run the ACP fake-peer MCP smoke test and report fields `transport`, `tools`, `approval_metadata`, `acp_session`, `outcome`, and `safe_artifacts`; it no longer patches a plain child. Delete `tests/fixtures/fake_grok.py`; all tests import `tests/fixtures/fake_grok_acp.py`.

`check_plugin_policy.py` parses Python with `ast` and inspects tokenized string/list literals. Its forbidden set contains exact `--allow`, `--permission-mode`, `--sandbox`, `--tools`, `--disallowed-tools`, `--deny`, `--disable-web-search`, `--no-memory`, `--no-subagents`, `--max-turns`, and `--max-turn-requests`. It accepts `--always-approve` and does not use substring matching. Separate AST name checks reject the removed `build_prompt`, `parse_report`, `Report`, and five-header constants after cutover. Tests include `--allow` versus `--always-approve`, every forbidden token, lookalikes, and source deletion.

### 2.7 Atomic cutover tests and commit

Run red tests for the new runner/server contracts against the old runtime, then implement all sections above without committing. The cutover must delete the old prompt/parser/report/argv paths from `contracts.py`/`runner.py`, remove the old fake fixture, migrate all imports and tests, and update README/docs/policy/smoke in the same commit. No intermediate state may be pushed or selected.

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

Create `/private/tmp/grokbuild-subagent-sdd/acp-acceptance/<run-id>` mode 0700. The coordinator owns `base.json`, `plugin-before.json`, `plugin-after.json`, `primary-before.json`, `primary-after.json`, `remote-before.txt`, `remote-after.txt`, `tps-before.txt`, `tps-after.txt`, `approval-transcript.jsonl`, `live-review.json`, `live-task.json`, `schema-validation.log`, and `final-report.md`. The remediation writer owns `/private/tmp/grokbuild-subagent-sdd/acp-plan-remediation-report.md`; neither report is committed.

For each plugin, primary, and TPS root run exactly these commands and store command, UTC time, exit code, stdout byte count, stderr byte count, and SHA-256:

~~~text
git -C ROOT rev-parse HEAD
git -C ROOT status --porcelain=v1 -z
git -C ROOT remote -v
~~~

Run them before and after; byte-compare status/remotes and compare HEAD. Any plugin/primary/TPS delta not explicitly owned fails acceptance. The schema record for every evidence JSON object is `{command: string, cwd: string, started_at: string, finished_at: string, exit_code: integer, stdout_sha256: string, stderr_sha256: string, stdout_bytes: integer, stderr_bytes: integer}`.

### 3.2 Exact two-root install and MCP evidence

Use two disposable roots outside the review writable exceptions. Run:

~~~text
/Applications/ChatGPT.app/Contents/Resources/codex plugin marketplace add /Users/andrewgordon/Projects/grok-codex-plugin
/Applications/ChatGPT.app/Contents/Resources/codex plugin marketplace list --json
(cd /private/tmp/grokbuild-acp-root-a && /Applications/ChatGPT.app/Contents/Resources/codex plugin list --available --json)
(cd /private/tmp/grokbuild-acp-root-b && /Applications/ChatGPT.app/Contents/Resources/codex plugin list --available --json)
/opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/scripts/mcp_smoke.py
~~~

Required JSON fields are marketplace `personal`, plugin `grokbuild-subagent`, server `grokbuild-subagent`, exact tools `grok_review`/`grok_task`, approval modes `approve`/`prompt`, ACP session success, and safe artifact paths. Do not infer visibility from one root or from a child response.

### 3.3 Approval evidence and live review/task

The top-level coordinator invokes exactly one native `grok_task`; no nested worker may invoke it. The host-visible Codex transcript is the authoritative approval source. Write event 1 as the one granted outer `grok_task` approval with stable sequence, timestamp, and call ID. Write event 2 from private bridge provenance with `spawn_started_at` and child PID. Check event order and that event 1 precedes event 2. Child `--always-approve`, ACP permission, and nested-worker output are not approval evidence. If the host transcript lacks a stable event/timestamp/sequence, mark acceptance `BLOCKED` and do not infer approval.

Live review uses an operator-owned existing repository whose canonical path is outside `~/.grok`, `/tmp`, `/var/tmp`, `/private/tmp`, `/private/var/tmp`, `/private/var/folders`, and `/var/folders`. Prove the child PID sandbox before prompt and again at the prompt write boundary; record zero outer approvals, no reverse permission prompt, structured ACP completion, fixed labels, safe artifacts, and identical Git before/after.

Live task uses a clean linked worktree. Record exactly one outer approval event, ACP completion, real inspect/edit/shell/test activity, independently derived Git changed files, private artifacts, unchanged primary checkout, clean plugin checkout, no remote, and unchanged TPS. Record the task unsandboxed control separately; do not claim review proof from task or from a Codex-sandboxed host. Remote web/MCP side effects remain a documented limitation.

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
- [ ] Dispatcher catches callback failures, removes reverse IDs exactly once, wakes all waiters, and starts cancellation.
- [ ] Token has no signal/process-group behavior; exact cancellation notification precedes TERM/KILL/reap.
- [ ] Complete suite gates every commit/task boundary; atomic cutover owns smoke and fake fixture.
- [ ] Protocol version/capabilities/RequestId/stop reason/MCP shapes match official v1; unknown extensions are ignored safely.
- [ ] Chunked framing, stderr drain, shared deadlines, joins, phase-injection, Git before/after, fixed labels, and secret-safe bounds have explicit tests.
- [ ] Approval evidence has a real top-level source/order or reports BLOCKED; no nested worker satisfies it.
- [ ] Plugin, primary, remote, and TPS snapshots compare before/after; acceptance evidence is private and uncommitted.
