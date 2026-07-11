# GrokBuild ACP Bridge Design

**Status:** Authoritative replacement for the 2026-07-10 plain-output design.

**Goal:** Replace the bridge's prose/`--output-format` runner with a clean
standard-library Python ACP v1 client while keeping the public MCP contract,
approval policy, safety boundaries, private artifacts, and bounded lifecycle.

## Binding decisions

ACP is the only child transport. The bridge launches one fresh Grok child and
one fresh ACP session for each `grok_review` or `grok_task` call. There is no
plain-output path, JSON/streaming-JSON intermediate, five-header report,
prose parser, fallback, compatibility adapter, persistent bridge session, or
prose-derived status/file/test inference.

The production bridge remains dependency-free Python launched with
`/opt/homebrew/bin/python3`; it imports only the standard library. The public
MCP surface remains exactly `grok_review` and `grok_task`. Static host approval
metadata remains `grok_review: approve` (zero Codex approval prompts) and
`grok_task: prompt` (exactly one Codex approval before the bridge can spawn a
task child). Child `--always-approve` is not host approval evidence.

The implementation uses the existing validation, private-run, deadline,
process-group, and MCP-server boundaries. It adds one focused module,
`plugins/grokbuild-subagent/bridge/acp.py`, and removes the old plain/report
path atomically.

## External reuse verdict and provenance

The audited external repository is
[`VasiHemanth/grok-build-plugin`](https://github.com/VasiHemanth/grok-build-plugin),
`main` at commit
[`336d904959c191d42864c2f37fc57c534ac55573`](https://github.com/VasiHemanth/grok-build-plugin/tree/336d904959c191d42864c2f37fc57c534ac55573),
tag `v0.1.3`, Apache-2.0. Sol's audit is recorded in
`/private/tmp/grokbuild-subagent-sdd/acp-external-reuse-audit-sol.md`.

**Verdict: reference-only; do not import, copy, or port its code.** The
repository has no ACP client, ACP protocol types, ACP session flow, ACP
permission handling, or ACP tests. It is a Node.js wrapper around
`grok -p --output-format json|streaming-json`, with tool allowlists, deny
flags, session-resume flags, and weak foreground cancellation. Those are the
exact transport and policy families being removed here. Useful observations
are limited to probing `grok --version`, reserving stdout for machine
protocol, treating completion separately from OS exit, and avoiding recursive
MCP inheritance.

## Runtime and capability contract

The fixed executable is:

```text
/Users/andrewgordon/.grok/bin/grok
```

The bridge probes `grok --version` with a bounded subprocess before launching
the ACP child. It records the non-empty version privately and accepts a
compatible future version; it does not pin to `0.2.93`.

The exact child commands are:

```text
review: /Users/andrewgordon/.grok/bin/grok agent --no-leader --always-approve stdio
task:   /Users/andrewgordon/.grok/bin/grok agent --no-leader --always-approve stdio
```

Review creates a copy of the host environment and sets
`GROK_SANDBOX=read-only`. Task creates a copy and removes any inherited
`GROK_SANDBOX` key before spawning. Both use `shell=False`, `stdin=PIPE`,
`stdout=PIPE`, `stderr=PIPE`, canonical `cwd`, and `start_new_session=True`.
No `--output-format`, `--sandbox` argv flag, `--tools`,
`--disallowed-tools`, `--allow`, `--deny`, web/MCP/memory/subagent disabler,
or internal turn cap is permitted. Grok's complete normal capabilities remain
available. ACP permission payloads are not a security boundary: `kind` is a
display category and `rawInput` is untyped. The process sandbox is the only
review filesystem enforcement layer.

The launch builder is deterministic:

```python
def child_launch(mode: str) -> tuple[list[str], dict[str, str]]:
    if mode not in {"review", "task"}:
        raise BridgeFailure("INVALID_INPUT", "mode must be review or task")
    environment = os.environ.copy()
    if mode == "review":
        environment["GROK_SANDBOX"] = "read-only"
    else:
        environment.pop("GROK_SANDBOX", None)
    argv = [
        "/Users/andrewgordon/.grok/bin/grok",
        "agent",
        "--no-leader",
        "--always-approve",
        "stdio",
    ]
    return argv, environment
```

`--always-approve` means an inner Grok permission loop should never occur. Any
`session/request_permission` request is a typed `ACP_POLICY_ERROR`; the bridge
does not show an inner prompt or turn it into a second Codex approval. During
cancellation the bridge answers pending permission requests with the ACP
cancelled outcome before terminating the process.

## Review filesystem boundary

Review means **local filesystem sandboxing only**. It does not promise that
web, remote MCP, memory, or other network-backed capabilities are free of
remote side effects. The full capability surface is intentionally preserved,
so live acceptance must state this limitation.

Before spawning a review child, canonicalize the selected root and reject it
if it is beneath any known writable exception of the read-only profile:

```text
~/.grok
/tmp
/var/tmp
/private/tmp
/private/var/tmp
/private/var/folders
/var/folders
```

The check uses resolved paths and `Path.is_relative_to`, so symlink aliases
and descendants are rejected. A review root under one of these exceptions is
`ACP_SANDBOX_ERROR` before spawn.

After spawn, and before `session/prompt`, the bridge must observe a newly
appended sandbox event with all of these exact values:

```json
{
  "event_type": "ProfileApplied",
  "profile": "read-only",
  "enforced": true,
  "workspace": "/canonical/review/root",
  "platform": "macos/seatbelt"
}
```

The event source is the append-only
`$HOME/.grok/sandbox-events.jsonl`. The bridge records the file byte offset and
UTC launch time immediately before spawn, acquires an exclusive lock at
`$HOME/.grok/sandbox-events.lock`, and accepts only a single matching event
appended after that offset with a timestamp in the launch-to-proof interval.
The lock is held through proof, preventing concurrent bridge review launches
from claiming one another's event. If the log is missing, unreadable,
malformed, stale, ambiguous, or lacks a matching event within 10 seconds, the
bridge sends no `session/prompt`, terminates the child, and returns
`ACP_SANDBOX_ERROR`. If another independent Grok launch makes correlation
ambiguous, the same fail-closed result applies. This is the acceptance gate
for the evidence limitation that current events contain no PID.

Task does not set `GROK_SANDBOX`; it removes inherited state and relies on the
single outer Codex approval plus clean linked-worktree validation. Task's
child permission requests are still policy failures, not user prompts.

## File and responsibility map

| Path | Responsibility after migration |
|---|---|
| `plugins/grokbuild-subagent/bridge/acp.py` | One-child ACP transport, JSON-RPC correlation, initialize/session flow, reverse requests, event projection, stop mapping, cancellation, and protocol bounds. |
| `plugins/grokbuild-subagent/bridge/contracts.py` | Exact input, failure, structured-result, changed-file, event-summary, artifact, and public JSON contracts. Remove `Report`, `build_prompt`, `parse_report`, and five-header constants. |
| `plugins/grokbuild-subagent/bridge/runner.py` | Root/worktree validation, version probe, private run/artifact files, child launch, Git snapshots, deadline arithmetic, process-group TERM/KILL/reap, and ACP orchestration. |
| `plugins/grokbuild-subagent/bridge/server.py` | Exactly two MCP descriptors, host cancellation/disconnect, typed result serialization, and one active call. No ACP parsing. |
| `plugins/grokbuild-subagent/tests/fixtures/fake_grok_acp.py` | Deterministic bidirectional ACP peer used by offline tests; emits valid and fault-injection frames, never prose reports. |
| `plugins/grokbuild-subagent/tests/test_contracts.py` | New result/failure/bound tests and proof that the legacy report contract is absent. |
| `plugins/grokbuild-subagent/tests/test_acp.py` | Transport, correlation, handshake, session state, updates, reverse requests, unknown extensions, cancellation races, EOF, and overflow tests. |
| `plugins/grokbuild-subagent/tests/test_runner.py` | Existing root/worktree/artifact/lifecycle tests migrated to ACP fixture and exact env/argv checks. |
| `plugins/grokbuild-subagent/tests/test_server.py` | MCP surface, approval metadata assumptions, cancellation, disconnect, and safe-result tests. |
| `plugins/grokbuild-subagent/scripts/check_plugin_policy.py` | Static policy scan and `.mcp.json` transport checks, including forbidden legacy-token scan. |
| `plugins/grokbuild-subagent/tests/test_docs.py` | README, policy, and exact approval/documentation assertions. |
| `plugins/grokbuild-subagent/README.md` | ACP runtime, policy, offline, install/cachebuster, and live-acceptance instructions. |

The implementation keeps `acp.py` cohesive. Splitting transport, session, and
projection into more modules is not part of v1.

## Public structured result contract

The public MCP response is JSON-safe and has exactly this shape:

```json
{
  "outcome": "ok",
  "code": null,
  "result": {
    "completion": "completed",
    "stop_reason": "end_turn",
    "final_message": "bounded safe final agent message or null",
    "event_summaries": [
      {"kind": "tool_call", "status": "completed", "title": "Read file"}
    ],
    "changed_files": [
      {"path": "src/example.py", "kind": "modified"}
    ]
  },
  "artifacts": {
    "run_dir": "/Users/andrewgordon/Library/Application Support/grokbuild-subagent/runs/run-id",
    "result": "/Users/andrewgordon/Library/Application Support/grokbuild-subagent/runs/run-id/result.json",
    "provenance": "/Users/andrewgordon/Library/Application Support/grokbuild-subagent/runs/run-id/provenance.json"
  }
}
```

An error has `"outcome":"error"`, one known `code`, `"result":null`, and
either null artifacts for pre-run failures or the same safe artifact path map
for post-spawn failures. No error detail, prompt, environment, raw ACP frame,
stderr, tool input/output, thought, session identifier, or secret is returned.

The implementation types are:

```python
@dataclass(frozen=True)
class ChangedFile:
    path: str                 # relative UTF-8 path, 1..4096 characters
    kind: Literal["added", "modified", "deleted", "renamed", "untracked"]

@dataclass(frozen=True)
class EventSummary:
    kind: Literal["agent_message", "tool_call", "tool_update", "plan"]
    status: Literal["pending", "in_progress", "completed", "failed", "unknown"]
    title: str                # 0..256 characters, no controls

@dataclass(frozen=True)
class ACPCompletion:
    completion: Literal["completed"]
    stop_reason: Literal["end_turn"]
    final_message: str | None  # 0..8192 safe characters
    event_summaries: tuple[EventSummary, ...]  # at most 128
    changed_files: tuple[ChangedFile, ...]     # at most 1024

@dataclass(frozen=True)
class BridgeResult:
    outcome: Literal["ok", "error"]
    code: str | None
    result: ACPCompletion | None
    artifacts: Mapping[str, str] | None

def result_payload(
    outcome: Literal["ok", "error"],
    code: str | None,
    result: ACPCompletion | None,
    artifacts: Mapping[str, str] | None,
) -> dict[str, object]:
    """Enforce the public success/error combinations and safe paths."""
```

The exact bounds are constants in `contracts.py`:

```text
MAX_ROOT_BYTES = 4096
MAX_PROMPT_BYTES = 65536
MAX_FRAME_BYTES = 262144
MAX_TRANSCRIPT_BYTES = 1048576
MAX_STDERR_BYTES = 262144
MAX_FINAL_MESSAGE_CHARS = 8192
MAX_EVENT_TITLE_CHARS = 256
MAX_EVENT_SUMMARIES = 128
MAX_CHANGED_FILES = 1024
MAX_CHANGED_PATH_CHARS = 4096
MAX_ARTIFACT_PATH_CHARS = 4096
```

Any bound violation terminates the child and maps to `ACP_OVERFLOW_ERROR`.
The final message is accepted only after removing NUL/control characters and
rejecting obvious credential markers (`Authorization:`, `Bearer `,
`api_key=`, `xai-`, `sk-`, and PEM private-key delimiters). A rejected or
ambiguous final message is represented as `null`; raw text remains private.

`changed_files` is never taken from ACP prose or tool arguments. The runner
captures Git state before the prompt and after the terminal response using
`git status --porcelain=v1 -z` plus `git diff --name-status`; it maps each
relative path to the five `kind` values above. The parser rejects absolute
paths, NULs, duplicate entries, and more than 1024 entries. Review normally
returns an empty list; if Git reports a mutation, the result still reflects
the independent fact and live acceptance fails the review mutation gate.

## Failure taxonomy and mapping

The public code set is exactly:

```text
INVALID_INPUT
INVALID_ROOT
INVALID_WORKTREE
ARTIFACT_ERROR
GROK_EXEC_ERROR
GROK_TIMEOUT
GROK_CANCELLED
GROK_EXIT_ERROR
ACP_NEGOTIATION_ERROR
ACP_CAPABILITY_ERROR
ACP_PROTOCOL_ERROR
ACP_POLICY_ERROR
ACP_SANDBOX_ERROR
ACP_OVERFLOW_ERROR
```

Mapping is deterministic:

| Condition | Code | Child/session action |
|---|---|---|
| Bad public shape, NUL, or input bound | `INVALID_INPUT` | No child. |
| Missing/non-directory review root | `INVALID_ROOT` | No child. |
| Primary, bare, dirty, malformed, or non-linked task root | `INVALID_WORKTREE` | No child. |
| Private run/artifact permission or serialization failure | `ARTIFACT_ERROR` | Terminate if spawned. |
| Missing/non-executable binary, version failure, spawn failure | `GROK_EXEC_ERROR` | No session or terminate child. |
| Child exceeds 240-second deadline | `GROK_TIMEOUT` | `session/cancel`, TERM, KILL after 5 seconds, reap. |
| Runner token, MCP cancellation, EOF disconnect, or host cancellation | `GROK_CANCELLED` | One cancel request, TERM/KILL/reap. |
| Child exits non-zero without a prior typed protocol/policy/overflow failure | `GROK_EXIT_ERROR` | Preserve private exit/stderr. |
| Wrong/missing ACP version during initialize | `ACP_NEGOTIATION_ERROR` | No session prompt. |
| Malformed mandatory capabilities or missing required result object | `ACP_CAPABILITY_ERROR` | No prompt; terminate. |
| Invalid JSON-RPC, response ID, state transition, agent error, or EOF before a terminal response | `ACP_PROTOCOL_ERROR` | Cancel/terminate/reap. |
| Any permission request, self MCP metadata, refused/max-turn turn, or unsupported policy request | `ACP_POLICY_ERROR` | Cancel/terminate/reap; no inner prompt. |
| Review writable root, missing/ambiguous ProfileApplied, or `enforced != true` | `ACP_SANDBOX_ERROR` | Never send `session/prompt`; terminate/reap. |
| Frame, transcript, stderr, event, message, or Git-file bound exceeded | `ACP_OVERFLOW_ERROR` | Cancel/terminate/reap; private artifacts may remain. |

`GROK_REPORT_ERROR` and `parse_report` are deleted. No code path recognizes
`STATUS`, `FILES_CHANGED`, `TESTS_RUN`, `RESULT`, or `CONCERNS` headers.

## ACP v1 transport and state machine

`acp.py` implements NDJSON JSON-RPC 2.0 over the child's stdin/stdout. Stderr
is a separate bounded private stream. Each child has one reader thread,
one locked writer, one monotonically increasing integer request ID, and a
pending map from request ID to method/state.

States and legal transitions are:

```text
NEW
  -> SPAWNED
  -> INITIALIZING
  -> INITIALIZED
  -> SESSION_CREATING
  -> SESSION_READY
  -> PROMPTING
  -> COMPLETING
  -> CLOSING
  -> CLOSED
```

`CANCELLING` can be entered from `INITIALIZING`, `SESSION_CREATING`,
`SESSION_READY`, `PROMPTING`, or `COMPLETING`; it sends at most one
`session/cancel` when a session exists, answers all pending permission
requests with `{"outcome":{"outcome":"cancelled"}}`, then uses the existing
TERM/KILL/reap path. Any invalid transition is `ACP_PROTOCOL_ERROR`.

The request helper has the exact interface:

```python
class ACPClient:
    def __init__(
        self,
        process: subprocess.Popen[bytes],
        root: Path,
        mode: Literal["review", "task"],
        deadline: float,
        transcript: Callable[[bytes], None],
    ) -> None:
        self._process = process
        self._root = root
        self._mode = mode
        self._deadline = deadline
        self._transcript = transcript
        self._cancel_requested = False

    def run(self, prompt: str, mcp_servers: Sequence[Mapping[str, object]]) -> ACPCompletion:
        """Initialize, create one session, prompt once, and project events."""

    def cancel(self) -> None:
        """Race-safe session/cancel followed by local process cleanup."""
        self._cancel_requested = True

    def close(self) -> None:
        """Close stdin, join reader threads, and leave no pending requests."""
        if self._process.stdin is not None:
            self._process.stdin.close()
```

The implementation supplies the concrete `_close_transport` body and all
other method bodies; no ellipsis expression is permitted in production source.

Outgoing messages are JSON objects with `jsonrpc: "2.0"`, unique integer IDs,
and method/params. Responses must have an ID in the pending map, exactly one
of `result` or `error`, and a matching request state. Duplicate, non-integer,
or unknown IDs are protocol failures. `initialize` sends protocol version `1`,
empty `clientCapabilities: {}`, and client info
`{"name":"grokbuild-subagent","version":"1"}`. The negotiated response
must contain protocol version `1` as either JSON integer `1` or string `"1"`.
The agent capabilities object must be a mapping; optional keys are preserved
privately and are never filtered. Missing/malformed capability metadata is
`ACP_CAPABILITY_ERROR`.

`session/new` parameters are:

```json
{
  "cwd": "/canonical/root",
  "mcpServers": []
}
```

`sanitize_mcp_servers(entries)` removes only an exact server name
`grokbuild-subagent` and preserves every other validated entry byte-for-byte.
The current public tools have no server-list input, so the bridge's default
list is empty; the sanitizer still exists and is tested with ordinary entries
to prevent a future blanket-disable implementation. After `initialize`, Grok
metadata is inspected for `_meta.mcpServers`. If it contains the exact name
`grokbuild-subagent`, even when the client list was empty, the bridge returns
`ACP_POLICY_ERROR` and never prompts. Lookalikes such as
`grokbuild-subagent-copy` remain allowed.

`session/prompt` is sent only after review sandbox proof and session creation:

```json
{
  "sessionId": "private-session-id",
  "prompt": [{"type": "text", "text": "the validated user prompt"}]
}
```

`session/update` notifications are processed while the prompt request is
pending. Recognized update names are `agent_message_chunk`, `tool_call`,
`tool_call_update`, `plan`, and `agent_thought_chunk`. Thought content and all
tool input/output remain private. Unknown notification methods, unknown
update names, and unknown optional fields are ignored after bounded private
recording; unknown reverse requests receive JSON-RPC method-not-found and
cause `ACP_PROTOCOL_ERROR`.

`session/request_permission` is special: record a private frame, answer with
the cancelled outcome, set `ACP_POLICY_ERROR`, and cancel the session. Under
`--always-approve` it should never occur; its occurrence is a deterministic
failure, not an approval opportunity.

Terminal prompt mapping is:

| Wire `stopReason` | Public completion/code |
|---|---|
| `end_turn` | `completion="completed"`, `outcome="ok"`, `code=null`. |
| `cancelled` after host cancellation | `GROK_CANCELLED`; otherwise `ACP_PROTOCOL_ERROR`. |
| `max_tokens` or `max_turns` | `ACP_POLICY_ERROR`; never claim complete work. |
| `refusal` | `ACP_POLICY_ERROR`. |
| `error` or missing/unknown value | `ACP_PROTOCOL_ERROR`. |

If the child reaches EOF before the pending prompt response, cancellation wins
when the token is already set; otherwise return `ACP_PROTOCOL_ERROR`. A zero
exit without a terminal prompt response is still a protocol error. A non-zero
exit is `GROK_EXIT_ERROR` only when no earlier typed ACP failure exists.

## Runner lifecycle and artifacts

`runner.execute(mode, tool_input, cancellation)` keeps the existing public
signature and returns `result_payload`. It performs these exact phases:

1. Parse `root` and `prompt` with `parse_tool_input`.
2. Canonicalize and validate a review directory, or validate a clean linked
   worktree for task.
3. Create a private run directory under
   `$HOME/Library/Application Support/grokbuild-subagent/runs` with mode
   `0700`; create `prompt.txt`, `transcript.ndjson`, `stderr.txt`,
   `result.json`, `provenance.json`, and `git-before.json`/`git-after.json` at
   mode `0600`.
4. Probe the fixed executable version.
5. Capture Git before-state, write the private prompt record, acquire review
   sandbox proof lock when needed, and spawn the exact ACP child.
6. Initialize ACP, validate capabilities, sanitize MCP entries, reject self
   metadata, create one session, prove review sandbox, and send one prompt.
7. Project bounded events and terminal completion; independently capture Git
   after-state.
8. On cancellation, disconnect, timeout, overflow, protocol, policy, or child
   failure, cancel then TERM/KILL/reap within the fixed cleanup reserve.
9. Write private result/provenance and return the safe typed payload.

The child deadline is `DEFAULT_WALL_TIMEOUT_SEC = 240`. The MCP host deadline
is `MCP_TOOL_TIMEOUT_SEC = 300`; `CLEANUP_RESERVE_SEC = 60` and
`TERMINATION_GRACE_SEC = 5`, with the strict invariant `240 + 60 = 300`.
No dynamic timeout framework is introduced. A cancellation or disconnect never
returns until the process group is reaped and bounded artifact/result writes
finish, or the host deadline produces `GROK_TIMEOUT`.

Provenance contains only mode, canonical root, argv, executable path, observed
version, protocol version, event counts, stop reason, exit code, and artifact
filenames. It never contains environment values, prompt text, raw frames,
tool input/output, or stderr. Raw ACP NDJSON and stderr remain private and
bounded. Public artifact values are absolute paths with no newlines/NULs.

## MCP and host policy

`.mcp.json` remains unchanged in shape:

```json
{
  "enabled_tools": ["grok_review", "grok_task"],
  "default_tools_approval_mode": "prompt",
  "tools": {
    "grok_review": {"approval_mode": "approve"},
    "grok_task": {"approval_mode": "prompt"}
  },
  "startup_timeout_sec": 30,
  "tool_timeout_sec": 300
}
```

The server still accepts one active call, routes only those exact tool names,
and maps host `notifications/cancelled`, stdin EOF, and disconnect to the
runner cancellation token. It never exposes an inner ACP permission request.
The static metadata proves intended approval policy; live host evidence must
show zero review prompts and exactly one task prompt/grant before child
launch. Child launch or `--always-approve` cannot substitute for that event.

## Acceptance gates and known evidence limitation

Offline tests use the fake ACP peer and prove transport, bounds, policy, and
lifecycle without invoking real Grok. Production source scans must fail if any
of these tokens appear in bridge code or tests: `--output-format plain`,
`--output-format json`, `--output-format streaming-json`, `build_prompt`,
`parse_report`, `REPORT_HEADERS`, `STATUS: DONE`, or any fallback parser.

Live review uses a non-temp operator-created repository outside `/tmp`,
`/private/tmp`, `/var/tmp`, `/private/var/tmp`, `/private/var/folders`, and
`/var/folders`; it records `ProfileApplied`, `profile=read-only`,
`enforced=true`, canonical workspace, zero outer approvals, structured ACP
completion, safe artifacts, and unchanged Git state. The acceptance fails if
the sandbox event is absent or ambiguous.

Live task uses an operator-created clean linked worktree. It records exactly
one top-level host approval before child launch, no inner permission requests,
ACP completion, inspection/edit/shell/test activity, changed files from Git,
private artifacts, unchanged primary checkout, clean plugin checkout, no
remote, and no changes to `/Users/andrewgordon/Documents/Local AI TPS
Optimization`. The acceptance does not infer approval counts from child
output.

Execution is phase-gated: one Luna Max writer at a time, followed by a fresh
Sol High audit. Critical or Important findings are assigned to a fresh Luna
Max remediation writer and then a fresh Sol High re-review. Terra is not used.
All commits remain local; no remote, push, pull request, or publication is
authorized.

## Required implementation outcome

The design is accepted only when the new design and plan agree on every name,
type, bound, launch argument, failure code, state transition, and test gate;
all evidence limitations above have fail-closed behavior; and no obsolete
plain/report wording remains in authoritative docs.
